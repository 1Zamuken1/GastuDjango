"""API del chat con el agente GASTU: mensajes, historial y confirmacion de acciones."""

import json
import logging
import re

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.http import require_GET, require_POST
from django_ratelimit.decorators import ratelimit

from . import acciones
from ia_gateway.cupos import cobrar_informe, cobrar_mensaje, restante
from ia_gateway.enrutador import cadena, modelo_principal
from ia_gateway.models import ModeloIA
from ia_gateway.servicios import SinRespuestaIA, conversar_con_tools
from usuarios.models import Preferencias

from .chat_ia import (
    MSG_INFORME_SIN_CUPO,
    MSG_SIN_CUPO,
    MSG_SISTEMA_RESERVA,
    TOOLS_DE_INFORME,
    detectar_tarea,
    etiqueta_modelo,
    tools_para,
)
from .herramientas import EjecutorHerramientas
from .models import AccionPendiente, MensajeChat
from .prompt_builder import construir_prompt
from .recolector import RecolectorDatos
from .servicios_bloques import detectar_y_ensamblar_bloques

logger = logging.getLogger(__name__)

MAX_HISTORIAL_CONTEXTO = 4
MAX_HISTORIAL_RESPUESTA = 50
MAX_LARGO_MENSAJE = 1000
MODOS_VALIDOS = (ModeloIA.Modo.RAPIDO, ModeloIA.Modo.RAZONAMIENTO)
MSG_SIN_ASISTENTE = (
    "No pude conectar con el asistente en este momento. Puedes intentarlo de nuevo en unos minutos "
    "o registrar movimientos desde Ingresos y Egresos."
)


RE_ECO_INTERNO = re.compile(r"^\s*\[?\s*acciones de esta (respuesta|conversaci[oó]n)\b.*$", re.IGNORECASE | re.MULTILINE)


def limpiar_eco_interno(texto: str) -> str:
    """Quita lineas en las que el modelo repite el formato interno de la lista de acciones."""
    return RE_ECO_INTERNO.sub("", texto or "").strip()


def _con_tarjetas(bloques, respuesta, tarjetas):
    """Agrega las tarjetas (confirmaciones, descargas) que prepararon las herramientas."""
    if not tarjetas:
        return bloques
    base = list(bloques) if bloques else [{"tipo": "texto", "texto": respuesta}]
    return base + tarjetas


def _con_nota_informe(bloques, respuesta):
    """Agrega la nota de que el informe completo se renueva mañana."""
    base = list(bloques) if bloques else [{"tipo": "texto", "texto": respuesta}]
    return base + [{"tipo": "texto", "texto": MSG_INFORME_SIN_CUPO}]


def _estado_tarjetas(usuario, mensajes):
    """Marca en el historial si cada confirmacion sigue pendiente, para no ofrecer botones muertos."""
    tokens = [
        b.get("token") for m in mensajes for b in (m["bloques"] or [])
        if isinstance(b, dict) and b.get("tipo") == "confirmacion"
    ]
    if not tokens:
        return
    estados = {
        a.token: ("VENCIDA" if a.estado == AccionPendiente.Estado.PENDIENTE and a.vencida else a.estado)
        for a in AccionPendiente.objects.filter(usuario=usuario, token__in=tokens)
    }
    for m in mensajes:
        for b in m["bloques"] or []:
            if isinstance(b, dict) and b.get("tipo") == "confirmacion":
                b["estado"] = estados.get(b.get("token"), "VENCIDA")


