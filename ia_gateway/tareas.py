"""Presupuesto y requisitos de cada tarea que usa el gateway de IA."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Tarea:
    """Limites y requisitos de una tarea."""

    nombre: str
    max_tokens: int
    continuaciones: int
    requiere_tools: bool
    requiere_json: bool
    modo_forzado: str | None
    timeout_intento: float
    timeout_total: float
    max_modelos: int | None
    temperatura: float


TAREAS: dict[str, Tarea] = {
    "chat": Tarea("chat", 1200, 1, True, False, None, 30, 90, None, 0.3),
    "accion": Tarea("accion", 1200, 0, True, False, None, 30, 90, None, 0.3),
    "informe": Tarea("informe", 4000, 2, True, False, "RAZONAMIENTO", 60, 90, None, 0.3),
    "alerta": Tarea("alerta", 800, 0, False, False, "RAPIDO", 10, 15, 2, 0.5),
    "captura": Tarea("captura", 800, 0, False, True, "RAPIDO", 30, 90, None, 0.0),
}
