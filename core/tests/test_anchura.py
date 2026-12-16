"""Nada ensancha la página en pantallas estrechas (360, 540 y 768 px).

Sin navegador en los tests, se comprueba lo que lo causaría: la barra común se pliega por
debajo de lg, y en las plantillas no hay anchos fijos que no quepan en 360 px ni textos sin
corte («nowrap») fuera de un contenedor con desplazamiento propio."""

import re
from html.parser import HTMLParser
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
    "base.html": "cifras de las tablas (td.cifra): con desplazamiento o apiladas en el móvil",
    "componentes/_historial_filas.html": "fecha, en la tabla del historial (table-responsive)",
    "catalogos/_resultados_busqueda.html": "precio y unidad, en la tabla (table-responsive)",
    "presupuestos/_cabecera.html": "botones «Nuevo» y «Nueva», en una fila flexible",
    "presupuestos/pdf/_estilo.html": "cifras de un documento A4 (el PDF), no una pantalla",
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


# Filas flexibles que no se parten: la barra común (se pliega por debajo de lg) y la cabecera
# del árbol del presupuesto (solo desde md)
FILA_SIN_PARTIR_PERMITIDA = {"base.html", "presupuestos/_arbol.html"}


def test_filas_flexibles_se_parten_en_pantallas_estrechas():
    """Una fila «d-flex» con varios botones o un título largo pasa de 360 px si no se parte:
    lleva «flex-wrap» (o es una columna, o reparte a los extremos un título y una cifra)."""
    sin_partir = []
    for ruta in _plantillas():
        nombre = str(ruta.relative_to(PLANTILLAS))
        if nombre in FILA_SIN_PARTIR_PERMITIDA or "/pdf/" in nombre:
            continue
        for clases in re.findall(r'class="([^"]*)"', ruta.read_text()):
            clases = set(clases.split())
            if "d-flex" in clases and not clases & {"flex-wrap", "flex-column", "flex-nowrap",
                                                    "justify-content-between"}:  # fmt: skip
                sin_partir.append(nombre)
    assert sin_partir == []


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


def test_las_cifras_de_las_tablas_no_se_parten():
    base = (PLANTILLAS / "base.html").read_text()
    assert "td.cifra { white-space: nowrap; }" in base
    # en el móvil, la tabla apilada vuelve a partir (cada celda lleva su etiqueta delante)
    assert re.search(r"\.tabla-apilada td \{[^}]*white-space: normal", base)


@pytest.mark.django_db
def test_sin_menu_de_modulo_no_hay_contenido_en_el_desplegable(cliente_con_rol, empresa):
    html = cliente_con_rol("Gerencia").get("/").content.decode()
    assert 'id="menu-modulo"></div>' in html  # el botón se oculta por CSS (:has)
    assert "nav.navbar:not(:has(#menu-modulo > *)) .navbar-toggler" in html


# ── Pantallas con datos: sin tablas que ensanchen la página ────────────────────


class _Tablas(HTMLParser):
    """Las tablas de una página: sus clases y, por fila, si cada celda con contenido lleva su
    etiqueta (data-etiqueta) para verse apilada."""

    def __init__(self):
        super().__init__()
        self.tablas, self.anchos, self._celda = [], [], None

    def handle_starttag(self, etiqueta, atributos):
        atributos = dict(atributos)
        estilo = atributos.get("style") or ""
        for valor, unidad in ANCHO.findall(estilo):
            px = float(valor) * (16 if unidad in ("rem", "em") else 1)
            if px > ANCHO_MAXIMO_PX:
                self.anchos.append(estilo)
        if etiqueta == "table":
            self.tablas.append({"clases": (atributos.get("class") or "").split(), "filas": []})
        elif etiqueta == "tr" and self.tablas:
            self.tablas[-1]["filas"].append([])
        elif etiqueta == "td" and self.tablas and self.tablas[-1]["filas"]:
            self._celda = {"etiqueta": "data-etiqueta" in atributos, "texto": "",
                           "colspan": "colspan" in atributos, "accion": False}  # fmt: skip
            self.tablas[-1]["filas"][-1].append(self._celda)
        elif etiqueta in ("a", "button") and self._celda is not None:
            self._celda["accion"] = True  # un botón o un enlace se explica solo

    def handle_data(self, texto):
        if self._celda is not None:
            self._celda["texto"] += texto.strip()

    def handle_endtag(self, etiqueta):
        if etiqueta == "td":
            self._celda = None


