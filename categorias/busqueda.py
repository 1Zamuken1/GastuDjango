"""Busqueda tolerante de objetos por nombre (sin tildes ni mayusculas)."""
import unicodedata


def normalizar(texto) -> str:
    """Minusculas, sin tildes y con los espacios colapsados."""
    sin_tildes = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode("ascii")
    return " ".join(sin_tildes.lower().split())


def _valor_campo(objeto, campo: str) -> str:
    """Sigue una ruta tipo 'categoria__nombre' sin fallar si algun eslabon es None."""
    valor = objeto
    for parte in campo.split("__"):
        valor = getattr(valor, parte, None)
        if valor is None:
            return ""
    return normalizar(valor)


def resolver_por_nombre(queryset, nombre, campos=("nombre",)):
    """Devuelve el objeto que mejor coincide con `nombre`, o None si no hay uno claro.

    Primero busca coincidencia exacta normalizada en cualquiera de `campos`; si no,
    una coincidencia parcial (el texto dentro del campo o el campo dentro del texto).
    Si hay mas de un candidato en cualquiera de los dos pasos es ambiguo y devuelve None.
    """
    buscado = normalizar(nombre)
    if not buscado:
        return None
    candidatos = [(obj, [v for v in (_valor_campo(obj, c) for c in campos) if v]) for obj in queryset]
    exactos = [obj for obj, valores in candidatos if buscado in valores]
    if exactos:
        return exactos[0] if len(exactos) == 1 else None
    parciales = [obj for obj, valores in candidatos if any(buscado in v or v in buscado for v in valores)]
    return parciales[0] if len(parciales) == 1 else None
