"""Pantallas de subcontratación: pestaña de la obra, alta del contrato, asignar líneas,
aprobar, valorada de subcontrata con su PDF; márgenes solo para quien los ve; en español y sin
anchos fijos."""

from decimal import Decimal

import pytest

from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from subcontratacion.models import ContratoSubcontrata, ValoradaSubcontrata

pytestmark = pytest.mark.django_db
D = Decimal


def test_de_la_pestana_al_contrato_aprobado(obra, subcontrata, gerente, cliente_con_rol):
    cliente = cliente_con_rol("Oficina técnica")
    html = cliente.get(f"/obras/{obra.pk}/?pestana=subcontratas", **EN).content.decode()
    assert "Contrato de subcontrata" in html and "Yesos Prueba SL" in html
    _comprobar_pantalla(html, "Ficha de obra: subcontratas")
    _sin_ingles(html, "subcontratas")
    seccion = obra.lineas.first().seccion
    respuesta = cliente.post(
        f"/obras/{obra.pk}/subcontratas/nuevo/",
        {"seccion": str(seccion.pk) if seccion else "", "subcontrata": str(subcontrata.pk)},
    )
    contrato = ContratoSubcontrata.objects.get()
    assert respuesta.url == f"/subcontratas/{contrato.pk}/"
    html = cliente.get(respuesta.url, **EN).content.decode()
    _comprobar_pantalla(html, "Contrato de subcontrata")
    _sin_ingles(html, "contrato")
    linea = obra.lineas.get(codigo="01.01")
    pk = str(linea.pk)
    assert f'name="asignar_{pk}"' in html and "Precio de venta" in html
    respuesta = cliente.post(
        respuesta.url,
        {"guardar": "lineas", f"asignar_{pk}": "1", f"medicion_{pk}": "500", f"precio_{pk}": ""},
    )
    assert "sin medición o sin precio" in respuesta.content.decode()
    cliente.post(f"/subcontratas/{contrato.pk}/", {"guardar": "lineas", f"asignar_{pk}": "1",
                                                   f"medicion_{pk}": "500",
                                                   f"precio_{pk}": "1,75"})  # fmt: skip
    ls = contrato.lineas.get()
    assert (ls.medicion, ls.precio) == (D("500"), D("1.75"))
    cliente.post(
        f"/subcontratas/{contrato.pk}/",
        {
            "guardar": "condiciones",
            "pct_retencion": "3",
            "meses_devolucion": "12",
            "regimen_iva": "isp",
            "forma_pago": "",
            "plazo_pago_dias": "",
            "notas": "",
        },
    )
    contrato.refresh_from_db()
    assert contrato.pct_retencion == D("3")
    # La oficina técnica no aprueba; Gerencia sí
    assert "Aprobar contrato" not in cliente.get(f"/subcontratas/{contrato.pk}/").content.decode()
    cliente.force_login(gerente)
    cliente.post(f"/subcontratas/{contrato.pk}/estado/aprobar/")
    contrato.refresh_from_db()
    assert contrato.estado == ContratoSubcontrata.APROBADO
    html = cliente.get(f"/subcontratas/{contrato.pk}/").content.decode()
    assert "Margen de la subcontratación" in html and "Valorada del periodo" in html


def test_margenes_solo_para_quien_los_ve(contrato, cliente_con_rol, usuario_con_rol):
    from core.models import PermisosPropiosUsuario

    tecnico = usuario_con_rol("Oficina técnica")
    cliente = cliente_con_rol()
    cliente.force_login(tecnico)
    url = f"/subcontratas/{contrato.pk}/"
    assert "Margen de la subcontratación" in cliente.get(url).content.decode()
    PermisosPropiosUsuario.objects.create(usuario=tecnico, ver_margenes="no")
    html = cliente.get(url).content.decode()
    assert "Margen de la subcontratación" not in html and "Precio de venta" not in html
    assert "Importe de la subcontrata" in html  # los importes sí


def test_el_jefe_de_obra_solo_ve_los_de_sus_obras(contrato, cliente_con_rol):
    cliente = cliente_con_rol("Jefe de obra")
    url = f"/subcontratas/{contrato.pk}/"
    assert cliente.get(url).status_code == 404
    contrato.obra.asignados.add(cliente.get("/").wsgi_request.user)
    html = cliente.get(url).content.decode()
    assert "Yesos Prueba SL" in html and "Guardar líneas" not in html
    assert cliente_con_rol("Encargado").get(url).status_code == 403


def test_valorada_de_subcontrata_en_pantalla_y_pdf(contrato, gerente, client):
    client.force_login(gerente)
    respuesta = client.post(f"/subcontratas/{contrato.pk}/valoradas/abrir/")
    valorada = ValoradaSubcontrata.objects.get()
    assert respuesta.url == f"/valoradas-subcontrata/{valorada.pk}/"
    html = client.get(respuesta.url, **EN).content.decode()
    _comprobar_pantalla(html, "Valorada de subcontrata")
    _sin_ingles(html, "valorada de subcontrata")
    assert "Aún no hay valorada propia" in html
    lv = valorada.lineas.get(linea__linea__codigo="01.01")
    client.post(respuesta.url, {f"origen_{lv.pk}": "120,5"})
    lv.refresh_from_db()
    assert lv.medicion_origen == D("120.5")
    client.post(f"/valoradas-subcontrata/{valorada.pk}/estado/revisar/")
    client.post(f"/valoradas-subcontrata/{valorada.pk}/estado/aprobar/")
    valorada.refresh_from_db()
    assert valorada.estado == ValoradaSubcontrata.APROBADA
    html = client.get(respuesta.url).content.decode()
    assert "Preparar la proforma" in html and f'name="origen_{lv.pk}"' not in html
    pdf = client.get(f"/valoradas-subcontrata/{valorada.pk}/valorada.pdf?html=1").content.decode()
    assert "Yesos Prueba SL" in pdf and "Importe del periodo" in pdf and "241,00" in pdf


def test_cerrar_el_contrato_lleva_a_evaluar(contrato, gerente, client):
    from subcontratacion import valoradas

    valorada = valoradas.abrir_valorada(contrato, gerente)
    lv = valorada.lineas.first()
    valoradas.medir(valorada, {lv.pk: D("10")}, gerente)
    valoradas.revisar(valorada, gerente)
    valoradas.aprobar(valorada, gerente)
    client.force_login(gerente)
    html = client.get(f"/subcontratas/{contrato.pk}/", **EN).content.decode()
    assert "Cerrar contrato" in html
    _sin_ingles(html, "contrato")
    respuesta = client.post(f"/subcontratas/{contrato.pk}/estado/cerrar/")
    assert respuesta.url == f"/subcontratas/{contrato.pk}/evaluar/"
    html = client.get(f"/subcontratas/{contrato.pk}/", **EN).content.decode()
    assert "Deshacer el cierre" in html and "Cerrado" in html
    assert "Valorada del periodo" not in html
    client.post(f"/subcontratas/{contrato.pk}/estado/reabrir_cierre/", {"motivo": "Repaso"})
    contrato.refresh_from_db()
    assert contrato.estado == ContratoSubcontrata.APROBADO