@method_decorator(login_required, name="dispatch")
@method_decorator(ratelimit(key="user", rate="15/m", method="POST", block=False), name="post")
@method_decorator(ratelimit(key="ip", rate="30/m", method="POST", block=False), name="post")
class ChatView(View):
    """API del chat con el agente GASTU."""

    def get(self, request, *args, **kwargs):
        """Ultimos mensajes del historial del usuario, con sus bloques estructurados."""
        mensajes = list(
            MensajeChat.objects.filter(usuario=request.user)
            .order_by("-creado_en")
            .values("id", "rol", "contenido", "bloques", "animo", "procedencia", "modelo_respuesta", "creado_en")[:MAX_HISTORIAL_RESPUESTA]
        )
        mensajes.reverse()
        _estado_tarjetas(request.user, mensajes)
        return JsonResponse({
            "ok": True,
            "mensajes": [
                {
                    "id": m["id"],
                    "rol": m["rol"],
                    "contenido": m["contenido"],
                    "bloques": m["bloques"],
                    "animo": m["animo"],
                    "procedencia": m["procedencia"],
                    "modelo_respuesta": m["modelo_respuesta"],
                    "hora": timezone.localtime(m["creado_en"]).strftime("%H:%M"),
                }
                for m in mensajes
            ],
        })

    def post(self, request, *args, **kwargs):
        if getattr(request, "limited", False):
            return JsonResponse({
                "ok": False,
                "error": "Has enviado demasiados mensajes. Espera un momento antes de continuar.",
            }, status=429)

        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"ok": False, "error": "Body debe ser JSON válido."}, status=400)
        if not isinstance(body, dict):
            return JsonResponse({"ok": False, "error": "Body debe ser JSON válido."}, status=400)

        pregunta = str(body.get("mensaje", "") or "").strip()
        if not pregunta:
            return JsonResponse({"ok": False, "error": "El campo 'mensaje' no puede estar vacío."}, status=400)
        if len(pregunta) > MAX_LARGO_MENSAJE:
            return JsonResponse({"ok": False, "error": "Mensaje demasiado largo (máximo 1000 caracteres)."}, status=400)

        preferencias, _ = Preferencias.objects.get_or_create(usuario=request.user)
        modo_body = body.get("modo")
        if modo_body in MODOS_VALIDOS and modo_body != preferencias.modo_ia:
            preferencias.modo_ia = modo_body
            preferencias.save(update_fields=["modo_ia"])
        modo = preferencias.modo_ia

        decision = cobrar_mensaje(request.user, modo)
        if not decision.permitido:
            return self._responder_sin_cupo(request.user, pregunta)

        tarea = "accion" if decision.solo_acciones else detectar_tarea(pregunta)
        informe_sin_cupo = []
        if tarea == "informe" and not cobrar_informe(request.user):
            tarea = "chat"
            informe_sin_cupo.append(True)

        def pasar_a_informe():
            permitido = cobrar_informe(request.user)
            if not permitido:
                informe_sin_cupo.append(True)
            return permitido

        try:
            datos = RecolectorDatos(request.user).recolectar_todo()
            # El historial se lee ANTES de guardar la pregunta: si no, el modelo la recibe dos veces.
            historial_previo = list(
                MensajeChat.objects.filter(usuario=request.user).order_by("-creado_en")[:MAX_HISTORIAL_CONTEXTO]
            )
            historial_previo.reverse()
            mensajes = construir_prompt(datos, pregunta, historial_previo)
            if decision.solo_acciones:
                mensajes.append({"role": "system", "content": MSG_SISTEMA_RESERVA})
        except Exception:
            logger.exception("[GASTU] Error preparando la consulta usuario %s", request.user.pk)
            return JsonResponse({"ok": False, "error": "Error al obtener tus datos financieros."}, status=500)

        msg_usuario = MensajeChat.objects.create(usuario=request.user, rol="user", contenido=pregunta)
        ejecutor = EjecutorHerramientas(request.user)

        try:
            resultado = conversar_con_tools(
                tarea=tarea,
                mensajes=mensajes,
                tools=tools_para(decision.solo_acciones),
                ejecutar_herramienta_fn=ejecutor.ejecutar,
                usuario=request.user,
                modo=decision.modo_efectivo,
                al_iniciar_intento=ejecutor.reiniciar_tarjetas,
                tools_de_informe=TOOLS_DE_INFORME,
                # Si la tarea ya es informe, el cupo se cobro arriba: no se cobra de nuevo al llamar la tool.
                al_pasar_a_informe=pasar_a_informe if tarea != "informe" else None,
            )
            respuesta = limpiar_eco_interno(resultado.texto)
            # Si un modelo anterior de la cadena preparo una accion y el que respondio no
            # volvio a llamar la herramienta, la accion sigue pendiente y debe verse.
            tarjetas = ejecutor.tarjetas + [t for t in ejecutor.tarjetas_preparadas() if t not in ejecutor.tarjetas]
            if not respuesta and tarjetas:
                respuesta = "Te dejé lista la acción. Revísala y confirma si está bien."
            bloques, animo, procedencia = detectar_y_ensamblar_bloques(request.user, pregunta, respuesta_llm=respuesta)
            bloques = _con_tarjetas(bloques, respuesta, tarjetas)
            if informe_sin_cupo:
                bloques = _con_nota_informe(bloques, respuesta)
            modelo = etiqueta_modelo(resultado, decision)
            MensajeChat.objects.create(
                usuario=request.user, rol="bot", contenido=respuesta or "",
                bloques=bloques or None, animo=animo, procedencia=procedencia,
                modelo_respuesta=modelo,
            )
            datos_respuesta = {"ok": True, "respuesta": respuesta, "modelo": modelo, "id_usuario": msg_usuario.pk}
            if bloques:
                datos_respuesta.update({"bloques": bloques, "animo": animo, "procedencia": procedencia})
            return JsonResponse(datos_respuesta)

        except Exception as exc:
            sin_respuesta = isinstance(exc, SinRespuestaIA)
            if sin_respuesta:
                logger.warning("[GASTU] Sin respuesta de IA usuario %s: %s", request.user.pk, exc)
            else:
                logger.exception("[GASTU] Error inesperado en el chat usuario %s", request.user.pk)

            # Si una herramienta ya preparo tarjetas (acciones o descargas) antes de que
            # fallara una vuelta posterior, se entregan igual: perderlas obligaba al usuario
            # a repetir la peticion y dejaba acciones huerfanas.
            tarjetas_listas = ejecutor.tarjetas or ejecutor.tarjetas_preparadas()
            if tarjetas_listas:
                txt_resp = "Te dejé esto listo, aunque no alcancé a redactar el resto de la respuesta. Revisa la tarjeta:"
                bloques_tj = _con_tarjetas(None, txt_resp, tarjetas_listas)
                MensajeChat.objects.create(
                    usuario=request.user, rol="bot", contenido=txt_resp, bloques=bloques_tj, animo="normal",
                )
                return JsonResponse({"ok": True, "respuesta": txt_resp, "bloques": bloques_tj, "animo": "normal", "id_usuario": msg_usuario.pk})

            # Respaldo determinista si la consulta es sobre presupuestos o movimientos.
            bloques_fb, animo_fb, proc_fb = detectar_y_ensamblar_bloques(request.user, pregunta, respuesta_llm=None)
            if sin_respuesta:
                # Nunca se muestra solo "no disponible": el texto fijo va junto al respaldo, si lo hay.
                bloques = [{"tipo": "texto", "texto": MSG_SIN_ASISTENTE}] + list(bloques_fb or [])
                animo = animo_fb or "normal"
                MensajeChat.objects.create(
                    usuario=request.user, rol="bot", contenido=MSG_SIN_ASISTENTE,
                    bloques=bloques, animo=animo, procedencia=proc_fb,
                )
                return JsonResponse({
                    "ok": True, "respuesta": MSG_SIN_ASISTENTE,
                    "bloques": bloques, "animo": animo, "procedencia": proc_fb, "id_usuario": msg_usuario.pk,
                })
            if bloques_fb:
                txt_resp = bloques_fb[0]["texto"]
                MensajeChat.objects.create(
                    usuario=request.user, rol="bot", contenido=txt_resp,
                    bloques=bloques_fb, animo=animo_fb, procedencia=proc_fb,
                )
                return JsonResponse({
                    "ok": True, "respuesta": txt_resp,
                    "bloques": bloques_fb, "animo": animo_fb, "procedencia": proc_fb, "id_usuario": msg_usuario.pk,
                })

            msg_usuario.delete()
            return JsonResponse({"ok": False, "error": "Error al conectar con el asistente."}, status=500)

    def _responder_sin_cupo(self, usuario, pregunta):
        """Sin cupo: se guarda la conversacion y se responde con el respaldo sin IA."""
        msg_usuario = MensajeChat.objects.create(usuario=usuario, rol="user", contenido=pregunta)
        bloques_fb, animo_fb, proc_fb = detectar_y_ensamblar_bloques(usuario, pregunta, respuesta_llm=None)
        bloques = [{"tipo": "texto", "texto": MSG_SIN_CUPO}] + list(bloques_fb or [])
        animo = animo_fb or "normal"
        MensajeChat.objects.create(
            usuario=usuario, rol="bot", contenido=MSG_SIN_CUPO,
            bloques=bloques, animo=animo, procedencia=proc_fb,
        )
        return JsonResponse({
            "ok": True, "respuesta": MSG_SIN_CUPO,
            "bloques": bloques, "animo": animo, "procedencia": proc_fb, "id_usuario": msg_usuario.pk,
        })


