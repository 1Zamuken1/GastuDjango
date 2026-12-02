"""Servicio principal del gateway: completar() y conversar_con_tools() con respaldo y registro de uso."""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from .adaptadores import obtener_adaptador
from .adaptadores.base import ErrorProveedor, ProveedorCaido
from .adaptadores.openai_compatible import limpiar_mensaje_asistente
from .enrutador import Candidato, cadena, modelo_principal, registrar_fallo
from .models import ModeloIA, UsoIA
from .tareas import TAREAS

logger = logging.getLogger(__name__)

PEDIDO_CONTINUAR = "Continúa exactamente donde quedaste, sin repetir lo ya escrito."
MAX_TOOL_CALLS_POR_VUELTA = 5
# Reserva de salida en vueltas que ofrecen tools: cubre el razonamiento de gpt-oss y una
# llamada grande (plan de 20 filas). Dos vueltas caben en los 8000 tokens/minuto de Groq.
TOPE_VUELTA_CON_TOOLS = 900
MAX_ARGUMENTOS_BYTES = 4000


class SinRespuestaIA(Exception):
    """Ningun modelo respondio o se agoto el tiempo total; el llamador usa su respaldo sin IA."""


@dataclass
class ResultadoIA:
    texto: str
    modelo: ModeloIA
    continuaciones: int
    uso: UsoIA
    es_respaldo: bool = False  # respondio un modelo distinto al principal del modo


def _ms(desde: float) -> int:
    return int((time.monotonic() - desde) * 1000)


def _mensaje_asistente(respuesta) -> dict:
    if respuesta.mensaje_crudo:
        return limpiar_mensaje_asistente(respuesta.mensaje_crudo)
    mensaje = {"role": "assistant", "content": respuesta.texto}
    if respuesta.tool_calls:
        mensaje["tool_calls"] = respuesta.tool_calls
    return mensaje


class _SinTiempo(Exception):
    """Se agoto el presupuesto total de la tarea."""


class _Ejecucion:
    """Estado compartido de una tarea: candidatos, plazo, intentos fallidos y tokens."""

    def __init__(self, tarea: str, modo: str, usuario):
        self.tarea = tarea
        self.modo = modo
        self.usuario = usuario
        self.config = TAREAS[tarea]
        self.modo_efectivo = self.config.modo_forzado or modo
        self.requisitos = {"requiere_tools": self.config.requiere_tools, "requiere_json": self.config.requiere_json}
        self.inicio = time.monotonic()
        self.limite = self.inicio + self.config.timeout_total
        candidatos = cadena(self.modo_efectivo, **self.requisitos)
        if self.config.max_modelos is not None:
            candidatos = candidatos[: self.config.max_modelos]
        self.candidatos = list(candidatos)
        self.intentos: list[dict] = []
        self.tokens_entrada = 0
        self.tokens_salida = 0

    def llamar(self, candidato: Candidato, mensajes: list[dict], tools, max_tokens: int):
        """Una llamada al adaptador. Devuelve la respuesta, o None si fallo (ya registrado)."""
        restante = self.limite - time.monotonic()
        if restante <= 0:
            raise _SinTiempo()
        modelo = candidato.modelo
        adaptador = obtener_adaptador(candidato.proveedor.tipo_adaptador)
        paso = time.monotonic()
        try:
            respuesta = adaptador.completar(
                url_base=candidato.proveedor.url_base,
                api_key=candidato.api_key,
                modelo=modelo.identificador,
                mensajes=mensajes,
                tools=tools,
                formato_json=self.config.requiere_json,
                max_tokens=max_tokens,
                temperatura=self.config.temperatura,
                opciones=modelo.opciones_extra,
                timeout=min(self.config.timeout_intento, restante),
            )
        except Exception as exc:
            if isinstance(exc, ErrorProveedor):
                error = exc
            else:
                logger.exception("Error inesperado del adaptador con el modelo %s", modelo.identificador)
                error = ProveedorCaido("Error inesperado del adaptador")
            logger.warning(
                "[IA] %s/%s fallo: %s: %s",
                candidato.proveedor.slug, modelo.identificador, type(error).__name__, error,
            )
            registrar_fallo(candidato, error)
            self.intentos.append({"modelo": modelo.identificador, "resultado": type(error).__name__, "ms": _ms(paso)})
            return None
        self.tokens_entrada += respuesta.tokens_entrada
        self.tokens_salida += respuesta.tokens_salida
        return respuesta

    def cerrar(self, final) -> ResultadoIA:
        """Registra el uso y devuelve el resultado, o lanza SinRespuestaIA si no hubo respuesta."""
        campos = {
            "usuario": self.usuario,
            "tarea": self.tarea,
            "modo_pedido": self.modo,
            "intentos": self.intentos,
            "tokens_entrada": self.tokens_entrada,
            "tokens_salida": self.tokens_salida,
            "duracion_ms": _ms(self.inicio),
        }
        if final is None:
            UsoIA.objects.create(resultado=UsoIA.Resultado.ERROR, **campos)
            raise SinRespuestaIA(f"Ningun modelo respondio para la tarea {self.tarea}")
        texto, candidato, continuaciones = final
        uso = UsoIA.objects.create(
            modelo=candidato.modelo,
            proveedor=candidato.proveedor,
            continuaciones=continuaciones,
            resultado=UsoIA.Resultado.OK,
            **campos,
        )
        principal = modelo_principal(self.modo_efectivo, **self.requisitos)
        es_respaldo = principal is not None and principal.pk != candidato.modelo.pk
        return ResultadoIA(
            texto=texto, modelo=candidato.modelo, continuaciones=continuaciones, uso=uso, es_respaldo=es_respaldo,
        )


