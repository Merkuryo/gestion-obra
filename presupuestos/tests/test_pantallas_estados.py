"""Pantallas de los estados: botones según estado y permisos, enviar, rechazar, duplicar,
obra en firme con no adjudicados y ficha del grupo de licitación."""

from decimal import Decimal

import pytest

from presupuestos import estados, servicios, valoracion
from presupuestos.models import Presupuesto

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("23.6250"), "calculado"))


@pytest.fixture
def presupuesto(nuevo_presupuesto, empresa, gerente):
    p = nuevo_presupuesto(pct_beneficio=D("10"))
    linea = servicios.nueva_linea(p.version_actual, gerente, resumen="Paredes", unidad="m2",
                                  medicion_cliente=D("100"))  # fmt: skip
    linea.precio_mo_ud = D("2.00")
    valoracion.guardar_valoracion(linea, gerente)
    return p


def test_botones_segun_estado_y_permisos(cliente_con_rol, presupuesto, gerente):
    url = f"/presupuestos/{presupuesto.pk}/"
    html = cliente_con_rol("Oficina técnica").get(url).content.decode()
    assert "bi-send" in html and "Duplicar" in html and "bi-check2-circle" not in html
    html = cliente_con_rol("Administración").get(url).content.decode()
    assert "bi-send" not in html and "Duplicar</a>" not in html
    estados.enviar(presupuesto, gerente)
    html = cliente_con_rol("Gerencia").get(url).content.decode()
    assert "bi-check2-circle" in html and "Válido hasta el" in html and "Rechazado</a>" in html


def test_enviar_y_aceptar_desde_la_ficha(cliente_con_rol, presupuesto):
    cliente = cliente_con_rol("Gerencia")
    respuesta = cliente.post(f"/presupuestos/{presupuesto.pk}/estado/enviar/", follow=True)
    assert "Presupuesto enviado" in respuesta.content.decode()
    cliente.post(f"/presupuestos/{presupuesto.pk}/estado/aceptar/")
    presupuesto.refresh_from_db()
    assert presupuesto.estado == Presupuesto.ACEPTADO
    respuesta = cliente.post(f"/presupuestos/{presupuesto.pk}/estado/enviar/", follow=True)
    assert "Solo se envía un borrador." in respuesta.content.decode()


def test_rechazar_desde_la_pantalla(cliente_con_rol, presupuesto, gerente):
    estados.enviar(presupuesto, gerente)
    cliente = cliente_con_rol("Oficina técnica")
    url = f"/presupuestos/{presupuesto.pk}/rechazar/"
    assert "obligatorio" in cliente.post(url, {}).content.decode()
    cliente.post(url, {"motivo": "plazo", "nota": "Necesitan empezar ya"})
    presupuesto.refresh_from_db()
    assert presupuesto.motivo_rechazo == "plazo"
    html = cliente.get(f"/presupuestos/{presupuesto.pk}/").content.decode()
    assert "Rechazado: Plazo · Necesitan empezar ya" in html


def test_duplicar_firme_y_grupo(cliente_con_rol, presupuesto, gerente, nuevo_tercero):
    otro = nuevo_tercero("Constructora Demo Norte SL")
    cliente = cliente_con_rol("Gerencia")
    respuesta = cliente.post(f"/presupuestos/{presupuesto.pk}/duplicar/", {"cliente": otro.pk},
                             follow=True)  # fmt: skip
    assert "creada para Constructora Demo Norte SL" in respuesta.content.decode()
    copia = Presupuesto.objects.get(duplicado_de=presupuesto)
    estados.enviar(copia, gerente)
    respuesta = cliente.post(f"/presupuestos/{presupuesto.pk}/firme/", follow=True)
    html = respuesta.content.decode()
    assert "es obra en firme" in html and str(copia) in html
    cliente.post(f"/presupuestos/{presupuesto.pk}/firme/",
                 {"accion": "no_adjudicados", "otros": [copia.pk]})  # fmt: skip
    copia.refresh_from_db()
    assert copia.motivo_rechazo == Presupuesto.NO_ADJUDICADA
    presupuesto.refresh_from_db()
    html = cliente.get(f"/presupuestos/licitaciones/{presupuesto.licitacion_id}/").content.decode()
    assert "Constructora Demo Norte SL" in html and "224,00 €" in html and "no adjudicada" in html
