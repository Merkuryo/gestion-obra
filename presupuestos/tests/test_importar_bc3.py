"""Importar el BC3 del cliente a un presupuesto: subir, revisión con avisos, importar con sus
líneas de medición, banco externo opcional, descargar el BC3 y deshacer
(presupuestos/documentos_bc3.py y las pantallas comunes). Los BC3 se generan en el test con
datos inventados (importadores/tests/bc3_muestra.py)."""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from catalogos.models import Banco
from catalogos.models import Partida as PartidaBanco
from core.models import Importacion, Rol
from importadores.tests import bc3_muestra as m
from presupuestos.models import Capitulo, DocumentoCliente, Linea, LineaMedicion

pytestmark = pytest.mark.django_db


@pytest.fixture
def gerencia(cliente_con_rol, empresa):
    return cliente_con_rol("Gerencia")


def _subir(cliente, presupuesto, contenido=None, nombre="proyecto.bc3", **extra):
    fichero = SimpleUploadedFile(nombre, m.presupuesto() if contenido is None else contenido,
                                 "application/octet-stream")  # fmt: skip
    respuesta = cliente.post(f"/presupuestos/{presupuesto.pk}/documentos/", {"fichero": fichero},
                             **extra)  # fmt: skip
    return respuesta, DocumentoCliente.objects.order_by("-pk").first()


def _url(documento, resto=""):
    return f"/presupuestos/{documento.version.presupuesto_id}/documentos/{documento.pk}/{resto}"


def _importar(cliente, documento, **extra):
    return cliente.post(_url(documento, "revisar/"), {"filas": json.dumps({}),
                                                      "accion": "importar", **extra})  # fmt: skip


def test_subir_el_bc3_pasa_directamente_a_la_revision(gerencia, nuevo_presupuesto):
    respuesta, documento = _subir(gerencia, nuevo_presupuesto())
    assert respuesta.status_code == 302 and respuesta.url == _url(documento)
    assert (documento.formato, documento.estado) == ("bc3", DocumentoCliente.REVISAR)
    assert documento.original.name.endswith(".bc3") and documento.lectura["descompuestos"] == 2
    html = gerencia.get(_url(documento)).content.decode()
    assert "BC3 del cliente" in html and "1. Revisión" in html and "Hoja y columnas" not in html
    assert "<strong>4</strong> partidas y <strong>3</strong> capítulos" in html
    assert "Importe del capítulo en el BC3" in html and "Importe de la raíz del BC3" in html
    assert "1.684,25" in html and "Elegir otras" not in html
    assert 'name="banco_externo"' in html and "con sus descompuestos: 2 conceptos" in html


def test_importar_crea_capitulos_lineas_y_lineas_de_medicion(gerencia, nuevo_presupuesto):
    presupuesto = nuevo_presupuesto()
    _, documento = _subir(gerencia, presupuesto)
    respuesta = _importar(gerencia, documento)
    assert respuesta.status_code == 302
    version = presupuesto.version_actual
    capitulos = {c.codigo: c for c in Capitulo.objects.filter(version=version)}
    assert set(capitulos) == {"01", "02", "02.01"}
    assert capitulos["02.01"].padre == capitulos["02"] and capitulos["02.01"].titulo == "Tabiques"
    lineas = {ln.codigo: ln for ln in Linea.objects.filter(version=version)}
    assert lineas["ALB010"].capitulo == capitulos["02.01"]
    assert lineas["ALB020"].capitulo == capitulos["02"]
    dem = lineas["DEM010"]
    assert (dem.medicion_cliente, dem.precio_referencia, dem.unidad) == (D("12.5"), D("8.5"),
                                                                         "m²")  # fmt: skip
    assert dem.descripcion_original.startswith("Demolición de tabique de ladrillo")
    assert [(x.comentario, x.parcial) for x in dem.mediciones.all()] == [
        ("Planta baja", D("12")), ("Planta primera", D("0.5"))]  # fmt: skip
    importacion = Importacion.objects.get()
    assert importacion.tipo == Importacion.BC3_CLIENTE and importacion.fichero == "proyecto.bc3"
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.IMPORTADO and documento.original
    assert not Banco.objects.filter(tipo=Banco.EXTERNO).exists()  # sin marcar, no va al banco
    # el BC3 se guarda entero y se descarga desde la ficha
    ficha = gerencia.get(f"/presupuestos/{presupuesto.pk}/").content.decode()
    assert "bi-file-earmark-code" in ficha and _url(documento, "original/") in ficha
    descarga = gerencia.get(_url(documento, "original/"))
    assert b"".join(descarga.streaming_content) == m.presupuesto()
    assert 'filename="proyecto.bc3"' in descarga["Content-Disposition"]


