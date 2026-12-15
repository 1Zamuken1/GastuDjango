"""
Cuenta demo: una cuenta compartida con datos de ejemplo para que cualquiera
(por ejemplo un reclutador) recorra GastuApp sin registrarse.

La cuenta se crea con `python manage.py crear_cuenta_demo` y se entra con un
boton (vista `entrar_demo`), sin contrasena: la cuenta no tiene una usable.
Como la usa cualquiera, no se le deja cambiar el correo, la contrasena ni
eliminarla.
"""
from django.conf import settings
from django.contrib.auth import get_user_model

MENSAJE_BLOQUEO = 'La cuenta demo es compartida: no se puede cambiar ni eliminar. Crea tu propia cuenta para eso.'


def correo_demo():
    """Correo que identifica la cuenta demo (configurable con DEMO_EMAIL)."""
    return (getattr(settings, 'DEMO_EMAIL', '') or '').strip().lower()


def obtener_cuenta_demo():
    """La cuenta demo activa, o None si todavia no se ha creado."""
    correo = correo_demo()
    if not correo:
        return None
    return get_user_model().objects.filter(email__iexact=correo, is_active=True).first()


def es_cuenta_demo(usuario):
    """True si el usuario es la cuenta demo compartida."""
    correo = correo_demo()
    return bool(
        correo
        and getattr(usuario, 'is_authenticated', False)
        and (usuario.email or '').lower() == correo
    )
