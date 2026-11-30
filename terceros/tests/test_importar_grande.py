"""Importar una agenda del tamaño máximo (5.000 filas y 500 empresas) por la pantalla, pasando
por los tres pasos con la vista real: lo elegido se guarda en el servidor y cada petición lleva
muy pocos campos (el límite de Django es de 1.000 por petición)."""

import itertools
import json

import pytest
from django.conf import settings as ajustes_django
from django.core.files.uploadedfile import SimpleUploadedFile

from importadores import contactos_csv
from terceros.models import Contacto, Tercero

pytestmark = pytest.mark.django_db

FILAS = contactos_csv.MAX_FILAS
SILABAS = ["ka", "lo", "tre", "vin", "sor", "mu", "pe", "dal"]  # 8³ = 512 palabras inventadas
EMPRESAS = ["".join(s).capitalize() for s in itertools.product(SILABAS, repeat=3)][:500]
NOMBRES = ["Ana", "Luis", "Eva", "Pablo", "Rosa", "Teo"]
APELLIDOS = ["Ruiz", "Gil", "Vega", "Mora", "Sanz"]
URL = "/terceros/contactos/importar/"


def _csv():
    lineas = ["Nombre,Apellidos,Email"]
    for i in range(FILAS):
        nombre, apellido = NOMBRES[i % len(NOMBRES)], APELLIDOS[i % len(APELLIDOS)]
        empresa = EMPRESAS[i % len(EMPRESAS)]
        lineas.append(f"{nombre},{apellido} {empresa},c{i}@agenda.example")
    return ("\n".join(lineas) + "\n").encode()


def test_agenda_maxima_por_los_tres_pasos(empresa, cliente_con_rol, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    cliente = cliente_con_rol("Gerencia")
    enviados = []

    def enviar(datos, **opciones):
        enviados.append(len(datos))
        respuesta = cliente.post(URL, datos, **opciones)
        assert respuesta.status_code in (200, 302)
        return respuesta

    html = enviar({"fichero": SimpleUploadedFile("agenda.csv", _csv())}).content.decode()
    assert 'aria-current="step">1. Columnas' in html

    html = enviar({"desde": "columnas", "paso": "empresas"}).content.decode()
    for palabra in EMPRESAS[:3] + EMPRESAS[-3:]:
        assert f'data-fila="p:{palabra.lower()}"' in html
    # Sin el script, el paso enviaría una casilla y un nombre por palabra: más del límite
    assert html.count('data-campo="') > ajustes_django.DATA_UPLOAD_MAX_NUMBER_FIELDS

    # Como el script: las 500 palabras marcadas, en un único campo JSON
    marcadas = {f"p:{p.lower()}": {"es": "on", "emp": f"{p} SL"} for p in EMPRESAS}
    datos = {"desde": "empresas", "paso": "contactos", "papel_nuevas": "subcontrata",
             "candidatas": json.dumps(marcadas)}  # fmt: skip
    html = enviar(datos).content.decode()
    assert 'aria-current="step">3. Contactos' in html
    recuento = f"{FILAS} contactos nuevos, 0 unidos a los que ya había, 0 omitidos y 500 empresas"
    assert recuento in html
    assert html.count('data-campo="') > ajustes_django.DATA_UPLOAD_MAX_NUMBER_FIELDS

    # Dos filas tocadas: una omitida y otra con el nombre corregido; el resto, como se propone
    filas = {"0": {"accion": "omitir", "empresa": "n:kakaka", "nombre": "Ana Ruiz",
                   "nombre_propuesto": "Ana Ruiz"},
             "1": {"accion": "crear", "empresa": "n:kakalo", "nombre": "Luis Gil Pérez",
                   "nombre_propuesto": "Luis Gil"}}  # fmt: skip
    respuesta = enviar({"desde": "contactos", "filas": json.dumps(filas), "confirmar": ""},
                       follow=True)  # fmt: skip
    assert f"Contactos importados: {FILAS - 1} nuevos" in respuesta.content.decode()

    assert Contacto.objects.count() == FILAS - 1
    assert Tercero.objects.filter(es_subcontrata=True).count() == 500
    luis = Contacto.objects.select_related("tercero").get(email="c1@agenda.example")
    assert (luis.nombre, luis.tercero.razon_social) == ("Luis Gil Pérez", "Kakalo SL")
    ultimo = Contacto.objects.select_related("tercero").get(email=f"c{FILAS - 1}@agenda.example")
    assert ultimo.tercero.razon_social == f"{EMPRESAS[(FILAS - 1) % 500]} SL"
    assert not ultimo.nombre.endswith(EMPRESAS[(FILAS - 1) % 500])
    # Ninguna petición se acerca al límite de campos
    assert max(enviados) <= 5, enviados
