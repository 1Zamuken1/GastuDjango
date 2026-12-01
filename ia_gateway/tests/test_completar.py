"""Pruebas de completar(): respaldo, continuacion, topes y registro de uso."""

import itertools

import pytest

from ia_gateway.adaptadores.base import LimiteTemporal, RespuestaLLM
from ia_gateway.models import ModeloIA, UsoIA
from ia_gateway.servicios import PEDIDO_CONTINUAR, SinRespuestaIA, completar

pytestmark = pytest.mark.django_db
MSG = [{"role": "user", "content": "hola"}]


def ok(texto="hola"):
    return RespuestaLLM(texto=texto, tokens_entrada=3, tokens_salida=2)


def corte(texto):
    return RespuestaLLM(texto=texto, corte_por_longitud=True, tokens_entrada=3, tokens_salida=2)


def test_devuelve_texto_del_primer_modelo(proveedores_prueba, cache_limpia, adaptador_falso):
    adaptador_falso([ok("hola")])
    r = completar(tarea="chat", mensajes=MSG)
    assert r.texto == "hola" and r.modelo.identificador == "r1"
    assert r.uso.resultado == UsoIA.Resultado.OK and r.uso.tokens_salida == 2
    assert r.uso.intentos == []


def test_pasa_al_siguiente_si_falla(proveedores_prueba, cache_limpia, adaptador_falso):
    adaptador_falso([LimiteTemporal(1), ok()])
    r = completar(tarea="chat", mensajes=MSG)
    assert r.modelo.identificador == "r2"
    assert [i["resultado"] for i in r.uso.intentos] == ["LimiteTemporal"]


def test_error_inesperado_del_adaptador_pasa_al_siguiente(proveedores_prueba, cache_limpia, adaptador_falso):
    adaptador_falso([AttributeError("payload raro"), ok()])
    r = completar(tarea="chat", mensajes=MSG)
    assert r.modelo.identificador == "r2"
    assert [i["resultado"] for i in r.uso.intentos] == ["ProveedorCaido"]


def test_sin_candidatos_lanza_sin_respuesta(proveedores_prueba, cache_limpia, adaptador_falso):
    adaptador_falso([])
    ModeloIA.objects.update(activo=False)
    with pytest.raises(SinRespuestaIA):
        completar(tarea="chat", mensajes=MSG)
    assert UsoIA.objects.get().resultado == UsoIA.Resultado.ERROR


def test_continuacion_concatena_textos(proveedores_prueba, cache_limpia, adaptador_falso):
    adaptador_falso([corte("parte 1 "), ok("parte 2")])
    r = completar(tarea="chat", mensajes=MSG)
    assert r.texto == "parte 1 parte 2" and r.continuaciones == 1
    assert r.uso.continuaciones == 1 and r.uso.tokens_salida == 4
    assert r.uso.intentos == []


def test_continuacion_pide_seguir_al_mismo_modelo(proveedores_prueba, cache_limpia, monkeypatch):
    vistos = []
    respuestas = [corte("a"), ok("b")]

    class Falso:
        def completar(self, *, modelo, mensajes, **kw):
            vistos.append((modelo, list(mensajes)))
            return respuestas.pop(0)

    monkeypatch.setattr("ia_gateway.servicios.obtener_adaptador", lambda tipo: Falso())
    completar(tarea="chat", mensajes=MSG)
    assert [v[0] for v in vistos] == ["r1", "r1"]
    assert vistos[1][1][-1] == {"role": "user", "content": PEDIDO_CONTINUAR}
    assert vistos[1][1][-2]["role"] == "assistant"


def test_continuaciones_agotadas_prueba_modelo_con_mas_salida(proveedores_prueba, cache_limpia, adaptador_falso):
    z1 = proveedores_prueba["z1"]
    z1.max_tokens_salida = 9000
    z1.save()
    falso = adaptador_falso([corte("a"), corte("b"), ok("completo")])
    r = completar(tarea="chat", mensajes=MSG)
    assert r.texto == "completo" and r.modelo.identificador == "z1"
    assert [c["modelo"] for c in falso.llamadas] == ["r1", "r1", "z1"]


def test_continuaciones_agotadas_sin_mayor_devuelve_acumulado(proveedores_prueba, cache_limpia, adaptador_falso):
    adaptador_falso([corte("a"), corte("b")])
    r = completar(tarea="chat", mensajes=MSG)
    assert r.texto == "ab" and r.modelo.identificador == "r1" and r.continuaciones == 1


def test_alerta_usa_maximo_dos_modelos(proveedores_prueba, cache_limpia, adaptador_falso):
    falso = adaptador_falso([LimiteTemporal(1), LimiteTemporal(1), LimiteTemporal(1)])
    with pytest.raises(SinRespuestaIA):
        completar(tarea="alerta", mensajes=MSG)
    assert len(falso.llamadas) == 2


def test_tope_de_tokens_respeta_el_modelo(proveedores_prueba, cache_limpia, adaptador_falso):
    z1 = proveedores_prueba["z1"]
    z1.max_tokens_salida = 2000
    z1.save()
    falso = adaptador_falso([ok()])
    completar(tarea="informe", mensajes=MSG)
    assert falso.llamadas[0]["modelo"] == "z1" and falso.llamadas[0]["max_tokens"] == 2000


def test_tiempo_total_agotado_lanza_sin_respuesta(proveedores_prueba, cache_limpia, adaptador_falso, monkeypatch):
    falso = adaptador_falso([ok()])
    reloj = itertools.count(0, 1000)
    monkeypatch.setattr("ia_gateway.servicios.time.monotonic", lambda: next(reloj))
    with pytest.raises(SinRespuestaIA):
        completar(tarea="chat", mensajes=MSG)
    assert falso.llamadas == []
    assert UsoIA.objects.get().resultado == UsoIA.Resultado.ERROR


def test_captura_pide_formato_json(proveedores_prueba, cache_limpia, monkeypatch):
    visto = {}

    class Falso:
        def completar(self, **kw):
            visto.update(kw)
            return ok()

    monkeypatch.setattr("ia_gateway.servicios.obtener_adaptador", lambda tipo: Falso())
    completar(tarea="captura", mensajes=MSG)
    assert visto["formato_json"] is True