@method_decorator(login_required, name="dispatch")
class LimpiarChatView(View):

    def post(self, request, *args, **kwargs):
        """Borra todo el historial del usuario."""
        eliminados, _ = MensajeChat.objects.filter(usuario=request.user).delete()
        return JsonResponse({"ok": True, "eliminados": eliminados})


@login_required
@require_POST
def editar_mensaje_view(request, pk):
    """Prepara la edicion de un mensaje propio: lo borra junto con todo lo posterior.

    El cliente reenvia despues el texto editado por el flujo normal del chat, que es
    el que cobra el cupo. Las acciones que el agente dejo sin confirmar se cancelan,
    porque pueden venir de las respuestas que se borran.
    """
    msg = MensajeChat.objects.filter(pk=pk, usuario=request.user, rol="user").first()
    if msg is None:
        return JsonResponse({"ok": False, "error": "Ese mensaje ya no existe."}, status=404)
    posteriores = MensajeChat.objects.filter(usuario=request.user, creado_en__gte=msg.creado_en)
    eliminados, _ = posteriores.delete()
    acciones.reemplazar_pendientes(request.user)
    return JsonResponse({"ok": True, "eliminados": eliminados})


@login_required
@require_POST
@ratelimit(key="user", rate="30/m", method="POST", block=False)
def resolver_accion_view(request, token, decision):
    """Confirma o cancela una accion preparada por el agente (solo del propio usuario)."""
    if getattr(request, "limited", False):
        return JsonResponse({"ok": False, "error": "Demasiadas solicitudes. Espera un momento."}, status=429)
    try:
        if decision == "confirmar":
            mensaje = acciones.confirmar_accion(request.user, token)
            estado = AccionPendiente.Estado.CONFIRMADA
        elif decision == "cancelar":
            mensaje = acciones.cancelar_accion(request.user, token)
            estado = AccionPendiente.Estado.CANCELADA
        else:
            return JsonResponse({"ok": False, "error": "Decisión inválida."}, status=400)
    except acciones.ErrorAccion as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    except Exception:
        logger.exception("[GASTU] Error resolviendo accion usuario %s", request.user.pk)
        return JsonResponse({"ok": False, "error": "No se pudo completar la acción."}, status=500)
    return JsonResponse({"ok": True, "estado": estado, "mensaje": mensaje})


