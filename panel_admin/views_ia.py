"""Seccion IA del panel de administracion: proveedores, modelos, uso y cupos."""

import json
from datetime import timedelta

from django.db.models import Count, Max
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ia_gateway import cupos
from ia_gateway.enrutador import modelo_enfriado, proveedor_enfriado
from ia_gateway.models import ConfiguracionIA, ModeloIA, Proveedor, UsoIA
from ia_gateway.servicios import probar_proveedor

from .views import admin_required

MAX_TOKENS_MAXIMO = 32000
CUPO_MAXIMO = 1_000_000
RESULTADOS = [valor for valor, _ in UsoIA.Resultado.choices]
CAMPOS_CUPO = ("cupo_chat", "cupo_razonamiento", "cupo_informes", "reserva_acciones")


def _error(errores, status=400):
    return JsonResponse({"ok": False, "errors": errores}, status=status)


def _estado_proveedor(proveedor):
    """Devuelve (codigo, etiqueta) del estado mas relevante del proveedor."""
    if not proveedor.activo:
        return "inactivo", "inactivo"
    if not proveedor.tiene_key:
        return "sin_key", "sin key"
    if proveedor_enfriado(proveedor.id):
        return "enfriado", "enfriado"
    return "activo", "activo"


def _conteos_por_modelo(desde):
    """{modelo_id o None: {resultado: n}} desde la fecha dada."""
    filas = UsoIA.objects.filter(creado_en__gte=desde).values("modelo_id", "resultado").annotate(n=Count("id"))
    datos = {}
    for fila in filas:
        datos.setdefault(fila["modelo_id"], {})[fila["resultado"]] = fila["n"]
    return datos


def _fila_uso(nombre, hoy, semana):
    return {
        "nombre": nombre,
        "hoy": [hoy.get(r, 0) for r in RESULTADOS],
        "semana": [semana.get(r, 0) for r in RESULTADOS],
    }


def _datos_uso():
    """Filas de uso por modelo, porcentaje de fallos de 7 dias y top de usuarios de hoy."""
    ahora = timezone.now()
    inicio_hoy = timezone.localtime(ahora).replace(hour=0, minute=0, second=0, microsecond=0)
    hoy = _conteos_por_modelo(inicio_hoy)
    semana = _conteos_por_modelo(ahora - timedelta(days=7))

    filas = []
    for modelo in ModeloIA.objects.select_related("proveedor").order_by("modo", "orden", "id"):
        h, s = hoy.get(modelo.id, {}), semana.get(modelo.id, {})
        if h or s:
            filas.append(_fila_uso(f"{modelo.proveedor.nombre} / {modelo.identificador}", h, s))
    if None in semana or None in hoy:
        filas.append(_fila_uso("(sin modelo)", hoy.get(None, {}), semana.get(None, {})))

    total = sum(sum(r.values()) for r in semana.values())
    malos = sum(
        n for r in semana.values() for res, n in r.items()
        if res in (UsoIA.Resultado.RESPALDO_SIN_IA, UsoIA.Resultado.ERROR)
    )
    pct_fallos = round(malos * 100 / total, 1) if total else 0.0

    top = (
        UsoIA.objects.filter(creado_en__gte=inicio_hoy, usuario__isnull=False)
        .values("usuario__email", "usuario__username")
        .annotate(llamadas=Count("id"))
        .order_by("-llamadas", "usuario__email")[:5]
    )
    top_usuarios = [
        {"nombre": f["usuario__email"] or f["usuario__username"], "llamadas": f["llamadas"]} for f in top
    ]
    return filas, pct_fallos, total, top_usuarios


@admin_required
def ia_panel(request):
    proveedores = []
    for proveedor in Proveedor.objects.order_by("nombre"):
        codigo, etiqueta = _estado_proveedor(proveedor)
        proveedores.append({"obj": proveedor, "estado": codigo, "estado_etiqueta": etiqueta})

    grupos = []
    for modo, etiqueta in ModeloIA.Modo.choices:
        modelos = list(
            ModeloIA.objects.filter(modo=modo).select_related("proveedor").order_by("orden", "id")
        )
        for modelo in modelos:
            modelo.enfriado = modelo_enfriado(modelo.id)
            modelo.opciones_json = json.dumps(modelo.opciones_extra, ensure_ascii=False)
        grupos.append({"modo": modo, "etiqueta": etiqueta, "modelos": modelos})

    filas_uso, pct_fallos, total_semana, top_usuarios = _datos_uso()
    contexto = {
        "proveedores": proveedores,
        "grupos": grupos,
        "resultados": [etiqueta for _, etiqueta in UsoIA.Resultado.choices],
        "filas_uso": filas_uso,
        "pct_fallos": pct_fallos,
        "total_semana": total_semana,
        "top_usuarios": top_usuarios,
        "config": ConfiguracionIA.actual(),
        "limites": cupos.limites(),
        "modos": ModeloIA.Modo.choices,
        "proveedores_select": Proveedor.objects.order_by("nombre"),
    }
    return render(request, "panel_admin/ia.html", contexto)


@admin_required
@require_POST
def ia_toggle_proveedor(request, proveedor_id):
    proveedor = get_object_or_404(Proveedor, pk=proveedor_id)
    proveedor.activo = not proveedor.activo
    proveedor.save(update_fields=["activo"])
    return JsonResponse({"ok": True, "activo": proveedor.activo})


