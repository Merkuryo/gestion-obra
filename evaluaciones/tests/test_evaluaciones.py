"""Evaluación de subcontratas y proveedores: al terminar el contrato o el pedido, de 1 a 5 en
calidad, plazo, documentación y precio; media en la ficha y aviso en el comparativo por
debajo del umbral de la empresa."""

from decimal import Decimal

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError

from comparativos import servicios as comparativos
from comparativos.models import SUBCONTRATA
from compras.models import PedidoCompra
from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from evaluaciones import servicios
from obras.models import Obra

pytestmark = pytest.mark.django_db
D = Decimal
BIEN = {"calidad": 4, "plazo": 5, "documentacion": 3, "precio": 4}
MAL = {"calidad": 2, "plazo": 1, "documentacion": 3, "precio": 2}


def _terminar(obra):
    Obra.objects.filter(pk=obra.pk).update(estado=Obra.TERMINADA)
    obra.refresh_from_db()


def test_se_evalua_al_terminar_y_se_corrige(contrato, obra, gerente):
    assert not servicios.evaluable(contrato)
    with pytest.raises(ValidationError, match="al terminar"):
        servicios.evaluar(contrato, BIEN, gerente)
    _terminar(obra)
    contrato.refresh_from_db()
    assert servicios.pendientes(obra) == [contrato]
    with pytest.raises(ValidationError, match="plazo"):
        servicios.evaluar(contrato, {**BIEN, "plazo": 6}, gerente)
    evaluacion = servicios.evaluar(contrato, BIEN, gerente, "Limpios y puntuales")
    assert evaluacion.media == D("4.00") and evaluacion.tercero == contrato.subcontrata
    servicios.evaluar(contrato, {**BIEN, "precio": 2}, gerente)
    evaluacion.refresh_from_db()
    assert evaluacion.media == D("3.50") and evaluacion.history.count() == 2
    assert servicios.pendientes(obra) == []
    r = servicios.resumen(contrato.subcontrata)
    assert (r.numero, r.media) == (1, D("3.50"))
    assert dict(r.criterios)["Precio"] == D("2.00")


def test_pedido_recibido_y_sin_permiso(pedido, gerente, django_user_model):
    assert not servicios.evaluable(pedido)
    PedidoCompra.objects.filter(pk=pedido.pk).update(estado=PedidoCompra.RECIBIDO)
    pedido.refresh_from_db()
    usuario = django_user_model.objects.create_user("ot_eval", password="x")
    usuario.groups.add(Group.objects.get(name="Encargado"))
    with pytest.raises(PermissionDenied):
        servicios.evaluar(pedido, BIEN, usuario)
    evaluacion = servicios.evaluar(pedido, MAL, gerente)
    assert evaluacion.pedido == pedido and evaluacion.media == D("2.00")


def test_aviso_en_el_comparativo_por_debajo_del_umbral(contrato, obra, empresa, gerente):
    _terminar(obra)
    contrato.refresh_from_db()
    servicios.evaluar(contrato, MAL, gerente)  # media 2,00 < 3,00
    subcontrata = contrato.subcontrata
    assert "por debajo de 3,00" in servicios.aviso(subcontrata)
    Obra.objects.filter(pk=obra.pk).update(estado=Obra.EN_PRODUCCION)
    obra.refresh_from_db()
    linea = obra.lineas.get(codigo="01.02")
    comparativo = comparativos.crear(obra, SUBCONTRATA, linea.seccion, "Techos", gerente,
                                     [linea])  # fmt: skip
    pk = comparativo.lineas.get().pk
    oferta = comparativos.guardar_oferta(comparativo, subcontrata, {pk: D("2")}, gerente)
    fila = comparativos.comparar(comparativo).ofertas[0]
    assert fila.mejor and fila.avisos
    with pytest.raises(ValidationError, match="evaluación media"):
        comparativos.adjudicar(comparativo, oferta, gerente)
    with pytest.raises(ValidationError, match="reábrelo"):  # ya tiene su contrato aprobado
        comparativos.adjudicar(comparativo, oferta, gerente, "Única oferta")
    empresa.umbral_evaluacion = D("1.50")
    empresa.save()
    assert servicios.aviso(subcontrata) is None


def test_pantallas(client, contrato, obra, gerente):
    _terminar(obra)
    contrato.refresh_from_db()
    client.force_login(gerente)
    html = client.get(f"/subcontratas/{contrato.pk}/", **EN).content.decode()
    assert f"/subcontratas/{contrato.pk}/evaluar/" in html
    html = client.get(f"/subcontratas/{contrato.pk}/evaluar/", **EN).content.decode()
    _sin_ingles(html, "evaluar")
    assert 'name="calidad"' in html
    respuesta = client.post(f"/subcontratas/{contrato.pk}/evaluar/",
                            {**{k: str(v) for k, v in BIEN.items()}, "nota": "Bien"})  # fmt: skip
    assert respuesta.status_code == 302
    html = client.get(f"/terceros/{contrato.subcontrata.pk}/", **EN).content.decode()
    assert "Evaluaciones" in html and "4,00" in html
    _comprobar_pantalla(html, "Ficha del tercero con evaluaciones")
    # Incompleta: vuelve a la pantalla con el aviso
    html = client.post(f"/subcontratas/{contrato.pk}/evaluar/", {"calidad": "3"}).content.decode()
    assert "Puntúa de 1 a 5" in html
