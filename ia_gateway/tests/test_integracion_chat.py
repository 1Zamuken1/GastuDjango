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


def test_tarjeta_del_primer_intento_se_muestra_si_el_respaldo_responde_sin_tools(
    proveedores_prueba, cache_limpia, adaptador_falso
):
    usuario = Usuario.objects.create_user(email="r@example.com", password="pass1234", username="r")
    Categoria.objects.create(nombre="Comida", tipo="EGRESO")
    argumentos = json.dumps({"tipo": "EGRESO", "categoria": "Comida", "monto": 15000})
    pide = RespuestaLLM(
        texto="", tokens_entrada=1, tokens_salida=1,
        tool_calls=[{"id": "c1", "type": "function", "function": {"name": "crear_movimiento", "arguments": argumentos}}],
    )
    # Intento 1 prepara la accion y luego se queda sin cupo; el respaldo responde solo con texto.
    adaptador_falso([pide, LimiteTemporal(1), RespuestaLLM(texto="Quedó lista para confirmar.", tokens_entrada=1, tokens_salida=1)])

    cliente = Client()
    cliente.force_login(usuario)
    r = cliente.post("/api/agente/chat/", data=json.dumps({"mensaje": "registra un gasto de 15000 en comida"}),
                     content_type="application/json")

    data = r.json()
    assert r.status_code == 200 and data["ok"] is True
    confirmaciones = [b for b in data["bloques"] if b.get("tipo") == "confirmacion"]
    assert len(confirmaciones) == 1
    assert confirmaciones[0]["token"] == AccionPendiente.objects.get(usuario=usuario).token


def _llamada(ident, nombre, argumentos):
    return {"id": ident, "type": "function", "function": {"name": nombre, "arguments": json.dumps(argumentos)}}


def test_chat_de_punta_a_punta_plan_de_presupuestos_y_aporte(proveedores_prueba, cache_limpia, adaptador_falso):
    from datetime import timedelta
    from decimal import Decimal

    from django.utils import timezone

    from ahorros.models import AhorroMeta
    from ahorros.services import generar_cuotas
    from movimientos.models import Movimiento
    from presupuesto.models import Presupuesto

    usuario = Usuario.objects.create_user(email="e2e@example.com", password="pass1234", username="e2e")
    hoy = timezone.localdate()
    ingreso = Categoria.objects.get_or_create(nombre="Sueldo e2e", tipo="INGRESO")[0]
    Movimiento.objects.create(usuario=usuario, tipo="INGRESO", categoria=ingreso, monto=Decimal("5000000"),
                              fecha_registro=timezone.now())
    for nombre in ("Salud", "Alimentación", "Transporte"):
        Categoria.objects.get_or_create(nombre=nombre, tipo="EGRESO")
    cat_ahorro = Categoria.objects.get_or_create(nombre="Fondo de Emergencia", tipo="AHORRO")[0]
    meta = AhorroMeta.objects.create(
        usuario=usuario, categoria=cat_ahorro, monto_meta=Decimal("400000"), frecuencia="MENSUAL",
        fecha_meta=hoy + timedelta(days=200), cantidad_cuotas=4,
    )
    generar_cuotas(meta)

    filas = [
        {"texto": "Gafas", "categoria": "Salud", "monto": 461000},
        {"texto": "Alimentación", "categoria": "Alimentación", "monto": 900000},
        {"texto": "Transporte", "categoria": "Transporte", "monto": 80000},
        {"texto": "Ahorro / emergencia", "categoria": "Fondo de Emergencia", "monto": 100000},
    ]
    plan = _llamada("c1", "preparar_plan_presupuestos", {"filas": filas, "mes": hoy.month, "anio": hoy.year})
    aporte = _llamada("c2", "preparar_aporte", {"meta": "Fondo de Emergencia", "extraordinario": False})
    adaptador_falso([
        RespuestaLLM(texto="", tokens_entrada=1, tokens_salida=1, tool_calls=[plan]),
        RespuestaLLM(texto="", tokens_entrada=1, tokens_salida=1, tool_calls=[aporte]),
        RespuestaLLM(texto="Quedaron listas para confirmar.", tokens_entrada=1, tokens_salida=1),
    ])

    cliente = Client()
    cliente.force_login(usuario)
    r = cliente.post("/api/agente/chat/", data=json.dumps({"mensaje": "Gafas 461000, Alimentación 900000, ..."}),
                     content_type="application/json")

    data = r.json()
    assert r.status_code == 200 and data["ok"] is True
    tarjetas = [b for b in data["bloques"] if b.get("tipo") == "confirmacion"]
    assert len(tarjetas) == 2
    tarjeta_plan, tarjeta_aporte = tarjetas
    assert tarjeta_plan["detalle"]
    assert not Presupuesto.objects.filter(usuario=usuario).exists()

    for tarjeta in (tarjeta_plan, tarjeta_aporte):
        conf = cliente.post(f"/api/agente/acciones/{tarjeta['token']}/confirmar/")
        assert conf.status_code == 200, conf.content
    assert Presupuesto.objects.filter(usuario=usuario).count() == 3
    assert Presupuesto.objects.get(usuario=usuario, categoria__nombre="Salud").descripcion == "Gafas"
    assert tarjeta_aporte["resumen"] == "Aporte de $100.000 a Fondo de Emergencia (cuota 1 de 4)"
    meta.refresh_from_db()
    assert meta.total_acumulado == Decimal("100000")


