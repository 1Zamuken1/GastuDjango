import pytest

from ia_gateway.models import ConfiguracionIA, ModeloIA, Proveedor

pytestmark = pytest.mark.django_db


def test_datos_iniciales_crean_cuatro_proveedores():
    assert set(Proveedor.objects.values_list("slug", flat=True)) == {"groq", "gemini", "cerebras", "openrouter"}


def test_proveedor_lee_key_del_entorno(monkeypatch):
    p = Proveedor.objects.get(slug="groq")
    monkeypatch.setenv("GROQ_API_KEY", "k-prueba")
    assert p.api_key == "k-prueba" and p.tiene_key
    monkeypatch.delenv("GROQ_API_KEY")
    assert p.api_key == "" and not p.tiene_key


def test_hay_modelos_activos_en_ambos_modos():
    activos = ModeloIA.objects.filter(activo=True, retirado_en__isnull=True)
    assert activos.filter(modo="RAPIDO").exists()
    assert activos.filter(modo="RAZONAMIENTO").exists()


def test_configuracion_es_singleton():
    assert ConfiguracionIA.actual().pk == ConfiguracionIA.actual().pk == 1
