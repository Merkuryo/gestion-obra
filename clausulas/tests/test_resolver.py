"""Variables de las cláusulas: valores de las condiciones efectivas, la empresa y el
presupuesto; al enviar se guarda el texto final y, si falta alguna, no se envía y se dice cuál."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from clausulas import presupuesto as clausulas
from clausulas import resolver
from clausulas.models import CategoriaClausula, ClausulaPresupuesto
from presupuestos import estados, servicios, valoracion

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("30.0000"), "calculado"))


@pytest.fixture
def presupuesto(nuevo_presupuesto, empresa, gerente):
    empresa.forma_pago, empresa.plazo_pago_dias = "transferencia", 60
    empresa.base_computo, empresa.dias_pago_fijos = "factura", "10,25"
    empresa.mes_revision_precios = 1
    empresa.save()
    p = nuevo_presupuesto(pct_desvio=D("3"), pct_beneficio=D("15"))
    linea = servicios.nueva_linea(p.version_actual, gerente, resumen="Paredes", unidad="m2",
                                  medicion_cliente=D("10"))  # fmt: skip
    linea.precio_fijado = D("5")
    valoracion.guardar_valoracion(linea, gerente)
    return p


def anadir(p, gerente, texto, clave="generales"):
    return clausulas.anadir(
        p.version_actual, gerente, categoria=CategoriaClausula.objects.get(clave=clave), texto=texto
    )


def test_valores_de_cada_variable(presupuesto, cliente):
    tabla = resolver.valores(presupuesto)
    assert {n: v.texto for n, v in tabla.items()} == {
        "cliente": "Obras del Norte SL",
        "obra": "Reforma de oficinas",
        "forma_pago": "transferencia a 60 días desde la fecha de la factura, con días de pago "
                      "10 y 25",
        "jornada_horas": "8",
        "recargo_festivos": "50 %",
        "mes_revision_precios": "enero",
        "precio_hora_administracion": "35,54",  # 30 × 1,03 × 1,15 = 35,535
    }  # fmt: skip


def test_precio_hora_de_administracion(presupuesto):
    hora = valoracion.precio_hora_administracion(presupuesto)
    assert (hora.precio, hora.precio_festivos, hora.escrito) == (D("35.54"), D("53.31"), False)
    presupuesto.precio_hora_administracion = D("29")
    hora = valoracion.precio_hora_administracion(presupuesto)
    assert hora.escrito and hora.aviso == "El precio hora de administración no cubre el coste hora."


def test_al_enviar_se_guarda_el_texto_final(presupuesto, gerente, empresa):
    cp = anadir(presupuesto, gerente,
                "Pago: **{forma_pago}**. Administración a {precio_hora_administracion} €/h.",
                "pago")  # fmt: skip
    estados.enviar(presupuesto, gerente)
    cp.refresh_from_db()
    assert cp.texto_resuelto == ("Pago: **transferencia a 60 días desde la fecha de la "
                                 "factura, con días de pago 10 y 25**. Administración a "
                                 "35,54 €/h.")  # fmt: skip
    assert presupuesto.version_actual.snapshot_totales["precio_hora_administracion"] == "35.54"
    # lo enviado ya no cambia aunque cambie la empresa
    empresa.forma_pago = "confirming"
    empresa.save()
    cp.refresh_from_db()
    assert "transferencia" in cp.texto_resuelto
    assert cp.history.first().history_change_reason == "Resuelta al enviar"


def test_si_falta_una_variable_no_se_envia_y_dice_cual(presupuesto, gerente, empresa):
    empresa.mes_revision_precios = None
    empresa.forma_pago = ""
    empresa.save()
    anadir(presupuesto, gerente, "Revisión anual en {mes_revision_precios}.")
    anadir(presupuesto, gerente, "Pago: {forma_pago}.", "pago")
    with pytest.raises(ValidationError) as error:
        estados.enviar(presupuesto, gerente)
    mensaje = error.value.messages[0]
    assert "{mes_revision_precios}: falta el mes de revisión de precios (Ajustes → Empresa)" in (
        mensaje)  # fmt: skip
    assert "{forma_pago}: falta la forma de pago" in mensaje
    presupuesto.refresh_from_db()
    assert presupuesto.estado == "borrador"
    assert not ClausulaPresupuesto.objects.exclude(texto_resuelto="").exists()


def test_forma_de_pago_del_cliente_y_otra(presupuesto, cliente, gerente):
    cliente.forma_pago, cliente.plazo_pago_dias, cliente.dias_pago_fijos = "pagare", 90, "ninguno"
    cliente.save()
    presupuesto = type(presupuesto).objects.get(pk=presupuesto.pk)
    assert resolver.forma_pago(presupuesto).texto == "pagaré a 90 días desde la fecha de la factura"
    cliente.forma_pago = "otra"
    cliente.save()
    presupuesto = type(presupuesto).objects.get(pk=presupuesto.pk)
    assert "«Otra»" in resolver.forma_pago(presupuesto).falta


def test_sin_coste_hora_el_precio_hora_falta(presupuesto, monkeypatch, gerente):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (None, ""))
    anadir(presupuesto, gerente, "Por administración a {precio_hora_administracion} €/h.")
    assert "{precio_hora_administracion}: falta el precio hora" in resolver.faltan_en(
        presupuesto.version_actual)[0]  # fmt: skip
    presupuesto.precio_hora_administracion = D("40")
    presupuesto.save()
    assert resolver.faltan_en(presupuesto.version_actual) == []


def test_pantalla_avisa_de_lo_que_falta(presupuesto, gerente, empresa, cliente_con_rol):
    empresa.mes_revision_precios = None
    empresa.save()
    anadir(presupuesto, gerente, "Revisión anual en {mes_revision_precios}.")
    html = cliente_con_rol("Gerencia").get(f"/presupuestos/{presupuesto.pk}/clausulas/"
                                            ).content.decode()  # fmt: skip
    assert "Hasta entonces no se puede enviar" in html
    assert "Revisión anual en <code>{mes_revision_precios}</code>." in html


def test_el_boton_enviar_de_la_ficha_no_envia_si_falta_una_variable(
    presupuesto, gerente, empresa, cliente_con_rol
):
    empresa.mes_revision_precios = None
    empresa.save()
    anadir(presupuesto, gerente, "Revisión anual en {mes_revision_precios}.")
    cliente = cliente_con_rol("Gerencia")
    url = f"/presupuestos/{presupuesto.pk}/estado/enviar/"
    html = cliente.post(url, follow=True).content.decode()
    assert "{mes_revision_precios}: falta el mes de revisión de precios" in html
    assert "Presupuesto enviado" not in html
    presupuesto.refresh_from_db()
    assert presupuesto.estado == "borrador"
    assert not ClausulaPresupuesto.objects.exclude(texto_resuelto="").exists()
    # Con el valor puesto, el mismo botón sí envía
    empresa.mes_revision_precios = 1
    empresa.save()
    assert "Presupuesto enviado" in cliente.post(url, follow=True).content.decode()
    presupuesto.refresh_from_db()
    assert presupuesto.estado == "enviado"
