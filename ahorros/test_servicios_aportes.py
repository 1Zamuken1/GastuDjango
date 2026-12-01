"""Pruebas de los servicios de aportes y creacion de metas de ahorro."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from ahorros.models import AhorroMeta, AporteAhorro
from ahorros.services import (
    AporteError,
    MetaError,
    crear_meta,
    generar_cuotas,
    hoy_local,
    proxima_cuota_habilitada,
    registrar_aporte,
    validar_aporte,
)
from categorias.models import Categoria
from movimientos.models import Movimiento
from usuarios.models import Usuario


@pytest.fixture
def usuario():
    return Usuario.objects.create_user(email="svc@example.com", password="pass1234", username="svcuser")


@pytest.fixture
def cat_ahorro():
    return Categoria.objects.create(nombre="Meta servicio", tipo="AHORRO", activo=True)


@pytest.fixture
def con_saldo(usuario):
    cat = Categoria.objects.create(nombre="Sueldo servicio", tipo="INGRESO")
    return Movimiento.objects.create(
        usuario=usuario, tipo="INGRESO", categoria=cat, monto=Decimal("5000000"),
        fecha_registro=timezone.now() - timedelta(days=90),
    )


def _meta(usuario, cat, monto="400000", cuotas=4, **extra):
    meta = AhorroMeta.objects.create(
        usuario=usuario, categoria=cat, monto_meta=Decimal(monto), frecuencia="MENSUAL",
        fecha_meta=hoy_local() + timedelta(days=200), cantidad_cuotas=cuotas, **extra,
    )
    generar_cuotas(meta)
    return meta


@pytest.fixture
def meta_con_cuotas(usuario, cat_ahorro, con_saldo):
    return _meta(usuario, cat_ahorro)


@pytest.fixture
def meta_abandonada(usuario, cat_ahorro, con_saldo):
    return _meta(usuario, cat_ahorro, estado=AhorroMeta.Estado.ABANDONADO.value)


@pytest.fixture
def meta_casi_completa(usuario, cat_ahorro, con_saldo):
    return _meta(usuario, cat_ahorro, total_acumulado=Decimal("350000"))


@pytest.mark.django_db
def test_registrar_aporte_normal_usa_cuota_habilitada(meta_con_cuotas):
    esperada = proxima_cuota_habilitada(meta_con_cuotas)
    cuota, completada = registrar_aporte(meta_con_cuotas, Decimal("100000"), False)
    assert cuota.id == esperada.id
    assert completada is False
    cuota.refresh_from_db()
    assert cuota.estado_ap == AporteAhorro.EstadoAp.APORTADO.value
    assert cuota.aporte == Decimal("100000")
    meta_con_cuotas.refresh_from_db()
    assert meta_con_cuotas.total_acumulado == Decimal("100000")
    assert meta_con_cuotas.estado == AhorroMeta.Estado.ACTIVO.value


@pytest.mark.django_db
def test_registrar_aporte_monto_distinto_recalcula(meta_con_cuotas):
    registrar_aporte(meta_con_cuotas, Decimal("40000"), False)
    pendientes = AporteAhorro.objects.filter(
        ahorro=meta_con_cuotas, estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value,
    )
    assert pendientes.count() == 3
    assert sum(p.aporte_asignado for p in pendientes) == Decimal("360000")
    assert all(p.aporte_asignado == Decimal("120000.00") for p in pendientes)


@pytest.mark.django_db
def test_registrar_aporte_extraordinario(meta_con_cuotas):
    cuota, completada = registrar_aporte(meta_con_cuotas, Decimal("50000"), True)
    assert cuota.es_extraordinario is True
    assert cuota.estado_ap == AporteAhorro.EstadoAp.APORTADO.value
    assert completada is False
    pendientes = AporteAhorro.objects.filter(
        ahorro=meta_con_cuotas, estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value,
    )
    assert sum(p.aporte_asignado for p in pendientes) == Decimal("350000")


@pytest.mark.django_db
def test_aporte_supera_lo_que_falta(meta_con_cuotas):
    with pytest.raises(AporteError) as exc:
        registrar_aporte(meta_con_cuotas, Decimal("500000"), False)
    assert str(exc.value) == "El aporte supera lo que falta para la meta. Solo necesitas $400.000."


@pytest.mark.django_db
def test_aporte_sin_saldo(meta_con_cuotas, monkeypatch):
    monkeypatch.setattr("dashboard.services.obtener_disponible", lambda *a, **k: Decimal("0"))
    with pytest.raises(AporteError) as exc:
        registrar_aporte(meta_con_cuotas, Decimal("100000"), False)
    assert str(exc.value) == "No tienes saldo suficiente para este aporte. Disponible: $0."


@pytest.mark.django_db
def test_aporte_reactiva_meta_abandonada(meta_abandonada):
    registrar_aporte(meta_abandonada, Decimal("100000"), False)
    meta_abandonada.refresh_from_db()
    assert meta_abandonada.estado == AhorroMeta.Estado.ACTIVO.value


@pytest.mark.django_db
def test_aporte_completa_meta_y_borra_pendientes(meta_casi_completa):
    cuota, completada = registrar_aporte(meta_casi_completa, Decimal("50000"), False)
    assert completada is True
    meta_casi_completa.refresh_from_db()
    assert meta_casi_completa.estado == AhorroMeta.Estado.COMPLETADO.value
    assert meta_casi_completa.total_acumulado == Decimal("400000")
    assert not AporteAhorro.objects.filter(
        ahorro=meta_casi_completa, estado_ap=AporteAhorro.EstadoAp.PENDIENTE.value,
    ).exists()
    assert meta_casi_completa.cantidad_cuotas == 1


@pytest.mark.django_db
def test_validar_aporte_no_escribe(meta_con_cuotas):
    objetivo = validar_aporte(meta_con_cuotas, Decimal("100000"), False)
    assert objetivo.id == proxima_cuota_habilitada(meta_con_cuotas).id
    assert validar_aporte(meta_con_cuotas, Decimal("100000"), True) is None
    assert not AporteAhorro.objects.filter(
        ahorro=meta_con_cuotas, estado_ap=AporteAhorro.EstadoAp.APORTADO.value,
    ).exists()
    meta_con_cuotas.refresh_from_db()
    assert meta_con_cuotas.total_acumulado == Decimal("0")
    with pytest.raises(AporteError, match="mayor que cero"):
        validar_aporte(meta_con_cuotas, Decimal("0"), False)


@pytest.mark.django_db
def test_crear_meta_con_fecha_calcula_cuotas(usuario, cat_ahorro):
    meta = crear_meta(usuario, {
        "categoria": cat_ahorro.id, "monto_meta": "300000", "frecuencia": "MENSUAL",
        "fecha_meta": (hoy_local() + timedelta(days=100)).isoformat(), "cantidad_cuotas": "",
    })
    assert meta.cantidad_cuotas >= 3
    assert meta.estado == AhorroMeta.Estado.SIN_INICIAR.value
    assert meta.total_acumulado == Decimal("0")
    assert AporteAhorro.objects.filter(ahorro=meta).count() == meta.cantidad_cuotas


@pytest.mark.django_db
def test_crear_meta_con_cuotas_calcula_fecha(usuario, cat_ahorro):
    meta = crear_meta(usuario, {
        "categoria": cat_ahorro.id, "monto_meta": "300000", "frecuencia": "MENSUAL",
        "fecha_meta": "", "cantidad_cuotas": "3",
    })
    assert meta.cantidad_cuotas == 3
    assert meta.fecha_meta is not None
    assert AporteAhorro.objects.filter(ahorro=meta).count() == 3


@pytest.mark.django_db
def test_crear_meta_invalida_lanza_meta_error(usuario, cat_ahorro):
    with pytest.raises(MetaError) as exc:
        crear_meta(usuario, {
            "categoria": cat_ahorro.id, "monto_meta": "0", "frecuencia": "MENSUAL",
            "fecha_meta": "", "cantidad_cuotas": "3",
        })
    assert str(exc.value) == "El monto meta debe ser mayor a 0."
    assert exc.value.errores["monto_meta"] == ["El monto meta debe ser mayor a 0."]
    assert not AhorroMeta.objects.filter(usuario=usuario).exists()
