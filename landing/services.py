"""Servicios de la landing."""
from django.db.models import Q

from usuarios.services import avatar_de

from .models import Testimonio

MAX_TESTIMONIOS = 6


def testimonios_publicos(limite=MAX_TESTIMONIOS):
    """
    Cards de usuarios listas para pintar en la landing.

    Solo testimonios visibles y activos. Si estan enlazados a una cuenta, la
    cuenta debe seguir activa; en ese caso el avatar sale de la cuenta (pool,
    foto de Google o silueta). Sin cuenta se pinta la inicial del nombre.
    """
    consulta = (
        Testimonio.objects
        .filter(visible=True, activo=True)
        .filter(Q(usuario__isnull=True) | Q(usuario__is_active=True))
        .select_related('usuario')[:limite]
    )
    cards = []
    for testimonio in consulta:
        nombre = testimonio.nombre()
        cards.append({
            'nombre': nombre,
            'descripcion': testimonio.descripcion,
            'texto': testimonio.texto,
            'inicial': nombre[:1].upper(),
            'avatar': avatar_de(testimonio.usuario) if testimonio.usuario_id else None,
        })
    return cards
