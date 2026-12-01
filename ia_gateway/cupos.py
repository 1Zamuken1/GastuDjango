"""Cupos diarios de IA por usuario (chat, razonamiento, informes y reserva para acciones)."""

import logging
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from ia_gateway.models import ConfiguracionIA, ModeloIA

logger = logging.getLogger(__name__)

TTL_SEGUNDOS = 26 * 3600
CLASES = ("chat", "razonamiento", "informes", "reserva")


@dataclass
class DecisionCupo:
    permitido: bool
    modo_efectivo: str
    solo_acciones: bool = False
    razonamiento_agotado: bool = False


def limites() -> dict[str, int]:
    """Limites diarios: el valor de ConfiguracionIA si no es nulo; si no, el de settings."""
    cfg = ConfiguracionIA.actual()
    pares = {
        "chat": (cfg.cupo_chat, settings.IA_CUPO_DIARIO_CHAT),
        "razonamiento": (cfg.cupo_razonamiento, settings.IA_CUPO_DIARIO_RAZONAMIENTO),
        "informes": (cfg.cupo_informes, settings.IA_CUPO_DIARIO_INFORMES),
        "reserva": (cfg.reserva_acciones, settings.IA_RESERVA_ACCIONES),
    }
    return {k: (valor if valor is not None else defecto) for k, (valor, defecto) in pares.items()}


def _es_staff(usuario) -> bool:
    return bool(getattr(usuario, "is_staff", False) or getattr(usuario, "rol", None) == "ADMIN")


def _clave(usuario, clase: str) -> str:
    return f"ia:cupo:{usuario.pk}:{timezone.localdate().isoformat()}:{clase}"


def _cobrar(usuario, clase: str, limite: int) -> bool:
    """Incrementa el contador de la clase; True si el nuevo valor no supera el limite."""
    if limite <= 0:
        return False
    clave = _clave(usuario, clase)
    cache.add(clave, 0, TTL_SEGUNDOS)
    return cache.incr(clave) <= limite


def cobrar_mensaje(usuario, modo: str) -> DecisionCupo:
    """Cobra un mensaje de chat (o de reserva) y, en modo razonamiento, un cupo de razonamiento."""
    if _es_staff(usuario):
        return DecisionCupo(True, modo)
    try:
        lim = limites()
        solo_acciones = False
        if not _cobrar(usuario, "chat", lim["chat"]):
            if not _cobrar(usuario, "reserva", lim["reserva"]):
                return DecisionCupo(False, modo)
            solo_acciones = True
        if modo == ModeloIA.Modo.RAZONAMIENTO and not _cobrar(usuario, "razonamiento", lim["razonamiento"]):
            return DecisionCupo(True, ModeloIA.Modo.RAPIDO, solo_acciones, True)
        return DecisionCupo(True, modo, solo_acciones)
    except Exception:
        logger.warning("Cache de cupos no disponible; se permite el mensaje", exc_info=True)
        return DecisionCupo(True, modo)


def cobrar_informe(usuario) -> bool:
    """Cobra un informe; True si hay cupo."""
    if _es_staff(usuario):
        return True
    try:
        return _cobrar(usuario, "informes", limites()["informes"])
    except Exception:
        logger.warning("Cache de cupos no disponible; se permite el informe", exc_info=True)
        return True


def restante(usuario) -> dict[str, int]:
    """Cupo restante por clase; el personal ve los limites completos."""
    lim = limites()
    if _es_staff(usuario):
        return lim
    try:
        return {
            clase: max(0, lim[clase] - int(cache.get(_clave(usuario, clase), 0) or 0))
            for clase in CLASES
        }
    except Exception:
        logger.warning("Cache de cupos no disponible", exc_info=True)
        return lim
