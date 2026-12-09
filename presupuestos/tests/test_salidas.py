"""Salidas del presupuesto: contenido de la oferta (capítulos con subtotal, opcionales aparte,
exclusiones, in situ, notas de medición, sin las eliminadas), el PDF (o el HTML si el servidor
no tiene WeasyPrint), el PDF interno de despiece y horas y el Excel de respuesta (en el libro
del cliente o uno nuevo)."""

import io
import json
from decimal import Decimal

import openpyxl
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from importadores.tests import excel_muestra as m
from presupuestos import salidas, servicios, valoracion
from presupuestos.models import DocumentoCliente, Linea

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("23.6250"), "calculado"))


def _valorar(linea, gerente, precio, clase=Linea.INCLUIDA, **campos):
    linea.precio_fijado, linea.clase = D(precio), clase
    linea.motivo = campos.pop("motivo", "")
    for campo, valor in campos.items():
        setattr(linea, campo, valor)
    return valoracion.guardar_valoracion(linea, gerente)


@pytest.fixture
def version(nuevo_presupuesto, empresa, gerente):
    p = nuevo_presupuesto()
    v = p.version_actual
    capitulo = servicios.nuevo_capitulo(v, gerente, titulo="Pinturas", codigo="01")

    def linea(codigo, resumen, medicion, **datos):
        return servicios.nueva_linea(v, gerente, dentro_de=capitulo, codigo=codigo,
                                     resumen=resumen, unidad="m2",
                                     medicion_cliente=D(medicion))  # fmt: skip

    _valorar(linea("01.01", "Paredes", "100"), gerente, "3.00", medicion_revisada=D("110"))
    _valorar(linea("01.02", "Techos", "50"), gerente, "4.00")
    _valorar(linea("01.03", "Rejas", "10"), gerente, "8.00", Linea.OPCIONAL)
    _valorar(linea("01.04", "Fachada", "20"), gerente, "9.00", Linea.EXCLUIDA,
             motivo="La hace otro gremio")  # fmt: skip
    eliminada = linea("01.05", "Garaje", "30")
    _valorar(eliminada, gerente, "2.00", eliminada_cliente=True)
    _valorar(linea("01.06", "Remates", "1"), gerente, "0", Linea.IN_SITU,
             motivo="Según las horas reales")  # fmt: skip
    return v


def test_contenido_de_la_oferta(version):
    oferta = salidas.oferta(version)
    (bloque,) = oferta.bloques
    assert [ln.codigo for ln in bloque.lineas] == ["01.01", "01.02"]
    assert bloque.subtotal == D("500.00") and oferta.total == D("500.00")
    assert [ln.codigo for ln in oferta.opcionales] == ["01.03"]
    assert oferta.total_opcionales == D("80.00")
    assert [(ln.codigo, ln.motivo) for ln in oferta.exclusiones] == [
        ("01.04", "La hace otro gremio")
    ]
    assert [ln.codigo for ln in oferta.discrepancias] == ["01.01"]


def test_pdf_de_la_oferta_o_su_html(cliente_con_rol, version):
    cliente = cliente_con_rol("Gerencia")
    url = f"/presupuestos/{version.presupuesto_id}/oferta.pdf"
    html = cliente.get(url + "?html=1").content.decode()
    assert "Presupuesto " + str(version) in html and "500,00 €" in html
    assert "Total Pinturas" in html and "Opcionales (no incluidos en el total)" in html
    assert "La hace otro gremio" in html and "Garaje" not in html
    assert "según nuestra revisión son 110" in html and "Página" in html
    # In situ en su apartado; sin condiciones vacías ni la retención si no hay retención
    assert "<h2>A valorar en obra</h2>" in html and "Remates: Según las horas reales" in html
    assert "<td>—</td>" not in html and "Retención e IVA" not in html
    respuesta = cliente.get(url)
    assert respuesta.status_code == 200
    if respuesta["Content-Type"] == "application/pdf":
        assert respuesta.content[:4] == b"%PDF"
    else:  # el servidor no tiene WeasyPrint: el documento para imprimir, con aviso
        assert "falta WeasyPrint" in respuesta.content.decode()


def test_trabajos_por_administracion_en_la_oferta(cliente_con_rol, version, gerente):
    from presupuestos import estados

    presupuesto = version.presupuesto
    url = f"/presupuestos/{presupuesto.pk}/oferta.pdf?html=1"
    cliente = cliente_con_rol("Gerencia")
    assert "Trabajos por administración" not in cliente.get(url).content.decode()
    presupuesto.incluir_administracion = True
    presupuesto.precio_hora_administracion, presupuesto.horas_administracion = D("32"), D("10")
    presupuesto.save()
    adm = salidas.administracion(version)
    assert adm.precio == D("32") and adm.importe == D("320.00")
    assert adm.precio_festivos >= adm.precio
    html = cliente.get(url).content.decode()
    assert "Trabajos por administración (no incluidos en el total)" in html
    assert "10 h × 32,00 €/h = 320,00 €" in html and "500,00 €" in html
    # Enviada: el precio guardado al enviar, aunque después cambie el del presupuesto
    version.snapshot_totales = estados.totales(version)
    version.save()
    presupuesto.precio_hora_administracion = D("40")
    presupuesto.save()
    assert salidas.administracion(version).precio == D("32")


