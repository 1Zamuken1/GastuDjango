"""Adaptadores de proveedores de IA."""

from .openai_compatible import AdaptadorOpenAICompatible

_ADAPTADORES = {"openai_compatible": AdaptadorOpenAICompatible}


def obtener_adaptador(tipo: str) -> AdaptadorOpenAICompatible:
    """Instancia el adaptador del tipo indicado; ValueError si no existe."""
    try:
        return _ADAPTADORES[tipo]()
    except KeyError:
        raise ValueError(f"Tipo de adaptador desconocido: {tipo}")
