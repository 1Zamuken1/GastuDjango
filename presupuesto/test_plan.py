"""Pruebas del plan de presupuestos en bloque (construir y aplicar)."""
import calendar
from datetime import date, timedelta
from decimal import Decimal

import pytest
from dateutil.relativedelta import relativedelta
from django.utils import timezone

from ahorros.models import AhorroMeta
from categorias.models import Categoria
from movimientos.models import Movimiento
from presupuesto.models import Presupuesto
from presupuesto.services import (
    ReglaPresupuestoError,
    aplicar_plan_presupuestos,
    construir_plan_presupuestos,
)
from usuarios.models import Usuario

pytestmark = pytest.mark.django_db


def _mes_actual():
    hoy = timezone.localdate()
    inicio = hoy.replace(day=1)
    fin = hoy.replace(day=calendar.monthrange(hoy.year, hoy.month)[1])
    return hoy, inicio, fin


@pytest.fixture
def usuario():
    return Usuario.objects.create_user(email="plan@example.com", password="pass1234", username="plan")


@pytest.fixture
def cats():
    nombres = ["Alimentación", "Transporte", "Salud", "Tecnología"]
    return {n: Categoria.objects.get_or_create(nombre=n, tipo="EGRESO")[0] for n in nombres}


def _fila(texto, categoria, monto):
    return {"texto": texto, "categoria": categoria, "monto": Decimal(str(monto))}


def _plan(usuario, filas, **kw):
    hoy, _, _ = _mes_actual()
    return construir_plan_presupuestos(usuario, filas, kw.pop("mes", hoy.month), kw.pop("anio", hoy.year), **kw)


def test_plan_crea_renueva_y_actualiza(usuario, cats):
    hoy, inicio, fin = _mes_actual()
    anterior_inicio = inicio - relativedelta(months=1)
    vencido = Presupuesto.objects.create(
        usuario=usuario, categoria=cats["Alimentación"], limite=Decimal("300000"),
        fecha_inicio=anterior_inicio, fecha_fin=inicio - timedelta(days=1), is_activo=False,
    )
    activo = Presupuesto.objects.create(
        usuario=usuario, categoria=cats["Tecnología"], limite=Decimal("462090"),
        fecha_inicio=inicio, fecha_fin=fin, is_activo=True,
    )
    plan = _plan(usuario, [
        _fila("Alimentación", "Alimentación", 245000),
        _fila("Transporte", "Transporte", 80000),
        _fila("Tecnología", "Tecnologia", 200000),
    ])
    por_cat = {f["categoria_nombre"]: f for f in plan["filas"]}
    assert por_cat["Alimentación"]["operacion"] == "RENOVAR"
    assert por_cat["Alimentación"]["presupuesto_id"] == vencido.pk
    assert por_cat["Alimentación"]["limite_anterior"] == "300000.00"
    assert por_cat["Transporte"]["operacion"] == "CREAR"
    assert por_cat["Transporte"]["presupuesto_id"] is None
    assert por_cat["Tecnología"]["operacion"] == "ACTUALIZAR"
    assert por_cat["Tecnología"]["presupuesto_id"] == activo.pk
    assert plan["periodo"] == {"inicio": inicio.isoformat(), "fin": fin.isoformat()}
    assert plan["total"] == "525000.00"
    assert plan["omitidas"] == [] and plan["ahorro"] == []
    # Construir no escribe nada.
    assert Presupuesto.objects.filter(usuario=usuario).count() == 2

    creados = aplicar_plan_presupuestos(usuario, plan)
    assert len(creados) == 3
    activo.refresh_from_db()
    assert activo.limite == Decimal("200000") and activo.is_activo
    vencido.refresh_from_db()
    assert not vencido.is_activo
    nuevo_alim = Presupuesto.objects.get(usuario=usuario, categoria=cats["Alimentación"], is_activo=True)
    assert (nuevo_alim.fecha_inicio, nuevo_alim.fecha_fin, nuevo_alim.limite) == (inicio, fin, Decimal("245000"))
    transporte = Presupuesto.objects.get(usuario=usuario, categoria=cats["Transporte"])
    assert (transporte.fecha_inicio, transporte.fecha_fin) == (inicio, fin)