def test_la_oferta_pide_ver_importes(cliente_con_rol, version):
    from core.models import PermisoRol

    PermisoRol.objects.filter(rol__nombre="Administración", parte="presupuestos").update(
        ver_importes=False)  # fmt: skip
    cliente = cliente_con_rol("Administración")
    pk = version.presupuesto_id
    assert cliente.get(f"/presupuestos/{pk}/oferta.pdf?html=1").status_code == 403
    assert cliente.get(f"/presupuestos/{pk}/respuesta.xlsx").status_code == 403
    html = cliente.get(f"/presupuestos/{pk}/despiece.pdf?html=1").content.decode()
    assert "Uso interno" in html and "Despiece de materiales" in html


def test_excel_de_respuesta_nuevo_con_sus_codigos_y_orden(cliente_con_rol, version):
    respuesta = cliente_con_rol("Gerencia").get(f"/presupuestos/{version.presupuesto_id}/"
                                                "respuesta.xlsx")  # fmt: skip
    assert respuesta.status_code == 200 and "attachment" in respuesta["Content-Disposition"]
    hoja = openpyxl.load_workbook(io.BytesIO(respuesta.content)).active
    filas = [fila for fila in hoja.iter_rows(values_only=True) if fila and fila[0]]
    assert filas[1][:3] == ("Código", "Unidad", "Resumen")
    assert filas[2][:3] == ("01", None, "Pinturas")
    assert filas[3][0] == "01.01" and filas[3][4] == 3 and filas[3][5] == 300
    assert [f[0] for f in filas[3:5]] == ["01.01", "01.02"]


def test_excel_de_respuesta_en_el_libro_del_cliente(cliente_con_rol, nuevo_presupuesto,
                                                   empresa, gerente):  # fmt: skip
    gerencia = cliente_con_rol("Gerencia")
    p = nuevo_presupuesto()
    fichero = SimpleUploadedFile("mediciones.xlsx", m.presupuesto(), "application/octet-stream")
    gerencia.post(f"/presupuestos/{p.pk}/documentos/", {"fichero": fichero})
    documento = DocumentoCliente.objects.order_by("-pk").first()
    base = f"/presupuestos/{p.pk}/documentos/{documento.pk}/"
    documento.refresh_from_db()
    datos = {"hoja": documento.mapeo["hoja"], "fila": str(documento.mapeo["fila"]),
             "accion": "leer",
             **{f"col_{c}": str(j) for c, j in documento.mapeo["columnas"].items()}}  # fmt: skip
    gerencia.post(base + "columnas/", datos)
    gerencia.post(base + "revisar/", {"filas": json.dumps({}), "accion": "importar"})
    lineas = {ln.codigo: ln for ln in Linea.objects.filter(version=p.version_actual)}
    _valorar(lineas["01.01"], gerente, "14.00")
    _valorar(lineas["02.02"], gerente, "600.00")
    _valorar(lineas["01.02"], gerente, "6.00", Linea.EXCLUIDA, motivo="No procede")
    _valorar(lineas["02.01"], gerente, "2.00", Linea.OPCIONAL)
    respuesta = salidas.excel_respuesta(p.version_actual)
    assert respuesta.nombre == f"mediciones - oferta {p.version_actual}.xlsx"
    hoja = openpyxl.load_workbook(io.BytesIO(respuesta.contenido))["Presupuesto"]
    # Sus filas y sus columnas (F precio, G importe): nuestros precios
    assert (hoja["A6"].value, hoja["F6"].value, hoja["G6"].value) == ("01.01", 14, 1400)
    # Excluida: el texto en el precio (su importe no es fórmula) y en Observaciones
    assert (hoja["F7"].value, hoja["G7"].value) == ("Excluida", None)
    assert hoja["H4"].value == "Observaciones" and hoja["H7"].value == "Excluida: No procede"
    # Opcional en una fila con fórmula: sin texto en el precio (rompería su fórmula)
    assert hoja["F9"].value is None and hoja["G9"].value == "=E9*F9"  # sus fórmulas, intactas
    assert hoja["H9"].value == "Opcional: 2,00 €/m² (fuera del total)"
    assert hoja["F10"].value == 600 and hoja["G10"].value == 600
    # Al final, el total de cada capítulo y el general de nuestra oferta
    resumen = [(f[0], f[2], f[6]) for f in hoja.iter_rows(min_row=13, values_only=True)
               if any(f)]  # fmt: skip
    assert resumen == [
        (None, f"RESUMEN DE NUESTRA OFERTA ({p.version_actual})", None),
        ("01", "MOVIMIENTO DE TIERRAS", 1400),
        ("02", "ALBAÑILERÍA", 600),
        (None, "TOTAL (sin IVA)", 2000),
        (None, "Opcionales (fuera del total)", 2469.12),
    ]
    assert hoja["A1"].value == "PRESUPUESTO DE EJECUCIÓN MATERIAL"
    assert respuesta.rellenas == 2 and respuesta.avisos == []


def test_oferta_en_el_navegador_con_el_logo_por_la_url_de_media(cliente_con_rol, version,
                                                               settings):  # fmt: skip
    from django.core.files.base import ContentFile

    from empresa.models import Empresa

    empresa = Empresa.actual()
    empresa.logo.save("logo.png", ContentFile(b"\x89PNG"), save=True)
    empresa.pct_retencion_garantia, empresa.orden_retencion_iva = D("5"), "base"
    empresa.save()
    html = (
        cliente_con_rol("Gerencia")
        .get(f"/presupuestos/{version.presupuesto_id}/oferta.pdf?html=1")
        .content.decode()
    )
    assert f'src="{settings.MEDIA_URL}{empresa.logo.name}"' in html and "file://" not in html
    assert "Retención e IVA" in html
    assert "file://" in salidas.html_oferta(version, None)  # para WeasyPrint, por la ruta
