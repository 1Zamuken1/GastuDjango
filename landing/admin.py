from django.contrib import admin

from .models import Testimonio


@admin.register(Testimonio)
class TestimonioAdmin(admin.ModelAdmin):
    """Gestion de las cards de usuarios que aparecen en la landing."""

    list_display = ('__str__', 'usuario', 'visible', 'activo', 'orden', 'fecha_creacion')
    list_editable = ('visible', 'orden')
    list_filter = ('visible', 'activo')
    search_fields = ('nombre_visible', 'texto', 'usuario__email', 'usuario__username')
    autocomplete_fields = ('usuario',)
