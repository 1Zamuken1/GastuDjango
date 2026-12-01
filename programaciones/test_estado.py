from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from categorias.models import Categoria
from programaciones.models import Programacion
from programaciones.services import (
    EstadoProgramacionError, cambiar_estado, primera_ocurrencia_desde, puede_reanudar,
)
from programaciones.serializers import ProgramacionSerializer
from usuarios.models import Usuario


@pytest.fixture
def usuario(db):
    return Usuario.objects.create_user(email='estado@example.com', password='pass1234', username='estado')


@pytest.fixture
def categoria(db):
    return Categoria.objects.create(nombre='Arriendo', tipo='EGRESO')


def _crear(usuario, categoria, **extra):
    hoy = timezone.localdate()
    datos = dict(
        monto_programado=Decimal('100000'), tipo='EGRESO', descripcion='Arriendo',
        fecha_inicio=hoy - timedelta(days=90), frecuencia='MENSUAL',
        proxima_ejecucion=hoy + timedelta(days=5), activo=True,
        categoria=categoria, usuario=usuario,
    )
    datos.update(extra)
    return Programacion.objects.create(**datos)


def test_pausar(usuario, categoria):
    prog = _crear(usuario, categoria)
    proxima = prog.proxima_ejecucion
    cambiar_estado(prog, False)
    prog.refresh_from_db()
    assert prog.activo is False
    assert prog.proxima_ejecucion == proxima


def test_reanudar_recalcula_proxima(usuario, categoria):
    hoy = timezone.localdate()
    prog = _crear(usuario, categoria, activo=False, proxima_ejecucion=hoy - timedelta(days=40))
    cambiar_estado(prog, True)
    prog.refresh_from_db()
    assert prog.activo is True
    esperado = primera_ocurrencia_desde(prog.fecha_inicio, 'MENSUAL', hoy)
    assert prog.proxima_ejecucion == esperado


def test_reanudar_vencida_falla(usuario, categoria):
    hoy = timezone.localdate()
    prog = _crear(
        usuario, categoria, activo=False,
        fecha_fin=hoy - timedelta(days=1), proxima_ejecucion=hoy - timedelta(days=30),
    )
    assert puede_reanudar(prog) is False
    with pytest.raises(EstadoProgramacionError, match='ya terminó'):
        cambiar_estado(prog, True)
    prog.refresh_from_db()
    assert prog.activo is False


def test_mismo_estado_falla(usuario, categoria):
    activa = _crear(usuario, categoria)
    with pytest.raises(EstadoProgramacionError, match='ya está activa'):
        cambiar_estado(activa, True)
    pausada = _crear(usuario, categoria, activo=False)
    with pytest.raises(EstadoProgramacionError, match='ya está pausada'):
        cambiar_estado(pausada, False)


def _pausada_sin_proxima(usuario, categoria):
    hoy = timezone.localdate()
    return _crear(
        usuario, categoria, activo=False, proxima_ejecucion=None,
        fecha_fin=hoy + timedelta(days=365),
    )


def test_reanudar_con_proxima_none_la_recalcula(usuario, categoria):
    hoy = timezone.localdate()
    prog = _pausada_sin_proxima(usuario, categoria)
    cambiar_estado(prog, True)
    prog.refresh_from_db()
    assert prog.activo is True
    assert prog.proxima_ejecucion == primera_ocurrencia_desde(prog.fecha_inicio, 'MENSUAL', hoy)


def test_patch_activo_con_proxima_none_la_recalcula(usuario, categoria):
    hoy = timezone.localdate()
    prog = _pausada_sin_proxima(usuario, categoria)
    ser = ProgramacionSerializer(prog, data={'activo': True}, partial=True)
    assert ser.is_valid(), ser.errors
    ser.save()
    prog.refresh_from_db()
    assert prog.activo is True
    assert prog.proxima_ejecucion == primera_ocurrencia_desde(prog.fecha_inicio, 'MENSUAL', hoy)
