"""Pruebas de la seccion IA del panel de administracion."""

import json

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from ia_gateway.models import ConfiguracionIA, ModeloIA, Proveedor, UsoIA

Usuario = get_user_model()


@pytest.fixture
def usuario_normal(db):
    return Usuario.objects.create_user(email="normal@example.com", password="pass1234", username="normal")


@pytest.fixture
def client_admin(client, db):
    staff = Usuario.objects.create_user(
        email="staff@example.com", password="pass1234", username="staff", is_staff=True,
    )
    client.force_login(staff)
    return client


@pytest.fixture
def groq(db):
    return Proveedor.objects.get(slug="groq")


def test_panel_ia_solo_staff(client, usuario_normal):
    client.force_login(usuario_normal)
    resp = client.get(reverse("panel_admin:ia"))
    assert resp.status_code == 302
    assert resp.url == reverse("dashboard:home")


def test_panel_ia_lista_proveedores_y_modelos(client_admin, groq, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "valor-x")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    modelo = ModeloIA.objects.filter(proveedor=groq, modo="RAPIDO").first()
    UsoIA.objects.create(
        usuario=Usuario.objects.get(email="staff@example.com"), tarea="chat", modo_pedido="RAPIDO",
        modelo=modelo, proveedor=groq, resultado=UsoIA.Resultado.OK,
    )
    UsoIA.objects.create(tarea="chat", modo_pedido="RAPIDO", resultado=UsoIA.Resultado.ERROR)
    resp = client_admin.get(reverse("panel_admin:ia"))
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Groq" in html and "GROQ_API_KEY" in html
    assert "openai/gpt-oss-20b" in html
    assert "sin key" in html  # Gemini sin variable
    assert "staff@example.com" in html  # top de usuarios
    assert resp.context["pct_fallos"] == 50.0


def test_panel_marca_retirado_y_enfriado(client_admin, groq, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "valor-x")
    modelo = ModeloIA.objects.filter(proveedor=groq).first()
    modelo.retirado_en = timezone.now()
    modelo.save()
    cache.set(f"ia:enfriado:proveedor:{groq.id}", True, 60)
    html = client_admin.get(reverse("panel_admin:ia")).content.decode()
    assert "retirado" in html
    assert "enfriado" in html


def test_panel_no_muestra_valores_de_key(client_admin, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "secreto-123")
    resp = client_admin.get(reverse("panel_admin:ia"))
    assert "secreto-123" not in resp.content.decode()


def test_toggle_proveedor(client_admin, groq):
    resp = client_admin.post(reverse("panel_admin:ia_toggle_proveedor", args=[groq.id]))
    assert resp.status_code == 200
    groq.refresh_from_db()
    assert groq.activo is False
    assert resp.json()["activo"] is False


def test_editar_modelo_guarda_campos(client_admin, groq):
    modelo = ModeloIA.objects.filter(proveedor=groq, modo="RAPIDO").first()
    resp = client_admin.post(
        reverse("panel_admin:ia_editar_modelo", args=[modelo.id]),
        {"nombre_visible": "Nuevo", "palabra_clave": "veloz", "max_tokens_salida": "1234",
         "opciones_extra": '{"reasoning_effort": "low"}', "activo": "on"},
    )
    assert resp.status_code == 200 and resp.json()["ok"] is True
    modelo.refresh_from_db()
    assert modelo.nombre_visible == "Nuevo"
    assert modelo.palabra_clave == "veloz"
    assert modelo.max_tokens_salida == 1234
    assert modelo.opciones_extra == {"reasoning_effort": "low"}
    assert modelo.activo is True


def test_editar_modelo_valida_opciones_json(client_admin, groq):
    modelo = ModeloIA.objects.filter(proveedor=groq).first()
    base = {"nombre_visible": "X", "palabra_clave": "y", "max_tokens_salida": "100", "activo": "on"}
    for malo in ("[1]", "no es json", "5"):
        resp = client_admin.post(
            reverse("panel_admin:ia_editar_modelo", args=[modelo.id]), {**base, "opciones_extra": malo},
        )
        assert resp.status_code == 400
        assert "opciones_extra" in resp.json()["errors"]
        assert resp.json()["ok"] is False


@pytest.mark.parametrize("valor", ["0", "32001", "abc", ""])
def test_editar_modelo_valida_max_tokens(client_admin, groq, valor):
    modelo = ModeloIA.objects.filter(proveedor=groq).first()
    resp = client_admin.post(
        reverse("panel_admin:ia_editar_modelo", args=[modelo.id]),
        {"nombre_visible": "X", "palabra_clave": "y", "max_tokens_salida": valor, "opciones_extra": "{}"},
    )
    assert resp.status_code == 400
    assert "max_tokens_salida" in resp.json()["errors"]


