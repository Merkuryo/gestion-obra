"""Importar el Excel de estados que se descarga a mano de la plataforma de CAE: columnas
mapeables y recordadas, vista previa con lo que se crea, actualiza o no se reconoce, y nada se
guarda hasta confirmar."""

import datetime
import io

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

from cae import importar, servicios
from cae.models import DocumentoCAE, MapeoImportacionCAE, TipoDocumentoCAE, TrabajadorSubcontrata
from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles

pytestmark = pytest.mark.django_db
f = datetime.date

CABECERAS = ["DNI/NIE", "Trabajador", "Empresa", "Documento", "Fecha caducidad", "Estado"]
FILAS = [
    ["12345678Z", "Ana Ejemplo", "Nuestra", "Formación PRL", "15/03/2027", "Validado"],
    ["12345678Z", "Ana Ejemplo", "Nuestra", "Formación PRL", "15/03/2026", "Validado"],
    ["X1234567L", "Pablo Ejemplo", "Montajes", "Formación PRL", "01/01/2026", "Caducado"],
    ["00000000T", "Nadie Prueba", "Otra", "Formación PRL", "01/01/2027", "Validado"],
    ["12345678Z", "Ana Ejemplo", "Nuestra", "Curso desconocido", "01/01/2027", "Validado"],
    ["12345678Z", "Ana Ejemplo", "Nuestra", "Reconocimiento médico", "", "Apto"],
    ["12345678Z", "Ana Ejemplo", "Nuestra", "Entrega EPI", "", "Pendiente de revisar"],
]  # fmt: skip


def excel(cabeceras=CABECERAS, filas=FILAS, titulo=True) -> bytes:
    libro = Workbook()
    hoja = libro.active
    if titulo:  # una fila de título antes de la cabecera, como algunas plataformas
        hoja.append(["Informe de estados de documentación"])
    hoja.append(cabeceras)
    for fila in filas:
        hoja.append(fila)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


@pytest.fixture
def datos(tipos, nueva_persona, nuevo_tercero, gerente):
    ana = nueva_persona("Ana Ejemplo", nif="12345678Z")
    sub = nuevo_tercero("Montajes Prueba SL", es_subcontrata=True, nif="B12345674")
    pablo = servicios.guardar_trabajador(TrabajadorSubcontrata(
        subcontrata=sub, nombre="Pablo Ejemplo", nif="X1234567L"), gerente)  # fmt: skip
    for titular, caduca in ((ana, f(2026, 3, 15)), (pablo, f(2027, 1, 1))):
        campo = "personal" if titular is ana else "trabajador_subcontrata"
        servicios.guardar_documento(DocumentoCAE(tipo=tipos["formacion"], fecha_caducidad=caduca,
                                                 **{campo: titular}), gerente)  # fmt: skip
    return {"ana": ana, "pablo": pablo}


def _tipos(tipos):
    return {"Formación PRL": str(tipos["formacion"].pk), "Curso desconocido": "",
            "Reconocimiento médico": str(tipos["aptitud"].pk),
            "Entrega EPI": str(tipos["epi"].pk)}  # fmt: skip


def test_leer_con_fila_de_titulo_y_csv():
    cabeceras, filas = importar.leer(excel(), "estados.xlsx")
    assert cabeceras == CABECERAS
    assert filas[0][:2] == ["12345678Z", "Ana Ejemplo"] and filas[0][-1] == "3"
    csv = "NIF;Documento;Caducidad\n12345678Z;Formación PRL;15/03/2027\n".encode("cp1252")
    cabeceras, filas = importar.leer(csv, "estados.csv")
    assert cabeceras == ["NIF", "Documento", "Caducidad"] and filas[0][1] == "Formación PRL"
    with pytest.raises(ValidationError, match="xls antiguo"):
        importar.leer(b"x", "estados.xls")
    with pytest.raises(ValidationError, match="Excel"):
        importar.leer(b"no es un excel", "estados.xlsx")


