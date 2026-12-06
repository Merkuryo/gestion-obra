"""Importar el Excel del cliente a un presupuesto: subir, hoja y columnas con vista previa,
mapeo guardado por cliente y reaplicado, revisión, importar y deshacer
(presupuestos/documentos_excel.py y sus pantallas). Los Excel se generan en el test con datos
inventados (importadores/tests/excel_muestra.py)."""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.models import Importacion
from importadores.tests import excel_muestra as m
from presupuestos.models import (
    Capitulo,
    DocumentoCliente,
    Linea,
    LineaMedicion,
    MapeoImportacion,
    Presupuesto,
)

pytestmark = pytest.mark.django_db
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def gerencia(cliente_con_rol, empresa):
    return cliente_con_rol("Gerencia")


def _subir(cliente, presupuesto, contenido=None, nombre="partidas.xlsx", **extra):
    fichero = SimpleUploadedFile(nombre, m.presupuesto() if contenido is None else contenido, XLSX)
    respuesta = cliente.post(f"/presupuestos/{presupuesto.pk}/documentos/", {"fichero": fichero},
                             **extra)  # fmt: skip
    return respuesta, DocumentoCliente.objects.order_by("-pk").first()


def _url(documento, resto=""):
    return f"/presupuestos/{documento.version.presupuesto_id}/documentos/{documento.pk}/{resto}"


def _columnas(documento, accion="leer", **cambios):
    """Los datos del paso de columnas con lo propuesto (y cambios: col_<campo>, fila…)."""
    documento.refresh_from_db()
    datos = {"hoja": documento.mapeo["hoja"], "fila": str(documento.mapeo["fila"]),
             "accion": accion}  # fmt: skip
    for campo, j in documento.mapeo["columnas"].items():
        datos[f"col_{campo}"] = str(j)
    datos.update(cambios)
    return {k: v for k, v in datos.items() if v is not None}


def _importar(cliente, documento):
    return cliente.post(_url(documento, "revisar/"), {"filas": json.dumps({}),
                                                      "accion": "importar"})  # fmt: skip


# ── Subir y columnas ───────────────────────────────────────────────────────────


def test_subir_propone_cabecera_y_columnas_con_vista_previa(gerencia, nuevo_presupuesto):
    respuesta, documento = _subir(gerencia, nuevo_presupuesto())
    assert respuesta.status_code == 302 and respuesta.url == _url(documento)
    assert (documento.formato, documento.estado) == ("excel", DocumentoCliente.ELEGIR)
    assert documento.mapeo == {"hoja": "Presupuesto", "fila": 4, "columnas": {
        "codigo": 0, "unidad": 1, "resumen": 2, "texto": 3, "medicion": 4, "precio": 5,
        "importe": 6}}  # fmt: skip
    assert documento.original.name.endswith(".xlsx")
    html = gerencia.get(_url(documento)).content.decode()
    assert "Excel del cliente" in html and "1. Hoja y columnas" in html
    assert 'name="fila" inputmode="numeric" value="4"' in html
    assert '<option value="4" selected>E · Medición</option>' in html
    assert "PRESUPUESTO DE EJECUCIÓN MATERIAL" in html  # filas de alrededor de la cabecera
    assert "Excavación en zanja" in html and "1.234,56" in html  # vista previa interpretada
    assert 'hx-target="#vista-previa"' in html and "Leer las partidas" in html
    assert "estas columnas se guardan para <strong>Obras del Norte SL</strong>" in html


def test_vista_previa_con_htmx_y_columnas_que_no_valen(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto())
    # Sin medición: la vista previa se recarga sola (HTMX) y se recuerda lo elegido
    datos = _columnas(documento, "previa", col_medicion="")
    respuesta = gerencia.post(_url(documento, "columnas/"), datos, HTTP_HX_REQUEST="true")
    html = respuesta.content.decode()
    assert respuesta.status_code == 200 and "<html" not in html and "Excavación" in html
    documento.refresh_from_db()
    assert "medicion" not in documento.mapeo["columnas"]
    # Leer así no vale; tampoco la misma columna para dos datos
    respuesta = gerencia.post(_url(documento, "columnas/"), _columnas(documento, col_uds="0"))
    assert respuesta.status_code == 422
    html = respuesta.content.decode()
    assert "Elige la columna de la medición" in html
    assert "La columna A está elegida para código y para uds." in html
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.ELEGIR


