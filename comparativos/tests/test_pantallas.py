"""Pantallas del comparativo: alta con las líneas de contrato, ficha con la tabla y las
ofertas, adjudicar; en español y a 360 px; sin permiso, no se ve."""

from decimal import Decimal

import pytest
from django.contrib.auth.models import Group

from comparativos.models import Comparativo
from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles

pytestmark = pytest.mark.django_db
D = Decimal


def test_alta_ofertas_y_adjudicar(client, obra, gerente, subcontrata):
    client.force_login(gerente)
    html = client.get(f"/obras/{obra.pk}/?pestana=subcontratas").content.decode()
    assert f"/obras/{obra.pk}/comparativos/" in html
    html = client.get(f"/obras/{obra.pk}/comparativos/", **EN).content.decode()
    _sin_ingles(html, "lista de comparativos")
    _comprobar_pantalla(html, "Comparativos de la obra")
    html = client.get(f"/obras/{obra.pk}/comparativos/nuevo/", **EN).content.decode()
    _sin_ingles(html, "nuevo comparativo")
    assert "Qué se pide" in html
    lineas = [str(x.pk) for x in obra.lineas.all()]
    respuesta = client.post(
        f"/obras/{obra.pk}/comparativos/nuevo/",
        {"tipo": "subcontrata", "seccion": "", "descripcion": "Tabiquería", "lineas": lineas},
    )
    comparativo = Comparativo.objects.get()
    assert respuesta.url == f"/comparativos/{comparativo.pk}/"
    precios = {f"precio_{x.pk}": "2,5" for x in comparativo.lineas.all()}
    client.post(f"/comparativos/{comparativo.pk}/oferta/",
                {"tercero": str(subcontrata.pk), "fecha": "2026-12-01", **precios})  # fmt: skip
    html = client.get(f"/comparativos/{comparativo.pk}/", **EN).content.decode()
    _sin_ingles(html, "ficha del comparativo")
    _comprobar_pantalla(html, "Ficha del comparativo")
    assert "Yesos Prueba SL" in html and "3.000,00" in html  # 1200 × 2,5
    oferta = comparativo.ofertas.get()
    respuesta = client.post(f"/comparativos/{comparativo.pk}/adjudicar/{oferta.pk}/")
    comparativo.refresh_from_db()
    assert comparativo.estado == Comparativo.ADJUDICADO
    assert respuesta.url == f"/subcontratas/contratos/{comparativo.contrato_id}/" or (
        str(comparativo.contrato_id) in respuesta.url
    )


def test_sin_permiso_no_se_ve(client, obra, gerente, django_user_model):
    usuario = django_user_model.objects.create_user("enc_pant_comp", password="x")
    usuario.groups.add(Group.objects.get(name="Encargado"))
    client.force_login(usuario)
    assert client.get(f"/obras/{obra.pk}/comparativos/").status_code == 404
