from channels_redis.core import RedisChannelLayer
from channels_redis.utils import create_pool

from gastu_django.canales import capa_redis


def test_el_socket_espera_mas_que_el_bzpopmin_de_channels_redis():
    """Con redis-py 8 el socket_timeout por defecto (5 s) tumbaba el WebSocket."""
    config = capa_redis('redis://redis:6379/0')['default']['CONFIG']
    pool = create_pool(config['hosts'][0])

    assert pool.connection_kwargs['socket_timeout'] > RedisChannelLayer.brpop_timeout
    assert pool.connection_kwargs['host'] == 'redis'
