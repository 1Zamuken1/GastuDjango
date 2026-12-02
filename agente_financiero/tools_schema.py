"""
Definiciones de las herramientas (tools) que el modelo puede invocar.

Es la fuente unica de verdad: el gateway de IA las envia al modelo y herramientas.py
valida cada llamada contra estos mismos esquemas antes de ejecutarla.

Reglas de diseno:
- Nombres en snake_case que digan lo que hacen; descripciones cortas que digan
  cuando usar la herramienta. Se reenvian en cada vuelta y el plan gratuito de
  Groq tiene ~8.000 tokens por minuto: cada palabra cuenta.
- additionalProperties=false en todas: un argumento que no esta en el esquema
  se rechaza en vez de ignorarse.
- Las herramientas que escriben datos (crear_movimiento, preparar_cambio,
  preparar_plan_presupuestos, preparar_aporte, preparar_meta_ahorro,
  preparar_estado_programacion) nunca escriben: dejan una accion pendiente que
  el usuario confirma con un boton.
"""

MAX_TEXTO_CORTO = 60
MAX_DESCRIPCION = 255
ANIO_MIN, ANIO_MAX = 2000, 2100
MONTO_MAX = 9999999999
MAX_TEXTO_FILA = 80
MAX_FILAS_PLAN = 20
MAX_TEXTO_META = 80
MAX_DESCRIPCION_META = 150
FRECUENCIAS = ["DIARIA", "SEMANAL", "QUINCENAL", "MENSUAL", "TRIMESTRAL", "SEMESTRAL", "ANUAL"]

_MES = {"type": "integer", "minimum": 1, "maximum": 12}
_ANIO = {"type": "integer", "minimum": ANIO_MIN, "maximum": ANIO_MAX}
_CATEGORIA = {"type": "string", "maxLength": MAX_TEXTO_CORTO}
_CAT_SIN_DESC = {"type": "string", "maxLength": MAX_TEXTO_CORTO}
_MONTO = {"type": "number", "exclusiveMinimum": 0, "maximum": MONTO_MAX}


def _tool(nombre, descripcion, propiedades=None, requeridos=None):
    return {
        "type": "function",
        "function": {
            "name": nombre,
            "description": descripcion,
            "parameters": {
                "type": "object",
                "properties": propiedades or {},
                "required": requeridos or [],
                "additionalProperties": False,
            },
        },
    }


