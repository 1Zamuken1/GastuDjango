"""Pruebas del adaptador compatible con OpenAI."""

from unittest.mock import MagicMock, patch

import pytest
import requests

from ia_gateway.adaptadores import obtener_adaptador
from ia_gateway.adaptadores.base import (
    CredencialInvalida,
    LimiteTemporal,
    ModeloRetirado,
    ProveedorCaido,
    SolicitudInvalida,
)
from ia_gateway.adaptadores.openai_compatible import (
    AdaptadorOpenAICompatible,
    limpiar_mensaje_asistente,
)


@pytest.fixture
def post():
    with patch("ia_gateway.adaptadores.openai_compatible.requests.post") as mock:
        yield mock


def _respuesta(status=200, cuerpo=None):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = cuerpo if cuerpo is not None else {}
    resp.text = str(cuerpo)
    return resp


def _ok(mensaje=None, finish="stop", usage=None):
    return _respuesta(200, {
        "choices": [{"message": mensaje or {"role": "assistant", "content": "hola"}, "finish_reason": finish}],
        "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5},
    })


def _llamar(**extra):
    args = dict(
        url_base="https://api.test/v1", api_key="k", modelo="m",
        mensajes=[{"role": "user", "content": "hola"}], tools=None,
        formato_json=False, max_tokens=100, temperatura=0.3, opciones={}, timeout=10,
    )
    args.update(extra)
    return AdaptadorOpenAICompatible().completar(**args)


def test_respuesta_normal_devuelve_texto_y_tokens(post):
    post.return_value = _ok()
    r = _llamar()
    assert r.texto == "hola" and r.tokens_entrada == 10 and r.tokens_salida == 5 and not r.corte_por_longitud
    assert post.call_args.args[0] == "https://api.test/v1/chat/completions"
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer k"


def test_finish_reason_length_marca_corte(post):
    post.return_value = _ok(finish="length")
    assert _llamar().corte_por_longitud


def test_tool_calls_se_devuelven(post):
    tc = {"id": "1", "type": "function", "function": {"name": "listar_categorias", "arguments": "{}"}}
    post.return_value = _ok({"role": "assistant", "content": None, "tool_calls": [tc]})
    r = _llamar()
    assert r.tool_calls[0]["function"]["name"] == "listar_categorias"
    assert r.texto == ""


def test_envia_tools_json_y_opciones(post):
    post.return_value = _ok()
    _llamar(tools=[{"type": "function"}], formato_json=True, opciones={"reasoning_effort": "low"}, timeout=12)
    payload = post.call_args.kwargs["json"]
    assert payload["tool_choice"] == "auto" and payload["response_format"] == {"type": "json_object"}
    assert payload["reasoning_effort"] == "low" and post.call_args.kwargs["timeout"] == 12
    assert payload["stream"] is False


def test_sin_tools_ni_json_no_se_envian(post):
    post.return_value = _ok()
    _llamar()
    payload = post.call_args.kwargs["json"]
    assert "tools" not in payload and "tool_choice" not in payload and "response_format" not in payload


@pytest.mark.parametrize("status,cuerpo,error", [
    (429, {"error": {"message": "Please try again in 7.5s"}}, LimiteTemporal),
    (404, {"error": {"message": "model not found"}}, ModeloRetirado),
    (404, {"error": {"message": "The model `x` does not exist"}}, ModeloRetirado),
    (404, {"error": {"message": "No endpoints found for x"}}, SolicitudInvalida),
    (413, {"error": {"message": "Request too large for model, tokens per minute"}}, LimiteTemporal),
    (422, {"error": {"message": "unprocessable"}}, SolicitudInvalida),
    (400, {"error": {"message": "The model x has been decommissioned"}}, ModeloRetirado),
    (400, {"error": {"message": "model not found"}}, ModeloRetirado),
    (503, {}, ProveedorCaido),
    (401, {}, CredencialInvalida),
    (403, {}, CredencialInvalida),
    (400, {"error": {"message": "tool schema invalid"}}, SolicitudInvalida),
])
def test_errores_http_se_traducen(post, status, cuerpo, error):
    post.return_value = _respuesta(status, cuerpo)
    with pytest.raises(error):
        _llamar()
    assert post.call_count == 1


def test_espera_de_429_se_lee_del_mensaje(post):
    post.return_value = _respuesta(429, {"error": {"message": "Please try again in 7.5s"}})
    with pytest.raises(LimiteTemporal) as exc:
        _llamar()
    assert exc.value.espera_s == 7.5


def test_429_sin_espera_usa_30(post):
    post.return_value = _respuesta(429, {})
    with pytest.raises(LimiteTemporal) as exc:
        _llamar()
    assert exc.value.espera_s == 30


@pytest.mark.parametrize("excepcion", [requests.Timeout, requests.ConnectionError])
def test_timeout_y_conexion_son_proveedor_caido(post, excepcion):
    post.side_effect = excepcion("fallo")
    with pytest.raises(ProveedorCaido):
        _llamar()


def test_200_sin_choices_es_proveedor_caido(post):
    post.return_value = _respuesta(200, {"foo": "bar"})
    with pytest.raises(ProveedorCaido):
        _llamar()


def test_limpiar_mensaje_asistente_deja_campos_validos():
    msg = {"role": "assistant", "content": "x", "tool_calls": [], "reasoning": "r", "refusal": None}
    assert limpiar_mensaje_asistente(msg) == {"role": "assistant", "content": "x", "tool_calls": []}


def test_obtener_adaptador():
    assert isinstance(obtener_adaptador("openai_compatible"), AdaptadorOpenAICompatible)
    with pytest.raises(ValueError):
        obtener_adaptador("otro")


def test_413_es_limite_temporal_de_60s(post):
    post.return_value = _respuesta(413, {"error": {"message": "Request too large"}})
    with pytest.raises(LimiteTemporal) as info:
        _llamar()
    assert info.value.espera_s == 60
