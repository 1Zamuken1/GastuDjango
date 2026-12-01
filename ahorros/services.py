"""
services.py — Logica de negocio de la app Ahorros.

Contiene las funciones de dominio para calcular cuotas, fechas,
recalcular aportes, gestionar estados de metas y armar el resumen
que muestran las cards y el detalle de cada meta.
"""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from dateutil.relativedelta import relativedelta
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .models import AhorroMeta, AporteAhorro


class AporteError(Exception):
    """Un aporte no se puede registrar; el mensaje es apto para el usuario."""


class MetaError(Exception):
    """Los datos de una meta no son validos; el mensaje es apto para el usuario.

    errores: dict campo -> lista de mensajes (los de form.errors).
    form: el formulario ya validado, para volver a mostrarlo con sus errores.
    """

    def __init__(self, mensaje, errores=None, form=None):
        super().__init__(mensaje)
        self.errores = errores or {}
        self.form = form


def formatear_pesos(valor):
    """Formatea un monto en pesos sin decimales y con punto de miles: $1.250.000."""
    return f"${valor:,.0f}".replace(',', '.')


# ── Calculo de periodos y fechas ────────────────────────────────────────────

# Limites de una meta: cada cuota es una fila en BD, asi que sin tope un solo
# POST podia generar millones de filas.
MAX_CUOTAS = 1000
MAX_ANIOS_META = 30

DELTA_FRECUENCIA = {
    'DIARIA': relativedelta(days=1),
    'SEMANAL': relativedelta(weeks=1),
    'QUINCENAL': relativedelta(days=15),
    'MENSUAL': relativedelta(months=1),
    'TRIMESTRAL': relativedelta(months=3),
    'SEMESTRAL': relativedelta(months=6),
    'ANUAL': relativedelta(years=1),
}


def hoy_local():
    """Fecha de hoy en la zona horaria del proyecto."""
    return timezone.localdate()


def calcular_periodo(frecuencia):
    """Retorna la cantidad aproximada de dias de una frecuencia (solo para ventanas)."""
    mapa = {
        'DIARIA': 1,
        'SEMANAL': 7,
        'QUINCENAL': 15,
        'MENSUAL': 30,
        'TRIMESTRAL': 90,
        'SEMESTRAL': 180,
        'ANUAL': 365,
    }
    return mapa.get(frecuencia, 30)


def delta_de(frecuencia):
    """relativedelta de una frecuencia; mensual por defecto."""
    return DELTA_FRECUENCIA.get(frecuencia, DELTA_FRECUENCIA['MENSUAL'])


def sumar_frecuencia(fecha, frecuencia):
    """Suma a una fecha un periodo de la frecuencia dada."""
    return fecha + delta_de(frecuencia)


def primera_cuota(fecha_base):
    """Fecha de la primera cuota: el dia siguiente a la creacion de la meta."""
    return fecha_base + timedelta(days=1)


def fecha_cuota(inicio, frecuencia, n):
    """Fecha de la cuota n (0 = primera), calculada siempre desde la primera.

    Sumar meses en cadena corre las fechas (31 ene -> 28 feb -> 28 mar);
    multiplicar el periodo desde el inicio las mantiene en el mismo dia.
    """
    return inicio + delta_de(frecuencia) * n


def calcular_campo_faltante(fecha_meta, cuotas, frecuencia, fecha_base=None):
    """
    Calcula el campo faltante (fecha_meta o cuotas) a partir del otro.

    La fecha meta es la fecha de la ultima cuota, de modo que siempre
    coincide con el calendario de cuotas.

    Returns:
        tuple: (fecha_meta, cuotas)
    """
    if not fecha_meta and not cuotas:
        raise ValueError("Debes enviar fecha_meta o cuotas")

    inicio = primera_cuota(fecha_base or hoy_local())

    if not cuotas:
        cuotas = 1
        # El tope evita que una fecha lejana con frecuencia diaria bloquee el servidor;
        # el formulario rechaza antes cualquier meta que supere MAX_CUOTAS.
        while cuotas <= MAX_CUOTAS and fecha_cuota(inicio, frecuencia, cuotas) <= fecha_meta:
            cuotas += 1
        return fecha_meta, cuotas

    return fecha_cuota(inicio, frecuencia, cuotas - 1), cuotas


