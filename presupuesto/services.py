import calendar
import re
from datetime import date, timedelta
from decimal import Decimal

from dateutil.relativedelta import relativedelta

from django.db import transaction
from django.db.models import OuterRef, Subquery, Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from django.utils import timezone

from ahorros.models import AhorroMeta
from categorias.busqueda import normalizar, resolver_por_nombre
from categorias.models import Categoria
from movimientos.models import Movimiento
from .models import Presupuesto


def _qs_con_total_gastado(qs):
    """Annota cada presupuesto con el total gastado en su rango de fechas en 1 subquery.

    Usa un Subquery correlacionado para evitar N+1 al calcular el gasto
    de múltiples presupuestos a la vez. El valor queda disponible como
    `presupuesto._total_gastado`.
    """
    return qs.select_related('categoria').annotate(
        _total_gastado=Coalesce(
            Subquery(
                Movimiento.objects.filter(
                    usuario=OuterRef('usuario'),
                    categoria=OuterRef('categoria'),
                    tipo='EGRESO',
                    activo=True,
                    fecha_registro__date__gte=OuterRef('fecha_inicio'),
                    fecha_registro__date__lte=OuterRef('fecha_fin'),
                ).values('categoria').annotate(
                    total=Sum('monto')
                ).values('total')[:1],
                output_field=DecimalField(max_digits=12, decimal_places=2)
            ),
            Value(0),
            output_field=DecimalField(max_digits=12, decimal_places=2)
        )
    )


def desactivar_presupuestos_vencidos(usuario):
    """Desactiva todos los presupuestos cuya fecha_fin ya pasó. Retorna los desactivados."""
    hoy = timezone.localdate()
    vencidos = Presupuesto.objects.filter(
        usuario=usuario,
        is_activo=True,
        fecha_fin__lt=hoy
    )
    desactivados = list(vencidos.values('id', 'fecha_fin', 'categoria__nombre'))
    vencidos.update(is_activo=False)
    return desactivados


def calcular_alerta_presupuesto(presupuesto):
    """Calcula el total gastado y porcentaje respecto al límite para un presupuesto.

    Si el presupuesto ya tiene el atributo ``_total_gastado`` (ej: vía
    ``_qs_con_total_gastado``) lo reusa; de lo contrario hace una consulta SUM.
    """
    total_gastado = getattr(presupuesto, '_total_gastado', None)
    if total_gastado is None:
        total_gastado = Movimiento.objects.filter(
            usuario=presupuesto.usuario,
            categoria=presupuesto.categoria,
            tipo='EGRESO',
            activo=True,
            fecha_registro__date__range=(
                presupuesto.fecha_inicio,
                presupuesto.fecha_fin
            )
        ).aggregate(total=Sum('monto'))['total'] or Decimal('0')

    limite = presupuesto.limite
    porcentaje = (total_gastado / limite) * 100 if limite > 0 else 0
    return total_gastado, porcentaje


def nivel_alerta(porcentaje):
    """Clasifica un porcentaje de consumo en un nivel de alerta textual.

    Los niveles van desde ``baja`` (< 50 %), pasando por ``nivel_50`` …
    ``nivel_95`` (cada 5 %), hasta ``critica`` (>= 100 %).
    """
    if porcentaje >= 100:
        return "critica"
    if porcentaje >= 50:
        return f"nivel_{(int(porcentaje) // 5) * 5}"
    return "baja"


def ritmo_presupuesto(presupuesto, disponible, hoy=None):
    """Calcula los dias que quedan del periodo y cuanto se puede gastar por dia.

    Retorna ``(dias_restantes, gasto_diario)``. Si el periodo ya termino o
    no ha empezado, ``gasto_diario`` es None.
    """
    hoy = hoy or timezone.localdate()
    if hoy > presupuesto.fecha_fin:
        return 0, None
    desde = max(hoy, presupuesto.fecha_inicio)
    dias = (presupuesto.fecha_fin - desde).days + 1
    if hoy < presupuesto.fecha_inicio or dias <= 0:
        return dias, None
    gasto_diario = max(Decimal(disponible), Decimal('0')) / dias
    return dias, gasto_diario


