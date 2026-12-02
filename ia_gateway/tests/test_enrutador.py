from unittest import mock

import pytest
from django.core.cache import cache

from ia_gateway.adaptadores.base import (
    CredencialInvalida, LimiteTemporal, ModeloRetirado, ProveedorCaido, SolicitudInvalida,
)
from ia_gateway.enrutador import cadena, hay_candidatos, registrar_fallo


def ids(candidatos):
    return [c.modelo.identificador for c in candidatos]


def test_cadena_rapido_en_orden(proveedores_prueba):
    assert ids(cadena("RAPIDO")) == ["r1", "r2"]


def test_razonamiento_agrega_rapido_al_final(proveedores_prueba):
    assert ids(cadena("RAZONAMIENTO")) == ["z1", "r1", "r2"]


def test_cadena_omite_proveedor_sin_key(proveedores_prueba, monkeypatch):
    monkeypatch.delenv("KEY_PRUEBA_A")
    assert ids(cadena("RAPIDO")) == ["r2"]


def test_cadena_omite_modelos_sin_tools_si_se_requieren(proveedores_prueba):
    m = proveedores_prueba["r1"]
    m.soporta_tools = False
    m.save()
    assert ids(cadena("RAPIDO", requiere_tools=True)) == ["r2"]
    assert ids(cadena("RAPIDO")) == ["r1", "r2"]


def test_cadena_omite_modelos_sin_json_si_se_requiere(proveedores_prueba):
    m = proveedores_prueba["r2"]
    m.soporta_json = False
    m.save()
    assert ids(cadena("RAPIDO", requiere_json=True)) == ["r1"]


def test_limite_temporal_enfria_modelo_minimo_30s(proveedores_prueba, cache_limpia):
    candidato = cadena("RAPIDO")[0]
    with mock.patch("ia_gateway.enrutador.cache.set") as set_mock:
        registrar_fallo(candidato, LimiteTemporal(2))
    clave, _, ttl = set_mock.call_args.args
    assert clave == f"ia:enfriado:modelo:{candidato.modelo.id}"
    assert ttl >= 30


def test_limite_temporal_larga_espera_se_respeta(proveedores_prueba, cache_limpia):
    candidato = cadena("RAPIDO")[0]
    with mock.patch("ia_gateway.enrutador.cache.set") as set_mock:
        registrar_fallo(candidato, LimiteTemporal(75))
    assert set_mock.call_args.args[2] == 75


def test_limite_temporal_enfria_solo_ese_modelo(proveedores_prueba, cache_limpia):
    candidato = cadena("RAPIDO")[0]
    registrar_fallo(candidato, LimiteTemporal(2))
    assert ids(cadena("RAPIDO")) == ["r2"]


def test_proveedor_caido_enfria_todos_sus_modelos(proveedores_prueba, cache_limpia):
    candidato = cadena("RAPIDO")[1]  # r2, proveedor B (tambien tiene z1)
    registrar_fallo(candidato, ProveedorCaido("x"))
    assert ids(cadena("RAZONAMIENTO")) == ["r1"]
    assert cache.get(f"ia:enfriado:proveedor:{candidato.proveedor.id}")


def test_credencial_invalida_enfria_proveedor_3600s(proveedores_prueba, cache_limpia):
    candidato = cadena("RAPIDO")[0]
    with mock.patch("ia_gateway.enrutador.cache.set") as set_mock:
        registrar_fallo(candidato, CredencialInvalida("x"))
    clave, _, ttl = set_mock.call_args.args
    assert clave == f"ia:enfriado:proveedor:{candidato.proveedor.id}"
    assert ttl == 3600


def test_solicitud_invalida_no_enfria(proveedores_prueba, cache_limpia):
    candidato = cadena("RAPIDO")[0]
    with mock.patch("ia_gateway.enrutador.cache.set") as set_mock:
        registrar_fallo(candidato, SolicitudInvalida("x"))
    set_mock.assert_not_called()
    assert ids(cadena("RAPIDO")) == ["r1", "r2"]


def test_modelo_retirado_no_se_vuelve_a_intentar(proveedores_prueba):
    candidato = cadena("RAPIDO")[0]
    registrar_fallo(candidato, ModeloRetirado("x"))
    candidato.modelo.refresh_from_db()
    assert candidato.modelo.retirado_en is not None
    assert ids(cadena("RAPIDO")) == ["r2"]


def test_cadena_funciona_si_cache_falla(proveedores_prueba, monkeypatch):
    def falla(*a, **k):
        raise RuntimeError("cache caida")

    monkeypatch.setattr("ia_gateway.enrutador.cache.get", falla)
    monkeypatch.setattr("ia_gateway.enrutador.cache.set", falla)
    assert ids(cadena("RAPIDO")) == ["r1", "r2"]
    registrar_fallo(cadena("RAPIDO")[0], ProveedorCaido("x"))


def test_hay_candidatos(proveedores_prueba):
    assert hay_candidatos("RAPIDO")
    assert hay_candidatos("RAPIDO", requiere_tools=True)
    proveedores_prueba["r1"].delete()
    proveedores_prueba["r2"].delete()
    assert not hay_candidatos("RAPIDO")


def test_modelo_principal_ignora_el_enfriamiento(proveedores_prueba, cache_limpia):
    from ia_gateway.adaptadores.base import LimiteTemporal
    from ia_gateway.enrutador import Candidato, modelo_principal
    r1 = proveedores_prueba["r1"]
    registrar_fallo(Candidato(modelo=r1, proveedor=r1.proveedor, api_key="k"), LimiteTemporal(60))
    assert cadena("RAPIDO")[0].modelo.identificador == "r2"
    assert modelo_principal("RAPIDO").identificador == "r1"
    assert modelo_principal("RAZONAMIENTO").identificador == "z1"
