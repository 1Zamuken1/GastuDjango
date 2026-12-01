from django.contrib import admin

from .models import ModeloIA, Proveedor, UsoIA


@admin.register(Proveedor)
class ProveedorAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'slug', 'variable_api_key', 'activo')


@admin.register(ModeloIA)
class ModeloIAAdmin(admin.ModelAdmin):
    list_display = ('proveedor', 'identificador', 'modo', 'orden', 'activo', 'retirado_en')
    list_filter = ('modo', 'proveedor', 'activo')


@admin.register(UsoIA)
class UsoIAAdmin(admin.ModelAdmin):
    """Registro de solo lectura."""

    list_display = ('creado_en', 'usuario', 'tarea', 'proveedor', 'modelo', 'resultado')
    list_filter = ('resultado', 'proveedor')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
