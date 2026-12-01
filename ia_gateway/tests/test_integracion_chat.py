"""Integracion del chat con el gateway real: tarjetas conservadas si toda la cadena falla."""

import json

import pytest
from django.test import Client

from agente_financiero.models import AccionPendiente
from categorias.models import Categoria
from ia_gateway.adaptadores.base import LimiteTemporal, ProveedorCaido, RespuestaLLM
from usuarios.models import Usuario

pytestmark = pytest.mark.django_db


def test_tarjeta_del_primer_intento_se_muestra_si_la_cadena_falla(proveedores_prueba, cache_limpia, adaptador_falso):
    usuario = Usuario.objects.create_user(email="t@example.com", password="pass1234", username="t")
    Categoria.objects.create(nombre="Comida", tipo="EGRESO")
    argumentos = json.dumps({"tipo": "EGRESO", "categoria": "Comida", "monto": 15000})
    pide = RespuestaLLM(
        texto="", tokens_entrada=1, tokens_salida=1,
        tool_calls=[{"id": "c1", "type": "function", "function": {"name": "crear_movimiento", "arguments": argumentos}}],
    )
    # Intento 1: prepara la accion y el siguiente llamado agota el tiempo; intento 2: proveedor caido.
    adaptador_falso([pide, LimiteTemporal(1), ProveedorCaido("caido")])

    cliente = Client()
    cliente.force_login(usuario)
    r = cliente.post("/api/agente/chat/", data=json.dumps({"mensaje": "registra un gasto de 15000 en comida"}),
                     content_type="application/json")

    data = r.json()
    assert r.status_code == 200 and data["ok"] is True
    confirmaciones = [b for b in data["bloques"] if b.get("tipo") == "confirmacion"]
    assert len(confirmaciones) == 1
    assert AccionPendiente.objects.filter(usuario=usuario).count() == 1
    assert confirmaciones[0]["token"] == AccionPendiente.objects.get(usuario=usuario).token
