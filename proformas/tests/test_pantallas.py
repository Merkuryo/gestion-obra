"""Pantallas de proformas: emitida desde la valorada de subcontrata y recibida del cliente
(alta con su PDF, cruce, factura y cobros); pestañas Proformas y Resultado de la obra."""

from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from proformas.models import ProformaEmitida, ProformaRecibida

pytestmark = pytest.mark.django_db
D = Decimal


def test_emitida_desde_la_valorada(valorada_sub, gerente, client):
    client.force_login(gerente)
    respuesta = client.post(f"/valoradas-subcontrata/{valorada_sub.pk}/proforma/")
    proforma = ProformaEmitida.objects.get()
    assert respuesta.url == f"/proformas/emitidas/{proforma.pk}/"
    html = client.get(respuesta.url, **EN).content.decode()
    _sin_ingles(html, "proforma emitida")
    assert "En borrador" in html and "665,00" in html and "Emitir" in html
    client.post(f"/proformas/emitidas/{proforma.pk}/emitir/")
    proforma.refresh_from_db()
    assert proforma.estado == "emitida" and proforma.numero.startswith("PF-")
    html = client.get(f"/obras/{proforma.contrato.obra_id}/?pestana=proformas",
                      **EN).content.decode()  # fmt: skip
    assert proforma.numero in html
    _comprobar_pantalla(html, "Ficha de obra: proformas")
    _sin_ingles(html, "pestaña proformas")


def test_recibida_alta_cruce_y_cobro(valorada_propia, obra, client, usuario_con_rol, settings,
                                     tmp_path, gerente):  # fmt: skip
    settings.MEDIA_ROOT = tmp_path
    administracion = usuario_con_rol("Administración")
    client.force_login(administracion)
    url = f"/obras/{obra.pk}/proformas/recibida/"
    html = client.get(url, **EN).content.decode()
    _sin_ingles(html, "alta de proforma recibida")
    assert f'value="{valorada_propia.pk}" selected' in html  # propuesta: su valorada
    seccion = valorada_propia.seccion
    datos = {"seccion": str(seccion.pk) if seccion else "", "numero_cliente": "CLI-7",
             "fecha": "2026-12-31", "desde": "2026-12-01", "hasta": "2026-12-31",
             "base": "1.000,00", "pct_retencion": "5", "regimen_iva": "isp", "pct_iva": "0",
             "valorada": str(valorada_propia.pk), "notas": ""}  # fmt: skip
    malo = client.post(url, {**datos, "documento": SimpleUploadedFile("a.txt", b"x")})
    assert "Sube el PDF" in malo.content.decode()
    pdf = SimpleUploadedFile("proforma.pdf", b"%PDF-1.4 prueba", content_type="application/pdf")
    respuesta = client.post(url, {**datos, "documento": pdf})
    proforma = ProformaRecibida.objects.get()
    assert respuesta.url == f"/proformas/recibidas/{proforma.pk}/"
    assert proforma.base == D("1000.00") and proforma.total == D("950.00")
    assert client.get(f"/proformas/recibidas/{proforma.pk}/documento.pdf").status_code == 200
    html = client.get(respuesta.url, **EN).content.decode()
    _sin_ingles(html, "proforma recibida")
    assert "Desviación del mes" in html and "Recibida" in html  # enlazada, sin cruzar aún
    client.post(
        f"/proformas/recibidas/{proforma.pk}/cruzar/",
        {"valorada": str(valorada_propia.pk), "estado": "conforme", "motivo": "", "notas": ""},
    )
    client.post(f"/proformas/recibidas/{proforma.pk}/facturar/", {"factura": "F-1"})
    client.post(f"/proformas/recibidas/{proforma.pk}/cobro/", {"importe": "500", "fecha": ""})
    proforma.refresh_from_db()
    assert (proforma.estado, proforma.estado_cruce) == ("cobrada_parcial", "conforme")
    html = client.get(respuesta.url).content.decode()
    assert "Desviación del mes" in html and "450,00" in html  # pendiente de cobro
    # Gerencia ve la proforma pero no la cambia
    client.force_login(gerente)
    html = client.get(respuesta.url).content.decode()
    assert "Guardar el cruce" not in html and "Apuntar cobro" not in html


def test_pestana_resultado(valorada_propia, valorada_sub, obra, gerente, client,
                           usuario_con_rol):  # fmt: skip
    from proformas import servicios

    servicios.emitir(servicios.preparar_emitida(valorada_sub, gerente), gerente)
    client.force_login(gerente)
    html = client.get(f"/obras/{obra.pk}/?pestana=resultado", **EN).content.decode()
    _sin_ingles(html, "resultado")
    venta = valorada_propia.importe_origen
    assert "Venta certificada" in html and "Margen" in html
    from django.utils.formats import number_format

    assert number_format(venta - D("700.00"), 2, force_grouping=True) in html
    assert "sin partes de horas" in html
    client.force_login(usuario_con_rol("Encargado"))
    assert client.get(f"/obras/{obra.pk}/?pestana=resultado").status_code in (403, 404)


def test_lista_general_de_proformas(valorada_propia, valorada_sub, obra, gerente, client,
                                    usuario_con_rol):  # fmt: skip
    from proformas import servicios

    emitida = servicios.preparar_emitida(valorada_sub, gerente)
    recibida = servicios.registrar_recibida(ProformaRecibida(
        obra=obra, seccion=valorada_propia.seccion, numero_cliente="CLI-77",
        fecha=valorada_propia.periodo.hasta, desde=valorada_propia.periodo.desde,
        hasta=valorada_propia.periodo.hasta, base=D("1000"), pct_retencion=D("0"),
        regimen_iva="isp", pct_iva=D("0")), usuario_con_rol("Administración"))  # fmt: skip
    client.force_login(gerente)
    html = client.get("/").content.decode()
    assert 'href="/proformas/"' in html
    html = client.get("/proformas/", **EN).content.decode()
    _sin_ingles(html, "lista de proformas")
    _comprobar_pantalla(html, "lista de proformas")
    assert f"/proformas/recibidas/{recibida.pk}/" in html and "CLI-77" in html
    assert f"/proformas/emitidas/{emitida.pk}/" in html and "(borrador)" in html
    html = client.get("/proformas/?tipo=recibidas").content.decode()
    assert "CLI-77" in html and f"/proformas/emitidas/{emitida.pk}/" not in html
    html = client.get("/proformas/?estado=borrador").content.decode()
    assert "CLI-77" not in html and f"/proformas/emitidas/{emitida.pk}/" in html
    subcontrata = valorada_sub.contrato.subcontrata_id
    html = client.get(f"/proformas/?tercero={subcontrata}").content.decode()
    assert "CLI-77" not in html and f"/proformas/emitidas/{emitida.pk}/" in html
    html = client.get(f"/proformas/?obra={obra.pk}").content.decode()
    assert "CLI-77" in html
    for rol in ("Jefe de obra", "Encargado"):
        client.force_login(usuario_con_rol(rol))
        assert client.get("/proformas/").status_code == 403
        assert 'href="/proformas/"' not in client.get("/").content.decode()
