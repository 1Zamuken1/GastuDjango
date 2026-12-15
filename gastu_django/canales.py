"""
Configuracion de la capa de canales (WebSockets de notificaciones) sobre Redis.

channels_redis espera mensajes con BZPOPMIN y un timeout de 5 s. Desde redis-py 8
cada conexion trae por defecto un socket_timeout de 5 s, que vence justo cuando
el BZPOPMIN termina sin mensajes y tumba el WebSocket ("Timeout reading from
redis"). Por eso el socket tiene que esperar mas que el BZPOPMIN.
"""
from channels_redis.core import RedisChannelLayer

# Margen sobre la espera de BZPOPMIN de channels_redis (5 s).
SOCKET_TIMEOUT_CANALES = RedisChannelLayer.brpop_timeout + 10


def capa_redis(redis_url):
    """CHANNEL_LAYERS para un Redis en `redis_url`."""
    return {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [{"address": redis_url, "socket_timeout": SOCKET_TIMEOUT_CANALES}],
            },
        },
    }
