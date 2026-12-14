"""Proforma recibida del cliente: alta con su número y el interno PR, propuesta desde la
valorada propia y las condiciones de la obra, cruce con la valorada del mismo periodo
(desviación del mes y a origen; estado del cruce cambiable), facturada y cobros parciales."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from proformas import servicios
from proformas.models import ProformaRecibida

from .conftest import HOY

pytestmark = pytest.mark.django_db
D = Decimal


def _recibida(obra, valorada, actor, base, **datos):
    datos = {"numero_cliente": "C-2026/88", "fecha": HOY, "desde": valorada.periodo.desde,
             "hasta": valorada.periodo.hasta, "base": D(base), "pct_retencion": D("5"),
             "regimen_iva": "isp", "pct_iva": D("0"), **datos}  # fmt: skip
    proforma = ProformaRecibida(obra=obra, seccion=valorada.seccion, **datos)
    return servicios.registrar_recibida(proforma, actor)


def test_propuesta_desde_la_valorada_y_las_condiciones(valorada_propia, obra, empresa):
    empresa.pct_retencion_garantia = D("5")
    empresa.save()
    datos = servicios.propuesta_recibida(obra, valorada_propia.seccion)
    assert datos["valorada"] == valorada_propia
    assert (datos["desde"], datos["hasta"]) == (valorada_propia.periodo.desde,
                                                valorada_propia.periodo.hasta)  # fmt: skip
    assert datos["base"] == valorada_propia.importe_periodo
    assert (datos["pct_retencion"], datos["regimen_iva"], datos["pct_iva"]) == (
        D("5"), "isp", D("0"))  # fmt: skip
    obra.sin_isp = True
    assert servicios.propuesta_recibida(obra, valorada_propia.seccion)["pct_iva"] == D("21")


def test_alta_cruce_desviacion_y_cobros(valorada_propia, obra, usuario_con_rol, gerente):
    administracion = usuario_con_rol("Administración")
    with pytest.raises(PermissionDenied):  # Gerencia ve las recibidas; las lleva Administración
        _recibida(obra, valorada_propia, gerente, "100")
    valorado = valorada_propia.importe_periodo
    base = valorado - D("120.00")  # el cliente reconoce 120 € menos
    proforma = _recibida(obra, valorada_propia, administracion, base)
    seccion = valorada_propia.seccion
    assert proforma.numero == "-".join(
        x for x in ["PR", "001", obra.codigo, seccion.codigo if seccion else "", "01"] if x
    )
    assert proforma.retencion == (base * D("0.05")).quantize(D("0.01"))
    assert proforma.total == base - proforma.retencion and proforma.estado == "recibida"
    with pytest.raises(ValidationError, match="motivo"):
        servicios.cruzar(proforma, valorada_propia, ProformaRecibida.DISCUSION, administracion)
    servicios.cruzar(proforma, valorada_propia, ProformaRecibida.DISCUSION, administracion,
                     "Medición de techos discutida")  # fmt: skip
    proforma.refresh_from_db()
    assert (proforma.estado, proforma.estado_cruce) == ("cruzada", "discusion")
    desviacion = servicios.desviacion(proforma)
    assert (desviacion.mes, desviacion.origen) == (D("120.00"), D("120.00"))
    # Se regulariza: el estado del cruce cambia, la proforma sigue cruzada
    servicios.cruzar(proforma, valorada_propia, ProformaRecibida.REGULARIZA, administracion,
                     "Entra el mes siguiente")  # fmt: skip
    with pytest.raises(ValidationError, match="facturada"):
        servicios.registrar_cobro(proforma, D("10"), administracion)
    servicios.marcar_facturada_recibida(proforma, administracion, "F-2026-001")
    servicios.registrar_cobro(proforma, D("100"), administracion, HOY)
    proforma.refresh_from_db()
    assert proforma.estado == ProformaRecibida.COBRADA_PARCIAL
    with pytest.raises(ValidationError, match="supera lo pendiente"):
        servicios.registrar_cobro(proforma, proforma.total, administracion)
    servicios.registrar_cobro(proforma, proforma.total - D("100"), administracion)
    proforma.refresh_from_db()
    assert proforma.estado == ProformaRecibida.COBRADA
    assert servicios.facturado(obra) == base
    motivos = " ".join(h.history_change_reason or "" for h in proforma.history.all())
    assert "Cruce: En discusión" in motivos and "Cobrada" in motivos


def test_desviacion_a_origen_suma_los_meses(valorada_propia, obra, usuario_con_rol, gerente):
    from obras import produccion

    administracion = usuario_con_rol("Administración")
    p1 = _recibida(obra, valorada_propia, administracion, valorada_propia.importe_periodo
                   - D("50"))  # fmt: skip
    servicios.cruzar(p1, valorada_propia, ProformaRecibida.RECLAMADA, administracion, "Falta")
    v2 = produccion.abrir_valorada(obra, valorada_propia.seccion, gerente)
    lineas = {lv.linea.codigo: lv for lv in v2.lineas.select_related("linea")}
    produccion.medir(v2, {lineas["01.01"].pk: D("500")}, gerente)
    produccion.revisar(v2, gerente)
    v2 = produccion.aprobar(v2, gerente)
    p2 = _recibida(obra, v2, administracion, v2.importe_periodo - D("30"),
                   fecha=datetime.date(2027, 1, 31), numero_cliente="C-2027/01")  # fmt: skip
    p2 = servicios.cruzar(p2, v2, ProformaRecibida.CONFORME, administracion)
    assert p2.numero.endswith("-02")
    desviacion = servicios.desviacion(p2)
    assert (desviacion.mes, desviacion.origen) == (D("30.00"), D("80.00"))
    assert desviacion.valorado_origen == v2.importe_origen


def test_detalle_por_partida_solo_informativo(valorada_propia, obra, usuario_con_rol):
    administracion = usuario_con_rol("Administración")
    linea = obra.lineas.first()
    proforma = ProformaRecibida(obra=obra, seccion=valorada_propia.seccion, numero_cliente="X1",
                                fecha=HOY, desde=HOY, hasta=HOY, base=D("10"))  # fmt: skip
    servicios.registrar_recibida(
        proforma, administracion, [("Pintura paredes", D("6"), linea), ("Otros", D("4"), None)]
    )
    assert [(x.concepto, x.importe, x.linea) for x in proforma.lineas.all()] == [
        ("Pintura paredes", D("6.00"), linea), ("Otros", D("4.00"), None)]  # fmt: skip