def test_chat_plan_reintenta_cuando_faltan_categorias(proveedores_prueba, cache_limpia, adaptador_falso):
    from django.utils import timezone

    from presupuesto.models import Presupuesto

    usuario = Usuario.objects.create_user(email="ret@example.com", password="pass1234", username="ret")
    hoy = timezone.localdate()
    for nombre in ("Salud", "Transporte"):
        Categoria.objects.get_or_create(nombre=nombre, tipo="EGRESO")
    # Primera llamada: el modelo deja las categorias como las escribio el usuario y redacta el texto.
    sin_mapear = _llamada("c1", "preparar_plan_presupuestos", {"mes": hoy.month, "anio": hoy.year, "filas": [
        {"texto": "Presupuesto para Gafas", "categoria": "Gafas", "monto": 461000},
        {"texto": "Transporte", "categoria": "Transporte", "monto": 80000},
    ]})
    mapeado = _llamada("c2", "preparar_plan_presupuestos", {"mes": hoy.month, "anio": hoy.year, "filas": [
        {"texto": "Presupuesto para Gafas", "categoria": "Salud", "monto": 461000},
        {"texto": "Transporte", "categoria": "Transporte", "monto": 80000},
    ]})
    falso = adaptador_falso([
        RespuestaLLM(texto="", tokens_entrada=1, tokens_salida=1, tool_calls=[sin_mapear]),
        RespuestaLLM(texto="", tokens_entrada=1, tokens_salida=1, tool_calls=[mapeado]),
        RespuestaLLM(texto="Quedó lista para confirmar.", tokens_entrada=1, tokens_salida=1),
    ])

    cliente = Client()
    cliente.force_login(usuario)
    r = cliente.post("/api/agente/chat/", data=json.dumps({"mensaje": "Gafas 461000, Transporte 80000"}),
                     content_type="application/json")

    data = r.json()
    tarjetas = [b for b in data["bloques"] if b.get("tipo") == "confirmacion"]
    assert len(tarjetas) == 1
    assert AccionPendiente.objects.filter(usuario=usuario).count() == 1
    # El modelo recibio la lista de categorias para reintentar.
    resultado_primera = next(m for m in falso.llamadas[1]["mensajes"] if m.get("role") == "tool")
    assert "FALTA_CATEGORIA" in resultado_primera["content"] and "Salud" in resultado_primera["content"]
    assert [f["etiqueta"] for f in tarjetas[0]["detalle"]["filas"]] == ["Salud · Gafas", "Transporte"]
    conf = cliente.post(f"/api/agente/acciones/{tarjetas[0]['token']}/confirmar/")
    assert conf.status_code == 200, conf.content
    assert Presupuesto.objects.get(usuario=usuario, categoria__nombre="Salud").descripcion == "Gafas"


def test_reserva_de_acciones_incluye_las_tools_de_presupuestos_ahorros_y_programaciones():
    from agente_financiero.chat_ia import MSG_SISTEMA_RESERVA, tools_para

    nombres = {t["function"]["name"] for t in tools_para(True)}
    assert {"preparar_plan_presupuestos", "preparar_aporte", "preparar_meta_ahorro",
            "preparar_estado_programacion", "listar_programaciones"} <= nombres
    assert "presupuestos" in MSG_SISTEMA_RESERVA
