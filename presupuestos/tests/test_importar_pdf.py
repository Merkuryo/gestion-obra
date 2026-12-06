"""Importar el PDF del cliente a un presupuesto: subir, elegir páginas, revisar, importar y
deshacer (presupuestos/documentos.py y sus pantallas). Los PDF son propios e inventados
(importadores/tests/pdf_muestra.py)."""

import json
from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core import importaciones
from core.models import Importacion
from importadores.tests import pdf_muestra
from presupuestos import documentos, servicios
from presupuestos.models import Capitulo, DocumentoCliente, Linea, LineaMedicion, Version

pytestmark = pytest.mark.django_db


@pytest.fixture
def gerencia(cliente_con_rol, empresa):
    return cliente_con_rol("Gerencia")


def _fichero(contenido=None, nombre="proyecto.pdf"):
    return SimpleUploadedFile(nombre, pdf_muestra.libro() if contenido is None else contenido,
                              "application/pdf")  # fmt: skip


def _url(documento, resto=""):
    return f"/presupuestos/{documento.version.presupuesto_id}/documentos/{documento.pk}/{resto}"


def _subir(cliente, presupuesto, contenido=None):
    respuesta = cliente.post(f"/presupuestos/{presupuesto.pk}/documentos/",
                             {"fichero": _fichero(contenido)})  # fmt: skip
    documento = DocumentoCliente.objects.order_by("-pk").first()
    return respuesta, documento


def _tramos(documento, cambios=None):
    """Los datos del formulario del paso 1 con los tramos propuestos (y cambios por fila)."""
    datos = {"num_tramos": str(len(documento.tramos) + 2)}
    for i, t in enumerate(documento.tramos):
        t = {**t, **(cambios or {}).get(i, {})}
        datos[f"clase_{i}"], datos[f"paginas_{i}"] = t["clase"], t["paginas"]
        if t["incluir"]:
            datos[f"incluir_{i}"] = "on"
    return datos


def _a_revision(cliente, presupuesto, contenido=None):
    _, documento = _subir(cliente, presupuesto, contenido)
    cliente.post(_url(documento, "paginas/"), _tramos(documento))
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.REVISAR
    return documento


def _indice(documento, codigo):
    return next(i for i, e in enumerate(documento.lectura["elementos"]) if e["codigo"] == codigo)


def _revisar(cliente, documento, filas, accion="guardar"):
    return cliente.post(_url(documento, "revisar/"), {"filas": json.dumps(filas),
                                                      "accion": accion})  # fmt: skip


# ── Paso 1: subir y elegir las páginas ─────────────────────────────────────────


