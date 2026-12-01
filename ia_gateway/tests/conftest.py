"""Fixtures del gateway de IA."""

import pytest
from django.core.cache import cache

from ia_gateway.models import ModeloIA, Proveedor


@pytest.fixture
def cache_limpia():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def proveedores_prueba(db, monkeypatch):
    """Deja solo dos proveedores activos con key y los modelos r1, r2 (RAPIDO) y z1 (RAZONAMIENTO)."""
    ModeloIA.objects.all().update(activo=False)
    Proveedor.objects.all().update(activo=False)
    monkeypatch.setenv("KEY_PRUEBA_A", "clave-a")
    monkeypatch.setenv("KEY_PRUEBA_B", "clave-b")
    prov_a = Proveedor.objects.create(
        nombre="Prueba A", slug="prueba-a", url_base="https://a.test/v1", variable_api_key="KEY_PRUEBA_A",
    )
    prov_b = Proveedor.objects.create(
        nombre="Prueba B", slug="prueba-b", url_base="https://b.test/v1", variable_api_key="KEY_PRUEBA_B",
    )

    def crear(proveedor, ident, modo, orden):
        return ModeloIA.objects.create(
            proveedor=proveedor, identificador=ident, nombre_visible=ident,
            palabra_clave=ident, modo=modo, orden=orden,
        )
    return {
        "a": prov_a,
        "b": prov_b,
        "r1": crear(prov_a, "r1", ModeloIA.Modo.RAPIDO, 1),
        "r2": crear(prov_b, "r2", ModeloIA.Modo.RAPIDO, 2),
        "z1": crear(prov_b, "z1", ModeloIA.Modo.RAZONAMIENTO, 1),
    }


class AdaptadorFalso:
    """Adaptador de prueba: devuelve o lanza las respuestas en orden y registra las llamadas."""

    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []

    def completar(self, *, modelo, max_tokens, **kwargs):
        registro = {"modelo": modelo, "max_tokens": max_tokens, **kwargs}
        if "mensajes" in registro:
            registro["mensajes"] = list(registro["mensajes"])
        self.llamadas.append(registro)
        item = self.respuestas.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def adaptador_falso(monkeypatch):
    def instalar(respuestas):
        falso = AdaptadorFalso(respuestas)
        monkeypatch.setattr("ia_gateway.servicios.obtener_adaptador", lambda tipo: falso)
        return falso
    return instalar
