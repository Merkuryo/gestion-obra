"""Pagos y tesorería: vencimientos de cobros y pagos según las condiciones, bloqueo del pago a
una subcontrata con la documentación en rojo (Gerencia lo levanta con motivo), facturas con
diferencias bloqueadas, retenciones pendientes con su fecha y la previsión por periodos."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from cae.models import DocumentoCAE
from compras import servicios as compras
from compras.tests.conftest import cantidades
from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from proformas import servicios as proformas
from proformas.models import ProformaRecibida
from tesoreria import servicios

pytestmark = pytest.mark.django_db
D = Decimal
HOY = datetime.date(2026, 12, 10)


def _facturada(valorada_sub, gerente):
    proforma = proformas.preparar_emitida(valorada_sub, gerente)
    proforma = proformas.emitir(proforma, gerente, hoy=HOY)
    return proformas.marcar_facturada_emitida(proforma, gerente, "FS-1")


def test_pago_bloqueado_por_documentacion_y_levantado_por_gerencia(valorada_sub, gerente,
                                                                    usuario_con_rol):  # fmt: skip
    contrato = valorada_sub.contrato
    contrato.plazo_pago_dias = 30
    contrato.save(update_fields=["plazo_pago_dias"])
    proforma = _facturada(valorada_sub, gerente)
    assert servicios.vence_pago(proforma) == datetime.date(2027, 1, 9)  # 10/12 + 30 días
    DocumentoCAE.objects.filter(tercero=contrato.subcontrata, tipo__bloquea_entrada=True)[
        :1
    ].get().delete()
    faltan = servicios.bloqueo_pago(proforma)
    assert faltan and "(bloquea)" in faltan[0]
    with pytest.raises(ValidationError, match="Pago bloqueado"):
        proformas.marcar_pagada(proforma, gerente, HOY)
    pago = next(v for v in servicios.pagos(HOY) if v.proforma_emitida == proforma)
    assert pago.bloqueo == faltan and pago.importe == D("665.00")
    administracion = usuario_con_rol("Administración")
    with pytest.raises(PermissionDenied):
        servicios.levantar_bloqueo(proforma, administracion, "Urgente")
    with pytest.raises(ValidationError, match="por qué"):
        servicios.levantar_bloqueo(proforma, gerente, " ")
    levantado = servicios.levantar_bloqueo(proforma, gerente, "Renovación ya presentada")
    assert levantado.faltaba == faltan and levantado.levantado_por == gerente
    pago = next(v for v in servicios.pagos(HOY) if v.proforma_emitida == proforma)
    assert pago.bloqueo == [] and pago.levantado == "Renovación ya presentada"
    assert proformas.marcar_pagada(proforma, gerente, HOY).estado == "pagada"


def test_cobros_retenciones_y_prevision(valorada_propia, valorada_sub, obra, gerente,
                                        usuario_con_rol):  # fmt: skip
    obra.plazo_pago_dias, obra.dias_pago_fijos = 60, ""
    obra.fecha_fin_prevista, obra.meses_devolucion_retencion = datetime.date(2027, 6, 30), 6
    obra.save()
    administracion = usuario_con_rol("Administración")
    recibida = proformas.registrar_recibida(ProformaRecibida(
        obra=obra, seccion=valorada_propia.seccion, numero_cliente="C-1", fecha=HOY,
        desde=valorada_propia.periodo.desde, hasta=valorada_propia.periodo.hasta,
        base=D("1000"), pct_retencion=D("5"), regimen_iva="isp", pct_iva=D("0")),
        administracion)  # fmt: skip
    cobro = next(v for v in servicios.cobros() if v.url.endswith(f"/{recibida.pk}/"))
    assert cobro.fecha == datetime.date(2027, 2, 8) and cobro.importe == D("950.00")
    _facturada(valorada_sub, gerente)
    retenciones = {(r.tipo, r.tercero.pk): r for r in servicios.retenciones()}
    del_cliente = retenciones[(servicios.COBRO, obra.cliente_id)]
    assert del_cliente.importe == D("50.00")
    assert del_cliente.devolucion == datetime.date(2027, 12, 30)  # final previsto + 6 meses
    a_subcontrata = retenciones[(servicios.PAGO, valorada_sub.contrato.subcontrata_id)]
    assert a_subcontrata.importe == D("35.00")
    assert a_subcontrata.devolucion == datetime.date(2028, 6, 30)  # + 12 meses del contrato
    lista = servicios.vencimientos(gerente, HOY)
    periodos = servicios.prevision(lista, HOY, "mes", 6)
    febrero = next(p for p in periodos if p.nombre == "febrero 2027")
    assert febrero.cobros == D("950.00")
    assert periodos[-1].acumulado == sum((p.saldo for p in periodos), D("0"))
    semanas = servicios.prevision(lista, HOY, "semana", 8)
    assert semanas[1].desde == HOY and semanas[1].hasta == datetime.date(2026, 12, 13)


def test_factura_con_diferencias_no_se_paga(pedido, proveedor, gerente):
    albaran, _ = compras.registrar_albaran(pedido, "A-1", HOY, cantidades(pedido, "10"), gerente)
    factura = compras.registrar_factura(proveedor, "F-1", HOY, [albaran], gerente)
    linea = factura.lineas.get()
    compras.guardar_lineas_factura(factura, {linea.pk: (D("10"), D("5"))}, gerente)
    pago = next(v for v in servicios.pagos(HOY) if v.concepto == "Factura F-1")
    assert pago.bloqueo and "sin aceptar" in pago.bloqueo[0]
    assert pago.fecha == datetime.date(2027, 1, 10)  # 10/12 + 30 días, día fijo 10


def test_pantalla_de_tesoreria(valorada_sub, gerente, usuario_con_rol, client):
    proforma = _facturada(valorada_sub, gerente)
    DocumentoCAE.objects.filter(tercero=proforma.contrato.subcontrata).delete()
    client.force_login(gerente)
    for url in ("/tesoreria/", "/tesoreria/?por=mes", "/tesoreria/?ver=bloqueados"):
        respuesta = client.get(url, **EN)
        assert respuesta.status_code == 200
        html = respuesta.content.decode()
        _sin_ingles(html, f"tesorería {url}")
        _comprobar_pantalla(html, f"tesorería {url}")
    assert "Bloqueado" in html and "Levantar" in html and proforma.numero in html
    respuesta = client.post(f"/tesoreria/levantar/{proforma.pk}/",
                            {"motivo": "Pago pactado", "volver": "/tesoreria/"})  # fmt: skip
    assert respuesta.url == "/tesoreria/"
    assert "Bloqueo levantado: Pago pactado" in client.get("/tesoreria/").content.decode()
    client.force_login(usuario_con_rol("Administración"))
    html = client.get("/tesoreria/").content.decode()
    assert proforma.numero in html and "Levantar" not in html
    client.force_login(usuario_con_rol("Encargado"))
    assert client.get("/tesoreria/").status_code == 403


def test_cobro_cuenta_desde_la_fecha_de_las_condiciones(valorada_propia, obra, usuario_con_rol):
    """El plazo de cobro cuenta desde la proforma, nuestra factura o la conformidad, según las
    condiciones de la obra (heredadas); los días de pago fijos se aplican después. Sin esa
    fecha todavía, provisional desde la proforma."""
    obra.plazo_pago_dias, obra.dias_pago_fijos, obra.base_computo = 30, "25", "factura"
    obra.save()
    administracion = usuario_con_rol("Administración")
    recibida = proformas.registrar_recibida(ProformaRecibida(
        obra=obra, seccion=valorada_propia.seccion, numero_cliente="C-2", fecha=HOY,
        desde=valorada_propia.periodo.desde, hasta=valorada_propia.periodo.hasta,
        base=D("1000"), pct_retencion=D("0"), regimen_iva="isp", pct_iva=D("0")),
        administracion)  # fmt: skip
    previsto = servicios.cobro_previsto(recibida)
    assert previsto.provisional and previsto.fecha == datetime.date(2027, 1, 25)  # 9/1 → 25
    cobro = next(v for v in servicios.cobros() if v.url.endswith(f"/{recibida.pk}/"))
    assert cobro.nota.startswith("Provisional")
    recibida = proformas.cruzar(recibida, valorada_propia, ProformaRecibida.CONFORME,
                                administracion, hoy=datetime.date(2026, 12, 20))  # fmt: skip
    assert recibida.fecha_conformidad == datetime.date(2026, 12, 20)
    recibida = proformas.marcar_facturada_recibida(recibida, administracion, "F-9",
                                                   datetime.date(2027, 1, 5))  # fmt: skip
    previsto = servicios.cobro_previsto(recibida)
    assert not previsto.provisional
    assert previsto.fecha == datetime.date(2027, 2, 25)  # 5/1 + 30 = 4/2 → día fijo 25
    obra.base_computo = "conformidad"
    obra.save()
    recibida = ProformaRecibida.objects.get(pk=recibida.pk)
    assert servicios.cobro_previsto(recibida).fecha == datetime.date(2027, 1, 25)  # 19/1 → 25
    obra.base_computo = ""
    obra.save()
    obra.cliente.base_computo = "proforma"
    obra.cliente.save()
    recibida = ProformaRecibida.objects.get(pk=recibida.pk)
    assert servicios.cobro_previsto(recibida).fecha == datetime.date(2027, 1, 25)  # 9/1 → 25
    recibida = proformas.cruzar(recibida, valorada_propia, ProformaRecibida.DISCUSION,
                                administracion, motivo="Mediciones")  # fmt: skip
    assert recibida.fecha_conformidad is None
