"""
Poses de Gastu (el buho de traje y gafas) para la landing y el acceso.

Reutiliza la cabeza y el traje de usuarios/avatares_gastu.py y le agrega un
objeto distinto por seccion, con fondo transparente, para que cada vista
tenga su propio Gastu en lugar de repetir el mismo logo. Los SVG se versionan
en landing/static/landing/img/gastu/; este script solo hace falta para
regenerarlos o anadir poses:

    venv/Scripts/python.exe -m landing.mascota
"""
from pathlib import Path

from usuarios.avatares_gastu import TRAZO, T, _cabeza, _traje

SALIDA = Path(__file__).resolve().parent / 'static' / 'landing' / 'img' / 'gastu'

ANCHO, ALTO = 160, 128
VERDE = '#10b981'
VERDE_OSCURO = '#047857'
TINTA = '#10231c'
AMBAR = '#e8ae2a'
MORADO = '#6d2a78'
PAPEL = '#ffffff'


def _ala(x1, y1, x2, y2):
    """Brazo del traje que sostiene el objeto."""
    return (
        f'<path d="M{x1} {y1} Q{(x1 + x2) / 2 + 4} {(y1 + y2) / 2 + 10} {x2} {y2}" fill="none" '
        f'stroke="{TRAZO}" stroke-width="11" stroke-linecap="round"/>'
        f'<path d="M{x1} {y1} Q{(x1 + x2) / 2 + 4} {(y1 + y2) / 2 + 10} {x2} {y2}" fill="none" '
        f'stroke="#4b5563" stroke-width="7" stroke-linecap="round"/>'
        f'<circle cx="{x2}" cy="{y2}" r="5.5" fill="#a5622b" {T}/>'
    )


def _libreta():
    lineas = ''.join(
        f'<path d="M{104} {y} L{128} {y}" stroke="#cbd5e1" stroke-width="2" stroke-linecap="round"/>'
        for y in (92, 99, 106, 113)
    )
    return (
        f'<rect x="98" y="80" width="36" height="42" rx="4" fill="{PAPEL}" {T}/>'
        f'<rect x="98" y="80" width="36" height="8" rx="3" fill="{VERDE}" {T}/>' + lineas +
        f'<path d="M150 70 L126 104 L122 108 L124 102 L148 68 Z" fill="{AMBAR}" {T}/>'
        f'<path d="M148 68 L150 70" stroke="#f472b6" stroke-width="5" stroke-linecap="round"/>'
        + _ala(96, 104, 104, 112)
    )


def _calendario():
    puntos = ''.join(
        f'<rect x="{x}" y="{y}" width="6" height="6" rx="1.5" fill="{c}"/>'
        for x, y, c in (
            (104, 100, '#cbd5e1'), (113, 100, TINTA), (122, 100, '#cbd5e1'), (131, 100, '#cbd5e1'),
            (104, 109, '#cbd5e1'), (113, 109, '#cbd5e1'), (122, 109, VERDE), (131, 109, '#cbd5e1'),
        )
    )
    return (
        f'<rect x="98" y="78" width="46" height="42" rx="5" fill="{PAPEL}" {T}/>'
        f'<path d="M98 90 L98 83 Q98 78 103 78 L139 78 Q144 78 144 83 L144 90 Z" fill="#1d4ed8" {T}/>'
        f'<path d="M108 74 L108 82 M134 74 L134 82" stroke="{TRAZO}" stroke-width="3.4" stroke-linecap="round"/>'
        + puntos + _ala(94, 104, 100, 114)
    )


def _calculadora():
    teclas = ''.join(
        f'<rect x="{x}" y="{y}" width="8" height="6" rx="1.5" fill="{c}"/>'
        for x, y, c in (
            (104, 98, '#e2e8f0'), (115, 98, '#e2e8f0'), (126, 98, AMBAR),
            (104, 107, '#e2e8f0'), (115, 107, '#e2e8f0'), (126, 107, AMBAR),
        )
    )
    return (
        f'<rect x="98" y="72" width="40" height="48" rx="6" fill="{TINTA}" {T}/>'
        f'<rect x="103" y="78" width="30" height="13" rx="2" fill="#bbf7d0"/>'
        '<text x="130" y="88.5" font-family="Arial, sans-serif" font-weight="700" font-size="10" '
        f'fill="{VERDE_OSCURO}" text-anchor="end">82%</text>' + teclas + _ala(94, 104, 100, 114)
    )


def _monedas():
    pila = ''.join(
        f'<ellipse cx="122" cy="{y}" rx="16" ry="5" fill="{AMBAR}" {T}/>' for y in (116, 109, 102)
    )
    return (
        pila +
        f'<circle cx="138" cy="80" r="15" fill="#fcd34d" {T}/>'
        f'<circle cx="138" cy="80" r="10.5" fill="none" stroke="#d97706" stroke-width="2"/>'
        '<text x="138" y="85" font-family="Arial, sans-serif" font-weight="900" font-size="14" '
        'fill="#92400e" text-anchor="middle">$</text>' + _ala(94, 104, 104, 100)
    )


def _burbuja():
    return (
        f'<path d="M104 8 L150 8 Q156 8 156 14 L156 40 Q156 46 150 46 L122 46 L110 56 L112 46 '
        f'L104 46 Q98 46 98 40 L98 14 Q98 8 104 8 Z" fill="{MORADO}" {T}/>'
        '<text x="127" y="37" font-family="Arial, sans-serif" font-weight="900" font-size="28" '
        'fill="#fff" text-anchor="middle">?</text>'
        + _ala(94, 104, 112, 86)
    )


def _gafete():
    return (
        f'<path d="M46 90 L58 108 M74 90 L62 108" stroke="{VERDE}" stroke-width="3.4"/>'
        f'<rect x="46" y="104" width="28" height="20" rx="3" fill="{PAPEL}" {T}/>'
        f'<rect x="46" y="104" width="28" height="6" rx="2" fill="{VERDE}" {T}/>'
        '<text x="60" y="120.5" font-family="Arial, sans-serif" font-weight="900" font-size="7.5" '
        f'fill="{TINTA}" text-anchor="middle">DEMO</text>'
        # Mano saludando
        + _ala(98, 100, 128, 72)
        + f'<path d="M124 64 L126 58 M131 62 L134 57 M135 68 L140 65" stroke="{TRAZO}" stroke-width="2.2" stroke-linecap="round"/>'
    )


# clave: (titulo accesible, objeto)
POSES = {
    'registra': ('Gastu anotando en su libreta', _libreta),
    'programa': ('Gastu con un calendario', _calendario),
    'presupuesta': ('Gastu con una calculadora', _calculadora),
    'ahorra': ('Gastu con una pila de monedas', _monedas),
    'pregunta': ('Gastu con una burbuja de pregunta', _burbuja),
    'demo': ('Gastu saludando con su gafete de invitado', _gafete),
}


def svg_de(clave):
    titulo, objeto = POSES[clave]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ANCHO} {ALTO}" role="img" '
        f'aria-label="{titulo}"><g transform="translate(6 2)">'
        f'{_traje()}{_cabeza()}</g>{objeto()}</svg>\n'
    )


def generar():
    SALIDA.mkdir(parents=True, exist_ok=True)
    for clave in POSES:
        (SALIDA / f'gastu_{clave}.svg').write_text(svg_de(clave), encoding='utf-8')
    return len(POSES)


if __name__ == '__main__':
    print('generadas', generar())
