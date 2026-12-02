"""Seleccion de modelos con cadenas por modo y enfriamiento temporal en cache."""

import logging
from dataclasses import dataclass

from django.core.cache import cache
from django.utils import timezone

from .adaptadores.base import (
    CredencialInvalida,
    ErrorProveedor,
    LimiteTemporal,
    ModeloRetirado,
    ProveedorCaido,
)
from .models import ModeloIA, Proveedor

logger = logging.getLogger(__name__)

ENFRIAMIENTO_MINIMO_LIMITE_S = 30
ENFRIAMIENTO_PROVEEDOR_CAIDO_S = 120
ENFRIAMIENTO_CREDENCIAL_S = 3600


@dataclass
class Candidato:
    modelo: ModeloIA
    proveedor: Proveedor
    api_key: str


def _clave_modelo(modelo_id) -> str:
    return f"ia:enfriado:modelo:{modelo_id}"


def _clave_proveedor(proveedor_id) -> str:
    return f"ia:enfriado:proveedor:{proveedor_id}"


def _esta_enfriado(clave) -> bool:
    try:
        return bool(cache.get(clave))
    except Exception:
        return False


def modelo_enfriado(modelo_id) -> bool:
    """True si el modelo esta en enfriamiento temporal."""
    return _esta_enfriado(_clave_modelo(modelo_id))


def proveedor_enfriado(proveedor_id) -> bool:
    """True si el proveedor esta en enfriamiento temporal (la cache no guarda el motivo)."""
    return _esta_enfriado(_clave_proveedor(proveedor_id))


def _enfriar(clave, segundos) -> None:
    try:
        cache.set(clave, True, segundos)
    except Exception:
        logger.warning("No se pudo registrar el enfriamiento en cache")


def _cadena_modo(modo, requiere_tools, requiere_json) -> list[Candidato]:
    modelos = (
        ModeloIA.objects.filter(
            modo=modo, activo=True, retirado_en__isnull=True, proveedor__activo=True,
        )
        .select_related("proveedor")
        .order_by("orden", "id")
    )
    if requiere_tools:
        modelos = modelos.filter(soporta_tools=True)
    if requiere_json:
        modelos = modelos.filter(soporta_json=True)

    candidatos = []
    for modelo in modelos:
        proveedor = modelo.proveedor
        api_key = proveedor.api_key
        if not api_key:
            continue
        if _esta_enfriado(_clave_proveedor(proveedor.id)) or _esta_enfriado(_clave_modelo(modelo.id)):
            continue
        candidatos.append(Candidato(modelo=modelo, proveedor=proveedor, api_key=api_key))
    return candidatos


def modelo_principal(modo: str, *, requiere_tools: bool = False, requiere_json: bool = False) -> ModeloIA | None:
    """Primer modelo del modo con key configurada, sin contar pausas temporales.

    Sirve para saber si quien respondio es un respaldo: cuando el principal esta
    enfriado por cupo, `cadena` lo salta y responde el siguiente.
    """
    modelos = (
        ModeloIA.objects.filter(modo=modo, activo=True, retirado_en__isnull=True, proveedor__activo=True)
        .select_related("proveedor")
        .order_by("orden", "id")
    )
    if requiere_tools:
        modelos = modelos.filter(soporta_tools=True)
    if requiere_json:
        modelos = modelos.filter(soporta_json=True)
    return next((m for m in modelos if m.proveedor.api_key), None)


def cadena(modo: str, *, requiere_tools: bool = False, requiere_json: bool = False) -> list[Candidato]:
    """Candidatos disponibles para el modo; RAZONAMIENTO termina con la cadena RAPIDO."""
    resultado = _cadena_modo(modo, requiere_tools, requiere_json)
    if modo == ModeloIA.Modo.RAZONAMIENTO:
        vistos = {c.modelo.id for c in resultado}
        for candidato in _cadena_modo(ModeloIA.Modo.RAPIDO, requiere_tools, requiere_json):
            if candidato.modelo.id not in vistos:
                resultado.append(candidato)
    return resultado


def hay_candidatos(modo: str, **requisitos) -> bool:
    return bool(cadena(modo, **requisitos))


def registrar_fallo(candidato: Candidato, error: ErrorProveedor) -> None:
    """Aplica el enfriamiento o la baja que corresponde segun el tipo de error."""
    if isinstance(error, LimiteTemporal):
        _enfriar(_clave_modelo(candidato.modelo.id), max(error.espera_s, ENFRIAMIENTO_MINIMO_LIMITE_S))
    elif isinstance(error, ProveedorCaido):
        _enfriar(_clave_proveedor(candidato.proveedor.id), ENFRIAMIENTO_PROVEEDOR_CAIDO_S)
    elif isinstance(error, CredencialInvalida):
        _enfriar(_clave_proveedor(candidato.proveedor.id), ENFRIAMIENTO_CREDENCIAL_S)
    elif isinstance(error, ModeloRetirado):
        candidato.modelo.retirado_en = timezone.now()
        candidato.modelo.save(update_fields=["retirado_en"])
    # SolicitudInvalida no enfria: solo afecta a la peticion actual, que ya pasa al siguiente modelo.
