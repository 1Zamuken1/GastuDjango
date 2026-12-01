"""
Crea el superusuario inicial si no existe ninguno.

Requiere DJANGO_SUPERUSER_PASSWORD en el entorno. Si falta, no crea el usuario
y solo avisa, para no bloquear el arranque del contenedor ni usar una
contrasena conocida.
"""
import os

from django.contrib.auth import get_user_model

User = get_user_model()

if User.objects.filter(is_superuser=True).exists():
    print("Superuser already exists, skipping")
else:
    password = os.getenv("DJANGO_SUPERUSER_PASSWORD", "").strip()
    if not password:
        print("DJANGO_SUPERUSER_PASSWORD no definida: no se crea el superusuario")
    else:
        username = os.getenv("DJANGO_SUPERUSER_USERNAME", "admin")
        email = os.getenv("DJANGO_SUPERUSER_EMAIL", "admin@gastuapp.com")
        User.objects.create_superuser(username=username, email=email, password=password)
        print("Superuser created successfully")