# ── Generacion de cuotas ────────────────────────────────────────────────────

def generar_cuotas_preview(ahorro):
    """
    Genera una lista de objetos AporteAhorro sin guardar en BD.
    Se usa tanto para crear cuotas reales como para previsualizar
    la distribucion de montos.
    """
    if ahorro.cantidad_cuotas <= 0:
        raise ValueError("La cantidad de cuotas debe ser mayor a 0")

    inicio = primera_cuota(ahorro.fecha_creacion or hoy_local())
    monto_total = ahorro.monto_meta or Decimal('0.00')
    cantidad = ahorro.cantidad_cuotas

    monto_base = Decimal('0.00')
    resto = Decimal('0.00')
    if monto_total > 0:
        monto_base = (monto_total / cantidad).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        resto = monto_total - monto_base * cantidad

    return [
        AporteAhorro(
            ahorro=ahorro,
            estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value,
            fecha_limite=fecha_cuota(inicio, ahorro.frecuencia, i),
            aporte_asignado=monto_base + resto if i == cantidad - 1 else monto_base,
        )
        for i in range(cantidad)
    ]


def generar_cuotas(ahorro):
    """Genera cuotas en BD para un ahorro dado."""
    cuotas = generar_cuotas_preview(ahorro)
    AporteAhorro.objects.bulk_create(cuotas)
    return cuotas


# ── Recalculo de aportes ────────────────────────────────────────────────────