def test_columnas_y_tipos_propuestos(tipos):
    activos = TipoDocumentoCAE.objects.filter(activo=True)
    columnas = importar.proponer_columnas(CABECERAS, activos)
    assert columnas == {"DNI/NIE": "nif", "Trabajador": "nombre", "Empresa": "empresa",
                        "Documento": "documento", "Fecha caducidad": "caducidad",
                        "Estado": "estado"}  # fmt: skip
    # Una columna por documento: la cabecera con el nombre de nuestro tipo
    ancho = importar.proponer_columnas(["NIF", "Formación Prueba", "Estado Formación Prueba"],
                                       activos)  # fmt: skip
    pk = tipos["formacion"].pk
    assert ancho == {"NIF": "nif", "Formación Prueba": f"caducidad:{pk}",
                     "Estado Formación Prueba": f"estado:{pk}"}  # fmt: skip
    assert importar.proponer_tipos(["Formación Prueba", "Aptitud", "Otra cosa"], activos) == {
        "Formación Prueba": str(pk),
        "Aptitud": str(tipos["aptitud"].pk),
        "Otra cosa": "",
    }
    with pytest.raises(ValidationError, match="de quién"):
        importar.comprobar_columnas({"Documento": "documento", "Caducidad": "caducidad"})
    with pytest.raises(ValidationError, match="nombre del documento"):
        importar.comprobar_columnas({"NIF": "nif", "Caducidad": "caducidad"})
    assert importar.leer_estado("No válido") == DocumentoCAE.RECHAZADO
    assert importar.leer_estado("VALIDADO") == DocumentoCAE.VALIDO
    assert importar.leer_estado("En revisión") == DocumentoCAE.PENDIENTE
    assert importar.leer_estado("Lo que sea") == ""


def test_vista_previa_y_aplicar_solo_lo_elegido(datos, tipos, gerente):
    cabeceras, filas = importar.leer(excel(), "estados.xlsx")
    columnas = importar.proponer_columnas(cabeceras, TipoDocumentoCAE.objects.filter(activo=True))
    plan = importar.plan(cabeceras, filas, columnas, _tipos(tipos), hoy=f(2026, 6, 1))
    acciones = [(e.fila, e.accion, e.motivo) for e in plan.entradas]
    assert acciones == [
        (3, importar.CREAR, ""),  # caduca más tarde que la nuestra: la renovación
        (4, importar.ACTUALIZAR, ""),  # la nuestra: cambia lo que dice la plataforma
        (5, importar.ANTIGUO, "el nuestro caduca el 01/01/2027"),
        (6, importar.NO_RECONOCIDA, "no hay ningún trabajador con NIF 00000000T"),
        (7, importar.NO_RECONOCIDA, "documento sin corresponder con uno nuestro"),
        (8, importar.CREAR, ""),  # la aptitud: solo apto
        (9, importar.NO_RECONOCIDA, "falta la caducidad"),
    ]
    assert plan.entradas[1].cambios == ["estado en la plataforma: sin estado → válido"]
    assert plan.tipos_sin_elegir == ["Curso desconocido"]
    assert DocumentoCAE.objects.count() == 2  # la vista previa no guarda nada
    elegidos = [e.clave for e in plan.entradas if e.fila in (4, 8)]
    cuentas = importar.aplicar(plan, elegidos, gerente, hoy=f(2026, 6, 1))
    registro = cuentas.pop("importacion")
    assert cuentas == {importar.CREAR: 1, importar.ACTUALIZAR: 1}
    assert (registro.creados, registro.actualizados) == (1, 1)
    ana = datos["ana"]
    formacion = DocumentoCAE.objects.get(personal=ana, tipo=tipos["formacion"])
    assert formacion.estado_plataforma == DocumentoCAE.VALIDO
    assert formacion.fecha_plataforma == f(2026, 6, 1) and formacion.texto_plataforma == "Validado"
    aptitud = DocumentoCAE.objects.get(personal=ana, tipo=tipos["aptitud"])
    assert aptitud.apto is True and aptitud.archivo.name == ""
    assert aptitud.history.first().history_change_reason == importar.NOTA
    # Otra vez el mismo Excel: lo actualizado ya está igual
    plan = importar.plan(cabeceras, filas, columnas, _tipos(tipos), hoy=f(2026, 6, 1))
    assert plan.entradas[1].accion == importar.IGUAL
    assert plan.entradas[5].accion == importar.IGUAL


