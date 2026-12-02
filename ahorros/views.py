from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404

from categorias.models import Categoria
from .forms import AhorroMetaForm
from .models import AhorroMeta, AporteAhorro
from .services import (
    AporteError,
    MetaError,
    abandono_ahorro,
    actualizar_estados_usuario,
    calcular_campo_faltante,
    crear_meta,
    formatear_pesos,
    hoy_local,
    pasar_cuotas_a_perdidas,
    recalcular_aportes,
    recalcular_fechas_cuotas,
    registrar_aporte as registrar_aporte_servicio,
    resumen_meta,
)


_pesos = formatear_pesos


# ── LISTAR AHORROS ──────────────────────────────────────────────────────────

@login_required
def listar(request):
    """Vista principal de ahorros: metas con su resumen, avisos y estadisticas.

    Antes de armar la vista pone al dia las cuotas vencidas, para que las
    cards y el detalle no muestren como pendiente una cuota que ya paso.
    Los filtros por estado y la busqueda se aplican en el navegador.
    """
    actualizar_estados_usuario(request.user)

    metas = list(
        AhorroMeta.objects.filter(usuario=request.user)
        .select_related('categoria')
        .prefetch_related(Prefetch('aporteahorro_set', queryset=AporteAhorro.objects.order_by('fecha_limite')))
        .order_by('-fecha_creacion')
    )
    hoy = hoy_local()
    for meta in metas:
        meta.resumen = resumen_meta(meta, list(meta.aporteahorro_set.all()), hoy)

    cerradas = (AhorroMeta.Estado.COMPLETADO.value, AhorroMeta.Estado.ABANDONADO.value)
    abiertas = [m for m in metas if m.estado not in cerradas]
    por_aportar = sorted(
        (m for m in abiertas if m.resumen['proxima_disponible']),
        key=lambda m: m.resumen['proxima'].fecha_limite,
    )
    con_proxima = sorted(
        (m for m in abiertas if m.resumen['proxima']),
        key=lambda m: m.resumen['proxima'].fecha_limite,
    )

    return render(request, "ahorros/lista.html", {
        "ahorros": metas,
        "total_ahorrado": sum((m.total_acumulado or Decimal('0')) for m in metas),
        "falta_abiertas": sum((m.resumen['restante'] for m in abiertas), Decimal('0')),
        "conteos": {
            'en_curso': len(abiertas),
            'completadas': sum(1 for m in metas if m.estado == AhorroMeta.Estado.COMPLETADO.value),
            'abandonadas': sum(1 for m in metas if m.estado == AhorroMeta.Estado.ABANDONADO.value),
            'todas': len(metas),
        },
        "por_aportar": por_aportar,
        "atrasadas": [m for m in abiertas if m.resumen['estado'] == 'atrasada'],
        "proxima_meta": con_proxima[0] if con_proxima else None,
    })


# ── CREAR AHORRO ────────────────────────────────────────────────────────────

@login_required
@transaction.atomic
def crear_ahorro(request):
    """Crea una nueva meta de ahorro con sus cuotas generadas."""
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if request.method == "POST":
        try:
            crear_meta(request.user, request.POST)
        except MetaError as exc:
            if es_ajax:
                return JsonResponse({'ok': False, 'errors': exc.errores}, status=400)
            form = exc.form
        else:
            if es_ajax:
                return JsonResponse({'ok': True, 'message': 'Meta creada'})
            return redirect("ahorros:listar_ahorros")

    else:
        form = AhorroMetaForm()

    categorias_ahorro = Categoria.objects.filter(tipo=Categoria.TipoCategoria.AHORRO, activo=True)
    return render(request, "ahorros/crear.html", {"form": form, "categorias": categorias_ahorro})


# ── EDITAR AHORRO ───────────────────────────────────────────────────────────