def test_subir_propone_las_secciones(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    ficha = gerencia.get(f"/presupuestos/{p.pk}/").content.decode()
    assert "Documento del cliente" in ficha and 'name="fichero"' in ficha
    respuesta, documento = _subir(gerencia, p)
    assert respuesta.status_code == 302 and respuesta.url == _url(documento)
    assert documento.estado == DocumentoCliente.ELEGIR and documento.paginas == 12
    assert documento.nombre == "proyecto.pdf" and documento.original
    assert [(t["titulo"], t["paginas"], t["incluir"]) for t in documento.tramos] == [
        ("MEDICIONES", "6-7", True), ("PRESUPUESTO", "8-9", True),
        ("CUADRO DE DESCOMPUESTOS", "10-11", False), ("RESUMEN DE PRESUPUESTO", "12", True),
    ]  # fmt: skip
    html = gerencia.get(_url(documento)).content.decode()
    assert "Secciones que se leen" in html and 'value="8-9"' in html
    assert "Otra (sin título detectado)" in html  # filas libres para tramos sin título
    assert f'hx-get="{_url(documento, "miniaturas/")}?desde=6"' in html
    ficha = gerencia.get(f"/presupuestos/{p.pk}/").content.decode()
    assert "Seguir con la importación" in ficha


def test_miniaturas_y_paginas(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto())
    html = gerencia.get(_url(documento, "miniaturas/?desde=5")).content.decode()
    assert html.count('loading="lazy"') == 8  # de la 5 a la 12
    assert "p. 6 · " in html and "Mediciones" in html and "Anteriores" in html
    assert "Siguientes" not in html
    png = gerencia.get(_url(documento, "pagina/8.png"))
    assert png["Content-Type"] == "image/png" and png.content.startswith(b"\x89PNG")
    assert gerencia.get(_url(documento, "pagina/13.png")).status_code == 404


@pytest.mark.parametrize("cambios, error", [
    ({1: {"paginas": "8-20"}}, "PRESUPUESTO: La página 20 no existe: el PDF tiene 12."),
    ({1: {"paginas": "9-8"}}, "PRESUPUESTO: El tramo «9-8» va al revés."),
    ({1: {"paginas": "8 a 9"}}, "PRESUPUESTO: No se entiende «a»"),
    ({1: {"paginas": "7-9"}}, "La página 7 está en dos secciones."),
    ({2: {"incluir": True}}, "CUADRO DE DESCOMPUESTOS: los cuadros de precios y de"),
    ({0: {"incluir": False}, 1: {"incluir": False}},
     "Elige al menos una sección de presupuesto o de mediciones."),
])  # fmt: skip
def test_paginas_que_no_valen(gerencia, nuevo_presupuesto, cambios, error):
    _, documento = _subir(gerencia, nuevo_presupuesto())
    respuesta = gerencia.post(_url(documento, "paginas/"), _tramos(documento, cambios))
    assert respuesta.status_code == 422
    assert error in respuesta.content.decode()
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.ELEGIR


def test_tramo_libre_y_paginas_sueltas(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto())
    datos = _tramos(documento, {0: {"incluir": False}, 3: {"incluir": False}})
    # El presupuesto, por partes: 8 y, en una fila libre, la 9
    datos.update({"paginas_1": "8", "clase_4": "presupuesto", "paginas_4": "9",
                  "incluir_4": "on"})  # fmt: skip
    gerencia.post(_url(documento, "paginas/"), datos)
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.REVISAR
    assert documento.tramos[-1] == {"titulo": "", "clase": "presupuesto", "paginas": "9",
                                    "incluir": True}  # fmt: skip
    codigos = [e["codigo"] for e in documento.lectura["elementos"]]
    assert "02.02" in codigos and "01.03" not in codigos  # sin mediciones


def test_subir_solo_pdf_y_hasta_100_mb(gerencia, nuevo_presupuesto, monkeypatch):
    p = nuevo_presupuesto()
    url = f"/presupuestos/{p.pk}/documentos/"
    respuesta = gerencia.post(url, {"fichero": _fichero(b"PK\x03\x04", "proyecto.pdf")},
                              follow=True)  # fmt: skip
    assert "El fichero no es un PDF." in respuesta.content.decode()
    respuesta = gerencia.post(url, {"fichero": _fichero(nombre="proyecto.docx")}, follow=True)
    html = respuesta.content.decode()
    assert "El fichero debe ser un PDF, un Excel (.xlsx o .xlsm) o un BC3." in html
    monkeypatch.setattr("presupuestos.formularios.MAX_PDF_MB", 0)
    respuesta = gerencia.post(url, {"fichero": _fichero()}, follow=True)
    assert "El PDF pasa de 0 MB." in respuesta.content.decode()
    assert not DocumentoCliente.objects.exists()


def test_pdf_danado(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto(), b"%PDF-1.4 roto")
    assert documento.estado == DocumentoCliente.ERROR
    html = gerencia.get(_url(documento)).content.decode()
    assert "No se puede abrir el PDF: puede estar dañado o protegido con contraseña." in html


def test_escaneado(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto(), pdf_muestra.escaneado(3))
    assert documento.estado == DocumentoCliente.ELEGIR and documento.sin_texto == [1, 2, 3]
    html = gerencia.get(_url(documento)).content.decode()
    assert "parece un PDF escaneado" in html and "No se ha encontrado ningún título" in html
    datos = {"num_tramos": "2", "clase_0": "presupuesto", "paginas_0": "1-3", "incluir_0": "on"}
    respuesta = gerencia.post(_url(documento, "paginas/"), datos)
    assert respuesta.status_code == 422
    assert "La lectura con inteligencia artificial llegará con el servidor MCP" in (
        respuesta.content.decode()
    )


# ── Paso 2: lectura en segundo plano ───────────────────────────────────────────


def test_progreso_y_lectura_interrumpida(gerencia, nuevo_presupuesto, gerente):
    _, documento = _subir(gerencia, nuevo_presupuesto())
    respuesta = gerencia.get(_url(documento, "progreso/"))
    assert respuesta.status_code == 204 and respuesta["HX-Refresh"] == "true"  # ya ha leído
    DocumentoCliente.objects.filter(pk=documento.pk).update(
        estado=DocumentoCliente.LEYENDO, paso=DocumentoCliente.SECCIONES, progreso=40
    )
    html = gerencia.get(_url(documento)).content.decode()
    assert "Buscando las secciones" in html and 'hx-trigger="every 1s"' in html
    assert "40 %" in html and "Volver a leer" not in html
    assert gerencia.get(_url(documento, "progreso/")).status_code == 200
    # Sin avanzar desde hace rato: el servidor se reinició a mitad
    DocumentoCliente.objects.filter(pk=documento.pk).update(
        modificado_en=timezone.now() - timedelta(minutes=5)
    )
    html = gerencia.get(_url(documento)).content.decode()
    assert "La lectura se ha parado" in html and 'hx-trigger="every 1s"' not in html
    gerencia.post(_url(documento, "releer/"))
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.ELEGIR and documento.progreso == 100


def test_se_lee_en_un_hilo(nuevo_presupuesto, gerente, settings, monkeypatch,
                           django_capture_on_commit_callbacks):  # fmt: skip
    settings.PDF_EN_SEGUNDO_PLANO = True
    hilos = []

    class Hilo:
        def __init__(self, target, args, daemon):
            hilos.append((target, args, daemon))

        def start(self):
            hilos.append("arrancado")

    monkeypatch.setattr(documentos.threading, "Thread", Hilo)
    with django_capture_on_commit_callbacks(execute=True):
        documento = documentos.subir(nuevo_presupuesto().version_actual, _fichero(), gerente)
    # La subida vuelve en el acto; la lectura, en un hilo que cierra sus conexiones al acabar
    assert documento.estado == DocumentoCliente.LEYENDO
    assert hilos == [(documentos._hilo, (documentos.leer_secciones, documento.pk), True),
                     "arrancado"]  # fmt: skip


def test_cancelar_a_mitad_no_lo_pisa_la_lectura(nuevo_presupuesto, gerente):
    documento = documentos.subir(nuevo_presupuesto().version_actual, _fichero(), gerente)
    DocumentoCliente.objects.filter(pk=documento.pk).update(estado=DocumentoCliente.LEYENDO)
    documentos.cancelar(documento, gerente)
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.CANCELADO and not documento.original
    documentos.leer_secciones(documento.pk)  # el hilo que terminaba a la vez
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.CANCELADO


# ── Paso 3: revisión ───────────────────────────────────────────────────────────


def test_revision_con_avisos_y_cuadre(gerencia, nuevo_presupuesto):
    documento = _a_revision(gerencia, nuevo_presupuesto())
    html = gerencia.get(_url(documento)).content.decode()
    assert "<strong>5</strong> partidas y <strong>3</strong> capítulos marcados" in html
    assert "2 filas con aviso." in html
    assert "No está en MEDICIONES." in html and "Está en MEDICIONES pero no en el" in html
    assert "Totales por capítulo" in html and "98.370,92" in html and "text-bg-danger" not in html
    assert 'data-envio-filas="filas"' in html and 'data-fila="e1"' in html
    assert 'name="e1_texto" data-campo="texto"' in html and "Ventanas fachada PP-ABC-10" in html
    solo = gerencia.get(_url(documento, "?avisos=1")).content.decode()
    assert solo.count('data-fila="e') == 2 and 'name="solo_avisos" value="1"' in solo


def test_revision_sin_ver_importes_no_ensena_precios(cliente_con_rol, empresa, gerente,
                                                     nuevo_presupuesto):  # fmt: skip
    from core.models import Rol

    tecnico = cliente_con_rol("Oficina técnica")
    Rol.objects.get(nombre="Oficina técnica").permisos.filter(parte="presupuestos").update(
        ver_importes=False
    )
    documento = _a_revision(tecnico, nuevo_presupuesto())
    html = tecnico.get(_url(documento)).content.decode()
    assert "_precio" not in html and "98.370,92" not in html and "Totales por capítulo" in html
    # Lo que no se ve no se cambia
    i = _indice(documento, "01.01")
    _revisar(tecnico, documento, {f"e{i}": {"precio": "1"}})
    documento.refresh_from_db()
    assert documento.lectura["elementos"][i]["precio"] == "45.20"


def test_corregir_en_la_revision(gerencia, nuevo_presupuesto):
    documento = _a_revision(gerencia, nuevo_presupuesto())
    i, j = _indice(documento, "01.01"), _indice(documento, "01.03")
    respuesta = _revisar(gerencia, documento, {
        f"e{i}": {"resumen": "Desmontaje de ventanas", "medicion": "1,2,3"},
        f"e{j}": {"incluir": "on"},
    })  # fmt: skip
    assert respuesta.status_code == 422
    html = respuesta.content.decode()
    assert "No se entiende el número «1,2,3»" in html and 'value="1,2,3"' in html
    documento.refresh_from_db()
    assert documento.lectura["elementos"][i]["resumen"] == "Desmontaje de carpintería"  # nada
    _revisar(
        gerencia,
        documento,
        {
            f"e{i}": {"resumen": "Desmontaje de ventanas", "medicion": "7,5"},
            f"e{j}": {"incluir": "on"},
        },
    )
    documento.refresh_from_db()
    e = documento.lectura["elementos"]
    assert (e[i]["resumen"], e[i]["medicion"], e[j]["incluir"]) == (
        "Desmontaje de ventanas", "7.5", True)  # fmt: skip
    html = gerencia.get(_url(documento)).content.decode()
    assert 'value="Desmontaje de ventanas"' in html
    assert "El importe del documento (271,20) no es medición × precio (339,00)." in html
    assert not Linea.objects.exists()  # nada se guarda hasta importar


def test_revision_con_numeros_en_formato_de_espana(gerencia, nuevo_presupuesto):
    documento = _a_revision(gerencia, nuevo_presupuesto())
    i = _indice(documento, "01.01")
    html = gerencia.get(_url(documento)).content.decode()
    assert f'name="e{i}_medicion" data-campo="medicion" value="6,00"' in html
    assert f'name="e{i}_precio" data-campo="precio" value="45,20"' in html
    assert 'value="6.00"' not in html and 'value="45.20"' not in html
    # Lo que se ve vuelve tal cual: se lee con coma decimal y no cambia
    _revisar(gerencia, documento, {f"e{i}": {"medicion": "6,00", "precio": "45,20"}})
    documento.refresh_from_db()
    e = documento.lectura["elementos"][i]
    assert (e["medicion"], e["precio"]) == ("6.00", "45.20")
    _revisar(gerencia, documento, {f"e{i}": {"medicion": "1.234,5"}})
    documento.refresh_from_db()
    assert documento.lectura["elementos"][i]["medicion"] == "1234.5"
    html = gerencia.get(_url(documento)).content.decode()
    assert f'name="e{i}_medicion" data-campo="medicion" value="1234,5"' in html


def test_revision_sin_script_campo_a_campo(gerencia, nuevo_presupuesto):
    documento = _a_revision(gerencia, nuevo_presupuesto())
    i = _indice(documento, "02.02")
    datos = {
        "mostradas": f"{i}",
        f"e{i}_codigo": "02.02",
        f"e{i}_resumen": "Ayudas",
        f"e{i}_medicion": "2",
        "accion": "guardar",
    }  # sin «incluir»: desmarcada
    gerencia.post(_url(documento, "revisar/"), datos)
    documento.refresh_from_db()
    e = documento.lectura["elementos"][i]
    assert (e["resumen"], e["medicion"], e["incluir"]) == ("Ayudas", "2", False)


# ── Paso 4: importar ───────────────────────────────────────────────────────────


def test_importar_crea_capitulos_lineas_y_mediciones(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    version = p.version_actual
    documento = _a_revision(gerencia, p)
    respuesta = _revisar(gerencia, documento, {}, "importar")
    assert respuesta.status_code == 302 and respuesta.url == f"/presupuestos/{p.pk}/"
    capitulos = {c.codigo: c for c in Capitulo.objects.filter(version=version)}
    lineas = {x.codigo: x for x in Linea.objects.filter(version=version)}
    assert sorted(capitulos) == ["01", "02", "02.01"]
    assert capitulos["02.01"].padre == capitulos["02"]
    assert set(lineas) == {"01.01", "01.02", "02.01.01", "02.01.02", "02.02"}  # 01.03, no
    assert lineas["02.02"].capitulo == capitulos["02"]
    assert lineas["02.01.01"].capitulo == capitulos["02.01"]
    linea = lineas["01.02"]
    assert (linea.unidad, linea.resumen, linea.medicion_cliente, linea.precio_referencia) == (
        "m²", "Demolición de solera", D("573.500"), D("12.4000"))  # fmt: skip
    assert linea.descripcion_original.startswith("Demolición de solera de hormigón en masa")
    assert linea.descripcion_trabajo == "" and linea.orden_cliente == 2
    assert lineas["02.02"].orden_cliente == 5  # cuenta las partidas del documento
    assert [(m.comentario, m.largo, m.ancho, m.parcial) for m in linea.mediciones.all()] == [
        ("Zona de taller", D("25.000"), D("20.000"), D("500.000")),
        ("Almacén", D("10.500"), D("7.000"), D("73.500")),
    ]  # fmt: skip
    assert linea.history.first().history_change_reason == "Importado del PDF proyecto.pdf"
    # El orden de los hermanos, como en el documento
    hijos_02 = servicios.arbol(version)[1].hijos
    assert [n.objeto.codigo for n in hijos_02] == ["02.01", "02.02"]
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.IMPORTADO and not documento.original
    assert documento.paginas_rango == "6-9, 12"
    from importadores import pdf_fichero

    assert pdf_fichero.numero_de_paginas(documento.rango.path) == 5
    importacion = documento.importacion
    assert importacion.tipo == Importacion.PDF_CLIENTE
    assert importacion.resumen == f"3 capítulos y 5 líneas en {version}"
    assert importacion.elementos.count() == 3 + 5 + 6  # capítulos, líneas y mediciones
    ficha = gerencia.get(f"/presupuestos/{p.pk}/").content.decode()
    assert "Importado: 3 capítulos y 5 líneas" in ficha
    assert "Medición del cliente: 2 líneas" in ficha and "Zona de taller" in ficha
    assert f'href="{_url(documento, "importado.pdf")}"' in ficha and "páginas 6-9, 12" in ficha
    pdf = gerencia.get(_url(documento, "importado.pdf"))
    assert pdf["Content-Type"] == "application/pdf"
    assert b"".join(pdf.streaming_content).startswith(b"%PDF")


def test_importar_al_final_y_codigos_que_ya_estan(gerencia, nuevo_presupuesto, gerente):
    p = nuevo_presupuesto()
    version = p.version_actual
    previo = servicios.nuevo_capitulo(version, gerente, titulo="Trabajos previos")
    servicios.nueva_linea(version, gerente, dentro_de=previo, codigo="01.01", resumen="Ya")
    documento = _a_revision(gerencia, p)
    i, j = _indice(documento, "01.01"), _indice(documento, "01.02")
    html = gerencia.get(_url(documento)).content.decode()
    assert "Ya hay una línea con este código en el presupuesto." in html
    assert f'name="e{i}_existente"' in html and f'name="e{j}_existente"' not in html
    assert "1 ya están en el presupuesto y se saltan" in html
    _revisar(gerencia, documento, {}, "importar")
    assert Linea.objects.filter(version=version, codigo="01.01").count() == 1  # se salta
    raiz = [n.objeto for n in servicios.arbol(version)]
    assert [str(x) for x in raiz] == ["Trabajos previos", "01 DEMOLICIONES", "02 CUBIERTAS"]
    # Otra vez, ahora añadiéndola igualmente
    documento = _a_revision(gerencia, p)
    _revisar(gerencia, documento, {f"e{i}": {"existente": "anadir"}}, "importar")
    assert Linea.objects.filter(version=version, codigo="01.01").count() == 2


def test_capitulo_desmarcado_sus_partidas_suben(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    documento = _a_revision(gerencia, p)
    _revisar(gerencia, documento, {f"e{_indice(documento, '02.01')}": {"incluir": ""}},
             "importar")  # fmt: skip
    linea = Linea.objects.get(codigo="02.01.01")
    assert linea.capitulo.codigo == "02"


def test_solo_mediciones_sin_precio(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    documento = _a_revision(gerencia, p, pdf_muestra.solo_mediciones())
    assert [t["titulo"] for t in documento.tramos] == ["MEDICIONES"]
    html = gerencia.get(_url(documento)).content.decode()
    assert "Sin precios: las partidas salen de MEDICIONES." in html
    assert "Totales por capítulo" not in html
    _revisar(gerencia, documento, {}, "importar")
    linea = Linea.objects.get(codigo="01.02")
    assert linea.medicion_cliente == D("573.500") and linea.precio_referencia is None
    assert linea.descripcion_original.startswith("Demolición de solera de hormigón")
    assert linea.mediciones.count() == 2 and Linea.objects.count() == 5


def test_presupuesto_y_mediciones_combinado(gerencia, nuevo_presupuesto):
    documento = _a_revision(gerencia, nuevo_presupuesto(), pdf_muestra.combinada())
    assert [(t["titulo"], t["clase"]) for t in documento.tramos] == [
        ("PRESUPUESTO Y MEDICIONES", "combinada")
    ]
    _revisar(gerencia, documento, {}, "importar")
    linea = Linea.objects.get(codigo="01.02")
    assert (linea.medicion_cliente, linea.precio_referencia) == (D("573.500"), D("12.4000"))
    assert [m.comentario for m in linea.mediciones.all()] == ["Taller", "Almacén"]


def test_importar_con_la_version_cerrada(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    documento = _a_revision(gerencia, p)
    Version.objects.filter(pk=p.version_actual.pk).update(estado=Version.ENVIADA)
    respuesta = _revisar(gerencia, documento, {}, "importar")
    assert respuesta.status_code == 302
    assert "está enviada: no se puede cambiar" in gerencia.get(respuesta.url).content.decode()
    assert not Linea.objects.exists()
    ficha = gerencia.get(f"/presupuestos/{p.pk}/").content.decode()
    assert 'name="fichero"' not in ficha  # con la versión cerrada no se sube


# ── Cancelar, volver y deshacer ────────────────────────────────────────────────


def test_volver_a_elegir_y_cancelar(gerencia, nuevo_presupuesto):
    p = nuevo_presupuesto()
    documento = _a_revision(gerencia, p)
    gerencia.post(_url(documento, "volver/"))
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.ELEGIR and documento.lectura == {}
    respuesta = gerencia.post(_url(documento, "cancelar/"))
    assert respuesta.url == f"/presupuestos/{p.pk}/"
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.CANCELADO and not documento.original
    assert "proyecto.pdf" not in gerencia.get(f"/presupuestos/{p.pk}/").content.decode()


def test_deshacer_respeta_lo_cambiado_y_lo_anadido(gerencia, nuevo_presupuesto, gerente):
    p = nuevo_presupuesto()
    version = p.version_actual
    documento = _a_revision(gerencia, p)
    _revisar(gerencia, documento, {}, "importar")
    documento.refresh_from_db()
    # Después de importar: una línea a mano dentro del capítulo 01 y otra importada, cambiada
    capitulo = Capitulo.objects.get(version=version, codigo="01")
    servicios.nueva_linea(version, gerente, dentro_de=capitulo, resumen="A mano")
    cambiada = Linea.objects.get(codigo="02.02")
    cambiada.motivo = "Revisar con el cliente"
    servicios.guardar_linea(cambiada, gerente)
    html = gerencia.get(_url(documento)).content.decode()
    assert "Deshacer la importación" in html
    assert gerencia.post(_url(documento, "deshacer/")).status_code == 302  # sin confirmar
    assert Linea.objects.filter(version=version).count() == 6
    respuesta = gerencia.post(_url(documento, "deshacer/"), {"confirmo": "1"}, follow=True)
    assert "Importación deshecha:" in respuesta.content.decode()
    quedan = {(type(x).__name__, str(x)) for x in [*Capitulo.objects.all(), *Linea.objects.all()]}
    assert quedan == {
        ("Capitulo", "01 DEMOLICIONES"),
        ("Linea", "A mano"),
        ("Capitulo", "02 CUBIERTAS"),
        ("Linea", "02.02 Ayudas de albañilería"),
    }
    assert not LineaMedicion.objects.filter(linea__codigo="01.02").exists()
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.DESHECHO and documento.rango  # queda algo
    with pytest.raises(ValidationError):
        documentos.deshacer(documento, gerente)


def test_deshacer_todo_borra_el_pdf(gerencia, nuevo_presupuesto, gerente,
                                    django_capture_on_commit_callbacks):  # fmt: skip
    documento = _a_revision(gerencia, nuevo_presupuesto())
    documentos.importar(documento, gerente)
    documento.refresh_from_db()
    ruta = documento.rango.path
    with django_capture_on_commit_callbacks(execute=True):
        resultado = documentos.deshacer(documento, gerente)
    assert resultado.quedan == 0 and resultado.borrados == 3 + 5 + 6
    documento.refresh_from_db()
    assert not documento.rango
    import os

    assert not os.path.exists(ruta)
    assert not Linea.objects.exists() and not Capitulo.objects.exists()


def test_deshacer_fuera_de_plazo(gerencia, nuevo_presupuesto, gerente):
    documento = _a_revision(gerencia, nuevo_presupuesto())
    importacion = documentos.importar(documento, gerente)
    Importacion.objects.filter(pk=importacion.pk).update(
        creado_en=timezone.now() - timedelta(days=importaciones.DIAS_PARA_DESHACER + 1)
    )
    documento.refresh_from_db()
    assert not documentos.se_puede_deshacer(documento)
    assert "Deshacer la importación" not in gerencia.get(_url(documento)).content.decode()


def test_el_fichero_subido_se_borra_a_los_3_dias(nuevo_presupuesto, gerente):
    version = nuevo_presupuesto().version_actual
    viejo = documentos.subir(version, _fichero(), gerente)
    ruta = viejo.original.path
    DocumentoCliente.objects.filter(pk=viejo.pk).update(
        creado_en=timezone.now() - timedelta(days=documentos.DIAS_ORIGINAL + 1)
    )
    documentos.subir(version, _fichero(), gerente)
    viejo.refresh_from_db()
    import os

    assert viejo.estado == DocumentoCliente.CANCELADO and not viejo.original
    assert not os.path.exists(ruta)


# ── Permisos ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("rol, subir, pdf", [
    ("Gerencia", 302, 200), ("Oficina técnica", 302, 200), ("Administración", 403, 200),
    ("Jefe de obra", 403, 200), ("Encargado", 403, 403),
])  # fmt: skip
def test_permisos(cliente_con_rol, empresa, nuevo_presupuesto, gerente, rol, subir, pdf):
    p = nuevo_presupuesto()
    documento = documentos.subir(p.version_actual, _fichero(), gerente)
    documentos.elegir_tramos(documento, documento.tramos, gerente)
    documento.refresh_from_db()
    documentos.importar(documento, gerente)
    cliente = cliente_con_rol(rol)
    respuesta = cliente.post(f"/presupuestos/{p.pk}/documentos/", {"fichero": _fichero()})
    assert respuesta.status_code == subir
    assert cliente.get(_url(documento)).status_code == (200 if subir == 302 else 403)
    assert cliente.get(_url(documento, "importado.pdf")).status_code == pdf
    if subir == 403 and pdf == 200:
        ficha = cliente.get(f"/presupuestos/{p.pk}/").content.decode()
        assert "páginas 6-9, 12" in ficha and 'name="fichero"' not in ficha
        assert "Detalle" not in ficha


def test_documento_de_otro_presupuesto(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto())
    otro = nuevo_presupuesto()
    assert gerencia.get(f"/presupuestos/{otro.pk}/documentos/{documento.pk}/").status_code == 404
