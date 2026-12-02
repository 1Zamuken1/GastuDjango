"""Reglas del chat del agente que dependen del gateway de IA: tarea, tools y etiquetas."""

import unicodedata

from .tools_schema import TOOLS

PALABRAS_INFORME = ("informe", "reporte", "analisis", "resumen del ano", "resumen anual", "exporta")

TOOLS_RESERVA = frozenset({
    "listar_categorias", "calcular_capacidad_disponible", "crear_movimiento", "preparar_cambio",
    "preparar_plan_presupuestos", "preparar_aporte", "preparar_meta_ahorro",
    "preparar_estado_programacion", "listar_programaciones",
})
TOOLS_DE_INFORME = frozenset({"generar_reporte_descarga"})

MSG_SISTEMA_RESERVA = (
    "Hoy el usuario agotó su cupo de conversación. Solo puedes registrar o preparar movimientos, "
    "presupuestos, aportes y metas de ahorro, y pausar o reanudar programaciones con las "
    "herramientas disponibles. Si pide otra cosa, explícale en una frase que la "
    "conversación general se renueva mañana."
)
MSG_SIN_CUPO = (
    "Llegaste al límite de consultas de hoy. Mañana se renueva; mientras tanto puedes registrar "
    "movimientos desde Ingresos y Egresos."
)
MSG_INFORME_SIN_CUPO = (
    "Hoy ya usaste tus informes completos; te dejé una versión resumida. "
    "El informe completo se renueva mañana."
)


def _normalizar(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in descompuesto if not unicodedata.combining(c)).lower()


def detectar_tarea(pregunta: str) -> str:
    """'informe' si la pregunta pide un informe o analisis (sin distinguir tildes); si no, 'chat'."""
    normalizada = _normalizar(pregunta)
    return "informe" if any(p in normalizada for p in PALABRAS_INFORME) else "chat"


def tools_para(solo_acciones: bool) -> list[dict]:
    """Todas las tools, o solo las permitidas cuando el usuario consume la reserva de acciones."""
    if not solo_acciones:
        return list(TOOLS)
    return [t for t in TOOLS if t["function"]["name"] in TOOLS_RESERVA]


def etiqueta_modelo(resultado, decision) -> str:
    """Texto '<modelo> · <palabra clave>' que se muestra bajo la respuesta del agente."""
    visible = resultado.modelo.nombre_visible
    if decision.razonamiento_agotado:
        return f"{visible} · razonamiento agotado hoy"
    if getattr(resultado, "es_respaldo", False):
        return f"{visible} · respaldo"
    return f"{visible} · {resultado.modelo.palabra_clave}"
