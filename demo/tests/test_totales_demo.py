"""El total del presupuesto valorado de la demo es el mismo en la lista, la ficha, Resultados, la
oferta y el Excel de respuesta; y al cambiar los Parámetros se revaloran todas las líneas y todo
sigue cuadrando con el total nuevo."""

import io
from decimal import Decimal as D

import openpyxl
import pytest
from django.core.management import call_command
from django.utils.formats import number_format

from presupuestos import resultados, salidas, valoracion
from presupuestos.formularios import ParametrosForm
from presupuestos.models import DocumentoCliente, Linea
from presupuestos.valoracion import CLASES_EN_TOTAL

pytestmark = pytest.mark.django_db

TOTAL_DEMO = D("170601.35")  # con el calendario de 2026 (festivos de Barcelona)


def _en_pantalla(importe):
    return number_format(importe, 2, use_l10n=True, force_grouping=True)


def _total_del_excel(contenido):
    hoja = openpyxl.load_workbook(io.BytesIO(contenido)).active
    for fila in hoja.iter_rows():
        textos = [c.value for c in fila if isinstance(c.value, str)]
        if "TOTAL (sin IVA)" in textos:
            numeros = [c.value for c in fila if isinstance(c.value, (int, float))]
            return D(str(numeros[-1])).quantize(D("0.01"))
    raise AssertionError("El Excel de respuesta no lleva el total")


def _mismo_total_en_todo(cliente, presupuesto, total):
    pk, version = presupuesto.pk, presupuesto.version_actual
    texto = _en_pantalla(total)
    assert texto in cliente.get("/presupuestos/").content.decode(), "lista"
    assert texto in cliente.get(f"/presupuestos/{pk}/").content.decode(), "ficha"
    assert resultados.calcular(version).precio == total
    assert texto in cliente.get(f"/presupuestos/{pk}/resultados/").content.decode(), "resultados"
    assert salidas.oferta(version).total == total
    oferta = cliente.get(f"/presupuestos/{pk}/oferta.pdf?html=1").content.decode()
    assert texto in oferta, "oferta"
    respuesta = cliente.get(f"/presupuestos/{pk}/respuesta.xlsx")
    assert respuesta.status_code == 200
    assert _total_del_excel(respuesta.content) == total, "Excel de respuesta"


def _datos_parametros(presupuesto, usuario, **cambios):
    form = ParametrosForm(instance=presupuesto, usuario=usuario)
    datos = {}
    for nombre in form.fields:
        valor = cambios.get(nombre, form[nombre].value())
        if isinstance(valor, bool):
            if valor:
                datos[nombre] = "on"
            continue
        datos[nombre] = "" if valor is None else str(valor).replace(".", ",")
    return datos


def test_el_total_es_el_mismo_en_todas_partes_y_tras_cambiar_parametros(
    cliente_con_rol, django_user_model
):
    call_command("cargar_demo", contrasena="contrasena-de-prueba")
    presupuesto = DocumentoCliente.objects.get(
        formato=DocumentoCliente.EXCEL, modo=DocumentoCliente.ANADIR
    ).version.presupuesto
    cliente = cliente_con_rol("Gerencia")
    _mismo_total_en_todo(cliente, presupuesto, TOTAL_DEMO)

    # Cambiar los Parámetros revalora todas las líneas valoradas y el total nuevo cuadra igual
    version = presupuesto.version_actual
    valoradas = Linea.objects.filter(version=version, valorada_en__isnull=False).count()
    gerente = django_user_model.objects.get(username="u_Gerencia")
    datos = _datos_parametros(presupuesto, gerente, pct_beneficio=D("25"))
    respuesta = cliente.post(f"/presupuestos/{presupuesto.pk}/parametros/", datos, follow=True)
    assert f"{valoradas} líneas revaloradas" in respuesta.content.decode()
    presupuesto.refresh_from_db()
    assert valoracion.lineas_desactualizadas(version) == []
    nuevo = valoracion.resumen(version)["total"]
    assert nuevo > TOTAL_DEMO
    cuentan = Linea.objects.filter(version=version, clase__in=CLASES_EN_TOTAL,
                                   eliminada_cliente=False)  # fmt: skip
    assert not cuentan.filter(precio_ud__isnull=True).exists()
    _mismo_total_en_todo(cliente, presupuesto, nuevo)
