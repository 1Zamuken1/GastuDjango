import os

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

from movimientos.models import ModeloBase


class Proveedor(ModeloBase):
    """Proveedor de LLM con API compatible; la key vive solo en el entorno."""

    nombre = models.CharField(max_length=60)
    slug = models.SlugField(max_length=40, unique=True)
    tipo_adaptador = models.CharField(max_length=40, default='openai_compatible')
    url_base = models.URLField(max_length=200)
    variable_api_key = models.CharField(
        max_length=60,
        validators=[RegexValidator(
            r'^[A-Z][A-Z0-9_]*_API_KEY$',
            'Debe ser un nombre de variable en mayusculas que termine en _API_KEY.',
        )],
    )

    class Meta:
        verbose_name = 'proveedor'
        verbose_name_plural = 'proveedores'

    def __str__(self):
        return self.nombre

    @property
    def api_key(self):
        """Valor de la variable de entorno, o cadena vacia si falta."""
        return os.environ.get(self.variable_api_key, '')

    @property
    def tiene_key(self):
        return bool(self.api_key)


class ModeloIA(ModeloBase):
    """Modelo concreto de un proveedor, asignado a un modo de uso."""

    class Modo(models.TextChoices):
        RAPIDO = 'RAPIDO', 'Rapido'
        RAZONAMIENTO = 'RAZONAMIENTO', 'Razonamiento'

    proveedor = models.ForeignKey(Proveedor, on_delete=models.CASCADE, related_name='modelos')
    identificador = models.CharField(max_length=120)
    nombre_visible = models.CharField(max_length=80)
    palabra_clave = models.CharField(max_length=40)
    modo = models.CharField(max_length=20, choices=Modo.choices)
    orden = models.PositiveIntegerField(default=100)
    soporta_tools = models.BooleanField(default=True)
    soporta_json = models.BooleanField(default=True)
    max_tokens_salida = models.PositiveIntegerField(default=4000)
    opciones_extra = models.JSONField(default=dict, blank=True)
    retirado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['modo', 'orden']
        verbose_name = 'modelo de IA'
        verbose_name_plural = 'modelos de IA'
        constraints = [
            models.UniqueConstraint(fields=['proveedor', 'identificador'], name='uniq_modeloia_proveedor_identificador'),
        ]

    def __str__(self):
        return f'{self.proveedor.nombre} / {self.identificador}'


class UsoIA(models.Model):
    """Registro de cada llamada al gateway."""

    class Resultado(models.TextChoices):
        OK = 'OK', 'Correcto'
        RESPALDO_SIN_IA = 'RESPALDO_SIN_IA', 'Respaldo sin IA'
        SIN_CUPO = 'SIN_CUPO', 'Sin cupo'
        ERROR = 'ERROR', 'Error'

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='usos_ia',
    )
    tarea = models.CharField(max_length=40)
    modo_pedido = models.CharField(max_length=20)
    modelo = models.ForeignKey(ModeloIA, null=True, blank=True, on_delete=models.SET_NULL, related_name='usos')
    proveedor = models.ForeignKey(Proveedor, null=True, blank=True, on_delete=models.SET_NULL, related_name='usos')
    intentos = models.JSONField(default=list, blank=True)
    tokens_entrada = models.PositiveIntegerField(default=0)
    tokens_salida = models.PositiveIntegerField(default=0)
    continuaciones = models.PositiveIntegerField(default=0)
    resultado = models.CharField(max_length=20, choices=Resultado.choices)
    duracion_ms = models.PositiveIntegerField(default=0)
    creado_en = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-creado_en']
        verbose_name = 'uso de IA'
        verbose_name_plural = 'usos de IA'

    def __str__(self):
        return f'{self.tarea} {self.resultado}'


class ConfiguracionIA(models.Model):
    """Configuracion unica (pk=1); un campo nulo usa el default de settings."""

    cupo_chat = models.PositiveIntegerField(null=True, blank=True)
    cupo_razonamiento = models.PositiveIntegerField(null=True, blank=True)
    cupo_informes = models.PositiveIntegerField(null=True, blank=True)
    reserva_acciones = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        verbose_name = 'configuracion de IA'
        verbose_name_plural = 'configuracion de IA'

    def __str__(self):
        return 'Configuracion de IA'

    @classmethod
    def actual(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
