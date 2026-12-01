from django.db import migrations

PROVEEDORES = [
    ('groq', 'Groq', 'https://api.groq.com/openai/v1', 'GROQ_API_KEY'),
    ('gemini', 'Gemini', 'https://generativelanguage.googleapis.com/v1beta/openai', 'GEMINI_API_KEY'),
    ('cerebras', 'Cerebras', 'https://api.cerebras.ai/v1', 'CEREBRAS_API_KEY'),
    ('openrouter', 'OpenRouter', 'https://openrouter.ai/api/v1', 'OPENROUTER_API_KEY'),
]

BAJO = {'reasoning_effort': 'low'}

# (proveedor, modo, orden, identificador, nombre_visible, palabra_clave, max_tokens, opciones, activo)
# Gemini y Cerebras arrancan inactivos: sus identificadores se verifican contra el
# listado /models de cada proveedor y se activan desde el panel cuando haya key.
MODELOS = [
    ('groq', 'RAPIDO', 10, 'openai/gpt-oss-20b', 'gpt-oss 20B', 'ágil', 8000, BAJO, True),
    ('cerebras', 'RAPIDO', 20, 'gpt-oss-20b', 'gpt-oss 20B', 'ágil', 8000, BAJO, False),
    ('gemini', 'RAPIDO', 30, 'gemini-flash-lite-latest', 'Gemini Flash-Lite', 'ágil', 8000, {}, False),
    ('openrouter', 'RAPIDO', 90, 'openrouter/free', 'Modelo libre', 'respaldo', 4000, {}, True),
    ('groq', 'RAZONAMIENTO', 10, 'openai/gpt-oss-120b', 'gpt-oss 120B', 'analítico', 8000, BAJO, True),
    ('gemini', 'RAZONAMIENTO', 20, 'gemini-flash-latest', 'Gemini Flash', 'analítico', 8000, {}, False),
    ('cerebras', 'RAZONAMIENTO', 30, 'gpt-oss-120b', 'gpt-oss 120B', 'analítico', 8000, BAJO, False),
]


def cargar_datos(apps, schema_editor):
    Proveedor = apps.get_model('ia_gateway', 'Proveedor')
    ModeloIA = apps.get_model('ia_gateway', 'ModeloIA')
    por_slug = {}
    for slug, nombre, url_base, variable in PROVEEDORES:
        por_slug[slug], _ = Proveedor.objects.get_or_create(
            slug=slug,
            defaults={'nombre': nombre, 'url_base': url_base, 'variable_api_key': variable},
        )
    for slug, modo, orden, ident, visible, clave, max_tokens, opciones, activo in MODELOS:
        ModeloIA.objects.get_or_create(
            proveedor=por_slug[slug],
            identificador=ident,
            defaults={
                'modo': modo,
                'orden': orden,
                'nombre_visible': visible,
                'palabra_clave': clave,
                'soporta_tools': True,
                'soporta_json': True,
                'max_tokens_salida': max_tokens,
                'opciones_extra': dict(opciones),
                'activo': activo,
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ('ia_gateway', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(cargar_datos, migrations.RunPython.noop),
    ]
