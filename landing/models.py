from django.conf import settings
from django.db import models

from movimientos.models import ModeloBase


class Testimonio(ModeloBase):
    """
    Opinion de un usuario real que se muestra en la landing.

    Se crea desde el admin. El usuario es opcional para poder dejar la card
    lista antes de que la cuenta exista y enlazarla despues; mientras no haya
    usuario se usa nombre_visible. Solo salen en la landing los marcados como
    visibles (y activos), en el orden indicado.
    """

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='testimonios',
        help_text='Cuenta del autor. Se puede enlazar despues de crear la card.',
    )
    nombre_visible = models.CharField(
        max_length=80,
        blank=True,
        help_text='Nombre que se muestra. Si se deja vacio se usa el de la cuenta.',
    )
    descripcion = models.CharField(
        max_length=80,
        blank=True,
        help_text='Linea corta bajo el nombre, por ejemplo "Estudiante, Medellin".',
    )
    texto = models.TextField(max_length=420)
    visible = models.BooleanField(
        default=False,
        help_text='Marcar para publicarlo en la landing.',
    )
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['orden', '-fecha_creacion']
        verbose_name = 'testimonio'
        verbose_name_plural = 'testimonios'

    def __str__(self):
        return f'{self.nombre()}: {self.texto[:40]}'

    def nombre(self):
        """Nombre a mostrar: el escrito a mano, o el de la cuenta enlazada."""
        if self.nombre_visible:
            return self.nombre_visible
        if self.usuario_id:
            completo = self.usuario.get_full_name().strip()
            return completo or self.usuario.username or 'Usuario de GastuApp'
        return 'Usuario de GastuApp'