def test_deshacer_la_ultima_importacion(datos, tipos, gerente, usuario_con_rol, client):
    from cae.models import ImportacionEstadosCAE

    cabeceras, filas = importar.leer(excel(), "estados.xlsx")
    columnas = importar.proponer_columnas(cabeceras, TipoDocumentoCAE.objects.filter(activo=True))
    plan = importar.plan(cabeceras, filas, columnas, _tipos(tipos), hoy=f(2026, 6, 1))
    elegidos = [e.clave for e in plan.entradas if e.fila in (4, 8)]
    primera = importar.aplicar(plan, elegidos, gerente, hoy=f(2026, 6, 1),
                               fichero="estados.xlsx")["importacion"]  # fmt: skip
    formacion = DocumentoCAE.objects.get(personal=datos["ana"], tipo=tipos["formacion"])
    assert formacion.estado_plataforma == DocumentoCAE.VALIDO
    # Sin motivo, no; quien no edita la CAE, tampoco
    with pytest.raises(ValidationError, match="Di por qué"):
        importar.deshacer(primera, gerente, " ")
    with pytest.raises(PermissionDenied):
        importar.deshacer(primera, usuario_con_rol("Oficina técnica"), "Error")
    # Una segunda importación: la primera ya no se deshace
    plan = importar.plan(cabeceras, filas, columnas, _tipos(tipos), hoy=f(2026, 6, 2))
    segunda = importar.aplicar(plan, [e.clave for e in plan.entradas if e.fila == 3], gerente,
                               hoy=f(2026, 6, 2), fichero="otro.xlsx")["importacion"]  # fmt: skip
    with pytest.raises(ValidationError, match="Solo se deshace la última"):
        importar.deshacer(primera, gerente, "Error")
    importar.deshacer(segunda, gerente, "Fichero equivocado")
    assert DocumentoCAE.objects.count() == 3  # el creado por la segunda, borrado
    with pytest.raises(ValidationError, match="ya está deshecha"):
        importar.deshacer(segunda, gerente, "Otra vez")
    # Ahora la última es la deshecha: la primera tampoco se deshace
    assert importar.ultima_importacion() == segunda
    ImportacionEstadosCAE.objects.filter(pk=segunda.pk).delete()
    # Con un documento tocado después, no se deshace
    formacion.refresh_from_db()
    formacion.notas = "Cambio a mano"
    formacion.texto_plataforma = "Revisado a mano"
    servicios.guardar_documento(formacion, gerente)
    with pytest.raises(ValidationError, match="después se ha cambiado Formación Prueba de Ana"):
        importar.deshacer(primera, gerente, "Error")
    formacion.texto_plataforma = "Validado"
    servicios.guardar_documento(formacion, gerente)
    # Desde la pantalla: los actualizados vuelven a como estaban y los creados se borran
    client.force_login(gerente)
    html = client.get("/cae/importar/", **EN).content.decode()
    assert "Última importación" in html and "Motivo para deshacerla" in html
    _sin_ingles(html, "importar con la última importación")
    respuesta = client.post("/cae/importar/deshacer/", {"motivo": "Plataforma equivocada"},
                            follow=True)  # fmt: skip
    assert "Importación deshecha" in respuesta.content.decode()
    formacion.refresh_from_db()
    assert formacion.estado_plataforma == "" and formacion.fecha_plataforma is None
    assert formacion.history.first().history_change_reason == (
        "Deshecha la importación: Plataforma equivocada")  # fmt: skip
    assert not DocumentoCAE.objects.filter(personal=datos["ana"], tipo=tipos["aptitud"]).exists()
    html = client.get("/cae/importar/").content.decode()
    assert "Deshecha el" in html and "Plataforma equivocada" in html