def completar(*, tarea: str, mensajes: list[dict], usuario=None, modo: str = "RAPIDO") -> ResultadoIA:
    """Resuelve la tarea con la cadena de modelos del modo, continuando respuestas cortadas."""
    ejec = _Ejecucion(tarea, modo, usuario)
    config = ejec.config
    pendientes = list(ejec.candidatos)
    usados: set[int] = set()
    acumulado = None  # (texto, candidato, continuaciones) de una respuesta cortada
    final = None

    while pendientes and final is None:
        candidato: Candidato = pendientes.pop(0)
        usados.add(candidato.modelo.id)
        modelo = candidato.modelo
        tope = min(config.max_tokens, modelo.max_tokens_salida)
        trabajo = list(mensajes)
        texto = ""
        continuaciones = 0
        fallo = False
        cortado = False

        while True:
            try:
                respuesta = ejec.llamar(candidato, trabajo, None, tope)
            except _SinTiempo:
                pendientes = []
                fallo = True
                break
            if respuesta is None:
                fallo = True
                break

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
        for otro in cadena("RAZONAMIENTO", **ejec.requisitos):
            if otro.modelo.id not in usados and otro.modelo.max_tokens_salida > modelo.max_tokens_salida:
                pendientes = [otro]
                break
        if not pendientes:
            final = acumulado

    if final is None and acumulado is not None:
        final = acumulado
    return ejec.cerrar(final)


def _argumentos(tool_call: dict) -> dict:
    """Argumentos de una tool call como dict; {"__invalido__": True} si no son un objeto JSON razonable."""
    crudo = (tool_call.get("function") or {}).get("arguments") or "{}"
    if len(crudo) > MAX_ARGUMENTOS_BYTES:
        return {"__invalido__": True}
    try:
        valor = json.loads(crudo)
    except (json.JSONDecodeError, TypeError):
        return {"__invalido__": True}
    return valor if isinstance(valor, dict) else {"__invalido__": True}


