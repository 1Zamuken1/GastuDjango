"""Pruebas de los comandos probar_proveedores_ia y purgar_uso_ia."""

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from ia_gateway import servicios
from ia_gateway.adaptadores.base import RespuestaLLM
from ia_gateway.management.commands import probar_proveedores_ia as cmd
from ia_gateway.models import UsoIA


def _uso():
    return UsoIA.objects.create(tarea="chat", modo_pedido="RAPIDO", resultado=UsoIA.Resultado.OK)


def test_purgar_borra_solo_lo_viejo(db):
    viejo, _nuevo = _uso(), _uso()
    UsoIA.objects.filter(pk=viejo.pk).update(creado_en=timezone.now() - timedelta(days=100))
    salida = StringIO()
    call_command("purgar_uso_ia", stdout=salida)
    assert UsoIA.objects.count() == 1
    assert "Borrados: 1" in salida.getvalue()


def test_probar_reporta_falla_con_codigo_1(proveedores_prueba, monkeypatch):
    monkeypatch.setattr(servicios, "probar_proveedor", lambda p: (False, "ProveedorCaido"))
    salida = StringIO()
    with pytest.raises(SystemExit) as exc:
        call_command("probar_proveedores_ia", stdout=salida)
    assert exc.value.code == 1
    assert "prueba-a: FALLA ProveedorCaido" in salida.getvalue()


def test_probar_ok_no_sale_con_error(proveedores_prueba, monkeypatch):
    monkeypatch.setattr(servicios, "probar_proveedor", lambda p: (True, "Respondió r1"))
    salida = StringIO()
    call_command("probar_proveedores_ia", stdout=salida)
    assert "prueba-a: OK" in salida.getvalue()
    assert "clave-a" not in salida.getvalue()


class _Adaptador:
    def __init__(self, respuesta):
        self.respuesta = respuesta

    def completar(self, **kwargs):
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


def _llamada(nombre, argumentos):
    return {"id": "1", "type": "function", "function": {"name": nombre, "arguments": argumentos}}


@pytest.mark.parametrize("respuesta,esperado,codigo", [
    (RespuestaLLM(texto="", tool_calls=[_llamada("sumar", '{"a": 2, "b": 3}')]), "r1: tools OK", None),
    (RespuestaLLM(texto="5"), "r1: tools FALLA (sin tool_call)", 1),
    (RespuestaLLM(texto="", tool_calls=[_llamada("sumar", "no json")]), "r1: tools FALLA (JSONDecodeError)", 1),
    (RuntimeError("clave-a"), "r1: tools FALLA (RuntimeError)", 1),
])
def test_probar_tools(proveedores_prueba, monkeypatch, respuesta, esperado, codigo):
    monkeypatch.setattr(servicios, "probar_proveedor", lambda p: (True, "ok"))
    monkeypatch.setattr(cmd, "obtener_adaptador", lambda tipo: _Adaptador(respuesta))
    salida = StringIO()
    if codigo:
        with pytest.raises(SystemExit) as exc:
            call_command("probar_proveedores_ia", "--tools", stdout=salida)
        assert exc.value.code == codigo
    else:
        call_command("probar_proveedores_ia", "--tools", stdout=salida)
    assert esperado in salida.getvalue()
    assert "clave-a" not in salida.getvalue()


def test_purgar_rechaza_dias_menor_a_1(db):
    _uso()
    with pytest.raises(CommandError, match="--dias"):
        call_command("purgar_uso_ia", "--dias=0", stderr=StringIO())
    assert UsoIA.objects.count() == 1