def test_otra_fila_de_cabecera_y_otra_hoja(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto(), m.varias_hojas())
    assert documento.mapeo["hoja"] == "Partidas"  # la que tiene las partidas
    assert [h["nombre"] for h in documento.hojas] == ["Portada", "Resumen", "Partidas"]
    html = gerencia.get(_url(documento)).content.decode()
    assert "Partidas (2 filas con medición)" in html
    gerencia.post(_url(documento, "columnas/"), {"hoja": "Resumen", "accion": "hoja"})
    documento.refresh_from_db()
    assert documento.mapeo == {"hoja": "Resumen", "fila": 1, "columnas": {}}
    gerencia.post(_url(documento, "columnas/"), {"hoja": "Partidas", "fila": "1",
                                                 "accion": "fila"})  # fmt: skip
    documento.refresh_from_db()
    assert documento.mapeo["columnas"]["medicion"] == 4


def test_leer_guarda_el_mapeo_en_el_cliente_y_revisa(gerencia, nuevo_presupuesto, cliente):
    p = nuevo_presupuesto()
    _, documento = _subir(gerencia, p)
    respuesta = gerencia.post(_url(documento, "columnas/"), _columnas(documento), follow=True)
    html = respuesta.content.decode()
    assert "Columnas guardadas para Obras del Norte SL" in html
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.REVISAR
    mapeo = MapeoImportacion.objects.get(tercero=cliente)
    assert (mapeo.hoja, mapeo.fila_cabecera) == ("Presupuesto", 4)
    assert mapeo.columnas["medicion"] == {"cabecera": "medicion", "texto": "Medición",
                                          "letra": "E"}  # fmt: skip
    assert mapeo.history.count() == 1
    # La revisión es la del PDF, con la fila de la hoja en vez de la página
    assert "Hoja «Presupuesto», cabecera en la fila 4" in html
    assert "fila 6" in html and "Fila del capítulo en el Excel" in html
    assert 'value="1234,56"' in html and "Elegir otras columnas" in html
    # Volver a las columnas
    gerencia.post(_url(documento, "volver/"))
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.ELEGIR


def test_el_mapeo_del_cliente_se_aplica_solo(gerencia, nuevo_presupuesto, cliente, gerente):
    _, primero = _subir(gerencia, nuevo_presupuesto())
    gerencia.post(_url(primero, "columnas/"), _columnas(primero, col_texto=""))
    # Otro presupuesto del mismo cliente con las columnas en otro orden y más filas de título
    otro = m.libro({"Mediciones": [
        ["Cliente: ejemplo"], [], [], [],
        ["Medición", "Código", "Ud", "Resumen", "Descripción", "Importe", "Precio"],
        [3, "05.01", "ud", "Puerta de paso", "Puerta de madera lacada.", 600, 200],
    ]})  # fmt: skip
    respuesta, documento = _subir(gerencia, nuevo_presupuesto(), otro, follow=True)
    assert "Mapeo de Obras del Norte SL aplicado" in respuesta.content.decode()
    assert documento.estado == DocumentoCliente.REVISAR
    assert documento.mapeo == {
        "hoja": "Mediciones", "fila": 5, "origen": "cliente",
        "columnas": {"codigo": 1, "unidad": 2, "resumen": 3, "medicion": 0, "precio": 6,
                     "importe": 5},
    }  # fmt: skip
    partida = documento.lectura["elementos"][0]
    assert (partida["codigo"], partida["medicion"], partida["precio"]) == ("05.01", "3", "200")
    assert partida["texto"] == ""  # «Descripción» no estaba en el mapeo
    html = gerencia.get(_url(documento)).content.decode()
    assert "Mapeo de Obras del Norte SL aplicado" in html


