from django.apps import AppConfig
from django.db.models.signals import post_migrate


def cargar_categorias_iniciales(sender, **kwargs):
    """
    Carga el fixture de categorias base solo si la tabla esta vacia.

    El fixture escribe por pk; correrlo sobre una base con datos podria
    sobrescribir categorias existentes en cada migrate.
    """
    from django.core.management import call_command
    from categorias.models import Categoria

    if Categoria.objects.exists():
        return
    try:
        call_command('loaddata', 'categorias_iniciales.json')
    except Exception as e:
        print(f"Error cargando categorias iniciales: {e}")


class CategoriasConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'categorias'

    def ready(self):
        post_migrate.connect(cargar_categorias_iniciales, sender=self)
