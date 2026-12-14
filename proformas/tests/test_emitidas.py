"""Proforma emitida a una subcontrata: solo desde su valorada aprobada; borrador → emitida
(número PF definitivo, importes y datos congelados) → facturada → pagada; anulada con motivo
sin reutilizar el número; retención sobre la base; IVA o ISP con su leyenda."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from proformas import servicios
from proformas.models import LEYENDA_ISP, ProformaEmitida
from subcontratacion import valoradas

from .conftest import HOY

pytestmark = pytest.mark.django_db
D = Decimal


def test_importes_con_isp_y_con_iva():
    p = ProformaEmitida(base=D("1000"), pct_retencion=D("5"), regimen_iva="isp",
                        pct_iva=D("21"))  # fmt: skip
    servicios.calcular_importes(p)
    assert (p.retencion, p.iva, p.total) == (D("50.00"), D("0.00"), D("950.00"))
    p.regimen_iva, p.pct_iva = "general", D("21")
    servicios.calcular_importes(p)
    assert (p.retencion, p.iva, p.total) == (D("50.00"), D("210.00"), D("1160.00"))
    p.base, p.pct_retencion = D("700.00"), D("5")
    servicios.calcular_importes(p)
    assert (p.retencion, p.iva, p.total) == (D("35.00"), D("147.00"), D("812.00"))


def test_solo_desde_una_valorada_aprobada(contrato, gerente):
    valorada = valoradas.abrir_valorada(contrato, gerente, hoy=HOY)
    with pytest.raises(ValidationError, match="aprobada"):
        servicios.preparar_emitida(valorada, gerente)


def test_de_borrador_a_pagada(valorada_sub, gerente, usuario_con_rol):
    administracion = usuario_con_rol("Administración")
    proforma = servicios.preparar_emitida(valorada_sub, administracion)
    assert (proforma.estado, proforma.numero, proforma.base) == ("borrador", "", D("700.00"))
    assert (proforma.retencion, proforma.iva, proforma.total) == (D("35.00"), D("0.00"),
                                                                  D("665.00"))  # fmt: skip
    with pytest.raises(ValidationError, match="ya tiene proforma"):
        servicios.preparar_emitida(valorada_sub, administracion)
    with pytest.raises(PermissionDenied):  # Administración prepara; emite Gerencia
        servicios.emitir(proforma, administracion)
    proforma = servicios.emitir(proforma, gerente, hoy=HOY)
    contrato = valorada_sub.contrato
    esperado = "-".join(
        x
        for x in [
            "PF",
            "001",
            contrato.obra.codigo,
            contrato.seccion.codigo if contrato.seccion else "",
            contrato.subcontrata.codigo_subcontrata,
            "01",
        ]
        if x
    )
    assert proforma.numero == esperado and proforma.fecha == HOY
    assert proforma.datos_subcontrata["razon_social"] == "Yesos Prueba SL"
    assert proforma.datos_empresa["razon_social"] == "Construcciones Ejemplo SL"
    assert proforma.retencion_acumulada == D("35.00")
    with pytest.raises(ValidationError):
        servicios.marcar_pagada(proforma, administracion)
    servicios.marcar_facturada_emitida(proforma, administracion, "F-12")
    servicios.marcar_pagada(proforma, administracion, HOY)
    proforma.refresh_from_db()
    assert (proforma.estado, proforma.factura_subcontrata) == ("pagada", "F-12")
    assert servicios.coste_subcontratas(contrato.obra) == D("700.00")
    with pytest.raises(ValidationError):  # pagada: ya no se anula
        servicios.anular_emitida(proforma, gerente, "Error")


def test_anulada_no_reutiliza_el_numero(valorada_sub, gerente):
    primera = servicios.emitir(servicios.preparar_emitida(valorada_sub, gerente), gerente)
    with pytest.raises(ValidationError, match="por qué"):
        servicios.anular_emitida(primera, gerente, " ")
    servicios.anular_emitida(primera, gerente, "Importe mal")
    assert servicios.coste_subcontratas(valorada_sub.contrato.obra) == D("0")
    segunda = servicios.emitir(servicios.preparar_emitida(valorada_sub, gerente), gerente)
    assert primera.numero.endswith("-01") and segunda.numero.endswith("-02")
    primera.refresh_from_db()
    assert primera.estado == "anulada" and primera.numero.endswith("-01")


def test_permisos(valorada_sub, usuario_con_rol):
    for rol in ("Oficina técnica", "Jefe de obra", "Encargado"):
        with pytest.raises(PermissionDenied):
            servicios.preparar_emitida(valorada_sub, usuario_con_rol(rol))


def test_pdf_con_la_leyenda_isp(valorada_sub, gerente, client):
    proforma = servicios.emitir(servicios.preparar_emitida(valorada_sub, gerente), gerente)
    client.force_login(gerente)
    html = client.get(f"/proformas/emitidas/{proforma.pk}/proforma.pdf?html=1").content.decode()
    assert proforma.numero in html and LEYENDA_ISP[:40] in html and "665,00" in html
    assert "Retención de garantía 5 %" in html


def test_iva_de_la_obra(enviado, gerente, empresa, subcontrata):
    """El tipo de IVA va por obra: se copia del presupuesto al aceptar y lo usan las proformas
    con IVA (con ISP, 0 %)."""
    from obras import servicios as servicios_obras
    from obras.tests.test_aceptar import _nueva
    from subcontratacion import servicios as contratos

    assert enviado.tipo_iva == 21  # el de la empresa al crearlo
    enviado.tipo_iva = 10
    enviado.save()
    obra = servicios_obras.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    assert obra.tipo_iva == 10
    obra.sin_isp = True
    obra.save()
    contrato = contratos.crear_contrato(obra, obra.lineas.first().seccion, subcontrata, gerente)
    linea = obra.lineas.get(codigo="01.01")
    contratos.guardar_lineas(contrato, {linea.pk: (D("100"), D("2"))}, gerente)
    contratos.aprobar_contrato(contrato, gerente)
    valorada = valoradas.abrir_valorada(contrato, gerente, hoy=HOY)
    valoradas.medir(valorada, {valorada.lineas.get().pk: D("50")}, gerente)
    valoradas.revisar(valorada, gerente)
    valorada = valoradas.aprobar(valorada, gerente)
    proforma = servicios.preparar_emitida(valorada, gerente)
    assert (proforma.regimen_iva, proforma.pct_iva, proforma.base, proforma.iva) == (
        "general", D("10"), D("100.00"), D("10.00"))  # fmt: skip
    assert servicios.pct_iva("isp", obra) == 0
