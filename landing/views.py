from django.shortcuts import render

from usuarios.demo import obtener_cuenta_demo


def home(request):
    """Landing publica. La card de la cuenta demo se activa cuando la cuenta existe."""
    return render(request, 'landing/home.html', {
        'demo_disponible': obtener_cuenta_demo() is not None,
    })