def test_subtotales_del_m_se_guardan_marcados(gerencia, nuevo_presupuesto):
    lineas = [("", "Zona A", "2", "3", "", ""), ("1", "", "", "", "", ""),
              ("3", "a*b", "", "", "", "")]  # fmt: skip
    arbol = [{"capitulo": "01", "titulo": "Único", "hijos": [
        {"codigo": "P01", "resumen": "Partida inventada", "precio": "10", "medicion": "6",
         "lineas": lineas}]}]  # fmt: skip
    presupuesto = nuevo_presupuesto()
    _, documento = _subir(gerencia, presupuesto, m.generar(arbol))
    _importar(gerencia, documento)
    filas = [(x.comentario, x.parcial, x.subtotal) for x in LineaMedicion.objects.all()]
    assert filas == [("Zona A", D("6"), False), ("Subtotal", D("6"), True),
                     ("Fórmula: a*b", None, False)]  # fmt: skip
    html = gerencia.get(f"/presupuestos/{presupuesto.pk}/").content.decode()
    assert '<tr class="fst-italic"><td>Subtotal</td>' in html


def test_medicion_del_m_que_no_cuadra_se_avisa_en_la_revision(gerencia, nuevo_presupuesto):
    arbol = [{"capitulo": "01", "titulo": "Único", "hijos": [
        {"codigo": "P01", "resumen": "Partida inventada", "precio": "10", "medicion": "5",
         "total_m": "6", "lineas": [("", "Zona", "6", "", "", "")]}]}]  # fmt: skip
    _, documento = _subir(gerencia, nuevo_presupuesto(), m.generar(arbol))
    html = gerencia.get(_url(documento) + "?avisos=1").content.decode()
    assert (
        "Su medición (~M) dice 6,000: se importa la de la partida en su capítulo (5,000)."
    ) in html
    assert "Las líneas de medición suman 6,000: se importa la medición de la partida." in html
    _importar(gerencia, documento)
    assert Linea.objects.get().medicion_cliente == D("5")


def test_guardar_tambien_como_banco_externo(gerencia, nuevo_presupuesto):
    _, documento = _subir(gerencia, nuevo_presupuesto())
    respuesta = _importar(gerencia, documento, banco_externo="on")
    assert respuesta.status_code == 302
    banco = Banco.objects.get(tipo=Banco.EXTERNO)
    codigos = set(PartidaBanco.objects.filter(banco=banco).values_list("codigo", flat=True))
    assert {"DEM010", "DEM020", "ALB010", "ALB020"} <= codigos
    assert banco.partidas.get(codigo="DEM010").lineas.count() == 2  # con su descompuesto
    mensajes = [str(x) for x in gerencia.get("/").wsgi_request._messages]
    assert any(f"banco externo «{banco.nombre}» (no se deshace" in x for x in mensajes)
    # deshacer la importación no toca el banco externo
    gerencia.post(_url(documento, "deshacer/"), {"confirmo": "1"})
    assert not Linea.objects.exists() and Banco.objects.filter(tipo=Banco.EXTERNO).exists()


def test_sin_permiso_en_el_banco_no_se_ofrece_ni_se_guarda(cliente_con_rol, empresa,
                                                           nuevo_presupuesto):  # fmt: skip
    tecnico = cliente_con_rol("Oficina técnica")
    Rol.objects.get(nombre="Oficina técnica").permisos.filter(parte="banco").update(
        crear=False, editar=False)  # fmt: skip
    _, documento = _subir(tecnico, nuevo_presupuesto())
    html = tecnico.get(_url(documento)).content.decode()
    assert 'name="banco_externo"' not in html
    _importar(tecnico, documento, banco_externo="on")
    assert Linea.objects.exists() and not Banco.objects.filter(tipo=Banco.EXTERNO).exists()


