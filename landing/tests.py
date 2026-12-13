import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from landing import models, services

Usuario = get_user_model()


@pytest.fixture
def usuario(db):
    return Usuario.objects.create_user(
        email='ana@example.com', password='Clave-segura-123', username='ana',
        first_name='Ana', last_name='Rojas',
    )


@pytest.mark.django_db
def test_landing_sin_testimonios_muestra_la_invitacion(client):
    respuesta = client.get(reverse('landing:home'))
    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert 'Las primeras historias están por llegar.' in html
    # Las metricas inventadas de la landing anterior ya no estan
    assert 'Usuarios activos' not in html
    assert 'Valoración promedio' not in html


@pytest.mark.django_db
def test_solo_salen_los_testimonios_visibles_y_activos(usuario):
    models.Testimonio.objects.create(usuario=usuario, texto='Visible', visible=True, orden=1)
    models.Testimonio.objects.create(nombre_visible='Borrador', texto='Oculto', visible=False)
    models.Testimonio.objects.create(nombre_visible='Retirado', texto='Inactivo', visible=True, activo=False)

    cards = services.testimonios_publicos()

    assert [c['texto'] for c in cards] == ['Visible']
    assert cards[0]['nombre'] == 'Ana Rojas'
    assert cards[0]['avatar']['url']


@pytest.mark.django_db
def test_testimonio_sin_cuenta_usa_nombre_e_inicial():
    models.Testimonio.objects.create(nombre_visible='Carlos', texto='Aun sin cuenta', visible=True)

    card = services.testimonios_publicos()[0]

    assert card['nombre'] == 'Carlos'
    assert card['inicial'] == 'C'
    assert card['avatar'] is None


@pytest.mark.django_db
def test_no_sale_el_testimonio_de_una_cuenta_desactivada(usuario):
    models.Testimonio.objects.create(usuario=usuario, texto='De una cuenta cerrada', visible=True)
    usuario.is_active = False
    usuario.save()

    assert services.testimonios_publicos() == []


@pytest.mark.django_db
def test_landing_pinta_los_testimonios(client, usuario):
    models.Testimonio.objects.create(usuario=usuario, descripcion='Bogotá', texto='Me ordenó el mes', visible=True)

    html = client.get(reverse('landing:home')).content.decode()

    assert 'Me ordenó el mes' in html
    assert 'Ana Rojas' in html
    assert 'Tu historia puede ser la próxima.' in html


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