def conversar_con_tools(
    *,
    tarea: str,
    mensajes: list[dict],
    tools: list[dict],
    ejecutar_herramienta_fn: Callable[[str, dict], str],
    usuario,
    modo: str,
    al_iniciar_intento: Callable[[], None] | None = None,
    tools_de_informe: frozenset[str] = frozenset(),
    al_pasar_a_informe: Callable[[], bool] | None = None,
    max_vueltas: int = 4,
) -> ResultadoIA:
    """Conversacion con tools: ejecuta las tools que pide el modelo y devuelve el texto final.

    Cada candidato empieza desde los mensajes originales y antes de cada uno se llama
    a `al_iniciar_intento`. Si el modelo pide una tool de informe y `al_pasar_a_informe`
    devuelve True, las vueltas restantes usan el tope de tokens de la tarea "informe".
    """
    ejec = _Ejecucion(tarea, modo, usuario)
    config = ejec.config
    decision_informe: list[bool] = []  # el cupo se consulta una sola vez por conversacion
    final = None

    for candidato in ejec.candidatos:
        if al_iniciar_intento is not None:
            al_iniciar_intento()
        modelo = candidato.modelo
        tope = min(config.max_tokens, modelo.max_tokens_salida)
        trabajo = list(mensajes)
        texto = None
        fallo = False
        continuaciones = 0

        try:
            for vuelta in range(max_vueltas):
                es_ultima = vuelta == max_vueltas - 1
                en_informe = bool(decision_informe) and decision_informe[0]
                # Groq descuenta max_tokens del cupo por minuto aunque no se use: en las
                # vueltas que ofrecen tools (suelen ser solo la llamada) se reserva menos.
                limite = tope if es_ultima or en_informe else min(tope, TOPE_VUELTA_CON_TOOLS)
                respuesta = ejec.llamar(candidato, trabajo, None if es_ultima else tools, limite)
                if respuesta is None:
                    fallo = True
                    break
                if es_ultima or not respuesta.tool_calls:
                    texto = respuesta.texto
                    while respuesta.corte_por_longitud and continuaciones < config.continuaciones:
                        trabajo = trabajo + [_mensaje_asistente(respuesta), {"role": "user", "content": PEDIDO_CONTINUAR}]
                        continuaciones += 1
                        respuesta = ejec.llamar(candidato, trabajo, None, tope)
                        if respuesta is None:
                            fallo = True
                            break
                        texto += respuesta.texto
                    break

                trabajo.append(_mensaje_asistente(respuesta))
                for i, tool_call in enumerate(respuesta.tool_calls):
                    if not isinstance(tool_call, dict):
                        trabajo.append({
                            "role": "tool", "tool_call_id": "",
                            "content": json.dumps({"error": "La llamada a la herramienta no es válida."}),
                        })
                        continue
                    nombre = (tool_call.get("function") or {}).get("name", "")
                    if i >= MAX_TOOL_CALLS_POR_VUELTA:
                        resultado = json.dumps({"error": "Demasiadas herramientas en una sola vuelta; usa menos."})
                    else:
                        argumentos = _argumentos(tool_call)
                        if argumentos.get("__invalido__"):
                            resultado = json.dumps({"error": "Los argumentos no son un objeto JSON válido."})
                        else:
                            resultado = ejecutar_herramienta_fn(nombre, argumentos)
                    trabajo.append({"role": "tool", "tool_call_id": tool_call.get("id", ""), "content": resultado})
                    if nombre in tools_de_informe and al_pasar_a_informe is not None:
                        if not decision_informe:
                            decision_informe.append(bool(al_pasar_a_informe()))
                        if decision_informe[0]:
                            tope = min(TAREAS["informe"].max_tokens, modelo.max_tokens_salida)
        except _SinTiempo:
            break

        if not fallo and texto is not None:
            final = (texto.strip(), candidato, continuaciones)
            break

    return ejec.cerrar(final)


def probar_proveedor(proveedor) -> tuple[bool, str]:
    """Llamada minima al primer modelo activo del proveedor; el detalle nunca incluye la key."""
    modelo = (
        proveedor.modelos.filter(activo=True, retirado_en__isnull=True).order_by("orden", "id").first()
    )
    if modelo is None:
        return False, "Sin modelos activos"
    api_key = proveedor.api_key
    if not api_key:
        return False, "Sin key configurada"
    try:
        obtener_adaptador(proveedor.tipo_adaptador).completar(
            url_base=proveedor.url_base,
            api_key=api_key,
            modelo=modelo.identificador,
            mensajes=[{"role": "user", "content": "Responde solo: ok"}],
            tools=None,
            formato_json=False,
            max_tokens=20,
            temperatura=0,
            opciones=modelo.opciones_extra,
            timeout=15,
        )
    except Exception as exc:
        logger.warning("Prueba de proveedor %s fallo: %s", proveedor.slug, type(exc).__name__)
        return False, type(exc).__name__
    return True, f"Respondió {modelo.identificador}"
