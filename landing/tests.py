from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse

from movimientos.models import Movimiento

Usuario = get_user_model()
CORREO_DEMO = 'demo@gastu.invalid'


@pytest.fixture
def cuenta_demo(db, settings):
    settings.DEMO_EMAIL = CORREO_DEMO
    call_command('crear_cuenta_demo', stdout=StringIO())
    return Usuario.objects.get(email=CORREO_DEMO)


@pytest.mark.django_db
def test_landing_sin_datos_inventados(client, settings):
    settings.DEMO_EMAIL = CORREO_DEMO
    html = client.get(reverse('landing:home')).content.decode()
    assert 'Usuarios activos' not in html
    assert 'Valoración promedio' not in html
    assert 'historias' not in html.lower()


@pytest.mark.django_db
def test_sin_cuenta_demo_el_boton_queda_desactivado(client, settings):
    settings.DEMO_EMAIL = CORREO_DEMO
    html = client.get(reverse('landing:home')).content.decode()
    assert 'Cuenta demo en preparación' in html
    assert reverse('entrar_demo') not in html
    assert reverse('entrar_demo') not in client.get(reverse('login')).content.decode()


@pytest.mark.django_db
def test_comando_crea_la_cuenta_con_datos_y_se_puede_repetir(cuenta_demo):
    assert not cuenta_demo.has_usable_password()
    assert not cuenta_demo.is_staff
    primeros = Movimiento.objects.filter(usuario=cuenta_demo).count()
    assert primeros > 0
    assert cuenta_demo.presupuesto_set.exists()

    call_command('crear_cuenta_demo', stdout=StringIO())
    assert Movimiento.objects.filter(usuario=cuenta_demo).count() == primeros


@pytest.mark.django_db
def test_boton_de_la_landing_entra_a_la_cuenta_demo(client, cuenta_demo):
    html = client.get(reverse('landing:home')).content.decode()
    assert reverse('entrar_demo') in html
    assert reverse('entrar_demo') in client.get(reverse('login')).content.decode()

    respuesta = client.post(reverse('entrar_demo'))
    assert respuesta.status_code == 302
    assert int(client.session['_auth_user_id']) == cuenta_demo.pk


@pytest.mark.django_db
def test_entrar_demo_no_acepta_get(client, cuenta_demo):
    assert client.get(reverse('entrar_demo')).status_code == 405
    assert '_auth_user_id' not in client.session


@pytest.mark.django_db
@pytest.mark.parametrize('accion', ['eliminar_cuenta', 'actualizar_datos', 'cambiar_password'])
def test_la_cuenta_demo_no_se_puede_cambiar_ni_borrar(client, cuenta_demo, accion):
    client.force_login(cuenta_demo)
    respuesta = client.post(
        reverse('perfil'), {accion: '1', 'email': 'otro@example.com', 'username': 'x'},
        HTTP_X_REQUESTED_WITH='XMLHttpRequest',
    )
    assert respuesta.status_code == 403
    cuenta_demo.refresh_from_db()
    assert cuenta_demo.email == CORREO_DEMO
    assert Usuario.objects.filter(pk=cuenta_demo.pk).exists()


@pytest.mark.django_db
@pytest.mark.parametrize('ruta, ids', [
    ('login', ['login-form', 'id_email', 'id_password', 'togglePass', 'err-email']),
    ('register', ['register-form', 'id_username', 'id_email', 'id_telefono', 'id_password1',
                  'id_password2', 'strength-bar', 'match-indicator', 'submit-btn']),
])
def test_paginas_de_acceso_conservan_los_ids_que_usa_el_js(client, ruta, ids):
    respuesta = client.get(reverse(ruta))
    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    for id_ in ids:
        assert f'id="{id_}"' in html
