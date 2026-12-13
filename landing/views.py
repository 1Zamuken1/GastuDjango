from django.shortcuts import render

from .services import testimonios_publicos


def home(request):
    """Landing publica. Las cards de usuarios salen de Testimonio (admin)."""
    return render(request, 'landing/home.html', {
        'testimonios': testimonios_publicos(),
    })