def obtener_estado_presupuesto(presupuesto):
    """Arma el dict de estado completo (gastado, porcentaje, alerta) para un presupuesto."""
    total_gastado, porcentaje = calcular_alerta_presupuesto(presupuesto)
    alerta = nivel_alerta(porcentaje)
    disponible = presupuesto.limite - total_gastado
    dias_restantes, gasto_diario = ritmo_presupuesto(presupuesto, disponible)
    return {
        "id": presupuesto.id,
        "categoria": presupuesto.categoria.nombre,
        "categoria_id": presupuesto.categoria.id,
        "limite": float(presupuesto.limite),
        "gastado": float(total_gastado),
        "disponible": float(presupuesto.limite - total_gastado),
        "porcentaje": round(float(porcentaje), 2),
        "alerta": alerta,
        "dias_restantes": dias_restantes,
        "gasto_diario": round(float(gasto_diario)) if gasto_diario is not None else None,
    }


def obtener_estados_presupuestos(usuario, solo_activos=True):
    """Retorna los presupuestos con su alerta en 1 sola consulta SQL."""
    qs = Presupuesto.objects.filter(usuario=usuario)
    if solo_activos:
        qs = qs.filter(is_activo=True)
    presupuestos = _qs_con_total_gastado(qs)
    return [obtener_estado_presupuesto(p) for p in presupuestos]

def _es_mes_calendario(inicio, fin):
    """True si el periodo cubre meses completos (del dia 1 al ultimo dia de un mes)."""
    ultimo = calendar.monthrange(fin.year, fin.month)[1]
    return inicio.day == 1 and fin.day == ultimo


def periodo_siguiente(inicio, fin, hoy=None):
    """Calcula el periodo que sigue a ``inicio``-``fin`` y que todavia esta vigente.

    Los periodos de meses completos avanzan por meses (abril -> mayo);
    los demas avanzan por la misma cantidad de dias. Si el usuario renueva
    tarde, se saltan los periodos que ya terminaron.
    """
    hoy = hoy or timezone.localdate()
    if _es_mes_calendario(inicio, fin):
        meses = (fin.year - inicio.year) * 12 + (fin.month - inicio.month) + 1
        nuevo_inicio = inicio + relativedelta(months=meses)
        nuevo_fin = nuevo_inicio + relativedelta(months=meses) - timedelta(days=1)
        while nuevo_fin < hoy:
            nuevo_inicio += relativedelta(months=meses)
            nuevo_fin = nuevo_inicio + relativedelta(months=meses) - timedelta(days=1)
        return nuevo_inicio, nuevo_fin

    duracion = (fin - inicio).days + 1
    nuevo_inicio = fin + timedelta(days=1)
    while nuevo_inicio + timedelta(days=duracion - 1) < hoy:
        nuevo_inicio += timedelta(days=duracion)
    return nuevo_inicio, nuevo_inicio + timedelta(days=duracion - 1)


class RenovacionError(Exception):
    """El presupuesto no se puede renovar; el mensaje es apto para el usuario."""


def renovar_presupuesto(presupuesto, hoy=None):
    """Crea el presupuesto del periodo siguiente con la misma categoria y limite.

    Solo se renuevan presupuestos inactivos o vencidos, y siempre que la
    categoria no tenga ya otro presupuesto activo. El original queda inactivo.
    """
    hoy = hoy or timezone.localdate()
    if presupuesto.is_activo and presupuesto.fecha_fin >= hoy:
        raise RenovacionError("Este presupuesto sigue vigente. Podrás renovarlo cuando termine.")

    otro_activo = Presupuesto.objects.filter(
        usuario=presupuesto.usuario, categoria=presupuesto.categoria, is_activo=True
    ).exclude(pk=presupuesto.pk).exists()
    if otro_activo:
        raise RenovacionError("Ya tienes un presupuesto activo para esta categoría.")

    inicio, fin = periodo_siguiente(presupuesto.fecha_inicio, presupuesto.fecha_fin, hoy)
    if presupuesto.is_activo:
        presupuesto.is_activo = False
        presupuesto.save(update_fields=['is_activo'])

    return Presupuesto.objects.create(
        usuario=presupuesto.usuario,
        categoria=presupuesto.categoria,
        limite=presupuesto.limite,
        fecha_inicio=inicio,
        fecha_fin=fin,
        descripcion=presupuesto.descripcion,
        is_activo=True,
    )


