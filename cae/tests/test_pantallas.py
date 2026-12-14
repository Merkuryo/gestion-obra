"""Pantallas de la documentación CAE: semáforo, documentos con archivo, configuración, Excel de
carga y el semáforo en la pestaña Personal de la obra."""

import datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from cae import servicios
from cae.models import DocumentoCAE, PlantillaExportacionCAE, TipoDocumentoCAE
from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from personal import servicios as personal

pytestmark = pytest.mark.django_db
f = datetime.date


def test_semaforo_documentos_y_configuracion(tipos, nueva_persona, nueva_obra, gerente, client,
                                             nuevo_tercero, settings, tmp_path):  # fmt: skip
    settings.MEDIA_ROOT = tmp_path
    ana = nueva_persona("Ana Ejemplo")
    sub = nuevo_tercero("Reformas Prueba SL", es_subcontrata=True)
    client.force_login(gerente)
    html = client.get("/cae/", **EN).content.decode()
    assert "Ana Ejemplo" in html and "Reformas Prueba SL" in html and "Rojo" in html
    _sin_ingles(html, "panel CAE")
    _comprobar_pantalla(html, "panel CAE")
    url = f"/cae/personal/{ana.pk}/"
    datos = {"tipo": str(tipos["formacion"].pk), "fecha_expedicion": "2026-03-15",
             "fecha_caducidad": "", "resultado": "", "notas": "",
             "archivo": SimpleUploadedFile("formacion.pdf", b"%PDF-1.4 prueba")}  # fmt: skip
    assert client.post(url, datos).status_code == 302
    documento = DocumentoCAE.objects.get(personal=ana)
    assert documento.fecha_caducidad == f(2027, 3, 15)  # 12 meses
    assert client.get(f"/cae/documentos/{documento.pk}/archivo/").status_code == 200
    # La aptitud, sin resultado: error
    respuesta = client.post(url, {"tipo": str(tipos["aptitud"].pk), "fecha_expedicion": "",
                                  "fecha_caducidad": "2027-01-01", "resultado": ""})  # fmt: skip
    assert respuesta.status_code == 422 and "apto o no apto" in respuesta.content.decode()
    html = client.get(url, **EN).content.decode()
    assert "Formación Prueba" in html and "Aptitud Prueba (bloquea)" in html
    _sin_ingles(html, "documentos CAE")
    _comprobar_pantalla(html, "documentos CAE")
    assert client.get(f"/cae/subcontratas/{sub.pk}/").status_code == 200
    assert client.get(f"/cae/subcontratas/{ana.pk + 9999}/").status_code == 404
    assert client.get(f"/cae/otra/{ana.pk}/").status_code == 404
    client.post(f"/cae/documentos/{documento.pk}/borrar/")
    assert not DocumentoCAE.objects.filter(pk=documento.pk).exists()
    # Configuración: tipo nuevo, máquina y plantilla con un dato que no existe
    html = client.get("/cae/configuracion/", **EN).content.decode()
    _sin_ingles(html, "configuración CAE")
    _comprobar_pantalla(html, "configuración CAE")
    respuesta = client.post(
        "/cae/maquinas/nueva/",
        {"nombre": "Plataforma elevadora Prueba", "identificador": "PE-1", "activa": "on"},
    )
    assert respuesta.status_code == 302
    respuesta = client.post(
        "/cae/plantillas/nueva/",
        {"nombre": "Plataforma Prueba", "columnas": "DNI = nif\nSueldo = sueldo"},
    )
    assert respuesta.status_code == 422 and "sueldo" in respuesta.content.decode()
    # Excel de carga de una obra
    obra = nueva_obra()
    personal.asignar(ana, obra, f(2026, 12, 1), None, gerente, motivo_sin_cae="Prueba")
    plantilla = PlantillaExportacionCAE.objects.get(por_defecto=True)
    respuesta = client.get(f"/cae/exportar/?plantilla={plantilla.pk}&obra={obra.pk}")
    assert respuesta.status_code == 200
    assert respuesta["Content-Disposition"].startswith(f'attachment; filename="cae-{obra.codigo}')


def test_encargado_ve_la_cae_de_sus_obras(tipos, nueva_persona, nueva_obra, gerente, client,
                                          usuario_con_rol):  # fmt: skip
    ana, luis = nueva_persona("Ana Ejemplo"), nueva_persona("Luis Prueba")
    obra = nueva_obra()
    personal.asignar(ana, obra, datetime.date.today(), None, gerente, motivo_sin_cae="Prueba")
    encargado = usuario_con_rol("Encargado")
    obra.asignados.add(encargado)
    client.force_login(encargado)
    html = client.get("/cae/").content.decode()
    assert "Ana Ejemplo" in html and "Luis Prueba" not in html and "Configuración" not in html
    assert client.get(f"/cae/personal/{ana.pk}/").status_code == 200
    assert client.get(f"/cae/personal/{luis.pk}/").status_code == 403
    assert client.post(f"/cae/personal/{ana.pk}/", {}).status_code == 403
    assert client.get("/cae/configuracion/").status_code == 403
    assert client.get("/cae/exportar/?plantilla=1").status_code == 403
    # En la pestaña Personal de la obra, el semáforo de cada uno
    html = client.get(f"/obras/{obra.pk}/?pestana=personal").content.decode()
    assert "Documentación CAE" in html and "Rojo" in html
    assert TipoDocumentoCAE.objects.filter(activo=True).count() == 4
    assert servicios.semaforo(ana).color == "rojo"


def test_asignar_sin_documentacion_desde_la_obra(tipos, nueva_persona, nueva_obra, gerente,
                                                 client, usuario_con_rol):  # fmt: skip
    """Sin la documentación que bloquea, la pestaña avisa de lo que falta; Gerencia la asigna
    escribiendo el motivo; Administración no puede."""
    from personal.models import AsignacionObra

    ana = nueva_persona("Ana Ejemplo")
    obra = nueva_obra()
    datos = {"asignar-personal": str(ana.pk), "asignar-desde": "2026-12-14",
             "asignar-hasta": "", "asignar-nota": ""}  # fmt: skip
    url = f"/obras/{obra.pk}/personal/asignar/"
    client.force_login(usuario_con_rol("Administración"))
    html = client.post(url, datos).content.decode()
    assert "Formación Prueba" in html and "Solo quien aprueba las asignaciones" in html
    html = client.post(url, {**datos, "asignar-motivo_sin_cae": "Urgente"}).content.decode()
    assert "Solo quien aprueba" in html and not AsignacionObra.objects.exists()
    client.force_login(gerente)
    html = client.post(url, datos).content.decode()
    assert "Asignar sin la documentación" in html
    assert client.post(url, {**datos, "asignar-motivo_sin_cae": "Urgente"}).status_code == 302
    asignacion = AsignacionObra.objects.get(personal=ana)
    assert asignacion.sin_cae_faltaba == ["Formación Prueba", "Aptitud Prueba"]
    html = client.get(f"/obras/{obra.pk}/?pestana=personal").content.decode()
    assert "Asignada sin la documentación" in html and "Rojo" in html
