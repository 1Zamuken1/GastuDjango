"""Borra los registros de uso de IA mas antiguos que un numero de dias."""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from ia_gateway.models import UsoIA


class Command(BaseCommand):
    help = "Borra UsoIA anterior a hoy menos --dias (90 por defecto)."

    def add_arguments(self, parser):
        parser.add_argument("--dias", type=int, default=90)

    def handle(self, *args, **opciones):
        limite = timezone.now() - timedelta(days=opciones["dias"])
        borrados, _ = UsoIA.objects.filter(creado_en__lt=limite).delete()
        self.stdout.write(f"Borrados: {borrados}")