def test_plan_descripcion_conserva_texto_original(usuario, cats):
    plan = _plan(usuario, [_fila("Gafas", "Salud", 461000), _fila("transporte", "Transporte", 1000)])
    por_cat = {f["categoria_nombre"]: f for f in plan["filas"]}
    assert por_cat["Salud"]["descripcion"] == "Gafas"
    assert por_cat["Transporte"]["descripcion"] == ""
    aplicar_plan_presupuestos(usuario, plan)
    assert Presupuesto.objects.get(usuario=usuario, categoria=cats["Salud"]).descripcion == "Gafas"


def test_plan_suma_filas_misma_categoria(usuario, cats):
    plan = _plan(usuario, [_fila("Gafas", "Salud", 461000), _fila("Medicamentos", "Salud", 39000)])
    assert len(plan["filas"]) == 1
    fila = plan["filas"][0]
    assert fila["monto"] == "500000.00"
    assert fila["descripcion"] == "Gafas, Medicamentos"


def test_plan_omite_sin_categoria(usuario, cats):
    plan = _plan(usuario, [_fila("Apoyo familiar", "Familia", 200000), _fila("Bus", "Transporte", 80000)])
    assert [f["categoria_nombre"] for f in plan["filas"]] == ["Transporte"]
    assert plan["omitidas"] == [{"texto": "Apoyo familiar", "motivo": "Sin categoría de gasto que coincida"}]
    assert plan["total"] == "80000.00"


def test_plan_separa_filas_de_ahorro(usuario, cats):
    cat_ahorro = Categoria.objects.get_or_create(nombre="Otros ahorros", tipo="AHORRO")[0]
    AhorroMeta.objects.create(
        usuario=usuario, categoria=cat_ahorro, monto_meta=Decimal("1000000"), frecuencia="MENSUAL",
        fecha_meta=timezone.localdate() + timedelta(days=200), cantidad_cuotas=6, descripcion="Moto nueva",
    )
    plan = _plan(usuario, [
        _fila("Ahorro / emergencia", "Ahorro", 300000),
        _fila("Moto nueva", "Transporte", 425000),
        _fila("Otros ahorros", "Otros", 100000),
        _fila("Bus", "Transporte", 80000),
    ])
    assert [a["texto"] for a in plan["ahorro"]] == ["Ahorro / emergencia", "Moto nueva", "Otros ahorros"]
    assert plan["ahorro"][0]["monto"] == "300000.00"
    assert len(plan["filas"]) == 1 and plan["filas"][0]["monto"] == "80000.00"
    assert plan["total"] == "80000.00"
    assert plan["omitidas"] == []


def test_plan_rechaza_mes_pasado(usuario, cats):
    hoy = timezone.localdate()
    pasado = hoy.replace(day=1) - timedelta(days=1)
    with pytest.raises(ReglaPresupuestoError, match="Ese mes ya pasó"):
        construir_plan_presupuestos(usuario, [_fila("Bus", "Transporte", 1000)], pasado.month, pasado.year)


def test_plan_nota_gasto_mayor_al_limite(usuario, cats):
    hoy, inicio, fin = _mes_actual()
    activo = Presupuesto.objects.create(
        usuario=usuario, categoria=cats["Salud"], limite=Decimal("500000"),
        fecha_inicio=inicio, fecha_fin=fin, is_activo=True,
    )
    Movimiento.objects.create(usuario=usuario, categoria=cats["Salud"], tipo="EGRESO", monto=Decimal("120000"))
    plan = _plan(usuario, [_fila("Salud", "Salud", 100000)])
    fila = plan["filas"][0]
    assert fila["operacion"] == "ACTUALIZAR" and fila["presupuesto_id"] == activo.pk
    assert fila["gastado"] == "120000.00"
    assert fila["inicio"] == inicio.isoformat() and fila["fin"] == fin.isoformat()


def test_plan_omite_filas_que_fallan_la_regla(usuario, cats):
    # Un monto que al redondear queda en cero incumple la regla del limite.
    plan = _plan(usuario, [_fila("Bus", "Transporte", 0.001)])
    assert plan["filas"] == []
    assert plan["omitidas"] == [{"texto": "Bus", "motivo": "El límite debe ser mayor a 0."}]


