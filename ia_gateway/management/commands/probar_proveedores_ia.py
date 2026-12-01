"""Prueba cada proveedor de IA activo y, opcionalmente, el contrato de tools de sus modelos."""

import json
import logging
import sys

from django.core.management.base import BaseCommand

from ia_gateway import servicios
from ia_gateway.adaptadores import obtener_adaptador
from ia_gateway.models import ModeloIA, Proveedor

logger = logging.getLogger(__name__)

TOOL_SUMAR = {
    "type": "function",
    "function": {
        "name": "sumar",
        "description": "Suma dos numeros.",
        "parameters": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
    },
}


def _tools_ok(proveedor, modelo) -> tuple[bool, str]:
    """Pide usar la tool sumar; devuelve (ok, motivo) sin incluir nunca la key."""
    try:
        respuesta = obtener_adaptador(proveedor.tipo_adaptador).completar(
            url_base=proveedor.url_base,
            api_key=proveedor.api_key,
            modelo=modelo.identificador,
            mensajes=[{"role": "user", "content": "Usa la herramienta sumar para calcular 2 + 3."}],
            tools=[TOOL_SUMAR],
            formato_json=False,
            max_tokens=200,
            temperatura=0,
            opciones=modelo.opciones_extra,
            timeout=20,
        )
        for llamada in respuesta.tool_calls:
            funcion = llamada.get("function") or {}
            if funcion.get("name") != "sumar":
                continue
            if isinstance(json.loads(funcion.get("arguments") or ""), dict):
                return True, ""
    except Exception as exc:
        logger.warning("Prueba de tools %s fallo: %s", modelo.identificador, type(exc).__name__)
        return False, type(exc).__name__
    logger.warning("Prueba de tools %s fallo: sin tool_call", modelo.identificador)
    return False, "sin tool_call"


class Command(BaseCommand):
    help = "Prueba los proveedores de IA activos con key; con --tools verifica tool calling."

    def add_arguments(self, parser):
        parser.add_argument("--tools", action="store_true", help="Prueba el contrato de tools de cada modelo.")

    def handle(self, *args, **opciones):
        fallo = False
        proveedores = [p for p in Proveedor.objects.filter(activo=True).order_by("id") if p.tiene_key]
        for proveedor in proveedores:
            ok, detalle = servicios.probar_proveedor(proveedor)
            if ok:
                self.stdout.write(f"{proveedor.slug}: OK {detalle.removeprefix('Respondió ')}")
            else:
                fallo = True
                self.stdout.write(f"{proveedor.slug}: FALLA {detalle}")
            if not opciones["tools"]:
                continue
            modelos = ModeloIA.objects.filter(
                proveedor=proveedor, activo=True, retirado_en__isnull=True, soporta_tools=True,
            ).order_by("orden", "id")
            for modelo in modelos:
                ok_tools, motivo = _tools_ok(proveedor, modelo)
                if ok_tools:
                    self.stdout.write(f"{modelo.identificador}: tools OK")
                else:
                    fallo = True
                    self.stdout.write(f"{modelo.identificador}: tools FALLA ({motivo})")
        if fallo:
            sys.exit(1)
