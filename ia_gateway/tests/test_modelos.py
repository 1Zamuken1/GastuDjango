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


@pytest.mark.parametrize("nombre", ["SECRET_KEY", "DATABASE_URL", "groq_api_key", "_API_KEY"])
def test_variable_api_key_rechaza_nombres_ajenos(db, nombre):
    from django.core.exceptions import ValidationError
    prov = Proveedor(nombre="X", slug="x", url_base="https://x.test/v1", variable_api_key=nombre)
    with pytest.raises(ValidationError) as exc:
        prov.full_clean()
    assert "variable_api_key" in exc.value.message_dict


def test_variable_api_key_acepta_nombre_valido(db):
    prov = Proveedor(nombre="X", slug="x", url_base="https://x.test/v1", variable_api_key="GROQ_API_KEY")
    prov.full_clean()


def test_qwen_de_groq_queda_en_la_cadena_antes_del_respaldo_libre():
    qwen = ModeloIA.objects.get(proveedor__slug="groq", identificador="qwen/qwen3.8-27b")
    assert qwen.activo and qwen.modo == "RAPIDO" and qwen.soporta_tools
    veinte = ModeloIA.objects.get(proveedor__slug="groq", identificador="openai/gpt-oss-20b")
    libre = ModeloIA.objects.get(identificador="openrouter/free")
    assert veinte.orden < qwen.orden < libre.orden