def _comprobar_pantalla(html, nombre):
    """Toda tabla se apila por debajo de md; en cada fila, solo la primera celda con texto (el
    título de la fila) puede ir sin etiqueta; ningún ancho fijo pasa de lo que cabe."""
    lector = _Tablas()
    lector.feed(html)
    assert lector.tablas, f"{nombre}: sin tablas que comprobar"
    assert lector.anchos == [], f"{nombre}: anchos fijos {lector.anchos}"
    for tabla in lector.tablas:
        assert "tabla-apilada" in tabla["clases"], f"{nombre}: tabla sin apilar {tabla['clases']}"
        for fila in tabla["filas"]:
            con_texto = [c for c in fila if c["texto"] and not c["colspan"] and not c["accion"]]
            sin_etiqueta = [c["texto"][:40] for c in con_texto[1:] if not c["etiqueta"]]
            assert sin_etiqueta == [], f"{nombre}: celdas sin etiqueta {sin_etiqueta}"


@pytest.fixture
def datos_del_asistente(usuario_con_rol, empresa):
    """Un token, varias llamadas y una propuesta de descompuesto con varias líneas (inventados)."""
    from datetime import date
    from decimal import Decimal

    from catalogos import servicios as catalogos
    from catalogos.models import Recurso
    from conector import propuestas, tokens
    from conector.models import LlamadaMCP, Propuesta

    gerente = usuario_con_rol("Gerencia")
    token, _ = tokens.crear(gerente, "Portátil de la oficina técnica", 90, gerente)
    tokens.crear(gerente, "Equipo de sobremesa", 0, gerente)
    for n in range(3):
        LlamadaMCP.objects.create(usuario=gerente, token=token, herramienta="proponer_descompuesto",
                                  argumentos='{"codigo": "REV-020", "lineas": [{"recurso_id": 1,'
                                             ' "rendimiento": "0.36"}, {"codigo": "MT-YESO-GRUESO"'
                                             ', "precio": "0.126"}]}',
                                  resultado=LlamadaMCP.BIEN, duracion_ms=120 + n)  # fmt: skip
    oficial = Recurso.objects.create(banco=catalogos.banco_propio(), codigo="MO-OFICIAL-1",
                                     tipo=Recurso.MANO_OBRA, unidad="h",
                                     resumen="Oficial de primera de albañilería",
                                     precio=Decimal("22.50"),
                                     fecha_precio=date(2026, 11, 24))  # fmt: skip
    lineas = [{"recurso_id": oficial.pk, "rendimiento": "0.36"}]
    lineas += [{"codigo": f"MT-YESO-{n}", "tipo": "material", "unidad": "kg",
                "resumen": "Yeso grueso de fraguado controlado para guarnecido (saco 20 kg)",
                "precio": "0.126", "fecha_precio": "2026-12-07",
                "fuente_precio": "Tarifa publicada por un almacén de materiales de la zona, "
                                 "precio sin IVA del saco de 20 kg; confirmar con el proveedor",
                "rendimiento": "12", "merma_pct": "5"} for n in range(3)]  # fmt: skip
    propuesta = propuestas.crear(gerente, Propuesta.DESCOMPUESTO, {
        "codigo": "REV-020", "unidad": "m2", "resumen": "Guarnecido y enlucido de yeso",
        "lineas": lineas}, explicacion="Rendimientos estimados.")  # fmt: skip
    return gerente, propuesta


@pytest.mark.django_db
def test_pantallas_del_asistente_con_datos_caben_en_360_px(client, datos_del_asistente):
    from conector import propuestas

    gerente, propuesta = datos_del_asistente
    client.force_login(gerente)
    pantallas = {
        "Mi perfil": "/perfil/",
        "Conexiones del asistente": "/ajustes/conexiones/",
        "Propuestas del banco": "/banco/propuestas/",
        "Propuesta pendiente (editable)": f"/propuestas/{propuesta.pk}/",
    }
    for nombre, url in pantallas.items():
        respuesta = client.get(url)
        assert respuesta.status_code == 200, nombre
        _comprobar_pantalla(respuesta.content.decode(), nombre)
    propuestas.aceptar(propuesta, gerente)
    for nombre, url in {"Propuesta aceptada": f"/propuestas/{propuesta.pk}/",
                        "Propuestas resueltas": "/banco/propuestas/"}.items():  # fmt: skip
        _comprobar_pantalla(client.get(url).content.decode(), nombre)