@login_required
@transaction.atomic
def editar_ahorro(request, id):
    """Edita una meta existente y recalcula sus cuotas."""
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    ahorro = get_object_or_404(AhorroMeta, id=id, usuario=request.user)

    if request.method == "GET" and es_ajax:
        return JsonResponse({
            'ok': True,
            'ahorro': {
                'id': ahorro.id,
                'categoria_id': ahorro.categoria_id,
                'categoria_nombre': ahorro.categoria.nombre if ahorro.categoria else '',
                'monto_meta': str(ahorro.monto_meta),
                'total_acumulado': str(ahorro.total_acumulado),
                'frecuencia': ahorro.frecuencia,
                'fecha_meta': ahorro.fecha_meta.strftime('%Y-%m-%d') if ahorro.fecha_meta else '',
                'fecha_creacion': ahorro.fecha_creacion.strftime('%Y-%m-%d'),
                'cantidad_cuotas': ahorro.cantidad_cuotas,
                'cuotas_minimas': AporteAhorro.objects.filter(
                    ahorro=ahorro,
                    estado_ap=AporteAhorro.EstadoAp.APORTADO.value,
                    es_extraordinario=False
                ).count(),
                'descripcion': ahorro.descripcion or '',
            }
        })

    if request.method == "POST":
        form = AhorroMetaForm(request.POST, instance=ahorro)

        if form.is_valid():
            nuevo_monto_meta = form.cleaned_data['monto_meta']

            if nuevo_monto_meta < ahorro.total_acumulado:
                msg = (
                    f"El monto meta no puede ser menor a lo que ya ahorraste "
                    f"({_pesos(ahorro.total_acumulado)})."
                )
                return JsonResponse({'ok': False, 'errors': {'monto_meta': [msg]}}, status=400)

            cuotas_regulares_aportadas = AporteAhorro.objects.filter(
                ahorro=ahorro,
                estado_ap=AporteAhorro.EstadoAp.APORTADO.value,
                es_extraordinario=False
            ).count()

            ahorro = form.save(commit=False)
            ahorro.usuario = request.user

            fecha_meta, cuotas = calcular_campo_faltante(
                ahorro.fecha_meta,
                ahorro.cantidad_cuotas,
                ahorro.frecuencia,
                fecha_base=ahorro.fecha_creacion,
            )

            if cuotas < cuotas_regulares_aportadas:
                if request.POST.get('fecha_meta'):
                    msg = (
                        "La fecha es muy cercana: debe alcanzar al menos para los "
                        f"{cuotas_regulares_aportadas} aportes que ya hiciste."
                    )
                    error_key = 'fecha_meta'
                else:
                    msg = f"No puedes bajar de {cuotas_regulares_aportadas} cuotas porque ya las aportaste."
                    error_key = 'cantidad_cuotas'
                return JsonResponse({'ok': False, 'errors': {error_key: [msg]}}, status=400)

            ahorro.fecha_meta = fecha_meta
            ahorro.cantidad_cuotas = cuotas

            if ahorro.total_acumulado >= ahorro.monto_meta:
                ahorro.estado = AhorroMeta.Estado.COMPLETADO.value
            elif ahorro.estado == AhorroMeta.Estado.COMPLETADO.value:
                ahorro.estado = AhorroMeta.Estado.ACTIVO.value

            ahorro.save()
            recalcular_aportes(ahorro)
            recalcular_fechas_cuotas(ahorro)

            if es_ajax:
                return JsonResponse({'ok': True, 'message': 'Cambios guardados'})
            return redirect("ahorros:listar_ahorros")

        if es_ajax:
            errores = {campo: list(errs) for campo, errs in form.errors.items()}
            return JsonResponse({'ok': False, 'errors': errores}, status=400)

    else:
        form = AhorroMetaForm(instance=ahorro)

    categorias_ahorro = Categoria.objects.filter(tipo=Categoria.TipoCategoria.AHORRO, activo=True)
    return render(request, "ahorros/editar.html", {"form": form, "ahorro": ahorro, "categorias": categorias_ahorro})


# ── ELIMINAR AHORRO ─────────────────────────────────────────────────────────

