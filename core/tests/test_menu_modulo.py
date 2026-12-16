"""Menú del módulo en la barra común: lo que no cabe en cada anchura pasa al desplegable «Más»
(sin JavaScript: anchuras estimadas en el servidor y clases por anchura)."""

import re

import pytest

from core import menu_modulo
from core.menu_modulo import PUNTOS, Barra, caben, repartir

BARRA = Barra(empresa="Construcciones Ejemplo", seccion="Todas las secciones",
              usuario="Marta Ejemplo Soler")  # fmt: skip


def _opciones(*textos, activo=None):
    return "\n".join(
        f'<li class="nav-item"><a class="nav-link{" active" if t == activo else ""}" '
        f'href="/{i}/">{t}</a></li>'
        for i, t in enumerate(textos)
    )


def _visible(clases: str, ancho: int, inicial: bool) -> bool:
    """¿Se ve con estas clases en una pantalla de `ancho` px (barra desplegada)?"""
    visible = inicial and "d-none" not in clases.split()
    for punto in PUNTOS:
        if punto > ancho:
            break
        if f"mm-{punto}-no" in clases:
            visible = False
        if f"mm-{punto}-si" in clases:
            visible = True
    return visible


def test_caben_todas_o_las_primeras_y_el_mas():
    assert caben([100, 100, 100], 300) == 3
    assert caben([100, 100, 100], 200 + menu_modulo.MAS) == 2  # dos y el «Más»
    assert caben([100, 100, 100], 199 + menu_modulo.MAS) == 1
    assert caben([100, 100, 100], 50) == 0


def test_lo_que_no_cabe_va_al_mas_y_en_pantallas_anchas_cabe_todo():
    textos = ["Cuadro de mando", "Resultado por obra", "Por subcontrata", "Producción mensual",
              "Cobros y pagos", "Personal y horas", "Presupuestos"]  # fmt: skip
    en_barra, desplegables = repartir(_opciones(*textos), "Informes", BARRA)
    assert len(en_barra) == len(textos)
    clases = [re.search(r'class="nav-item ?([^"]*)"', li).group(1) for li in en_barra]
    for ancho in (1280, 1366):
        visibles = [t for t, c in zip(textos, clases, strict=True) if _visible(c, ancho, True)]
        mas = [d for d in desplegables if _visible(d["clases"], ancho, False)]
        # Las primeras en la barra y las demás, una sola vez, en un solo «Más»
        assert 0 < len(visibles) < len(textos), ancho
        assert visibles == textos[: len(visibles)]
        assert len(mas) == 1
        en_mas = [re.search(r">([^<]+)</a>", li).group(1) for li in mas[0]["opciones"]]
        assert en_mas == textos[len(visibles) :]
        assert all('class="dropdown-item' in li for li in mas[0]["opciones"])
    # Cuanto más ancha la pantalla, más opciones en la barra
    cuantas = [sum(_visible(c, a, True) for c in clases) for a in PUNTOS]
    assert cuantas == sorted(cuantas) and cuantas[-1] == len(textos)
    assert not any(_visible(d["clases"], PUNTOS[-1], False) for d in desplegables)


def test_por_debajo_de_lg_todo_va_en_lista_y_sin_mas():
    en_barra, desplegables = repartir(_opciones(*"abcdefghij"), "Banco de precios", BARRA)
    assert all(_visible(re.search(r'class="([^"]*)"', li).group(1), 800, True) for li in en_barra)
    assert all(d["clases"].startswith("d-none") for d in desplegables)


def test_el_mas_se_marca_si_lleva_la_opcion_activa():
    textos = [f"Opción larga número {n}" for n in range(8)]
    for activo in (textos[0], textos[-1]):
        _, desplegables = repartir(_opciones(*textos, activo=activo), "Costes", BARRA)
        assert desplegables
        for d in desplegables:
            assert d["activo"] == any(f">{activo}<" in li for li in d["opciones"])


def test_con_pocas_opciones_no_hay_mas():
    corta = Barra(empresa="Demo", usuario="Ana")
    en_barra, desplegables = repartir(_opciones("Terceros", "Contactos"), "Terceros", corta)
    assert desplegables == []
    assert all('class="nav-item"' in li for li in en_barra)


def test_un_nombre_de_empresa_largo_deja_menos_sitio():
    textos = ["Coste hora", "Cierres mensuales", "Análisis", "Simulador", "Gastos de estructura"]
    corta = Barra(empresa="Demo", usuario="Ana")
    larga = Barra(empresa="Construcciones y Reformas Integrales del Ejemplo Norte SL",
                  seccion="PYL · Pladur y techos", usuario="Marta Ejemplo Soler")  # fmt: skip
    assert larga.fija() > corta.fija()
    _, con_larga = repartir(_opciones(*textos), "Costes", larga)
    _, con_corta = repartir(_opciones(*textos), "Costes", corta)
    assert len(con_larga) >= len(con_corta)


def test_estilos_de_menor_a_mayor_anchura():
    css = menu_modulo.estilos()
    anchos = [int(a) for a in re.findall(r"min-width: (\d+)px", css)]
    assert anchos == sorted(anchos) == list(PUNTOS)
    assert ".mm-1280-no { display: none !important; }" in css


@pytest.mark.django_db
def test_informes_en_la_barra_con_mas(cliente_con_rol, empresa):
    html = cliente_con_rol("Gerencia").get("/informes/").content.decode()
    barra = html[html.index('id="menu-modulo"') : html.index("</nav>")]
    assert 'ms-2 ps-3 me-2">Informes</span>' in barra
    assert 'class="navbar-nav"' in barra and "nav-pills" not in barra
    assert 'class="nav-link dropdown-toggle' in barra and ">Más</a>" in barra
    assert ".mm-1280-no" in html  # las reglas, en el estilo de la página


@pytest.mark.django_db
def test_todos_los_menus_de_modulo_usan_el_componente():
    from pathlib import Path

    from django.conf import settings

    plantillas = Path(settings.BASE_DIR) / "templates"
    propias = {"base.html", "_menu_modulo.html"}
    sueltos = [str(r.relative_to(plantillas)) for r in plantillas.rglob("*.html")
               if "navbar-nav" in r.read_text() and r.name not in propias]  # fmt: skip
    assert sueltos == []
