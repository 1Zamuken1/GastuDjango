"""Pruebas de probar_proveedor y de los ayudantes de enfriamiento."""

import pytest
from django.core.cache import cache

from ia_gateway import enrutador, servicios
from ia_gateway.adaptadores.base import CredencialInvalida, RespuestaLLM
from ia_gateway.models import ModeloIA, Proveedor


class _Adaptador:
    def __init__(self, respuesta=None, error=None):
        self.respuesta, self.error, self.kwargs = respuesta, error, None

    def completar(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.respuesta


@pytest.fixture
def groq(db, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "secreto-xyz")
    return Proveedor.objects.get(slug="groq")


def test_probar_ok(groq, monkeypatch):
    adaptador = _Adaptador(respuesta=RespuestaLLM(texto="ok"))
    monkeypatch.setattr(servicios, "obtener_adaptador", lambda tipo: adaptador)
    ok, detalle = servicios.probar_proveedor(groq)
    primero = groq.modelos.filter(activo=True, retirado_en__isnull=True).order_by("orden", "id").first()
    assert ok is True
    assert detalle == f"Respondió {primero.identificador}"
    assert adaptador.kwargs["modelo"] == primero.identificador
    assert adaptador.kwargs["max_tokens"] == 20
    assert adaptador.kwargs["timeout"] == 15


def test_probar_error_no_expone_key(groq, monkeypatch):
    adaptador = _Adaptador(error=CredencialInvalida("secreto-xyz rechazada"))
    monkeypatch.setattr(servicios, "obtener_adaptador", lambda tipo: adaptador)
    ok, detalle = servicios.probar_proveedor(groq)
    assert ok is False
    assert detalle == "CredencialInvalida"
    assert "secreto-xyz" not in detalle


def test_probar_sin_modelos_activos(groq):
    ModeloIA.objects.filter(proveedor=groq).update(activo=False)
    assert servicios.probar_proveedor(groq) == (False, "Sin modelos activos")


def test_probar_sin_key(db, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    proveedor = Proveedor.objects.get(slug="groq")
    assert servicios.probar_proveedor(proveedor) == (False, "Sin key configurada")


def test_ayudantes_de_enfriamiento(db):
    cache.clear()
    assert enrutador.proveedor_enfriado(5) is False
    assert enrutador.modelo_enfriado(5) is False
    cache.set("ia:enfriado:proveedor:5", True, 60)
    cache.set("ia:enfriado:modelo:5", True, 60)
    assert enrutador.proveedor_enfriado(5) is True
    assert enrutador.modelo_enfriado(5) is True
