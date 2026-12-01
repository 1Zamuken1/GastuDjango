import pytest


@pytest.fixture(autouse=True)
def cache_local_en_pruebas(settings):
    """Las pruebas usan cache en memoria aunque el entorno defina REDIS_URL."""
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    }
    from django.core.cache import cache
    cache.clear()
    yield
    cache.clear()
