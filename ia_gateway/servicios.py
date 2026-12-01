"""Servicio principal del gateway: completar() con respaldo, continuacion y registro de uso."""

import logging
import time
from dataclasses import dataclass

from .adaptadores import obtener_adaptador
from .adaptadores.base import ErrorProveedor, ProveedorCaido
from .adaptadores.openai_compatible import limpiar_mensaje_asistente
from .enrutador import Candidato, cadena, registrar_fallo
from .models import ModeloIA, UsoIA
from .tareas import TAREAS

logger = logging.getLogger(__name__)

PEDIDO_CONTINUAR = "Continúa exactamente donde quedaste, sin repetir lo ya escrito."


class SinRespuestaIA(Exception):
    """Ningun modelo respondio o se agoto el tiempo total; el llamador usa su respaldo sin IA."""


@dataclass
class ResultadoIA:
    texto: str
    modelo: ModeloIA
    continuaciones: int
    uso: UsoIA


def _ms(desde: float) -> int:
    return int((time.monotonic() - desde) * 1000)


def _mensaje_asistente(respuesta) -> dict:
    if respuesta.mensaje_crudo:
        return limpiar_mensaje_asistente(respuesta.mensaje_crudo)
    return {"role": "assistant", "content": respuesta.texto}


def completar(*, tarea: str, mensajes: list[dict], usuario=None, modo: str = "RAPIDO") -> ResultadoIA:
    """Resuelve la tarea con la cadena de modelos del modo, continuando respuestas cortadas."""
    config = TAREAS[tarea]
    modo_efectivo = config.modo_forzado or modo
    requisitos = {"requiere_tools": config.requiere_tools, "requiere_json": config.requiere_json}
    inicio = time.monotonic()
    limite = inicio + config.timeout_total

    candidatos = cadena(modo_efectivo, **requisitos)
    if config.max_modelos is not None:
        candidatos = candidatos[: config.max_modelos]
    pendientes = list(candidatos)
    usados: set[int] = set()

    intentos: list[dict] = []
    tokens_entrada = tokens_salida = 0
    acumulado = None  # (texto, candidato, continuaciones) de una respuesta cortada
    final = None

    while pendientes and final is None:
        candidato: Candidato = pendientes.pop(0)
        usados.add(candidato.modelo.id)
        modelo = candidato.modelo
        adaptador = obtener_adaptador(candidato.proveedor.tipo_adaptador)
        tope = min(config.max_tokens, modelo.max_tokens_salida)
        trabajo = list(mensajes)
        texto = ""
        continuaciones = 0
        fallo = False
        cortado = False

        while True:
            restante = limite - time.monotonic()
            if restante <= 0:
                pendientes = []
                fallo = True
                break
            paso = time.monotonic()
            try:
                respuesta = adaptador.completar(
                    url_base=candidato.proveedor.url_base,
                    api_key=candidato.api_key,
                    modelo=modelo.identificador,
                    mensajes=trabajo,
                    tools=None,
                    formato_json=config.requiere_json,
                    max_tokens=tope,
                    temperatura=config.temperatura,
                    opciones=modelo.opciones_extra,
                    timeout=min(config.timeout_intento, restante),
                )
            except Exception as exc:
                if isinstance(exc, ErrorProveedor):
                    error = exc
                else:
                    logger.exception("Error inesperado del adaptador con el modelo %s", modelo.identificador)
                    error = ProveedorCaido("Error inesperado del adaptador")
                registrar_fallo(candidato, error)
                intentos.append({"modelo": modelo.identificador, "resultado": type(error).__name__, "ms": _ms(paso)})
                fallo = True
                break

            intentos.append({"modelo": modelo.identificador, "resultado": "OK", "ms": _ms(paso)})
            tokens_entrada += respuesta.tokens_entrada
            tokens_salida += respuesta.tokens_salida
            texto += respuesta.texto
            cortado = respuesta.corte_por_longitud
            if cortado and continuaciones < config.continuaciones:
                trabajo = trabajo + [_mensaje_asistente(respuesta), {"role": "user", "content": PEDIDO_CONTINUAR}]
                continuaciones += 1
                continue
            break

        if fallo:
            if acumulado is not None and not pendientes:
                final = acumulado
            continue
        if not cortado:
            final = (texto, candidato, continuaciones)
            continue

        # Continuaciones agotadas y sigue cortado: probar un modelo con mas capacidad de salida.
        acumulado = (texto, candidato, continuaciones)
        pendientes = []
        for otro in cadena("RAZONAMIENTO", **requisitos):
            if otro.modelo.id not in usados and otro.modelo.max_tokens_salida > modelo.max_tokens_salida:
                pendientes = [otro]
                break
        if not pendientes:
            final = acumulado

    if final is None and acumulado is not None:
        final = acumulado

    campos = {
        "usuario": usuario,
        "tarea": tarea,
        "modo_pedido": modo,
        "intentos": intentos,
        "tokens_entrada": tokens_entrada,
        "tokens_salida": tokens_salida,
        "duracion_ms": _ms(inicio),
    }
    if final is None:
        UsoIA.objects.create(resultado=UsoIA.Resultado.ERROR, **campos)
        raise SinRespuestaIA(f"Ningun modelo respondio para la tarea {tarea}")

    texto, candidato, continuaciones = final
    uso = UsoIA.objects.create(
        modelo=candidato.modelo,
        proveedor=candidato.proveedor,
        continuaciones=continuaciones,
        resultado=UsoIA.Resultado.OK,
        **campos,
    )
    return ResultadoIA(texto=texto, modelo=candidato.modelo, continuaciones=continuaciones, uso=uso)
