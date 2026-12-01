"""Tipos comunes de los adaptadores de proveedores de IA."""

from dataclasses import dataclass, field


@dataclass
class RespuestaLLM:
    """Respuesta normalizada de un proveedor."""

    texto: str
    tool_calls: list = field(default_factory=list)
    corte_por_longitud: bool = False
    tokens_entrada: int = 0
    tokens_salida: int = 0
    mensaje_crudo: dict = field(default_factory=dict)


class ErrorProveedor(Exception):
    """Error del proveedor. str(exc) es solo para el log, nunca para el usuario."""


class LimiteTemporal(ErrorProveedor):
    """Limite de consultas alcanzado; espera_s es el tiempo sugerido de espera."""

    def __init__(self, espera_s: float = 30.0, detalle: str = ""):
        super().__init__(detalle)
        self.espera_s = espera_s


class ModeloRetirado(ErrorProveedor):
    """El modelo ya no existe o fue retirado."""


class ProveedorCaido(ErrorProveedor):
    """Fallo de red, timeout, 5xx o respuesta invalida."""


class SolicitudInvalida(ErrorProveedor):
    """El proveedor rechazo la solicitud por su contenido."""


class CredencialInvalida(ErrorProveedor):
    """API key ausente, invalida o sin permisos."""