TOOLS = [
    # ── Consultas ──────────────────────────────────────────────
    _tool(
        "obtener_movimientos",
        "Movimientos recientes con id; para historial, otros meses o hallar el id de un gasto.",
        {
            "tipo": {"type": "string", "enum": ["INGRESO", "EGRESO", "TODOS"]},
            "mes": _MES,
            "anio": _ANIO,
            "categoria": _CATEGORIA,
            "limite": {"type": "integer", "minimum": 1, "maximum": 100},
        },
    ),
    _tool(
        "obtener_resumen_periodo",
        "Ingresos, egresos y balance de un mes dado.",
        {"mes": _MES, "anio": _ANIO},
        ["mes", "anio"],
    ),
    _tool(
        "obtener_gastos_por_categoria",
        "Egresos por categoría de un mes (o del año sin mes).",
        {"anio": _ANIO, "mes": _MES},
        ["anio"],
    ),
    _tool(
        "listar_categorias",
        "Categorías de un tipo; úsala si dudas del nombre.",
        {"tipo": {"type": "string", "enum": ["INGRESO", "EGRESO"]}},
        ["tipo"],
    ),
    _tool(
        "obtener_estado_ahorros",
        "Metas de ahorro activas con id, acumulado y cuotas.",
    ),
    _tool(
        "obtener_estado_presupuestos",
        "Presupuestos activos con id, límite y gastado.",
    ),
    # ── Cálculos exactos (el modelo nunca calcula de cabeza) ───
    _tool(
        "calcular_proyeccion_meta",
        "Avance y cuotas restantes de una meta, con aporte extra opcional.",
        {
            "meta_id": {"type": "integer", "minimum": 1},
            "aporte_adicional_mensual": {"type": "number", "minimum": 0, "maximum": MONTO_MAX},
        },
        ["meta_id"],
    ),
    _tool(
        "calcular_ritmo_gasto",
        "Gasto diario y proyección al cierre del mes.",
        {"categoria": _CATEGORIA},
    ),
    _tool(
        "calcular_capacidad_disponible",
        "Dinero libre del mes tras egresos y cuotas de ahorro.",
    ),
    # ── Escritura con confirmación del usuario ─────────────────
    _tool(
        "crear_movimiento",
        "Prepara un gasto o ingreso (lo confirma el usuario). Solo si lo pidió.",
        {
            "tipo": {"type": "string", "enum": ["INGRESO", "EGRESO"]},
            "categoria": _CATEGORIA,
            "monto": {**_MONTO, "description": "Pesos colombianos."},
            "descripcion": {"type": "string", "maxLength": MAX_DESCRIPCION},
            "fecha": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$", "description": "AAAA-MM-DD; sin ella, hoy."},
        },
        ["tipo", "categoria", "monto"],
    ),
    _tool(
        "preparar_cambio",
        "Prepara editar/eliminar un movimiento o eliminar un presupuesto (lo confirma el usuario). "
        "Id de obtener_movimientos u obtener_estado_presupuestos.",
        {
            "accion": {"type": "string", "enum": ["ELIMINAR_MOVIMIENTO", "EDITAR_MOVIMIENTO", "ELIMINAR_PRESUPUESTO"]},
            "referencia_id": {"type": "integer", "minimum": 1},
            "nuevo_monto": _MONTO,
            "nueva_descripcion": {"type": "string", "maxLength": MAX_DESCRIPCION},
            "nueva_categoria": _CATEGORIA,
        },
        ["accion", "referencia_id"],
    ),
    _tool(
        "preparar_plan_presupuestos",
        "Presupuestos de un mes en una tarjeta; una fila por línea.",
        {
            "filas": {
                "type": "array", "minItems": 1, "maxItems": MAX_FILAS_PLAN,
                "items": {
                    "type": "object",
                    "properties": {
                        "texto": {"type": "string", "maxLength": MAX_TEXTO_FILA, },
                        "categoria": _CAT_SIN_DESC,
                        "monto": _MONTO,
                    },
                    "required": ["texto", "categoria", "monto"],
                    "additionalProperties": False,
                },
            },
            "mes": _MES,
            "anio": _ANIO,
        },
        ["filas"],
    ),
    _tool(
        "preparar_aporte",
        "Aporte a una meta de ahorro; sin monto usa la cuota.",
        {
            "meta": {"type": "string", "maxLength": MAX_TEXTO_META},
            "monto": _MONTO,
            "extraordinario": {"type": "boolean"},
            "meta_id": {"type": "integer", "minimum": 1},
        },
        ["meta", "extraordinario"],
    ),
    _tool(
        "preparar_meta_ahorro",
        "Crear meta de ahorro; fecha_meta o cantidad_cuotas, no ambos.",
        {
            "categoria": _CAT_SIN_DESC,
            "monto_meta": _MONTO,
            "frecuencia": {"type": "string", "enum": FRECUENCIAS},
            "fecha_meta": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
            "cantidad_cuotas": {"type": "integer", "minimum": 1, "maximum": 1000},
            "descripcion": {"type": "string", "maxLength": MAX_DESCRIPCION_META},
        },
        ["categoria", "monto_meta", "frecuencia"],
    ),
    _tool("listar_programaciones", "Lista las programaciones con id y estado."),
    _tool(
        "preparar_estado_programacion",
        "Pausar o reanudar una programación existente.",
        {
            "programacion": {"type": "string", "maxLength": MAX_TEXTO_META},
            "activo": {"type": "boolean"},
            "programacion_id": {"type": "integer", "minimum": 1},
        },
        ["programacion", "activo"],
    ),
    # ── Archivos ───────────────────────────────────────────────
    _tool(
        "generar_reporte_descarga",
        "Botón de descarga del reporte de movimientos de un mes.",
        {
            "formato": {"type": "string", "enum": ["EXCEL", "PDF", "CSV"]},
            "tipo": {"type": "string", "enum": ["INGRESO", "EGRESO", "AMBOS"]},
            "mes": _MES,
            "anio": _ANIO,
            "categoria": _CATEGORIA,
        },
    ),
]

ESQUEMAS = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}
