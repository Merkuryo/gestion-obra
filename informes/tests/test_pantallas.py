"""Pantallas de informes: cuadro de mando e informes con filtros, Excel y PDF; en español y a
360 px."""

import pytest

from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from informes.servicios import INFORMES

pytestmark = pytest.mark.django_db


def test_cuadro_e_informes(client, obra, valorada_propia, pedido, contrato, gerente):
    client.force_login(gerente)
    assert 'href="/informes/"' in client.get("/").content.decode()
    html = client.get("/informes/", **EN).content.decode()
    _sin_ingles(html, "cuadro de mando")
    _comprobar_pantalla(html, "Cuadro de mando")
    assert "Obras en curso" in html and "Tesorería prevista" in html
    for informe in INFORMES:
        url = f"/informes/{informe.clave}/"
        html = client.get(url, **EN).content.decode()
        _sin_ingles(html, f"informe {informe.clave}")
        _comprobar_pantalla(html, f"Informe {informe.titulo}")
        assert informe.titulo in html
        respuesta = client.get(url + "?formato=xlsx")
        assert respuesta["Content-Type"].startswith("application/vnd.openxmlformats")
        html = client.get(url + "?formato=pdf&html=1").content.decode()
        assert "<table>" in html and "<!doctype html>" in html


def test_filtro_por_obra(client, obra, valorada_propia, gerente):
    client.force_login(gerente)
    html = client.get(f"/informes/horas/?obra={obra.pk}").content.decode()
    assert obra.nombre in html
    html = client.get("/informes/obras/?estado=cerrada").content.decode()
    assert "No hay nada que enseñar" in html
