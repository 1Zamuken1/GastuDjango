import datetime

import pytest
from django.core.cache import cache
from django.utils import timezone

from ia_gateway import cupos
from ia_gateway.models import ConfiguracionIA
from usuarios.models import Usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def usuario():
    return Usuario.objects.create_user(email="u@test.com", password="x12345678", username="u1")


def _fijar(settings, chat=100, razonamiento=30, informes=10, reserva=20):
    settings.IA_CUPO_DIARIO_CHAT = chat
    settings.IA_CUPO_DIARIO_RAZONAMIENTO = razonamiento
    settings.IA_CUPO_DIARIO_INFORMES = informes
    settings.IA_RESERVA_ACCIONES = reserva


def test_cobra_chat_hasta_el_limite(settings, usuario):
    _fijar(settings, chat=2, reserva=0)
    for _ in range(2):
        d = cupos.cobrar_mensaje(usuario, "RAPIDO")
        assert d.permitido and not d.solo_acciones and d.modo_efectivo == "RAPIDO"
    assert not cupos.cobrar_mensaje(usuario, "RAPIDO").permitido


def test_sin_chat_usa_reserva_solo_acciones(settings, usuario):
    _fijar(settings, chat=1, reserva=1)
    assert not cupos.cobrar_mensaje(usuario, "RAPIDO").solo_acciones
    d = cupos.cobrar_mensaje(usuario, "RAPIDO")
    assert d.permitido and d.solo_acciones
    assert not cupos.cobrar_mensaje(usuario, "RAPIDO").permitido


def test_razonamiento_agotado_pasa_a_rapido(settings, usuario):
    _fijar(settings, razonamiento=0)
    d = cupos.cobrar_mensaje(usuario, "RAZONAMIENTO")
    assert d.permitido and d.modo_efectivo == "RAPIDO" and d.razonamiento_agotado


def test_razonamiento_con_cupo(settings, usuario):
    _fijar(settings, razonamiento=1)
    d = cupos.cobrar_mensaje(usuario, "RAZONAMIENTO")
    assert d.modo_efectivo == "RAZONAMIENTO" and not d.razonamiento_agotado
    assert cupos.restante(usuario)["razonamiento"] == 0


def test_no_permitido_no_cobra_razonamiento(settings, usuario):
    _fijar(settings, chat=0, reserva=0, razonamiento=5)
    assert not cupos.cobrar_mensaje(usuario, "RAZONAMIENTO").permitido
    assert cupos.restante(usuario)["razonamiento"] == 5


def test_cobrar_informe_respeta_limite(settings, usuario):
    _fijar(settings, informes=1)
    assert cupos.cobrar_informe(usuario) is True
    assert cupos.cobrar_informe(usuario) is False


def test_staff_no_consume(settings, usuario):
    _fijar(settings, chat=1, informes=1)
    usuario.is_staff = True
    for _ in range(3):
        assert cupos.cobrar_mensaje(usuario, "RAPIDO").permitido
        assert cupos.cobrar_informe(usuario)
    assert cupos.restante(usuario) == cupos.limites()
    usuario.is_staff = False
    usuario.rol = Usuario.Rol.ADMIN
    assert cupos.cobrar_mensaje(usuario, "RAPIDO").permitido
    assert cupos.restante(usuario)["chat"] == 1


def test_configuracion_en_bd_tiene_prioridad(settings, usuario):
    _fijar(settings, chat=100)
    cfg = ConfiguracionIA.actual()
    cfg.cupo_chat = 1
    cfg.save()
    assert cupos.limites()["chat"] == 1
    assert cupos.limites()["razonamiento"] == 30


def test_cupo_se_renueva_con_fecha_local(settings, usuario, monkeypatch):
    _fijar(settings, chat=1, reserva=0)
    assert cupos.cobrar_mensaje(usuario, "RAPIDO").permitido
    assert not cupos.cobrar_mensaje(usuario, "RAPIDO").permitido
    manana = timezone.localdate() + datetime.timedelta(days=1)
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: manana)
    assert cupos.restante(usuario)["chat"] == 1
    assert cupos.cobrar_mensaje(usuario, "RAPIDO").permitido


def test_restante(settings, usuario):
    _fijar(settings, chat=3)
    cupos.cobrar_mensaje(usuario, "RAPIDO")
    assert cupos.restante(usuario)["chat"] == 2


def test_cupo_permite_si_cache_falla(settings, usuario, monkeypatch):
    _fijar(settings, chat=1)

    def falla(*a, **k):
        raise RuntimeError("cache caida")

    monkeypatch.setattr(cache, "add", falla)
    monkeypatch.setattr(cache, "incr", falla)
    monkeypatch.setattr(cache, "get", falla)
    d = cupos.cobrar_mensaje(usuario, "RAZONAMIENTO")
    assert d.permitido and d.modo_efectivo == "RAZONAMIENTO" and not d.razonamiento_agotado
    assert cupos.cobrar_informe(usuario) is True
    assert cupos.restante(usuario) == cupos.limites()
