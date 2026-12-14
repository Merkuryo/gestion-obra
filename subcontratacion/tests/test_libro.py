"""Libro de Subcontratación: nivel de cada subcontrata (quién la contrata y nuestro nivel en la
obra), el nivel máximo que impide aprobar, entrada, salida y trabajadores, y su PDF."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from cae import servicios as cae
from cae.models import TrabajadorSubcontrata
from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from personal import servicios as personal
from subcontratacion import libro, servicios

pytestmark = pytest.mark.django_db
D = Decimal


def _subcontratada(obra, nombre, comitente, gerente, nuevo_tercero):
    tercero = nuevo_tercero(nombre, es_cliente=False, es_subcontrata=True)
    contrato = servicios.crear_contrato(obra, obra.lineas.first().seccion, tercero, gerente)
    contrato.comitente = comitente
    servicios.guardar_condiciones(contrato, gerente)
    linea = obra.lineas.get(codigo="01.02")
    servicios.guardar_lineas(contrato, {linea.pk: (D("10"), D("2.0000"))}, gerente)
    return contrato


def test_niveles_y_nivel_maximo(contrato, obra, gerente, nuevo_tercero, empresa):
    assert empresa.nivel_maximo_subcontratacion == 3
    assert contrato.nivel == 2  # por defecto somos subcontrata de primer nivel
    segunda = _subcontratada(obra, "Acabados Prueba SL", contrato, gerente, nuevo_tercero)
    assert segunda.nivel == 3
    segunda = servicios.aprobar_contrato(segunda, gerente)
    tercera = _subcontratada(obra, "Remates Demo SL", segunda, gerente, nuevo_tercero)
    assert tercera.nivel == 4
    with pytest.raises(ValidationError, match="supera el nivel máximo"):
        servicios.aprobar_contrato(tercera, gerente)
    servicios.guardar_nivel_propio(obra, "0", gerente)  # somos el contratista principal
    tercera.refresh_from_db()
    assert tercera.nivel == 3
    servicios.aprobar_contrato(tercera, gerente)
    una = _subcontratada(obra, "Una Prueba SL", None, gerente, nuevo_tercero)
    otra = _subcontratada(obra, "Otra Prueba SL", una, gerente, nuevo_tercero)
    una.comitente = otra
    with pytest.raises(ValidationError, match="vuelve a sí misma"):
        servicios.guardar_condiciones(una, gerente)


def test_libro_con_entradas_de_trabajadores_y_pdf(contrato, obra, gerente, client):
    trabajador = TrabajadorSubcontrata(subcontrata=contrato.subcontrata, nombre="Pol Ejemplo Ros",
                                       nif="00000007F")  # fmt: skip
    trabajador = cae.guardar_trabajador(trabajador, gerente)
    desde = datetime.date(2026, 12, 1)
    personal.asignar_otro(trabajador, obra, desde, None, gerente,
                          motivo_sin_cae="Documentación en trámite")  # fmt: skip
    fila = libro.filas(obra)[0]
    assert (fila.orden, fila.nivel, fila.entrada, fila.salida, fila.trabajadores) == (
        1, 2, desde, None, 1)  # fmt: skip
    assert fila.comitente == "Construcciones Ejemplo SL"  # la contratamos nosotros
    client.force_login(gerente)
    respuesta = client.get(f"/obras/{obra.pk}/libro-subcontratacion/", **EN)
    html = respuesta.content.decode()
    _sin_ingles(html, "libro de subcontratación")
    _comprobar_pantalla(html, "libro de subcontratación")
    assert "Yesos Prueba SL" in html and "sigue" in html
    respuesta = client.get(f"/obras/{obra.pk}/libro-subcontratacion/libro.pdf?html=1")
    assert "Libro de Subcontratación" in respuesta.content.decode()
    client.post(f"/obras/{obra.pk}/libro-subcontratacion/", {"nivel_propio": "0"})
    obra.refresh_from_db()
    assert obra.nivel_propio == 0
    html = client.get(f"/obras/{obra.pk}/?pestana=subcontratas").content.decode()
    assert f"/obras/{obra.pk}/libro-subcontratacion/" in html


def test_datos_del_libro_en_el_contrato_aprobado_y_en_el_pdf(contrato, obra, gerente, client,
                                                            usuario_con_rol):  # fmt: skip
    assert contrato.estado == contrato.APROBADO
    client.force_login(gerente)
    url = f"/subcontratas/{contrato.pk}/"
    html = client.get(url, **EN).content.decode()
    _sin_ingles(html, "contrato con los datos del Libro")
    assert 'value="libro"' in html and "Representante de los trabajadores" in html
    respuesta = client.post(url, {
        "guardar": "libro", "objeto": "Tabiquería de placa", "responsable_direccion":
        "Pol Ejemplo Ros", "representante_trabajadores": "Ana Demo Gil",
        "fecha_plan_seguridad": "2026-11-30",
        "fecha_instrucciones_seguridad": "2026-12-01"})  # fmt: skip
    assert respuesta.status_code == 302
    contrato.refresh_from_db()
    assert contrato.objeto == "Tabiquería de placa"
    assert contrato.fecha_instrucciones_seguridad == datetime.date(2026, 12, 1)
    assert contrato.history.first().history_change_reason == "Datos del Libro de Subcontratación"
    pdf = client.get(f"/obras/{obra.pk}/libro-subcontratacion/libro.pdf?html=1").content.decode()
    assert "Tabiquería de placa" in pdf and "Ana Demo Gil" in pdf and "30/11/2026" in pdf
    html = client.get(f"/obras/{obra.pk}/libro-subcontratacion/").content.decode()
    assert "Pol Ejemplo Ros" in html and "01/12/2026" in html
    contrato.objeto = ""
    with pytest.raises(PermissionDenied):
        servicios.guardar_datos_libro(contrato, usuario_con_rol("Encargado"))
    contrato = servicios.anular_contrato(contrato, gerente, "Prueba")
    with pytest.raises(ValidationError, match="anulado"):
        servicios.guardar_datos_libro(contrato, gerente)