def test_reactivar_modelo_retirado_limpia_fecha(client_admin, groq):
    modelo = ModeloIA.objects.filter(proveedor=groq).first()
    modelo.retirado_en = timezone.now()
    modelo.activo = False
    modelo.save()
    resp = client_admin.post(
        reverse("panel_admin:ia_editar_modelo", args=[modelo.id]),
        {"nombre_visible": "X", "palabra_clave": "y", "max_tokens_salida": "100",
         "opciones_extra": "{}", "activo": "on"},
    )
    assert resp.status_code == 200
    modelo.refresh_from_db()
    assert modelo.activo is True
    assert modelo.retirado_en is None


def test_crear_modelo(client_admin, groq):
    resp = client_admin.post(
        reverse("panel_admin:ia_crear_modelo"),
        {"proveedor": groq.id, "identificador": "modelo-nuevo", "modo": "RAZONAMIENTO",
         "nombre_visible": "Nuevo", "palabra_clave": "nuevo", "max_tokens_salida": "4000",
         "opciones_extra": "{}"},
    )
    assert resp.status_code == 200
    modelo = ModeloIA.objects.get(identificador="modelo-nuevo")
    assert modelo.proveedor == groq and modelo.modo == "RAZONAMIENTO"
    assert modelo.orden > ModeloIA.objects.filter(modo="RAZONAMIENTO").exclude(pk=modelo.pk).first().orden


def test_crear_modelo_valida(client_admin, groq):
    existente = ModeloIA.objects.filter(proveedor=groq).first()
    resp = client_admin.post(
        reverse("panel_admin:ia_crear_modelo"),
        {"proveedor": groq.id, "identificador": existente.identificador, "modo": "OTRO",
         "nombre_visible": "", "palabra_clave": "n", "max_tokens_salida": "4000", "opciones_extra": "{}"},
    )
    assert resp.status_code == 400
    errores = resp.json()["errors"]
    assert {"identificador", "modo", "nombre_visible"} <= set(errores)


def test_ordenar_modelos_reasigna_orden(client_admin):
    ids = list(ModeloIA.objects.filter(modo="RAPIDO").order_by("orden").values_list("id", flat=True))
    invertidos = list(reversed(ids))
    resp = client_admin.post(
        reverse("panel_admin:ia_ordenar_modelos"),
        data=json.dumps({"modo": "RAPIDO", "ids": invertidos}),
        content_type="application/json",
    )
    assert resp.status_code == 200
    ordenados = list(ModeloIA.objects.filter(modo="RAPIDO").order_by("orden").values_list("id", flat=True))
    assert ordenados == invertidos
    assert [ModeloIA.objects.get(pk=i).orden for i in invertidos] == [10 * (n + 1) for n in range(len(ids))]


def test_ordenar_modelos_rechaza_ids_de_otro_modo(client_admin):
    otro = ModeloIA.objects.filter(modo="RAZONAMIENTO").first()
    resp = client_admin.post(
        reverse("panel_admin:ia_ordenar_modelos"),
        data=json.dumps({"modo": "RAPIDO", "ids": [otro.id]}),
        content_type="application/json",
    )
    assert resp.status_code == 400


def test_guardar_cupos_vacio_usa_settings(client_admin):
    ConfiguracionIA.objects.update_or_create(pk=1, defaults={"cupo_chat": 7})
    resp = client_admin.post(
        reverse("panel_admin:ia_guardar_cupos"),
        {"cupo_chat": "", "cupo_razonamiento": "5", "cupo_informes": "0", "reserva_acciones": ""},
    )
    assert resp.status_code == 200
    cfg = ConfiguracionIA.actual()
    assert cfg.cupo_chat is None
    assert cfg.cupo_razonamiento == 5
    assert cfg.cupo_informes == 0
    assert cfg.reserva_acciones is None


def test_guardar_cupos_rechaza_negativos(client_admin):
    resp = client_admin.post(
        reverse("panel_admin:ia_guardar_cupos"),
        {"cupo_chat": "-1", "cupo_razonamiento": "x", "cupo_informes": "", "reserva_acciones": ""},
    )
    assert resp.status_code == 400
    assert {"cupo_chat", "cupo_razonamiento"} <= set(resp.json()["errors"])


def test_probar_proveedor_devuelve_resultado(client_admin, groq, monkeypatch):
    llamados = []

    def falso(proveedor):
        llamados.append(proveedor.id)
        return True, "Respondió gpt"

    monkeypatch.setattr("panel_admin.views_ia.probar_proveedor", falso)
    resp = client_admin.post(reverse("panel_admin:ia_probar_proveedor", args=[groq.id]))
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "detalle": "Respondió gpt"}
    assert llamados == [groq.id]


def test_vistas_post_rechazan_get(client_admin, groq):
    assert client_admin.get(reverse("panel_admin:ia_toggle_proveedor", args=[groq.id])).status_code == 405