@login_required
@require_GET
def modos_view(request):
    """Modos de IA disponibles, el modelo que respondera en cada uno y el cupo restante del dia."""
    preferencias, _ = Preferencias.objects.get_or_create(usuario=request.user)
    cupo = restante(request.user)
    modos = []
    for modo, etiqueta in (("RAPIDO", "Rápido"), ("RAZONAMIENTO", "Razonamiento")):
        candidatos = cadena(modo, requiere_tools=True)
        modelo = candidatos[0].modelo if candidatos else None
        principal = modelo_principal(modo, requiere_tools=True)
        # El principal puede estar pausado unos segundos por cupo: se avisa que responde un respaldo.
        es_respaldo = modelo is not None and principal is not None and modelo.pk != principal.pk
        modos.append({
            "id": modo,
            "etiqueta": etiqueta,
            "modelo": modelo.nombre_visible if modelo else None,
            "palabra_clave": ("respaldo temporal" if es_respaldo else modelo.palabra_clave) if modelo else None,
            "agotado": modo == "RAZONAMIENTO" and cupo["razonamiento"] <= 0,
        })
    return JsonResponse({"ok": True, "modo_actual": preferencias.modo_ia, "modos": modos, "cupo": cupo})


chat_view = ChatView.as_view()
limpiar_view = LimpiarChatView.as_view()