def test_cabeceras_cambiadas_avisa_y_vuelve_a_las_columnas(gerencia, nuevo_presupuesto, cliente):
    _, primero = _subir(gerencia, nuevo_presupuesto())
    gerencia.post(_url(primero, "columnas/"), _columnas(primero))
    cambiada = m.presupuesto(cabecera=["Ref.", "Ud", "Resumen", "Descripción", "Cantidad",
                                       "Precio", "Importe"])  # fmt: skip
    _, documento = _subir(gerencia, nuevo_presupuesto(), cambiada)
    assert documento.estado == DocumentoCliente.ELEGIR
    aviso = documento.mapeo["aviso"]
    assert aviso == (
        "Las cabeceras de este Excel no coinciden con el mapeo de Obras del Norte SL: no se "
        "encuentran «Código» y «Medición». Se proponen las columnas por los nombres de este "
        "Excel: revísalas."
    )
    # Lo que coincide y lo que se propone por el nombre
    assert documento.mapeo["columnas"]["unidad"] == 1
    columnas = documento.mapeo["columnas"]
    assert (columnas["codigo"], columnas["medicion"]) == (0, 4)
    html = gerencia.get(_url(documento)).content.decode()
    assert "no coinciden con el mapeo de Obras del Norte SL" in html
    # Al leer, el mapeo del cliente se actualiza con las cabeceras nuevas
    gerencia.post(_url(documento, "columnas/"), _columnas(documento))
    mapeo = MapeoImportacion.objects.get(tercero=cliente)
    assert mapeo.columnas["codigo"]["cabecera"] == "ref"
    assert mapeo.history.count() == 2


def test_mapeo_que_no_coincide_parte_de_la_propuesta_de_este_excel(gerencia, nuevo_presupuesto):
    # El cliente guardó «Descripción» como resumen (su Excel no tenía columna de resumen)
    primero = m.libro({"P": [["Código", "Descripción", "Ud", "Medición", "Precio"],
                             ["01.01", "Partida", "ud", 1, 2]]})  # fmt: skip
    _, documento = _subir(gerencia, nuevo_presupuesto(), primero)
    assert documento.mapeo["columnas"]["resumen"] == 1
    gerencia.post(_url(documento, "columnas/"), _columnas(documento))
    # Ahora trae Resumen y Descripción, y «Precio» se llama distinto: no coincide
    otro = m.libro({"P": [["Código", "Resumen", "Descripción", "Ud", "Medición", "P. Unit.",
                           "Observaciones del cliente"],
                          ["01.01", "Corto", "Largo", "ud", 1, 2, "x"]]})  # fmt: skip
    _, documento = _subir(gerencia, nuevo_presupuesto(), otro)
    assert "no se encuentra «Precio»" in documento.mapeo["aviso"]
    columnas = documento.mapeo["columnas"]
    assert (columnas["resumen"], columnas["texto"]) == (1, 2)  # por los nombres, no «arrastrado»
    assert (columnas["codigo"], columnas["unidad"], columnas["medicion"]) == (0, 3, 4)


def test_vista_previa_con_decimales_fijos(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto())
    html = gerencia.get(_url(documento)).content.decode()
    previa = html.split('id="vista-previa"')[1]
    assert "100,000" in previa and "12,50" in previa and "1.250,00" in previa
    assert "1.234,560" in previa and "1,50" in previa


# ── Importar y deshacer ────────────────────────────────────────────────────────


