import pytest

from categorias.busqueda import normalizar, resolver_por_nombre
from categorias.models import Categoria

pytestmark = pytest.mark.django_db


def _cats(*nombres):
    for n in nombres:
        Categoria.objects.get_or_create(nombre=n, tipo="EGRESO")
    return Categoria.objects.filter(nombre__in=nombres)


def test_normalizar_quita_tildes_y_espacios():
    assert normalizar("  Alimentación   Y  Café ") == "alimentacion y cafe"


def test_resolver_por_nombre_exacto():
    qs = _cats("Comida", "Comida rapida")
    assert resolver_por_nombre(qs, "comida").nombre == "Comida"


def test_resolver_por_nombre_ignora_tildes():
    qs = _cats("Alimentación", "Tecnología")
    assert resolver_por_nombre(qs, "alimentacion").nombre == "Alimentación"
    assert resolver_por_nombre(qs, "TECNOLOGIA").nombre == "Tecnología"


def test_resolver_por_nombre_parcial_unica():
    qs = _cats("Transporte publico", "Salud")
    assert resolver_por_nombre(qs, "transporte").nombre == "Transporte publico"


def test_resolver_por_nombre_ambigua_devuelve_none():
    qs = _cats("Comida rapida", "Comida casera")
    assert resolver_por_nombre(qs, "comida") is None


def test_resolver_por_nombre_vacio_o_sin_coincidencia():
    qs = _cats("Salud")
    assert resolver_por_nombre(qs, "") is None
    assert resolver_por_nombre(qs, "xyz") is None
