"""Pruebas de conversar_con_tools(): bucle de tools, reinicio por candidato y paso a informe."""

import json

import pytest

from ia_gateway.adaptadores.base import LimiteTemporal, RespuestaLLM
from ia_gateway.models import UsoIA
from ia_gateway.servicios import conversar_con_tools

pytestmark = pytest.mark.django_db
MSG = [{"role": "user", "content": "hola"}]
TOOLS = [{"type": "function", "function": {"name": "listar_categorias", "parameters": {"type": "object"}}}]


def ok(texto="listo"):
    return RespuestaLLM(texto=texto, tokens_entrada=3, tokens_salida=2)


def pide(nombre="listar_categorias", argumentos="{}", id_="c1"):
    return RespuestaLLM(
        texto="", tokens_entrada=3, tokens_salida=2,
        tool_calls=[{"id": id_, "type": "function", "function": {"name": nombre, "arguments": argumentos}}],
    )


def conversar(**extra):
    llamadas = []

    def ejecutar(nombre, argumentos):
        llamadas.append((nombre, argumentos))
        return json.dumps({"ok": True})

    params = {"tarea": "chat", "mensajes": MSG, "tools": TOOLS, "ejecutar_herramienta_fn": ejecutar,
              "usuario": None, "modo": "RAPIDO"}
    params.update(extra)
    return conversar_con_tools(**params), llamadas


def test_ejecuta_tool_y_devuelve_texto_final(proveedores_prueba, cache_limpia, adaptador_falso):
    falso = adaptador_falso([pide(), ok("listo")])
    r, llamadas = conversar()
    assert r.texto == "listo" and r.modelo.identificador == "r1"
    assert llamadas == [("listar_categorias", {})]
    assert r.uso.resultado == UsoIA.Resultado.OK and r.uso.tokens_salida == 4
    mensajes_2da = falso.llamadas[1]["mensajes"]
    assert mensajes_2da[-1]["role"] == "tool" and mensajes_2da[-1]["tool_call_id"] == "c1"
    assert mensajes_2da[-2]["tool_calls"][0]["function"]["name"] == "listar_categorias"


def test_ultima_vuelta_va_sin_tools(proveedores_prueba, cache_limpia, adaptador_falso):
    falso = adaptador_falso([pide(), ok("cierre")])
    r, _ = conversar(max_vueltas=2)
    assert r.texto == "cierre"
    assert falso.llamadas[0]["tools"] == TOOLS and falso.llamadas[1]["tools"] is None


def test_al_fallar_reinicia_desde_mensajes_originales(proveedores_prueba, cache_limpia, adaptador_falso):
    falso = adaptador_falso([pide(), LimiteTemporal(1), ok("listo")])
    inicios = []
    r, llamadas = conversar(al_iniciar_intento=lambda: inicios.append(1))
    assert r.modelo.identificador == "r2" and r.texto == "listo"
    assert len(inicios) == 2
    assert falso.llamadas[2]["modelo"] == "r2" and falso.llamadas[2]["mensajes"] == MSG
    assert [i["resultado"] for i in r.uso.intentos] == ["LimiteTemporal"]


def test_argumentos_invalidos_no_rompen(proveedores_prueba, cache_limpia, adaptador_falso):
    falso = adaptador_falso([pide(argumentos="{no json"), ok("seguimos")])
    r, llamadas = conversar()
    assert llamadas == [] and r.texto == "seguimos"
    resultado = json.loads(falso.llamadas[1]["mensajes"][-1]["content"])
    assert "error" in resultado


def test_argumentos_enormes_o_no_objeto_se_rechazan(proveedores_prueba, cache_limpia, adaptador_falso):
    adaptador_falso([pide(argumentos='{"a": "' + "x" * 5000 + '"}'), pide(argumentos="[1]", id_="c2"), ok()])
    r, llamadas = conversar()
    assert llamadas == []


def test_tope_de_tool_calls_por_vuelta(proveedores_prueba, cache_limpia, adaptador_falso):
    muchas = RespuestaLLM(texto="", tool_calls=[
        {"id": f"c{i}", "function": {"name": "listar_categorias", "arguments": "{}"}} for i in range(7)
    ])
    falso = adaptador_falso([muchas, ok()])
    _, llamadas = conversar()
    assert len(llamadas) == 5
    ultimos = falso.llamadas[1]["mensajes"][-2:]
    assert all("Demasiadas" in json.loads(m["content"])["error"] for m in ultimos)


def test_pasa_a_informe_sube_tokens_sin_cambiar_modelo(proveedores_prueba, cache_limpia, adaptador_falso):
    falso = adaptador_falso([pide("generar_reporte_descarga"), ok("informe")])
    modelo = proveedores_prueba["r1"]
    modelo.max_tokens_salida = 8000
    modelo.save()
    r, _ = conversar(tools_de_informe=frozenset({"generar_reporte_descarga"}), al_pasar_a_informe=lambda: True)
    assert falso.llamadas[0]["max_tokens"] == 1200
    assert falso.llamadas[1]["max_tokens"] == min(4000, 8000)
    assert falso.llamadas[1]["modelo"] == "r1" and r.modelo.identificador == "r1"


def test_sin_cupo_de_informe_mantiene_tokens(proveedores_prueba, cache_limpia, adaptador_falso):
    falso = adaptador_falso([pide("generar_reporte_descarga"), ok("sin informe")])
    conversar(tools_de_informe=frozenset({"generar_reporte_descarga"}), al_pasar_a_informe=lambda: False)
    assert falso.llamadas[1]["max_tokens"] == 1200


def test_sin_callback_de_informe_nunca_cambia(proveedores_prueba, cache_limpia, adaptador_falso):
    falso = adaptador_falso([pide("generar_reporte_descarga"), ok()])
    conversar(tools_de_informe=frozenset({"generar_reporte_descarga"}))
    assert falso.llamadas[1]["max_tokens"] == 1200


def test_tool_call_no_dict_no_escapa(proveedores_prueba, cache_limpia, adaptador_falso):
    rara = RespuestaLLM(texto="", tokens_entrada=1, tokens_salida=1, tool_calls=["basura", None])
    falso = adaptador_falso([rara, ok("listo")])
    r, llamadas = conversar()
    assert r.texto == "listo" and llamadas == []
    herramientas = [m for m in falso.llamadas[1]["mensajes"] if m["role"] == "tool"]
    assert len(herramientas) == 2 and all("error" in json.loads(m["content"]) for m in herramientas)


def test_detalle_del_proveedor_se_loguea_sin_la_key(proveedores_prueba, cache_limpia, adaptador_falso, caplog):
    import logging
    from ia_gateway.adaptadores.base import SolicitudInvalida
    adaptador_falso([SolicitudInvalida("HTTP 400: esquema de tool invalido"), ok("listo")])
    with caplog.at_level(logging.WARNING, logger="ia_gateway.servicios"):
        conversar()
    texto = caplog.text
    assert "prueba-a/r1" in texto and "SolicitudInvalida" in texto and "esquema de tool invalido" in texto
    assert "clave-a" not in texto