@admin_required
@require_POST
def ia_probar_proveedor(request, proveedor_id):
    proveedor = get_object_or_404(Proveedor, pk=proveedor_id)
    ok, detalle = probar_proveedor(proveedor)
    return JsonResponse({"ok": ok, "detalle": detalle})


def _validar_campos_modelo(post):
    """Devuelve (datos, errores) con los campos editables comunes de un modelo."""
    errores = {}
    datos = {}

    nombre = post.get("nombre_visible", "").strip()
    if not nombre or len(nombre) > 80:
        errores["nombre_visible"] = "Obligatorio, hasta 80 caracteres."
    datos["nombre_visible"] = nombre

    clave = post.get("palabra_clave", "").strip()
    if not clave or len(clave) > 40:
        errores["palabra_clave"] = "Obligatoria, hasta 40 caracteres."
    datos["palabra_clave"] = clave

    try:
        max_tokens = int(post.get("max_tokens_salida", "").strip())
        if not 1 <= max_tokens <= MAX_TOKENS_MAXIMO:
            raise ValueError
        datos["max_tokens_salida"] = max_tokens
    except ValueError:
        errores["max_tokens_salida"] = f"Debe ser un entero entre 1 y {MAX_TOKENS_MAXIMO}."

    crudo = post.get("opciones_extra", "").strip() or "{}"
    try:
        opciones = json.loads(crudo)
        if not isinstance(opciones, dict):
            raise ValueError
        datos["opciones_extra"] = opciones
    except ValueError:
        errores["opciones_extra"] = "Debe ser un objeto JSON valido."

    return datos, errores


@admin_required
@require_POST
def ia_editar_modelo(request, modelo_id):
    modelo = get_object_or_404(ModeloIA, pk=modelo_id)
    datos, errores = _validar_campos_modelo(request.POST)
    if errores:
        return _error(errores)
    for campo, valor in datos.items():
        setattr(modelo, campo, valor)
    modelo.activo = request.POST.get("activo") in ("on", "true", "1")
    if modelo.activo:
        modelo.retirado_en = None
    modelo.save()
    return JsonResponse({"ok": True, "msg": "Modelo actualizado."})


@admin_required
@require_POST
def ia_crear_modelo(request):
    datos, errores = _validar_campos_modelo(request.POST)
    identificador = request.POST.get("identificador", "").strip()
    modo = request.POST.get("modo", "")
    proveedor_id = request.POST.get("proveedor", "")
    proveedor = Proveedor.objects.filter(pk=proveedor_id).first() if proveedor_id.isdigit() else None

    if proveedor is None:
        errores["proveedor"] = "Proveedor no valido."
    if not identificador or len(identificador) > 120:
        errores["identificador"] = "Obligatorio, hasta 120 caracteres."
    if modo not in ModeloIA.Modo.values:
        errores["modo"] = "Modo no valido."
    if (
        proveedor and identificador and "identificador" not in errores
        and ModeloIA.objects.filter(proveedor=proveedor, identificador=identificador).exists()
    ):
        errores["identificador"] = "Ese proveedor ya tiene un modelo con ese identificador."
    if errores:
        return _error(errores)

    ultimo = ModeloIA.objects.filter(modo=modo).aggregate(m=Max("orden"))["m"] or 0
    ModeloIA.objects.create(
        proveedor=proveedor, identificador=identificador, modo=modo, orden=ultimo + 10, **datos,
    )
    return JsonResponse({"ok": True, "msg": "Modelo creado."})


@admin_required
@require_POST
def ia_ordenar_modelos(request):
    try:
        cuerpo = json.loads(request.body or b"{}")
        modo = cuerpo["modo"]
        ids = cuerpo["ids"]
        if modo not in ModeloIA.Modo.values or not isinstance(ids, list) or len(set(ids)) != len(ids):
            raise ValueError
        ids = [int(i) for i in ids]
    except (ValueError, KeyError, TypeError):
        return _error({"ids": "Pedido de orden no valido."})

    existentes = set(ModeloIA.objects.filter(modo=modo, id__in=ids).values_list("id", flat=True))
    if len(existentes) != len(ids):
        return _error({"ids": "Hay modelos que no pertenecen a ese modo."})
    for posicion, modelo_id in enumerate(ids, start=1):
        ModeloIA.objects.filter(pk=modelo_id).update(orden=posicion * 10)
    return JsonResponse({"ok": True})


@admin_required
@require_POST
def ia_guardar_cupos(request):
    errores = {}
    valores = {}
    for campo in CAMPOS_CUPO:
        crudo = request.POST.get(campo, "").strip()
        if crudo == "":
            valores[campo] = None
            continue
        try:
            numero = int(crudo)
            if not 0 <= numero <= CUPO_MAXIMO:
                raise ValueError
            valores[campo] = numero
        except ValueError:
            errores[campo] = "Debe ser un entero mayor o igual a 0, o vacio."
    if errores:
        return _error(errores)

    config = ConfiguracionIA.actual()
    for campo, valor in valores.items():
        setattr(config, campo, valor)
    config.save()
    return JsonResponse({"ok": True, "msg": "Cupos guardados.", "limites": cupos.limites()})