def test_sin_ver_importes_no_ve_precios_del_bc3(cliente_con_rol, empresa, nuevo_presupuesto):
    tecnico = cliente_con_rol("Oficina técnica")
    Rol.objects.get(nombre="Oficina técnica").permisos.filter(parte="presupuestos").update(
        ver_importes=False)  # fmt: skip
    _, documento = _subir(tecnico, nuevo_presupuesto())
    html = tecnico.get(_url(documento)).content.decode()
    assert "_precio" not in html and "1.684,25" not in html and "8,50" not in html
    assert "Demolición de tabique" in html


def test_un_banco_de_precios_no_se_importa_al_presupuesto(gerencia, nuevo_presupuesto):
    datos = m.generar([{"capitulo": "01", "titulo": "Banco", "hijos": [
        {"codigo": "P01", "resumen": "Partida de banco", "precio": "10", "medicion": "1"}]}],
        tipo_informacion="1")  # fmt: skip
    respuesta, _ = _subir(gerencia, presupuesto := nuevo_presupuesto(), datos, follow=True)
    assert "Este BC3 es un banco de precios" in respuesta.content.decode()
    assert not DocumentoCliente.objects.filter(version__presupuesto=presupuesto).exists()


@pytest.mark.parametrize(("contenido", "nombre", "mensaje"), [
    (b"%PDF-1.7 no", "proyecto.bc3", "El fichero no es un BC3."),
    (b"~V|X|FIEBDC-3/2016|\r\n", "proyecto.bc3", "No se puede leer el BC3"),
])  # fmt: skip
def test_ficheros_que_no_valen(gerencia, nuevo_presupuesto, contenido, nombre, mensaje):
    respuesta, _ = _subir(gerencia, nuevo_presupuesto(), contenido, nombre, follow=True)
    assert mensaje in respuesta.content.decode()
    assert not DocumentoCliente.objects.exists()


def test_deshacer_borra_lo_importado_y_el_bc3(gerencia, nuevo_presupuesto,
                                             django_capture_on_commit_callbacks):  # fmt: skip
    _, documento = _subir(gerencia, nuevo_presupuesto())
    _importar(gerencia, documento)
    documento.refresh_from_db()
    ruta = Path(documento.original.path)
    assert ruta.exists()
    with django_capture_on_commit_callbacks(execute=True):
        gerencia.post(_url(documento, "deshacer/"), {"confirmo": "1"})
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.DESHECHO and not documento.original
    assert not ruta.exists() and not Linea.objects.exists() and not Capitulo.objects.exists()
    assert gerencia.post(_url(documento, "volver/")).status_code == 302  # sin pasos previos


def test_capitulos_y_total_cuadran_con_el_redondeo(gerencia, nuevo_presupuesto):
    contenido = m.presupuesto().replace(b"|Proyecto de ejemplo|1684.25|",
                                        b"|Proyecto de ejemplo|1684.26|")  # fmt: skip
    contenido = contenido.replace(b"~C|01#||Demoliciones|206.25|", b"~C|01#||Demoliciones|206.26|")
    _, documento = _subir(gerencia, nuevo_presupuesto(), contenido)
    html = gerencia.get(_url(documento)).content.decode()
    assert html.count("Sí (redondeo 0,01)") == 2  # el capítulo 01 y el total
    assert 'text-bg-danger">No<' not in html
    contenido = contenido.replace(
        b"|Proyecto de ejemplo|1684.26|", b"|Proyecto de ejemplo|1684.30|"
    )
    _, documento = _subir(gerencia, nuevo_presupuesto(), contenido)
    html = gerencia.get(_url(documento)).content.decode()
    assert html.count('text-bg-danger">No<') == 1  # 0,05 con 4 partidas no es redondeo


def test_conceptos_sueltos_en_los_avisos_de_la_revision(gerencia, nuevo_presupuesto):
    contenido = m.presupuesto().replace(b"~C|MO1|", b"~C|MO.AYU|h|Ayudante|18|01012026|1|\r\n"
                                                    b"~C|MO1|", 1)  # fmt: skip
    _, documento = _subir(gerencia, nuevo_presupuesto(), contenido)
    html = gerencia.get(_url(documento)).content.decode()
    assert "El BC3 trae 1 concepto que no se usa en el presupuesto (MO.AYU); no se importa." in html
    assert "no cuelga" not in html