def estado_presupuesto_por_categoria(usuario):
    """
    Estado del presupuesto activo de cada categoria del usuario, para mostrarlo en
    las cards de Egresos: {categoria_id: {porcentaje, limite, gastado, disponible, nivel}}.

    nivel: "ok" por debajo del 80 %, "alerta" del 80 al 99 %, "excedido" desde el 100 %
    (los mismos umbrales que usan las alertas y el agente).
    """
    resultado = {}
    for estado in obtener_estados_presupuestos(usuario, solo_activos=True):
        porcentaje = estado["porcentaje"]
        resultado.setdefault(estado["categoria_id"], {
            "porcentaje": porcentaje,
            "limite": estado["limite"],
            "gastado": estado["gastado"],
            "disponible": estado["disponible"],
            "nivel": "excedido" if porcentaje >= 100 else ("alerta" if porcentaje >= 80 else "ok"),
        })
    return resultado


class ReglaPresupuestoError(Exception):
    """Un presupuesto incumple una regla de negocio; el mensaje es apto para el usuario."""


def validar_limite(limite):
    """El límite debe ser positivo."""
    if limite <= 0:
        raise ReglaPresupuestoError("El límite debe ser mayor a 0.")


def validar_categoria_egreso(categoria):
    """Los presupuestos solo aplican a categorías de egreso."""
    if categoria.tipo != 'EGRESO':
        raise ReglaPresupuestoError("Los presupuestos solo aplican a categorías de egreso.")


def validar_fecha_fin_no_pasada(fecha_fin, fecha_fin_original=None, hoy=None):
    """La fecha fin no puede quedar en el pasado, salvo que no haya cambiado respecto a la original."""
    if fecha_fin_original is not None and fecha_fin == fecha_fin_original:
        return
    if fecha_fin < (hoy or timezone.localdate()):
        raise ReglaPresupuestoError("La fecha final no puede ser anterior a hoy.")


def validar_presupuesto(usuario, categoria, limite, fecha_inicio, fecha_fin, *,
                        is_activo=True, excluir_id=None, fecha_fin_original=None, hoy=None):
    """Valida las reglas de un presupuesto o lanza ReglaPresupuestoError.

    Las usan la API web y el agente. ``excluir_id`` evita contar al propio
    presupuesto como "otro activo" y ``fecha_fin_original`` permite editar un
    presupuesto cuya fecha fin ya pasó sin cambiarla. Un presupuesto inactivo
    no se compara contra los activos ni exige vigencia.
    """
    hoy = hoy or timezone.localdate()
    if limite is not None:
        validar_limite(limite)
    if categoria is not None:
        validar_categoria_egreso(categoria)
    if fecha_fin is not None:
        validar_fecha_fin_no_pasada(fecha_fin, fecha_fin_original, hoy)

    if is_activo is True:
        otros = Presupuesto.objects.filter(usuario=usuario, categoria=categoria, is_activo=True)
        if excluir_id is not None:
            otros = otros.exclude(pk=excluir_id)
        if otros.exists():
            raise ReglaPresupuestoError("Ya existe un presupuesto activo para esta categoría.")
        if fecha_fin and fecha_fin < hoy:
            raise ReglaPresupuestoError(
                "Este presupuesto ya terminó. Usa Renovar para crear el del siguiente período."
            )

    if fecha_inicio and fecha_fin and fecha_fin <= fecha_inicio:
        raise ReglaPresupuestoError("La fecha de fin debe ser posterior a la fecha de inicio.")