def recalcular_aportes_restantes(ahorro):
    """
    Redistribuye el monto restante equitativamente entre las cuotas
    pendientes. Corrige la diferencia por redondeo en la ultima cuota.
    """
    aportes = list(AporteAhorro.objects.filter(ahorro=ahorro).order_by('fecha_limite'))
    aportado = sum(
        (a.aporte or Decimal('0.00'))
        for a in aportes
        if a.estado_ap == AporteAhorro.EstadoAp.APORTADO.value
    )
    restante = (ahorro.monto_meta or Decimal('0.00')) - aportado
    if restante <= Decimal('0.00'):
        return

    pendientes = [a for a in aportes if a.estado_ap == AporteAhorro.EstadoAp.PENDIENTE.value]
    if not pendientes:
        return

    asignado_base = (restante / len(pendientes)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    for p in pendientes:
        p.aporte_asignado = asignado_base
    diff = (restante - asignado_base * len(pendientes)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    pendientes[-1].aporte_asignado += diff
    AporteAhorro.objects.bulk_update(pendientes, ['aporte_asignado'])


def recalcular_aportes(ahorro):
    """
    Recalcula cuotas tras editar una meta: elimina pendientes/perdidas,
    genera cuotas nuevas y redistribuye montos.
    """
    todas = list(AporteAhorro.objects.filter(ahorro=ahorro).order_by('fecha_limite'))
    aportadas = [
        a for a in todas
        if a.estado_ap == AporteAhorro.EstadoAp.APORTADO.value and not a.es_extraordinario
    ]
    pendientes = [
        a for a in todas
        if a.estado_ap in (AporteAhorro.EstadoAp.PENDIENTE.value, AporteAhorro.EstadoAp.PERDIDO.value)
        and not a.es_extraordinario
    ]

    if pendientes:
        AporteAhorro.objects.filter(id__in=[p.id for p in pendientes]).delete()

    cuotas_nuevas = generar_cuotas_preview(ahorro)
    cuotas_aportadas_count = len(aportadas)

    if len(cuotas_nuevas) < cuotas_aportadas_count:
        ahorro.cantidad_cuotas = cuotas_aportadas_count
        ahorro.save(update_fields=['cantidad_cuotas'])
        cuotas_nuevas = generar_cuotas_preview(ahorro)

    cuotas_a_registrar = cuotas_nuevas[cuotas_aportadas_count:]

    if cuotas_a_registrar:
        AporteAhorro.objects.bulk_create(cuotas_a_registrar)
    else:
        total_aportado = sum(a.aporte for a in todas if a.estado_ap == AporteAhorro.EstadoAp.APORTADO.value and a.aporte)
        restante = (ahorro.monto_meta or Decimal('0.00')) - total_aportado

        if restante > Decimal('0.00'):
            ahorro.cantidad_cuotas = cuotas_aportadas_count + 1
            ahorro.save(update_fields=['cantidad_cuotas'])
            AporteAhorro.objects.create(
                ahorro=ahorro,
                estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value,
                fecha_limite=sumar_frecuencia(hoy_local(), ahorro.frecuencia),
                aporte_asignado=Decimal('0.00'),
                es_extraordinario=False,
            )

    recalcular_aportes_restantes(ahorro)


def recalcular_fechas_cuotas(ahorro):
    """
    Reasigna las fechas limite de las cuotas no aportadas
    segun la nueva configuracion de la meta.
    """
    cuotas = list(
        AporteAhorro.objects.filter(ahorro=ahorro, es_extraordinario=False).order_by('fecha_limite')
    )
    nuevas = generar_cuotas_preview(ahorro)

    if len(nuevas) < len(cuotas):
        raise ValueError("No hay suficientes cuotas nuevas para reasignar fechas")

    for i, cuota in enumerate(cuotas):
        if cuota.estado_ap != AporteAhorro.EstadoAp.APORTADO.value:
            cuota.fecha_limite = nuevas[i].fecha_limite

    AporteAhorro.objects.bulk_update(cuotas, ['fecha_limite'])


# ── Gestion de estados ──────────────────────────────────────────────────────

def pasar_cuotas_a_perdidas(ahorro):
    """Marca como PERDIDO las cuotas pendientes cuya fecha limite ya paso."""
    return AporteAhorro.objects.filter(
        ahorro=ahorro,
        estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value,
        fecha_limite__lt=hoy_local(),
        es_extraordinario=False,
    ).update(estado_ap=AporteAhorro.EstadoAp.PERDIDO.value)


def abandono_ahorro(ahorro):
    """
    Si las ultimas 3 cuotas vencidas son PERDIDO, marca la meta como ABANDONADO.
    Solo aplica si hay al menos 3 cuotas vencidas.
    """
    vencidas = list(
        AporteAhorro.objects.filter(
            ahorro=ahorro, es_extraordinario=False, fecha_limite__lt=hoy_local(),
        ).order_by('fecha_limite')
    )
    if len(vencidas) < 3:
        return False

    if all(a.estado_ap == AporteAhorro.EstadoAp.PERDIDO.value for a in vencidas[-3:]):
        if ahorro.estado not in (AhorroMeta.Estado.ABANDONADO.value, AhorroMeta.Estado.COMPLETADO.value):
            ahorro.estado = AhorroMeta.Estado.ABANDONADO.value
            ahorro.save(update_fields=['estado'])
            return True
    return False


def actualizar_estados_usuario(usuario):
    """Pone al dia las cuotas vencidas y el abandono de todas las metas abiertas.

    Antes esto solo pasaba al registrar un aporte, asi que una meta podia
    mostrar cuotas atrasadas como pendientes durante meses.
    """
    metas = AhorroMeta.objects.filter(
        usuario=usuario,
    ).exclude(estado=AhorroMeta.Estado.COMPLETADO.value)
    for meta in metas:
        if pasar_cuotas_a_perdidas(meta):
            abandono_ahorro(meta)


def cuota_disponible_pago(cuota, frecuencia, primera_pendiente=None):
    """
    Determina si una cuota pendiente esta dentro de la ventana
    de pago segun la frecuencia de la meta y es estrictamente
    la proxima a pagar (la primera pendiente).
    """
    if cuota is None or cuota.estado_ap != AporteAhorro.EstadoAp.PENDIENTE.value:
        return False

    if primera_pendiente is None:
        primera_pendiente = AporteAhorro.objects.filter(
            ahorro=cuota.ahorro,
            estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value,
            es_extraordinario=False,
        ).order_by('fecha_limite').first()

    if not primera_pendiente or primera_pendiente.id != cuota.id:
        return False

    hoy = hoy_local()
    if cuota.fecha_limite < hoy:
        return False

    ventana = timedelta(days=3) if frecuencia == AhorroMeta.Frecuencia.DIARIA else delta_de(frecuencia)
    return cuota.fecha_limite <= hoy + ventana


def fecha_habilitacion(cuota, frecuencia):
    """Dia desde el que se puede pagar una cuota pendiente."""
    if frecuencia == AhorroMeta.Frecuencia.DIARIA:
        return cuota.fecha_limite - timedelta(days=3)
    return cuota.fecha_limite - delta_de(frecuencia)


def proxima_cuota_habilitada(meta, hoy=None):
    """
    Primera cuota PENDIENTE regular de la meta si esta dentro de la ventana
    de pago; None si no hay ninguna habilitada. La ventana se evalua con la
    fecha local de hoy (el parametro hoy se conserva por compatibilidad).
    """
    primera = AporteAhorro.objects.filter(
        ahorro=meta, estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value, es_extraordinario=False,
    ).order_by('fecha_limite').first()
    if primera and cuota_disponible_pago(primera, meta.frecuencia, primera_pendiente=primera):
        return primera
    return None


def find_cuota_disponible(meta_id, usuario):
    """
    Encuentra la primera cuota PENDIENTE dentro de la ventana de pago
    para una meta dada.
    """
    meta = get_object_or_404(AhorroMeta, id=meta_id, usuario=usuario)
    return proxima_cuota_habilitada(meta)


def obtener_aportes_por_meta(meta_id, usuario):
    """Retorna los aportes de una meta ordenados por fecha limite."""
    meta = get_object_or_404(AhorroMeta, id=meta_id, usuario=usuario)
    return AporteAhorro.objects.filter(ahorro=meta).order_by('-es_extraordinario', 'fecha_limite')


# ── Resumen para la interfaz ────────────────────────────────────────────────

ESTADOS_VISUALES = {
    'completada': 'Completada',
    'abandonada': 'Abandonada',
    'atrasada': 'Atrasada',
    'por_aportar': 'Por aportar',
    'al_dia': 'Al día',
    'sin_iniciar': 'Sin iniciar',
}


def proyectar_fin(meta, hoy=None):
    """Fecha en que se completaria la meta al ritmo de ahorro actual.

    El ritmo es lo acumulado dividido por los dias transcurridos desde la
    creacion. Retorna None si todavia no hay datos suficientes.
    """
    hoy = hoy or hoy_local()
    acumulado = meta.total_acumulado or Decimal('0')
    restante = (meta.monto_meta or Decimal('0')) - acumulado
    if acumulado <= 0 or restante <= 0:
        return None
    dias = (hoy - meta.fecha_creacion).days
    if dias < 7:
        return None
    ritmo_diario = acumulado / dias
    return hoy + timedelta(days=int((restante / ritmo_diario).to_integral_value(rounding=ROUND_HALF_UP)))


def resumen_meta(meta, cuotas=None, hoy=None):
    """Arma los datos que muestran la card y el detalle de una meta.

    Espera que las cuotas vencidas ya esten marcadas como PERDIDO
    (ver ``actualizar_estados_usuario``).
    """
    hoy = hoy or hoy_local()
    if cuotas is None:
        cuotas = list(meta.aporteahorro_set.all())
    regulares = sorted((c for c in cuotas if not c.es_extraordinario), key=lambda c: c.fecha_limite)

    pagadas = sum(1 for c in regulares if c.estado_ap == AporteAhorro.EstadoAp.APORTADO.value)
    perdidas = sum(1 for c in regulares if c.estado_ap == AporteAhorro.EstadoAp.PERDIDO.value)
    pendientes = [c for c in regulares if c.estado_ap == AporteAhorro.EstadoAp.PENDIENTE.value]
    proxima = pendientes[0] if pendientes else None
    disponible = cuota_disponible_pago(proxima, meta.frecuencia, primera_pendiente=proxima) if proxima else False

    monto_meta = meta.monto_meta or Decimal('0')
    acumulado = meta.total_acumulado or Decimal('0')
    porcentaje = int(min(100, (acumulado / monto_meta) * 100)) if monto_meta > 0 else 0

    if meta.estado == AhorroMeta.Estado.COMPLETADO.value:
        estado = 'completada'
    elif meta.estado == AhorroMeta.Estado.ABANDONADO.value:
        estado = 'abandonada'
    elif perdidas:
        estado = 'atrasada'
    elif disponible:
        estado = 'por_aportar'
    elif pagadas or acumulado > 0:
        estado = 'al_dia'
    else:
        estado = 'sin_iniciar'

    proyeccion = proyectar_fin(meta, hoy) if estado not in ('completada', 'abandonada') else None
    proyeccion_tarde = bool(proyeccion and meta.fecha_meta and proyeccion > meta.fecha_meta)

    return {
        'estado': estado,
        'estado_label': ESTADOS_VISUALES[estado],
        'porcentaje': porcentaje,
        'restante': max(monto_meta - acumulado, Decimal('0')),
        'pagadas': pagadas,
        'perdidas': perdidas,
        'pendientes': len(pendientes),
        'total_cuotas': len(regulares),
        'proxima': proxima,
        'proxima_disponible': disponible,
        'proxima_desde': fecha_habilitacion(proxima, meta.frecuencia) if proxima and not disponible else None,
        'dias_proxima': (proxima.fecha_limite - hoy).days if proxima else None,
        'proyeccion': proyeccion,
        'proyeccion_tarde': proyeccion_tarde,
    }


# ── Aportes y creacion de metas ─────────────────────────────────────────────

def _validar_aporte(meta, monto, extraordinario, aporte_id, hoy, bloquear):
    """Reglas de un aporte; con bloquear=True la cuota se lee con select_for_update."""
    if monto is None or not monto.is_finite() or monto <= Decimal('0.00'):
        raise AporteError("El monto del aporte debe ser mayor que cero.")

    if meta.estado == AhorroMeta.Estado.COMPLETADO.value:
        raise AporteError("Esta meta de ahorro ya está completada.")
    if meta.categoria and not meta.categoria.activo:
        raise AporteError("La categoría de esta meta está inactiva y no permite aportes.")

    monto_meta = meta.monto_meta or Decimal('0.00')
    restante_meta = monto_meta - (meta.total_acumulado or Decimal('0.00'))
    if monto_meta > Decimal('0.00') and monto > restante_meta:
        raise AporteError(
            f"El aporte supera lo que falta para la meta. Solo necesitas {formatear_pesos(restante_meta)}."
        )

    from dashboard.services import obtener_disponible
    disponible = obtener_disponible(meta.usuario, hoy.month, hoy.year)
    if disponible < monto:
        raise AporteError(
            f"No tienes saldo suficiente para este aporte. Disponible: {formatear_pesos(disponible)}."
        )

    if extraordinario:
        return None

    cuotas = AporteAhorro.objects.select_for_update() if bloquear else AporteAhorro.objects
    if aporte_id:
        cuota = cuotas.filter(id=aporte_id, ahorro=meta).first()
        if cuota is None:
            raise AporteError("No encontramos esa cuota.")
    else:
        candidata = proxima_cuota_habilitada(meta, hoy)
        if not candidata:
            raise AporteError("No hay una cuota disponible para aportar hoy.")
        cuota = cuotas.get(id=candidata.id)

    if cuota.estado_ap == AporteAhorro.EstadoAp.PERDIDO.value:
        raise AporteError(
            f"Esta cuota venció el {cuota.fecha_limite:%d/%m/%Y} y ya no se puede pagar. "
            "Puedes ponerte al día con un aporte extraordinario."
        )
    if cuota.estado_ap != AporteAhorro.EstadoAp.PENDIENTE.value or cuota.aporte is not None:
        raise AporteError("Esta cuota ya tiene un aporte registrado.")
    if not cuota_disponible_pago(cuota, meta.frecuencia):
        raise AporteError("Esta cuota todavía no está habilitada para pago.")
    return cuota


def validar_aporte(meta, monto, extraordinario, aporte_id=None, hoy=None):
    """Aplica, sin escribir, las reglas de un aporte.

    Devuelve la cuota objetivo, o None si el aporte es extraordinario.
    Lanza AporteError con un mensaje apto para el usuario.
    """
    return _validar_aporte(meta, monto, extraordinario, aporte_id, hoy or hoy_local(), bloquear=False)


def registrar_aporte(meta, monto, extraordinario, aporte_id=None, hoy=None):
    """Registra un aporte en una cuota (o uno extraordinario) y actualiza la meta.

    Debe llamarse dentro de una transaccion. Devuelve (cuota, completada).
    Lanza AporteError si alguna regla no se cumple.
    """
    hoy = hoy or hoy_local()

    if meta.estado != AhorroMeta.Estado.COMPLETADO.value:
        if pasar_cuotas_a_perdidas(meta):
            abandono_ahorro(meta)

    cuota = _validar_aporte(meta, monto, extraordinario, aporte_id, hoy, bloquear=True)

    monto_meta = meta.monto_meta or Decimal('0.00')
    acumulado_actual = meta.total_acumulado or Decimal('0.00')

    if extraordinario:
        cuota = AporteAhorro(
            ahorro=meta,
            estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value,
            fecha_limite=hoy,
            aporte_asignado=monto,
            es_extraordinario=True,
        )

    cuota.aporte = monto
    cuota.estado_ap = AporteAhorro.EstadoAp.APORTADO.value
    cuota.fecha_aporte = hoy
    cuota._es_extraordinario = extraordinario
    cuota.save()
    # La senal post_save de AporteAhorro actualiza el ResumenMensual del mes del aporte.

    total_acumulado = acumulado_actual + monto
    if monto_meta > Decimal('0.00'):
        total_acumulado = min(total_acumulado, monto_meta)
    meta.total_acumulado = total_acumulado

    if meta.estado in (AhorroMeta.Estado.SIN_INICIAR.value, AhorroMeta.Estado.ABANDONADO.value):
        meta.estado = AhorroMeta.Estado.ACTIVO.value

    completada = monto_meta > Decimal('0.00') and total_acumulado >= monto_meta
    if completada:
        meta.estado = AhorroMeta.Estado.COMPLETADO.value
        pendientes = AporteAhorro.objects.filter(
            ahorro=meta, estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value, es_extraordinario=False,
        )
        cuotas_eliminadas = pendientes.count()
        if cuotas_eliminadas > 0:
            pendientes.delete()
            meta.cantidad_cuotas -= cuotas_eliminadas

    meta.save(update_fields=['total_acumulado', 'estado', 'cantidad_cuotas'])

    if not completada and (extraordinario or monto != (cuota.aporte_asignado or 0)):
        recalcular_aportes_restantes(meta)

    return cuota, completada


def crear_meta(usuario, datos):
    """Crea una meta de ahorro con sus cuotas a partir de los datos del formulario.

    Lanza MetaError (con errores por campo) si los datos no son validos.
    """
    from .forms import AhorroMetaForm

    form = AhorroMetaForm(datos)
    if not form.is_valid():
        errores = {campo: list(errs) for campo, errs in form.errors.items()}
        primero = next((m for msgs in errores.values() for m in msgs), "Los datos de la meta no son válidos.")
        raise MetaError(primero, errores=errores, form=form)

    ahorro = form.save(commit=False)
    ahorro.usuario = usuario

    fecha_meta, cuotas = calcular_campo_faltante(
        ahorro.fecha_meta,
        ahorro.cantidad_cuotas,
        ahorro.frecuencia,
        fecha_base=hoy_local(),
    )
    ahorro.fecha_meta = fecha_meta
    ahorro.cantidad_cuotas = cuotas
    ahorro.total_acumulado = Decimal('0.00')

    if not ahorro.estado:
        ahorro.estado = AhorroMeta.Estado.SIN_INICIAR.value

    ahorro.save()
    generar_cuotas(ahorro)
    return ahorro
