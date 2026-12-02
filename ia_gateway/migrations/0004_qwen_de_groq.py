"""Agrega qwen3.8-27b de Groq a la cadena Rapida: otro cupo de 8000 tokens/minuto antes del respaldo libre."""

from django.db import migrations


def agregar_qwen(apps, schema_editor):
    Proveedor = apps.get_model("ia_gateway", "Proveedor")
    ModeloIA = apps.get_model("ia_gateway", "ModeloIA")
    groq = Proveedor.objects.filter(slug="groq").first()
    if groq is None:
        return
    ModeloIA.objects.get_or_create(
        proveedor=groq,
        identificador="qwen/qwen3.8-27b",
        defaults={
            "nombre_visible": "Qwen3.8 27B",
            "palabra_clave": "versátil",
            "modo": "RAPIDO",
            "orden": 15,
            "soporta_tools": True,
            "soporta_json": True,
            "max_tokens_salida": 8000,
            "opciones_extra": {},
            "activo": True,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("ia_gateway", "0003_validar_variable_api_key"),
    ]

    operations = [
        migrations.RunPython(agregar_qwen, migrations.RunPython.noop),
    ]