def renovar_presupuesto_a_periodo(presupuesto, inicio, fin, limite, descripcion=""):
    """Crea un presupuesto activo en el período exacto indicado y deja inactivo el original.

    Valida el nuevo antes de tocar el original; si falla, lanza
    ReglaPresupuestoError y no cambia nada.
    """
    with transaction.atomic():
        validar_presupuesto(
            presupuesto.usuario, presupuesto.categoria, limite, inicio, fin,
            is_activo=True, excluir_id=presupuesto.pk,
        )
        if presupuesto.is_activo:
            presupuesto.is_activo = False
            presupuesto.save(update_fields=['is_activo'])
        return Presupuesto.objects.create(
            usuario=presupuesto.usuario,
            categoria=presupuesto.categoria,
            limite=limite,
            fecha_inicio=inicio,
            fecha_fin=fin,
            descripcion=descripcion,
            is_activo=True,
        )


# ── Plan de presupuestos en bloque (agente) ─────────────────────

NOMBRES_MES = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril", 5: "mayo", 6: "junio",
    7: "julio", 8: "agosto", 9: "septiembre", 10: "octubre", 11: "noviembre", 12: "diciembre",
}
MESES_CORTOS = {n: nombre[:3] for n, nombre in NOMBRES_MES.items()}

MAX_DESCRIPCION_PRESUPUESTO = 120
MOTIVO_SIN_CATEGORIA = "Sin categoría de gasto que coincida"
PALABRAS_AHORRO = ("ahorro", "emergencia")
# El modelo a veces redacta el texto ("Presupuesto para Gafas") en vez de copiar el del usuario.
RE_PREFIJO_FILA = re.compile(r"^\s*presupuestos?\s+(para|de|del|en)\s+", re.IGNORECASE)
# Algunos modelos copian tambien el monto ("Gafas: 461.000", "Transporte $80.000").
RE_MONTO_FINAL = re.compile(r"[\s:=\-–]*\$?\s*\d[\d.,]*\s*$")


def limpiar_texto_fila(texto) -> str:
    """Texto de una fila del plan sin el prefijo 'Presupuesto para' ni el monto final que agrega el modelo."""
    original = str(texto or "").strip()
    limpio = RE_MONTO_FINAL.sub("", RE_PREFIJO_FILA.sub("", original)).strip()
    return limpio or original


def formatear_rango(inicio, fin) -> str:
    """Rango corto para el usuario: '1 dic – 31 dic'."""
    return f"{inicio.day} {MESES_CORTOS[inicio.month]} – {fin.day} {MESES_CORTOS[fin.month]}"


def _periodo_del_mes(mes, anio):
    return date(anio, mes, 1), date(anio, mes, calendar.monthrange(anio, mes)[1])


def _es_fila_de_ahorro(texto, categoria, egreso, cats_ahorro, metas) -> bool:
    """Una fila es de ahorro si nombra una categoria AHORRO o una meta del usuario.

    La coincidencia exacta con un ahorro gana siempre. Un texto que dice
    'ahorro' es siempre de ahorro. La parcial (o la palabra 'emergencia') solo cuenta si la fila no coincide con una categoria de
    egreso: asi 'Educación' sigue siendo un gasto aunque exista 'Educación futura'.
    """
    nombres = {normalizar(texto), normalizar(categoria)}
    exactos = {normalizar(c.nombre) for c in cats_ahorro} | {normalizar(m.descripcion) for m in metas}
    if nombres & (exactos - {""}):
        return True
    if "ahorro" in normalizar(texto):
        # El modelo elige una categoria de egreso para toda fila; 'ahorro' en el texto manda.
        return True
    if egreso is not None:
        return False
    for valor in (texto, categoria):
        if resolver_por_nombre(cats_ahorro, valor) or resolver_por_nombre(metas, valor, campos=("descripcion",)):
            return True
    return any(palabra in nombre for nombre in nombres for palabra in PALABRAS_AHORRO)


def _se_solapa(presupuesto, inicio, fin) -> bool:
    """True si el rango del presupuesto toca el mes [inicio, fin]."""
    return presupuesto.fecha_fin >= inicio and presupuesto.fecha_inicio <= fin


