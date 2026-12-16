"""Menú del módulo en la barra común: las opciones que no caben pasan a un desplegable «Más».

Sin JavaScript: se estima en el servidor lo que ocupa cada parte de la barra (marca, selector de
sección, usuario, título del módulo y cada opción) y se calcula cuántas opciones caben en cada
anchura de PUNTOS (desde la de lg, en la que la barra se despliega, hasta las pantallas
anchas). Cada opción lleva las clases `mm-{anchura}-no`/`mm-{anchura}-si` (`estilos()`, en
base.html) de las anchuras en las que cambia, y cada desplegable «Más» sale solo en las
anchuras en las que hace falta, con las opciones que no caben. Por debajo de lg la barra está
plegada y todas las opciones van en lista.

Las anchuras son estimaciones prudentes (letra del sistema a 14 px): es mejor mandar una
opción de más al desplegable que partir la barra en dos líneas o cortar el nombre de la empresa.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

# Anchuras de pantalla (px) en las que se recalcula lo que cabe: la de lg (la barra se
# despliega) y las habituales de portátiles y monitores
PUNTOS = (992, 1100, 1200, 1280, 1366, 1440, 1536, 1680, 1920)

# Píxeles por carácter: texto normal a 14 px, seminegrita a 14 px y la marca (20 px)
LETRA = 7.2
LETRA_SEMI = 7.8
LETRA_MARCA = 11.2
ICONO = 18  # un icono de Bootstrap Icons y su espacio
MARCA_MAX = 352  # .navbar .marca span { max-width: 22rem }
LOGO_MAX = 72  # .navbar .marca img { max-width: 4.5rem }
ENLACE = 16  # relleno de un nav-link
BOTON = 18 + ICONO + 14  # relleno y borde de un btn-sm, icono y flecha del desplegable
HUECO = 8  # gap-2
BARRA_DE_DESPLAZAMIENTO = 17
MARGEN = 24
MAS = ENLACE + 3 * LETRA + 14  # «Más» y su flecha

_OPCION = re.compile(r"<li\b.*?</li>", re.S)
_ETIQUETA = re.compile(r"<[^>]+>")
_CLASE_LI = re.compile(r'^<li\b([^>]*?)class="([^"]*)"', re.S)


@dataclass
class Barra:
    """Lo que ocupa la barra común fuera del menú del módulo."""

    empresa: str
    logo: float = 0  # anchura del logo en la barra (0: sin logo)
    seccion: str | None = None  # texto del selector de sección (None: no sale)
    usuario: str = ""

    def fija(self) -> float:
        marca = ICONO + HUECO + min(len(self.empresa) * LETRA_MARCA, MARCA_MAX) + HUECO
        if self.logo:
            marca += min(self.logo, LOGO_MAX) + HUECO
        derecha = BOTON + len(self.usuario) * LETRA
        if self.seccion is not None:
            derecha += BOTON + len(self.seccion) * LETRA + HUECO
        return 32 + marca + HUECO + derecha + BARRA_DE_DESPLAZAMIENTO + MARGEN


@lru_cache(maxsize=8)
def ancho_logo(ruta: str) -> float:
    """Anchura del logo a 28 px de alto (la máxima si no se puede leer)."""
    try:
        from PIL import Image

        with Image.open(ruta) as imagen:
            ancho, alto = imagen.size
        return min(28 * ancho / alto, LOGO_MAX)
    except Exception:  # noqa: BLE001 — sin el fichero, la estimación prudente
        return LOGO_MAX


def _texto(html: str) -> str:
    return " ".join(_ETIQUETA.sub(" ", html).split())


def ancho_opcion(html: str) -> float:
    return ENLACE + len(_texto(html)) * LETRA + html.count('class="bi ') * ICONO


def ancho_titulo(titulo: str) -> float:
    return 8 + 1 + 16 + 8 + len(titulo) * LETRA_SEMI


def caben(anchos: list[float], disponible: float) -> int:
    """Cuántas opciones caben en `disponible`: todas, o las primeras y el «Más»."""
    if sum(anchos) <= disponible:
        return len(anchos)
    usado, n = MAS, 0
    for ancho in anchos:
        if usado + ancho > disponible:
            break
        usado, n = usado + ancho, n + 1
    return n


def estilos() -> str:
    """Las reglas de las clases `mm-{anchura}-si`/`mm-{anchura}-no`, de menor a mayor anchura
    (la última que se cumple manda)."""
    return "\n".join(
        f"@media (min-width: {ancho}px) {{ .mm-{ancho}-no {{ display: none !important; }} "
        f".mm-{ancho}-si {{ display: block !important; }} }}"
        for ancho in PUNTOS
    )


def _visibilidad(visible_por_punto: list[bool], inicial: bool) -> str:
    """Clases para que algo se vea (o no) a partir de cada anchura de PUNTOS."""
    clases, actual = [] if inicial else ["d-none"], inicial
    for ancho, visible in zip(PUNTOS, visible_por_punto, strict=True):
        if visible != actual:
            clases.append(f"mm-{ancho}-{'si' if visible else 'no'}")
            actual = visible
    return " ".join(clases)


def _con_clases(li: str, clases: str) -> str:
    if not clases:
        return li
    if _CLASE_LI.match(li):
        return _CLASE_LI.sub(lambda m: f'<li{m.group(1)}class="{m.group(2)} {clases}"', li, 1)
    return li.replace("<li", f'<li class="{clases}"', 1)


def _en_desplegable(li: str) -> str:
    """La opción dentro del desplegable: el enlace pasa de nav-link a dropdown-item."""
    interior = re.sub(r"^<li\b[^>]*>|</li>$", "", li.strip(), flags=re.S)
    interior = re.sub(r'class="nav-link\b', 'class="dropdown-item', interior, count=1)
    return f"<li>{interior}</li>"


def repartir(opciones_html: str, titulo: str, barra: Barra) -> tuple[list[str], list[dict]]:
    """(opciones de la barra con sus clases, desplegables «Más» con sus clases y opciones)."""
    opciones = _OPCION.findall(opciones_html)
    anchos = [ancho_opcion(li) for li in opciones]
    fija = barra.fija() + ancho_titulo(titulo)
    cuantas = [caben(anchos, ancho - fija) for ancho in PUNTOS]
    en_barra = [
        _con_clases(li, _visibilidad([i < k for k in cuantas], inicial=True))
        for i, li in enumerate(opciones)
    ]
    desplegables = []
    for k in sorted({k for k in cuantas if k < len(opciones)}):
        activo = any(' active"' in li or " active " in li for li in opciones[k:])
        desplegables.append({
            "clases": _visibilidad([c == k for c in cuantas], inicial=False),
            "activo": activo,
            "opciones": [_en_desplegable(li) for li in opciones[k:]],
        })  # fmt: skip
    return en_barra, desplegables
