"""Comparativo de ofertas: líneas con lo pendiente de asignar, comparación por línea y total
frente al coste estimado, adjudicación que crea el contrato de subcontrata o el pedido."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from comparativos import servicios
from comparativos.models import PROVEEDOR, SUBCONTRATA, Comparativo
from compras.models import PedidoCompra
from subcontratacion.models import ContratoSubcontrata

pytestmark = pytest.mark.django_db
D = Decimal


def _lineas(obra):
    return {linea.codigo: linea for linea in obra.lineas.all()}


@pytest.fixture
def otra(nuevo_tercero):
    return nuevo_tercero("Tabiques Demo SL", es_cliente=False, es_subcontrata=True)


@pytest.fixture
def comparativo(obra, subcontrata, otra, gerente):
    lineas = _lineas(obra)
    comparativo = servicios.crear(obra, SUBCONTRATA, lineas["01.01"].seccion, "Tabiquería",
                                  gerente, [lineas["01.01"], lineas["01.02"]])  # fmt: skip
    pks = {x.linea_contrato.codigo: x.pk for x in comparativo.lineas.all()}
    servicios.guardar_lineas(
        comparativo,
        {pks["01.01"]: (D("1000"), D("2.2")), pks["01.02"]: (D("200"), D("2.6"))},
        gerente,
    )
    servicios.guardar_oferta(comparativo, subcontrata, {pks["01.01"]: D("2"),
                                                        pks["01.02"]: D("3")}, gerente)  # fmt: skip
    servicios.guardar_oferta(comparativo, otra, {pks["01.01"]: D("2.1"),
                                                 pks["01.02"]: D("2.5")}, gerente)  # fmt: skip
    return comparativo


def test_numero_y_lineas_con_lo_pendiente_de_asignar(obra, contrato, gerente):
    """El contrato aprobado tiene 1000 de paredes y 100 de techos: queda 0 y 100."""
    lineas = _lineas(obra)
    comparativo = servicios.crear(obra, SUBCONTRATA, lineas["01.01"].seccion, "Techos",
                                  gerente, [lineas["01.01"], lineas["01.02"]])  # fmt: skip
    assert comparativo.numero.startswith("CO-")
    cantidades = {x.linea_contrato.codigo: x.cantidad for x in comparativo.lineas.all()}
    assert cantidades == {"01.01": D("0"), "01.02": D("100")}
    with pytest.raises(ValidationError, match="al menos una línea"):
        servicios.crear(obra, SUBCONTRATA, None, "Nada", gerente, [])


def test_comparacion_por_linea_total_y_estimado(comparativo):
    c = servicios.comparar(comparativo)
    assert c.estimado == D("2720.00")  # 1000 × 2,2 + 200 × 2,6
    sub, otra = c.ofertas
    assert (sub.total, otra.total) == (D("2600.00"), D("2600.00"))
    # Empate: la primera completa es la mejor; diferencias frente al estimado
    assert sub.diferencia_estimado == D("-120.00") and sub.pct_estimado == D("-4.41")
    assert [x.mejor for x in sub.celdas] == [True, False]
    assert [x.mejor for x in otra.celdas] == [False, True]
    assert sub.celdas[1].diferencia == D("80.00")  # 600 − 520


def test_adjudicar_crea_el_contrato_en_borrador(comparativo, subcontrata, gerente):
    oferta = comparativo.ofertas.get(tercero=subcontrata)
    comparativo = servicios.adjudicar(comparativo, oferta, gerente)
    assert comparativo.estado == Comparativo.ADJUDICADO
    contrato = comparativo.contrato
    assert contrato.estado == ContratoSubcontrata.BORRADOR and contrato.subcontrata == subcontrata
    asignado = {x.linea.codigo: (x.medicion, x.precio) for x in contrato.lineas.all()}
    assert asignado == {"01.01": (D("1000.000"), D("2.0000")),
                        "01.02": (D("200.000"), D("3.0000"))}  # fmt: skip
    with pytest.raises(ValidationError, match="Solo se anula un comparativo abierto"):
        servicios.anular(comparativo, gerente, "Otra")


def test_no_la_mas_barata_pide_motivo(comparativo, otra, gerente):
    pks = [x.pk for x in comparativo.lineas.all()]
    servicios.guardar_oferta(comparativo, otra, {pks[0]: D("2.1"), pks[1]: D("2.9")}, gerente)
    oferta = comparativo.ofertas.get(tercero=otra)
    with pytest.raises(ValidationError, match="di por qué"):
        servicios.adjudicar(comparativo, oferta, gerente)
    comparativo = servicios.adjudicar(comparativo, oferta, gerente, "Mejor plazo")
    assert comparativo.motivo == "Mejor plazo"


def test_oferta_incompleta_no_se_adjudica(comparativo, otra, gerente):
    pks = [x.pk for x in comparativo.lineas.all()]
    servicios.guardar_oferta(comparativo, otra, {pks[0]: D("1"), pks[1]: None}, gerente)
    oferta = comparativo.ofertas.get(tercero=otra)
    assert not next(f for f in servicios.comparar(comparativo).ofertas
                    if f.oferta == oferta).completa  # fmt: skip
    with pytest.raises(ValidationError, match="todas las líneas"):
        servicios.adjudicar(comparativo, oferta, gerente, "Por probar")
    with pytest.raises(ValidationError, match="Ya hay ofertas"):
        servicios.anadir_linea(comparativo, gerente, descripcion="Otra", cantidad=D("1"))


def test_proveedor_crea_el_pedido(obra, proveedor, placa, tarifa, gerente):
    comparativo = servicios.crear(obra, PROVEEDOR, None, "Placa de yeso", gerente)
    linea = servicios.anadir_linea(comparativo, gerente, articulo=placa, cantidad=D("100"))
    assert linea.coste_estimado == D("4.5000")  # la tarifa vigente más barata
    servicios.guardar_oferta(comparativo, proveedor, {linea.pk: D("4.2")}, gerente)
    oferta = comparativo.ofertas.get()
    comparativo = servicios.adjudicar(comparativo, oferta, gerente)
    pedido = comparativo.pedido
    assert pedido.estado == PedidoCompra.BORRADOR and pedido.proveedor == proveedor
    assert [(x.articulo, x.cantidad, x.precio) for x in pedido.lineas.all()] == [
        (placa, D("100.000"), D("4.2000"))]  # fmt: skip


def test_tercero_sin_el_papel_y_sin_permiso(comparativo, proveedor, gerente, django_user_model):
    from django.contrib.auth.models import Group

    pks = [x.pk for x in comparativo.lineas.all()]
    with pytest.raises(ValidationError, match="papel de subcontrata"):
        servicios.guardar_oferta(comparativo, proveedor, {pks[0]: D("1")}, gerente)
    usuario = django_user_model.objects.create_user("enc_comp", password="x")
    usuario.groups.add(Group.objects.get(name="Encargado"))
    with pytest.raises(PermissionDenied):
        servicios.anular(comparativo, usuario, "No")
    comparativo = servicios.anular(comparativo, gerente, "Se hace con personal propio")
    assert comparativo.estado == Comparativo.ANULADO


def test_adjudicar_a_quien_ya_tiene_contrato_en_borrador(obra, subcontrata, gerente):
    from subcontratacion import servicios as subcontratacion

    lineas = _lineas(obra)
    seccion = lineas["01.01"].seccion
    contrato = subcontratacion.crear_contrato(obra, seccion, subcontrata, gerente)
    subcontratacion.guardar_lineas(contrato, {lineas["01.01"].pk: (D("1000"), D("2"))}, gerente)
    comparativo = servicios.crear(obra, SUBCONTRATA, seccion, "Techos", gerente, [lineas["01.02"]])
    pk = comparativo.lineas.get().pk
    oferta = servicios.guardar_oferta(comparativo, subcontrata, {pk: D("2.4")}, gerente)
    comparativo = servicios.adjudicar(comparativo, oferta, gerente)
    assert comparativo.contrato == contrato
    assert sorted(contrato.lineas.values_list("linea__codigo", flat=True)) == ["01.01", "01.02"]