def _operacion_para(usuario, categoria, monto, inicio, fin, hoy):
    """Decide si la categoria se actualiza, se renueva o se crea, y valida la regla.

    Devuelve (operacion, presupuesto_existente, inicio, fin) o lanza ReglaPresupuestoError.
    """
    vigente = (
        Presupuesto.objects.filter(usuario=usuario, categoria=categoria, is_activo=True, fecha_fin__gte=hoy)
        .order_by("-fecha_fin", "-pk").first()
    )
    if vigente is not None:
        if not _se_solapa(vigente, inicio, fin):
            # Un presupuesto de otro mes (por ejemplo el actual al planear el siguiente)
            # no se toca: se renueva cuando termine.
            raise ReglaPresupuestoError(
                f"Ya tienes un presupuesto activo hasta el {vigente.fecha_fin.day} "
                f"{MESES_CORTOS[vigente.fecha_fin.month]}; podrás renovarlo cuando termine."
            )
        validar_presupuesto(
            usuario, categoria, monto, vigente.fecha_inicio, vigente.fecha_fin,
            excluir_id=vigente.pk, fecha_fin_original=vigente.fecha_fin, hoy=hoy,
        )
        return "ACTUALIZAR", vigente, vigente.fecha_inicio, vigente.fecha_fin

    anterior = (
        Presupuesto.objects.filter(usuario=usuario, categoria=categoria)
        .order_by("-is_activo", "-fecha_fin", "-pk").first()
    )
    if anterior is not None:
        validar_presupuesto(usuario, categoria, monto, inicio, fin, excluir_id=anterior.pk, hoy=hoy)
        return "RENOVAR", anterior, inicio, fin

    validar_presupuesto(usuario, categoria, monto, inicio, fin, hoy=hoy)
    return "CREAR", None, inicio, fin


def construir_plan_presupuestos(usuario, filas, mes, anio, hoy=None) -> dict:
    """Arma el plan de presupuestos de un mes a partir de las filas que trajo el agente.

    No escribe nada. Cada fila es {"texto", "categoria", "monto"}; el servidor
    resuelve la categoria de egreso, separa las filas de ahorro, suma las filas
    de la misma categoria y decide si cada una se actualiza, se renueva o se crea.
    Lanza ReglaPresupuestoError si el mes ya paso.
    """
    hoy = hoy or timezone.localdate()
    inicio, fin = _periodo_del_mes(mes, anio)
    if fin < hoy:
        raise ReglaPresupuestoError(
            "Ese mes ya pasó. Confirma con el usuario el mes del plan; solo se aceptan el actual o uno futuro."
        )

    egresos = list(Categoria.objects.filter(tipo="EGRESO", activo=True, es_sistema=False))
    cats_ahorro = list(Categoria.objects.filter(tipo="AHORRO", activo=True))
    metas = list(AhorroMeta.objects.filter(usuario=usuario).exclude(descripcion=""))

    omitidas, ahorro, grupos = [], [], {}
    for fila in filas:
        texto = limpiar_texto_fila(fila["texto"])
        monto = Decimal(str(fila["monto"])).quantize(Decimal("0.01"))
        egreso = resolver_por_nombre(egresos, fila["categoria"])
        if _es_fila_de_ahorro(texto, fila["categoria"], egreso, cats_ahorro, metas):
            ahorro.append({"texto": texto, "monto": str(monto)})
            continue
        if egreso is None:
            omitidas.append({"texto": texto, "motivo": MOTIVO_SIN_CATEGORIA})
            continue
        grupo = grupos.setdefault(egreso.pk, {"categoria": egreso, "monto": Decimal("0"), "textos": [], "descripciones": []})
        grupo["monto"] += monto
        grupo["textos"].append(texto)
        if normalizar(texto) != normalizar(egreso.nombre) and normalizar(texto) not in map(normalizar, grupo["descripciones"]):
            grupo["descripciones"].append(texto)

    resultado, total = [], Decimal("0")
    for grupo in grupos.values():
        categoria, monto = grupo["categoria"], grupo["monto"]
        try:
            operacion, existente, f_inicio, f_fin = _operacion_para(usuario, categoria, monto, inicio, fin, hoy)
        except ReglaPresupuestoError as exc:
            omitidas.append({"texto": ", ".join(grupo["textos"]), "motivo": str(exc)})
            continue
        gastado = None
        if operacion == "ACTUALIZAR":
            gastado = str(calcular_alerta_presupuesto(existente)[0].quantize(Decimal("0.01")))
        resultado.append({
            "categoria_id": categoria.pk,
            "categoria_nombre": categoria.nombre,
            "descripcion": ", ".join(grupo["descripciones"])[:MAX_DESCRIPCION_PRESUPUESTO],
            "monto": str(monto),
            "operacion": operacion,
            "presupuesto_id": existente.pk if existente else None,
            "limite_anterior": str(existente.limite) if existente else None,
            "gastado": gastado,
            "inicio": f_inicio.isoformat(),
            "fin": f_fin.isoformat(),
        })
        total += monto

    return {
        "periodo": {"inicio": inicio.isoformat(), "fin": fin.isoformat()},
        "filas": resultado,
        "omitidas": omitidas,
        "ahorro": ahorro,
        "total": str(total.quantize(Decimal("0.01"))),
    }