@login_required
@transaction.atomic
def eliminar_ahorro(request, id):
    """Elimina una meta y todos sus aportes asociados."""
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    ahorro = get_object_or_404(AhorroMeta, id=id, usuario=request.user)

    if request.method == "POST":
        from dashboard.services import actualizar_resumen

        meses = {
            (f.month, f.year)
            for f in AporteAhorro.objects.filter(
                ahorro=ahorro, estado_ap=AporteAhorro.EstadoAp.APORTADO.value, fecha_aporte__isnull=False,
            ).values_list('fecha_aporte', flat=True)
        }
        AporteAhorro.objects.filter(ahorro=ahorro).delete()
        ahorro.delete()
        # El borrado en bloque no dispara las senales de AporteAhorro,
        # asi que el resumen de esos meses se recalcula aqui.
        for mes, anio in meses:
            actualizar_resumen(usuario=request.user, mes=mes, anio=anio)

        if es_ajax:
            return JsonResponse({'ok': True, 'message': 'Meta eliminada'})
        return redirect("ahorros:listar_ahorros")

    if es_ajax:
        return JsonResponse({
            'ok': True,
            'nombre': ahorro.categoria.nombre if ahorro.categoria else 'esta meta',
            'descripcion': ahorro.descripcion or '',
        })

    return render(request, "ahorros/eliminar.html", {"ahorro": ahorro})


# ── REGISTRAR APORTE ────────────────────────────────────────────────────────

def _error_aporte(mensaje):
    """Respuesta de error del registro de aportes, apta para mostrar al usuario."""
    return JsonResponse({"ok": False, "error": mensaje}, status=400)


@login_required
@transaction.atomic
def registrar_aporte(request, meta_id, aporte_id=None):
    """
    GET: Renderiza el parcial HTML de detalle de meta con sus cuotas.
    POST: Registra un aporte en una cuota (o uno extraordinario),
    actualiza el acumulado y el estado de la meta.
    """
    usuario = request.user
    ahorro = get_object_or_404(AhorroMeta.objects.select_related('categoria'), id=meta_id, usuario=usuario)

    if ahorro.estado != AhorroMeta.Estado.COMPLETADO.value:
        if pasar_cuotas_a_perdidas(ahorro):
            abandono_ahorro(ahorro)

    if request.method == "GET":
        cuotas_todas = list(AporteAhorro.objects.filter(ahorro=ahorro).order_by('fecha_limite'))
        resumen = resumen_meta(ahorro, cuotas_todas)
        proxima_id = resumen['proxima'].id if resumen['proxima'] else None

        numero = 0
        for c in cuotas_todas:
            if c.es_extraordinario:
                c.numero_real = None
            else:
                numero += 1
                c.numero_real = numero
            c.es_proxima = c.id == proxima_id

        def orden(c):
            """Cuotas por fecha limite; los aportes extra en la fecha en que se hicieron."""
            fecha = (c.fecha_aporte or c.fecha_registro) if c.es_extraordinario else c.fecha_limite
            return (fecha, c.es_extraordinario)
        cuotas_todas.sort(key=orden)

        idx = next((i for i, c in enumerate(cuotas_todas) if c.es_proxima), len(cuotas_todas) - 1)
        inicio = max(0, idx - 6)
        cuotas_a_mostrar = cuotas_todas[inicio:inicio + 16]

        return render(request, "ahorros/aporte.html", {
            "ahorro": ahorro,
            "resumen": resumen,
            "cuotas": cuotas_a_mostrar,
            "cuotas_antes": inicio,
            "cuotas_despues": max(0, len(cuotas_todas) - inicio - len(cuotas_a_mostrar)),
            "total_regulares": numero,
            "hoy": hoy_local(),
        })

    try:
        aporte_ingresado = Decimal((request.POST.get("aporte") or '0').strip().replace(',', '.'))
    except InvalidOperation:
        return _error_aporte("Escribe el monto del aporte solo con números.")
    if not aporte_ingresado.is_finite() or aporte_ingresado <= Decimal('0.00'):
        return _error_aporte("El monto del aporte debe ser mayor que cero.")

    aporte_id = aporte_id or request.POST.get("aporte_id")
    es_extraordinario = request.POST.get('extraordinario') == 'true'

    try:
        _, completada = registrar_aporte_servicio(ahorro, aporte_ingresado, es_extraordinario, aporte_id)
    except AporteError as exc:
        return _error_aporte(str(exc))

    return JsonResponse({
        "ok": True,
        "message": "Meta completada. Lo lograste." if completada else "Aporte registrado",
        "completada": completada,
    })