def test_aplicar_plan_es_atomico(usuario, cats):
    plan = _plan(usuario, [_fila("Bus", "Transporte", 80000), _fila("Gafas", "Salud", 461000)])
    # Entre preparar y aplicar alguien crea a mano el presupuesto de Salud.
    _, inicio, fin = _mes_actual()
    Presupuesto.objects.create(
        usuario=usuario, categoria=cats["Salud"], limite=Decimal("1000"),
        fecha_inicio=inicio, fecha_fin=fin, is_activo=True,
    )
    with pytest.raises(ReglaPresupuestoError, match="Salud"):
        aplicar_plan_presupuestos(usuario, plan)
    assert not Presupuesto.objects.filter(usuario=usuario, categoria=cats["Transporte"]).exists()
    assert Presupuesto.objects.filter(usuario=usuario).count() == 1


def test_plan_gasto_parecido_a_ahorro_sigue_siendo_gasto(usuario, cats):
    educacion = Categoria.objects.get_or_create(nombre="Educación", tipo="EGRESO")[0]
    Categoria.objects.get_or_create(nombre="Educación futura", tipo="AHORRO")
    plan = _plan(usuario, [_fila("Educación", "Educación", 150000)])
    assert plan["ahorro"] == []
    assert plan["filas"][0]["categoria_id"] == educacion.pk


def test_plan_mes_futuro_no_toca_el_actual(usuario, cats):
    hoy = date(2026, 12, 10)
    diciembre = Presupuesto.objects.create(
        usuario=usuario, categoria=cats["Salud"], limite=Decimal("500000"),
        fecha_inicio=date(2026, 12, 1), fecha_fin=date(2026, 12, 31), is_activo=True,
    )
    plan = construir_plan_presupuestos(
        usuario, [_fila("Salud", "Salud", 100000), _fila("Bus", "Transporte", 80000)], 1, 2027, hoy=hoy,
    )
    assert [f["categoria_nombre"] for f in plan["filas"]] == ["Transporte"]
    assert plan["omitidas"] == [{
        "texto": "Salud",
        "motivo": "Ya tienes un presupuesto activo hasta el 31 dic; podrás renovarlo cuando termine.",
    }]
    aplicar_plan_presupuestos(usuario, plan, hoy=hoy)
    diciembre.refresh_from_db()
    assert diciembre.limite == Decimal("500000") and diciembre.is_activo
    assert Presupuesto.objects.filter(usuario=usuario, categoria=cats["Salud"]).count() == 1


def test_plan_actualiza_presupuesto_que_se_solapa(usuario, cats):
    hoy = date(2026, 12, 1)
    personalizado = Presupuesto.objects.create(
        usuario=usuario, categoria=cats["Salud"], limite=Decimal("500000"),
        fecha_inicio=date(2026, 11, 15), fecha_fin=date(2026, 12, 15), is_activo=True,
    )
    plan = construir_plan_presupuestos(usuario, [_fila("Salud", "Salud", 300000)], 12, 2026, hoy=hoy)
    fila = plan["filas"][0]
    assert fila["operacion"] == "ACTUALIZAR" and fila["presupuesto_id"] == personalizado.pk
    assert (fila["inicio"], fila["fin"]) == ("2026-11-15", "2026-12-15")
    aplicar_plan_presupuestos(usuario, plan, hoy=hoy)
    personalizado.refresh_from_db()
    assert personalizado.limite == Decimal("300000")


def test_plan_texto_con_ahorro_es_ahorro_aunque_la_categoria_sea_de_egreso(usuario, cats):
    Categoria.objects.get_or_create(nombre="Otros gastos", tipo="EGRESO")
    plan = _plan(usuario, [
        _fila("Ahorro / emergencia", "Otros gastos", 300000),
        _fila("Emergencias médicas", "Salud", 150000),
    ])
    assert [a["texto"] for a in plan["ahorro"]] == ["Ahorro / emergencia"]
    assert [f["categoria_nombre"] for f in plan["filas"]] == ["Salud"]
    assert plan["omitidas"] == []
    assert plan["total"] == "150000.00"


def test_plan_actualizar_sin_descripcion_conserva_la_existente(usuario, cats):
    _, inicio, fin = _mes_actual()
    activo = Presupuesto.objects.create(
        usuario=usuario, categoria=cats["Salud"], limite=Decimal("100000"), descripcion="Gafas",
        fecha_inicio=inicio, fecha_fin=fin, is_activo=True,
    )
    plan = _plan(usuario, [_fila("Salud", "Salud", 250000)])
    aplicar_plan_presupuestos(usuario, plan)
    activo.refresh_from_db()
    assert activo.limite == Decimal("250000") and activo.descripcion == "Gafas"