def aplicar_plan_presupuestos(usuario, datos, hoy=None) -> list:
    """Aplica un plan de construir_plan_presupuestos en una sola transaccion.

    Revalida cada fila con el estado actual de la base. Si alguna ya no es
    valida lanza ReglaPresupuestoError (con el nombre de la categoria) y no
    se aplica ninguna.
    """
    hoy = hoy or timezone.localdate()
    periodo = (date.fromisoformat(datos["periodo"]["inicio"]), date.fromisoformat(datos["periodo"]["fin"]))
    aplicados = []
    with transaction.atomic():
        for fila in datos["filas"]:
            nombre = fila.get("categoria_nombre") or "una categoría"
            try:
                aplicados.append(_aplicar_fila(usuario, fila, periodo, hoy))
            except ReglaPresupuestoError as exc:
                raise ReglaPresupuestoError(f"{nombre}: {exc}") from exc
    return aplicados


def _aplicar_fila(usuario, fila, periodo, hoy):
    cambio = "El presupuesto cambió desde que se preparó el plan. Pide a Gastu que lo prepare de nuevo."
    categoria = Categoria.objects.filter(
        pk=fila["categoria_id"], tipo="EGRESO", activo=True, es_sistema=False,
    ).first()
    if categoria is None:
        raise ReglaPresupuestoError("La categoría ya no está disponible.")
    monto = Decimal(fila["monto"])
    descripcion = (fila.get("descripcion") or "")[:MAX_DESCRIPCION_PRESUPUESTO]
    inicio, fin = date.fromisoformat(fila["inicio"]), date.fromisoformat(fila["fin"])
    operacion = fila["operacion"]

    if operacion == "ACTUALIZAR":
        presupuesto = Presupuesto.objects.select_for_update().filter(
            pk=fila["presupuesto_id"], usuario=usuario, categoria=categoria, is_activo=True, fecha_fin__gte=hoy,
        ).first()
        if presupuesto is None or not _se_solapa(presupuesto, *periodo):
            raise ReglaPresupuestoError(cambio)
        validar_presupuesto(
            usuario, categoria, monto, presupuesto.fecha_inicio, presupuesto.fecha_fin,
            excluir_id=presupuesto.pk, fecha_fin_original=presupuesto.fecha_fin, hoy=hoy,
        )
        presupuesto.limite = monto
        if descripcion:
            presupuesto.descripcion = descripcion
        presupuesto.save(update_fields=["limite", "descripcion"])
        return presupuesto

    if operacion == "RENOVAR":
        anterior = Presupuesto.objects.select_for_update().filter(
            pk=fila["presupuesto_id"], usuario=usuario, categoria=categoria,
        ).first()
        if anterior is None or (anterior.is_activo and anterior.fecha_fin >= hoy):
            raise ReglaPresupuestoError(cambio)
        validar_presupuesto(usuario, categoria, monto, inicio, fin, excluir_id=anterior.pk, hoy=hoy)
        return renovar_presupuesto_a_periodo(anterior, inicio, fin, monto, descripcion)

    if operacion == "CREAR":
        validar_presupuesto(usuario, categoria, monto, inicio, fin, hoy=hoy)
        return Presupuesto.objects.create(
            usuario=usuario, categoria=categoria, limite=monto, fecha_inicio=inicio,
            fecha_fin=fin, descripcion=descripcion, is_activo=True,
        )

    raise ReglaPresupuestoError(cambio)
