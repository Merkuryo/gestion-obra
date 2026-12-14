"""Pantallas de la liquidación: pestaña de la obra con contradictorios, certificación por
sección y retenciones; ficha de la certificación con su cierre y su PDF; en español y a 360 px."""

import datetime
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group

from certificacion.models import CertificacionFinal, PrecioContradictorio
from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from obras.models import Obra

from .test_certificacion import _terminar_con_todo

pytestmark = pytest.mark.django_db
D = Decimal
HOY = datetime.date(2026, 12, 10)


def _con_rol(client, django_user_model, rol, nombre, obra=None):
    usuario = django_user_model.objects.create_user(nombre, password="x")
    usuario.groups.add(Group.objects.get(name=rol))
    if obra is not None:
        obra.asignados.add(usuario)
    client.force_login(usuario)
    return usuario


def test_pestana_y_contradictorio_por_pantalla(client, obra, gerente, django_user_model):
    _con_rol(client, django_user_model, "Oficina técnica", "ot_pant")
    url = f"/obras/{obra.pk}/?pestana=liquidacion"
    html = client.get(url, **EN).content.decode()
    assert "Proponer un precio contradictorio" in html
    _sin_ingles(html, "pestaña liquidación")
    _comprobar_pantalla(html, "Ficha de obra: liquidación")
    respuesta = client.post(f"/obras/{obra.pk}/contradictorios/nuevo/", {
        "codigo": "", "unidad": "m2", "descripcion": "Refuerzo de dintel", "precio": "45,50",
        "medicion_estimada": "4", "justificacion": "Aparece al demoler"})  # fmt: skip
    assert respuesta.status_code == 302
    pc = PrecioContradictorio.objects.get()
    assert pc.precio == D("45.5")
    # Sin datos: vuelve a la pestaña con los errores
    html = client.post(f"/obras/{obra.pk}/contradictorios/nuevo/", {}, **EN).content.decode()
    assert "obligatorio" in html
    client.force_login(gerente)
    client.post(f"/contradictorios/{pc.pk}/aprobar/")
    _con_rol(client, django_user_model, "Administración", "adm_pant")
    client.post(
        f"/contradictorios/{pc.pk}/aceptar/",
        {"fecha": "2026-12-01", "referencia": "Correo de la propiedad"},
    )
    pc.refresh_from_db()
    assert pc.estado == pc.ACEPTADO and pc.linea is not None
    html = client.get(f"/obras/{obra.pk}/?pestana=presupuestos").content.decode()
    assert "Precios contradictorios aceptados por el cliente" in html


def test_jefe_de_obra_solo_ve_la_de_sus_obras(client, obra, django_user_model):
    _con_rol(client, django_user_model, "Jefe de obra", "jo_pant")
    assert client.get(f"/obras/{obra.pk}/?pestana=liquidacion").status_code == 404
    obra.asignados.add(django_user_model.objects.get(username="jo_pant"))
    html = client.get(f"/obras/{obra.pk}/?pestana=liquidacion").content.decode()
    assert "Precios contradictorios" in html and "Proponer" not in html
    assert client.post(f"/obras/{obra.pk}/contradictorios/nuevo/", {}).status_code in (200, 403)
    assert not PrecioContradictorio.objects.exists()


def test_certificacion_por_pantalla(client, obra, gerente, contrato, valorada_propia,
                                    valorada_sub, django_user_model):  # fmt: skip
    _terminar_con_todo(obra, gerente, contrato, valorada_propia, valorada_sub)
    admin = _con_rol(client, django_user_model, "Administración", "adm_cf_p")
    respuesta = client.post(f"/obras/{obra.pk}/certificacion/preparar/", {"seccion": ""})
    cf = CertificacionFinal.objects.get()
    assert respuesta.url == f"/certificaciones/{cf.pk}/"
    html = client.get(respuesta.url, **EN).content.decode()
    _sin_ingles(html, "certificación final")
    _comprobar_pantalla(html, "Certificación final")
    assert "Liquidación a origen" in html and "Aprobar" not in html  # aprueba Gerencia
    client.post(respuesta.url, {"cierre_desviacion": "asumida", "motivo_desviacion": "Pactado",
                                "notas": ""})  # fmt: skip
    client.force_login(gerente)
    client.post(f"/certificaciones/{cf.pk}/estado/aprobar/")
    cf.refresh_from_db()
    obra.refresh_from_db()
    assert cf.estado == cf.APROBADA and obra.estado == Obra.EN_GARANTIA
    pdf = client.get(f"/certificaciones/{cf.pk}/certificacion.pdf?html=1").content.decode()
    assert cf.numero in pdf and "Liquidación a origen" in pdf
    # Devolución de la retención del cliente desde la pestaña (Administración)
    client.force_login(admin)
    html = client.get(f"/obras/{obra.pk}/?pestana=liquidacion", **EN).content.decode()
    _comprobar_pantalla(html, "Liquidación con retenciones")
    assert "cobro-0" in html
    client.post(f"/obras/{obra.pk}/retenciones/devolver/",
                {"clave": "cobro-0", "fecha": HOY.isoformat(), "importe": "50,00"})  # fmt: skip
    assert obra.devoluciones_retencion.get().importe == D("50.00")
    html = client.get("/tesoreria/").content.decode()
    assert "(provisional)" not in html.split("titulo-retenciones")[1]