def test_importar_capitulos_lineas_mediciones_y_guarda_el_excel(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    _, documento = _subir(gerencia, p, m.con_detalle(), nombre="mediciones.xlsm")
    gerencia.post(_url(documento, "columnas/"), _columnas(documento))
    respuesta = _importar(gerencia, documento)
    assert respuesta.status_code == 302
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.IMPORTADO
    assert documento.importacion.tipo == Importacion.EXCEL_CLIENTE
    assert documento.original.name.endswith(".xlsm")  # el Excel se guarda entero
    capitulo = Capitulo.objects.get(version=p.version_actual)
    assert (capitulo.codigo, capitulo.titulo) == ("03", "REVESTIMIENTOS")
    lineas = {x.codigo: x for x in Linea.objects.filter(version=p.version_actual)}
    assert set(lineas) == {"03.01", "03.02", "03.03"}
    assert lineas["03.02"].medicion_cliente == D("25.000")
    assert lineas["03.02"].descripcion_original == ("Guarnecido de yeso maestreado en paredes y "
                                                    "techos.")  # fmt: skip
    assert lineas["03.01"].precio_referencia == D("20.0000") and lineas["03.01"].orden_cliente == 1
    assert LineaMedicion.objects.filter(linea=lineas["03.01"]).count() == 2
    assert lineas["03.01"].history.first().history_change_reason == ("Importado del Excel "
                                                                     "mediciones.xlsm")  # fmt: skip
    # Descargar el Excel importado (quien ve el presupuesto)
    descarga = gerencia.get(_url(documento, "original/"))
    assert descarga.status_code == 200
    assert b"".join(descarga.streaming_content)[:2] == b"PK"
    assert 'filename="mediciones.xlsm"' in descarga["Content-Disposition"]
    ficha = gerencia.get(f"/presupuestos/{p.pk}/").content.decode()
    assert "bi-file-earmark-spreadsheet" in ficha and "mediciones.xlsm" in ficha


def test_hoja_sin_codigos_se_numera_y_se_puede_cambiar(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    _, documento = _subir(gerencia, p, m.a_mano())
    html = gerencia.get(_url(documento)).content.decode()
    assert "La hoja no trae códigos" in html and "01.01" in html  # ya en la vista previa
    gerencia.post(_url(documento, "columnas/"), _columnas(documento))
    html = gerencia.get(_url(documento)).content.decode()
    assert "La hoja no trae códigos: se numeran al importar" in html
    assert "Partida sin código." not in html
    documento.refresh_from_db()
    indice = next(i for i, e in enumerate(documento.lectura["elementos"])
                  if e["codigo"] == "02.01")  # fmt: skip
    assert f'name="e{indice}_codigo" data-campo="codigo" value="02.01"' in html
    gerencia.post(_url(documento, "revisar/"), {"filas": json.dumps({f"e{indice}": {
        "codigo": "02.10"}}), "accion": "importar"})  # fmt: skip
    capitulos = Capitulo.objects.filter(version=p.version_actual).order_by("codigo")
    assert [(c.codigo, c.titulo) for c in capitulos] == [("01", "CIMENTACIÓN"),
                                                         ("02", "ESTRUCTURA")]  # fmt: skip
    lineas = Linea.objects.filter(version=p.version_actual)
    assert sorted((x.capitulo.codigo, x.codigo) for x in lineas) == [
        ("01", "01.01"),
        ("01", "01.02"),
        ("02", "02.10"),
    ]


def test_codigos_repetidos_saltar_o_anadir(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    _, documento = _subir(gerencia, p)
    gerencia.post(_url(documento, "columnas/"), _columnas(documento))
    _importar(gerencia, documento)
    assert Linea.objects.filter(version=p.version_actual).count() == 4
    _, otro = _subir(gerencia, p)  # el mapeo del cliente se aplica solo
    otro.refresh_from_db()
    assert otro.estado == DocumentoCliente.REVISAR
    html = gerencia.get(_url(otro)).content.decode()
    assert html.count("Ya hay una línea con este código en el presupuesto.") == 4
    indice = next(i for i, e in enumerate(otro.lectura["elementos"]) if e["codigo"] == "01.01")
    gerencia.post(_url(otro, "revisar/"), {"filas": json.dumps({f"e{indice}": {
        "existente": "anadir"}}), "accion": "importar"})  # fmt: skip
    codigos = list(Linea.objects.filter(version=p.version_actual).values_list("codigo", flat=True))
    assert sorted(codigos) == ["01.01", "01.01", "01.02", "02.01", "02.02"]


def test_deshacer_borra_lo_importado_y_el_excel(gerencia, nuevo_presupuesto,
                                                django_capture_on_commit_callbacks):  # fmt: skip
    p = nuevo_presupuesto()
    _, documento = _subir(gerencia, p)
    gerencia.post(_url(documento, "columnas/"), _columnas(documento))
    _importar(gerencia, documento)
    documento.refresh_from_db()
    ruta = documento.original.path
    with django_capture_on_commit_callbacks(execute=True):
        respuesta = gerencia.post(_url(documento, "deshacer/"), {"confirmo": "1"})
    assert respuesta.status_code == 302
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.DESHECHO
    assert not Linea.objects.filter(version=p.version_actual).exists()
    assert not Capitulo.objects.filter(version=p.version_actual).exists()
    assert not documento.original
    assert not Path(ruta).exists()


def test_importes_que_no_cuadran_en_la_revision(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto(), m.presupuesto(importe_02=2500))
    gerencia.post(_url(documento, "columnas/"), _columnas(documento))
    html = gerencia.get(_url(documento)).content.decode()
    assert (
        "La suma de sus partidas (2.403,10) no cuadra con su fila en el Excel (2.500,00)." in html
    )
    assert "text-bg-danger" in html


# ── Ficheros que no valen y permisos ───────────────────────────────────────────


def test_xls_antiguo_y_tamano(gerencia, nuevo_presupuesto, monkeypatch):
    p = nuevo_presupuesto()
    respuesta, _ = _subir(gerencia, p, m.xls_antiguo(), nombre="viejo.xls", follow=True)
    assert "Es un Excel antiguo (.xls): ábrelo en tu hoja de cálculo, guárdalo como .xlsx" in (
        respuesta.content.decode())  # fmt: skip
    respuesta, _ = _subir(gerencia, p, b"no es un excel", follow=True)
    assert "El fichero no es un Excel (.xlsx o .xlsm)." in respuesta.content.decode()
    respuesta, _ = _subir(gerencia, p, b"PK\x03\x04 roto", follow=True)
    assert "No se puede abrir el Excel" in respuesta.content.decode()
    monkeypatch.setattr("presupuestos.formularios.MAX_EXCEL_MB", 0)
    respuesta, _ = _subir(gerencia, p, follow=True)
    assert "El Excel pasa de 0 MB." in respuesta.content.decode()
    assert not DocumentoCliente.objects.exists()


def test_sin_ver_importes_no_ve_ni_cambia_precio_ni_importe(cliente_con_rol, empresa,
                                                            nuevo_presupuesto):  # fmt: skip
    from core.models import Rol

    tecnico = cliente_con_rol("Oficina técnica")
    Rol.objects.get(nombre="Oficina técnica").permisos.filter(parte="presupuestos").update(
        ver_importes=False
    )
    _, documento = _subir(tecnico, nuevo_presupuesto())
    html = tecnico.get(_url(documento)).content.decode()
    assert 'name="col_precio"' not in html and "12,5" not in html and "1.250" not in html
    assert "<td>(oculto)</td>" in html and "<td>100</td>" in html  # la medición sí se ve
    datos = _columnas(documento, col_precio="2")  # intenta cambiarlo: no se hace caso
    tecnico.post(_url(documento, "columnas/"), datos)
    documento.refresh_from_db()
    assert documento.mapeo["columnas"]["precio"] == 5
    assert documento.estado == DocumentoCliente.REVISAR


def test_ficha_del_tercero_ve_y_borra_el_mapeo(gerencia, cliente_con_rol, nuevo_presupuesto,
                                               cliente, gerente):  # fmt: skip
    _, documento = _subir(gerencia, nuevo_presupuesto())
    gerencia.post(_url(documento, "columnas/"), _columnas(documento))
    mapeo = MapeoImportacion.objects.get(tercero=cliente)
    html = gerencia.get(f"/terceros/{cliente.pk}/").content.decode()
    assert "Columnas de su Excel" in html and "<td>Medición</td>" in html
    assert "medicion" not in html.split("Columnas de su Excel")[1].split("</section>")[0]
    assert f"/presupuestos/mapeos/{mapeo.pk}/borrar/" in html
    # Administración ve presupuestos pero no los edita: lo ve y no lo puede borrar (el cliente
    # HTTP es el mismo: cambia de usuario)
    admin = cliente_con_rol("Administración")
    html = admin.get(f"/terceros/{cliente.pk}/").content.decode()
    assert "Columnas de su Excel" in html and "/borrar/" not in html
    assert admin.post(f"/presupuestos/mapeos/{mapeo.pk}/borrar/").status_code == 403
    admin.force_login(gerente)
    respuesta = admin.post(f"/presupuestos/mapeos/{mapeo.pk}/borrar/", follow=True)
    assert "Mapeo de columnas de Obras del Norte SL borrado" in respuesta.content.decode()
    assert not MapeoImportacion.objects.exists()
    assert MapeoImportacion.history.filter(history_type="-").count() == 1


def test_presupuesto_cerrado_no_se_sube(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    p.version_actual.__class__.objects.filter(pk=p.version_actual.pk).update(estado="enviada")
    respuesta, documento = _subir(gerencia, Presupuesto.objects.get(pk=p.pk), follow=True)
    assert documento is None
    assert "no se puede cambiar" in respuesta.content.decode()
