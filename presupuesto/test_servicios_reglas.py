"""Pruebas de las reglas de presupuestos en servicios y del campo descripcion."""
from datetime import date
from decimal import Decimal

import pytest
from django.test import Client

from categorias.models import Categoria
from presupuesto.models import Presupuesto
from presupuesto.services import (
    ReglaPresupuestoError,
    renovar_presupuesto_a_periodo,
    validar_presupuesto,
)
from usuarios.models import Usuario

pytestmark = pytest.mark.django_db

HOY = date(2026, 12, 1)


@pytest.fixture
def usuario():
    return Usuario.objects.create_user(email="reglas@example.com", password="pass1234", username="reglas")


@pytest.fixture
def cat_egreso():
    return Categoria.objects.create(nombre="Salud reglas", tipo="EGRESO")


@pytest.fixture
def cat_ingreso():
    return Categoria.objects.create(nombre="Sueldo reglas", tipo="INGRESO")


@pytest.fixture
def client_usuario(usuario):
    c = Client()
    c.force_login(usuario)
    return c


@pytest.fixture
def presupuesto_activo(usuario, cat_egreso):
    return Presupuesto.objects.create(
        limite=Decimal("100000"), fecha_inicio=date(2026, 12, 1), fecha_fin=date(2026, 12, 31),
        is_activo=True, categoria=cat_egreso, usuario=usuario,
    )


@pytest.fixture
def presupuesto_vencido_octubre(usuario, cat_egreso):
    return Presupuesto.objects.create(
        limite=Decimal("150000"), fecha_inicio=date(2026, 10, 1), fecha_fin=date(2026, 10, 31),
        is_activo=False, categoria=cat_egreso, usuario=usuario,
    )


def _validar(usuario, categoria, **kw):
    datos = dict(limite=Decimal("50000"), fecha_inicio=date(2026, 12, 1), fecha_fin=date(2026, 12, 31), hoy=HOY)
    datos.update(kw)
    return validar_presupuesto(
        usuario, categoria, datos.pop("limite"), datos.pop("fecha_inicio"), datos.pop("fecha_fin"), **datos
    )


def test_validar_rechaza_limite_cero(usuario, cat_egreso):
    with pytest.raises(ReglaPresupuestoError, match="El límite debe ser mayor a 0."):
        _validar(usuario, cat_egreso, limite=Decimal("0"))


def test_validar_rechaza_categoria_no_egreso(usuario, cat_ingreso):
    with pytest.raises(ReglaPresupuestoError, match="solo aplican a categorías de egreso"):
        _validar(usuario, cat_ingreso)


def test_validar_rechaza_fecha_pasada_salvo_original(usuario, cat_egreso):
    with pytest.raises(ReglaPresupuestoError, match="no puede ser anterior a hoy"):
        _validar(usuario, cat_egreso, fecha_inicio=date(2026, 10, 1), fecha_fin=date(2026, 10, 31), is_activo=False)
    _validar(usuario, cat_egreso, fecha_inicio=date(2026, 10, 1), fecha_fin=date(2026, 10, 31),
             is_activo=False, fecha_fin_original=date(2026, 10, 31))


def test_validar_rechaza_segundo_activo(usuario, cat_egreso, presupuesto_activo):
    with pytest.raises(ReglaPresupuestoError, match="Ya existe un presupuesto activo"):
        _validar(usuario, cat_egreso)


def test_validar_permite_excluir_el_mismo(usuario, presupuesto_activo):
    _validar(usuario, presupuesto_activo.categoria, excluir_id=presupuesto_activo.pk)


def test_validar_inactivo_omite_unico_activo(usuario, cat_egreso, presupuesto_activo):
    _validar(usuario, cat_egreso, is_activo=False)


def test_validar_activo_terminado_pide_renovar(usuario, cat_egreso):
    with pytest.raises(ReglaPresupuestoError, match="Usa Renovar"):
        _validar(usuario, cat_egreso, fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 11, 30),
                 fecha_fin_original=date(2026, 11, 30))


def test_validar_fin_antes_de_inicio(usuario, cat_egreso):
    with pytest.raises(ReglaPresupuestoError, match="posterior a la fecha de inicio"):
        _validar(usuario, cat_egreso, fecha_inicio=date(2026, 12, 20), fecha_fin=date(2026, 12, 10))


def test_renovar_a_periodo_crea_mes_exacto(usuario, presupuesto_vencido_octubre):
    nuevo = renovar_presupuesto_a_periodo(
        presupuesto_vencido_octubre, date(2026, 12, 1), date(2026, 12, 31), Decimal("200000"), "Gafas"
    )
    presupuesto_vencido_octubre.refresh_from_db()
    assert presupuesto_vencido_octubre.is_activo is False
    assert nuevo.is_activo is True
    assert (nuevo.fecha_inicio, nuevo.fecha_fin) == (date(2026, 12, 1), date(2026, 12, 31))
    assert nuevo.limite == Decimal("200000")
    assert nuevo.descripcion == "Gafas"
    assert nuevo.categoria_id == presupuesto_vencido_octubre.categoria_id
    assert nuevo.usuario_id == usuario.pk


def test_renovar_a_periodo_desactiva_el_original_activo(usuario, cat_egreso):
    original = Presupuesto.objects.create(
        limite=Decimal("1000"), fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 11, 30),
        is_activo=True, categoria=cat_egreso, usuario=usuario,
    )
    nuevo = renovar_presupuesto_a_periodo(original, date(2026, 12, 1), date(2026, 12, 31), Decimal("2000"))
    original.refresh_from_db()
    assert original.is_activo is False
    assert nuevo.is_activo is True


def test_renovar_a_periodo_falla_si_hay_otro_activo(usuario, cat_egreso, presupuesto_vencido_octubre,
                                                    presupuesto_activo):
    with pytest.raises(ReglaPresupuestoError, match="Ya existe un presupuesto activo"):
        renovar_presupuesto_a_periodo(
            presupuesto_vencido_octubre, date(2026, 12, 1), date(2026, 12, 31), Decimal("200000")
        )
    assert Presupuesto.objects.filter(usuario=usuario).count() == 2


def test_api_acepta_y_devuelve_descripcion(client_usuario, cat_egreso):
    r = client_usuario.post("/api/presupuestos/", {
        "categoria": cat_egreso.pk, "limite": "80000", "fecha_inicio": "2099-01-01",
        "fecha_fin": "2099-01-31", "is_activo": True, "descripcion": "Gafas",
    }, content_type="application/json")
    assert r.status_code == 201, r.json()
    assert r.json()["descripcion"] == "Gafas"
