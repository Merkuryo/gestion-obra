"""Nada ensancha la página en pantallas estrechas (360, 540 y 768 px).

Sin navegador en los tests, se comprueba lo que lo causaría: la barra común se pliega por
debajo de lg, y en las plantillas no hay anchos fijos que no quepan en 360 px ni textos sin
corte («nowrap») fuera de un contenedor con desplazamiento propio."""

import re
from pathlib import Path

import pytest
from django.conf import settings

PLANTILLAS = Path(settings.BASE_DIR) / "templates"
ANCHO_MAXIMO_PX = 256  # 360 px menos los márgenes de la página y de una tarjeta
ANCHO = re.compile(r"(?<![-\w])(?:min-)?width:\s*([\d.]+)(rem|px|em)")
SIN_CORTE = re.compile(r"text-nowrap|white-space:\s*nowrap|flex-nowrap")
# Textos sin corte permitidos: dentro de tablas con desplazamiento propio (table-responsive) o
# botones cortos dentro de una fila que se parte
SIN_CORTE_PERMITIDO = {
    "componentes/_historial_filas.html": "fecha, en la tabla del historial (table-responsive)",
    "catalogos/_resultados_busqueda.html": "precio y unidad, en la tabla (table-responsive)",
    "presupuestos/_cabecera.html": "botones «Nuevo» y «Nueva», en una fila flexible",
}


def _plantillas():
    return sorted(PLANTILLAS.rglob("*.html"))


def test_ningun_ancho_fijo_que_no_quepa_en_360_px():
    demasiado = []
    for ruta in _plantillas():
        for valor, unidad in ANCHO.findall(ruta.read_text()):
            px = float(valor) * (16 if unidad in ("rem", "em") else 1)
            if px > ANCHO_MAXIMO_PX:
                demasiado.append(f"{ruta.relative_to(PLANTILLAS)}: {valor}{unidad}")
    assert demasiado == []


def test_textos_sin_corte_solo_donde_hay_desplazamiento():
    sin_permiso = []
    for ruta in _plantillas():
        nombre = str(ruta.relative_to(PLANTILLAS))
        if SIN_CORTE.search(ruta.read_text()) and nombre not in SIN_CORTE_PERMITIDO:
            sin_permiso.append(nombre)
    assert sin_permiso == []


@pytest.mark.django_db
def test_barra_comun_plegable(cliente_con_rol, empresa):
    from empresa.models import Seccion

    Seccion.objects.create(codigo="PYL", nombre="Pladur")
    html = cliente_con_rol("Gerencia").get("/terceros/").content.decode()
    barra = html[html.index('<nav class="navbar') : html.index("</nav>")]
    assert "navbar-expand-lg" in barra
    # El menú del módulo, dentro del desplegable, con su botón accesible
    assert 'class="collapse navbar-collapse order-lg-1" id="menu-modulo"' in barra
    assert 'aria-controls="menu-modulo"' in barra and 'aria-label="Menú del módulo"' in barra
    menu = barra[barra.index('id="menu-modulo"') :]
    assert 'href="/terceros/contactos/"' in menu
    # Sección y usuario: texto largo solo desde lg
    assert '<span class="d-lg-none">Todas</span>' in barra
    assert 'aria-label="Usuario: u_Gerencia"' in barra
    assert '<span class="d-none d-lg-inline"> u_Gerencia</span>' in barra
    # El nombre de la empresa se corta en vez de ensanchar
    assert "text-truncate" in barra


@pytest.mark.django_db
def test_sin_menu_de_modulo_no_hay_contenido_en_el_desplegable(cliente_con_rol, empresa):
    html = cliente_con_rol("Gerencia").get("/").content.decode()
    assert 'id="menu-modulo"></div>' in html  # el botón se oculta por CSS (:has)
    assert "nav.navbar:not(:has(#menu-modulo > *)) .navbar-toggler" in html