def test_rechazado_en_la_plataforma_pone_el_semaforo_en_rojo_y_bloquea(datos, tipos, gerente):
    cabeceras = ["NIF", "Formación Prueba", "Estado Formación Prueba"]
    filas = [["X1234567L", "01/01/2027", "Rechazado: ilegible"]]
    cabeceras, filas = importar.leer(excel(cabeceras, filas, titulo=False), "e.xlsx")
    columnas = importar.proponer_columnas(cabeceras, TipoDocumentoCAE.objects.filter(activo=True))
    plan = importar.plan(cabeceras, filas, columnas, {}, hoy=f(2026, 6, 1))
    assert [e.accion for e in plan.entradas] == [importar.ACTUALIZAR]
    importar.aplicar(plan, [plan.entradas[0].clave], gerente, hoy=f(2026, 6, 1))
    s = servicios.semaforo(datos["pablo"], f(2026, 6, 1))
    assert s.color == servicios.ROJO
    assert "Formación Prueba (rechazado en la plataforma de CAE, bloquea)" in s.faltan
    faltan = servicios.faltan_para_entrar(datos["pablo"], f(2026, 6, 1))
    assert "Formación Prueba (rechazado en la plataforma de CAE)" in faltan
    # Pendiente de revisión: vale, pero en ámbar con el aviso
    documento = DocumentoCAE.objects.get(
        trabajador_subcontrata=datos["pablo"], tipo=tipos["formacion"]
    )
    DocumentoCAE.objects.filter(pk=documento.pk).update(estado_plataforma=DocumentoCAE.PENDIENTE)
    s = servicios.semaforo(datos["pablo"], f(2026, 6, 1))
    assert "Formación Prueba pendiente de revisión en la plataforma de CAE" in s.avisos
    assert "Formación Prueba (rechazado en la plataforma de CAE)" not in (
        servicios.faltan_para_entrar(datos["pablo"], f(2026, 6, 1))
    )


def test_pantallas_de_la_importacion(datos, tipos, gerente, usuario_con_rol, client):
    client.force_login(gerente)
    html = client.get("/cae/importar/", **EN).content.decode()
    assert "nada se guarda hasta que confirmas" in html
    _sin_ingles(html, "importar CAE")
    fichero = SimpleUploadedFile("estados.xlsx", excel())
    respuesta = client.post("/cae/importar/", {"fichero": fichero})
    assert respuesta.url == "/cae/importar/columnas/"
    html = client.get(respuesta.url, **EN).content.decode()
    assert "Columnas de «estados.xlsx»" in html and "7 filas" in html
    _sin_ingles(html, "columnas de la importación CAE")
    _comprobar_pantalla(html, "columnas de la importación CAE")
    columnas = {f"c{i}": d for i, d in enumerate(
        ["nif", "nombre", "empresa", "documento", "caducidad", "estado"])}  # fmt: skip
    # Primero aparecen los nombres de documento para corresponderlos con los nuestros
    html = client.post(respuesta.url, {**columnas, "nombre": "Plataforma Prueba"}).content.decode()
    assert "Documentos de la plataforma" in html and "Reconocimiento médico" in html
    tipos_post = {f"t{i}": v for i, v in enumerate(_tipos(tipos).values())}
    respuesta = client.post("/cae/importar/columnas/", {**columnas, **tipos_post,
                                                       "tipos_vistos": "1",
                                                       "nombre": "Plataforma Prueba"})  # fmt: skip
    assert respuesta.url == "/cae/importar/vista-previa/"
    html = client.get(respuesta.url, **EN).content.decode()
    assert "Se crea" in html and "Se actualiza" in html and "No se reconoce" in html
    assert "Todavía no se ha guardado nada" in html
    _sin_ingles(html, "vista previa de la importación CAE")
    _comprobar_pantalla(html, "vista previa de la importación CAE")
    assert DocumentoCAE.objects.count() == 2 and not MapeoImportacionCAE.objects.exists()
    claves = [c for c in html.split('name="elegir" value="')[1:]]
    claves = [c.split('"')[0] for c in claves]
    assert len(claves) == 3
    respuesta = client.post("/cae/importar/vista-previa/", {"elegir": claves[:1]})
    assert respuesta.url == "/cae/"
    assert DocumentoCAE.objects.count() == 3
    mapeo = MapeoImportacionCAE.objects.get()
    assert mapeo.nombre == "Plataforma Prueba" and mapeo.columnas["dni nie"] == "nif"
    # El mismo Excel otra vez: las columnas recordadas
    client.post("/cae/importar/", {"fichero": SimpleUploadedFile("estados.xlsx", excel())})
    html = client.get("/cae/importar/columnas/").content.decode()
    assert "Columnas recordadas" in html and "Plataforma Prueba" in html
    # Sin permiso de editar la CAE (Oficina técnica), ni entrar
    client.force_login(usuario_con_rol("Oficina técnica"))
    assert client.get("/cae/importar/").status_code == 403
    assert client.get("/cae/importar/vista-previa/").status_code == 403
