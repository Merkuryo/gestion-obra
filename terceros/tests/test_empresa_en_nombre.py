"""Paso «Empresas» al importar contactos: palabras candidatas, elección del usuario, empresa
dentro del nombre, cargos, contactos con dos empresas y memoria de lo elegido, con un CSV
inventado que reproduce lo que pasa en una agenda real."""

import json

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile

from importadores import contactos_csv
from terceros import dominios, importar
from terceros.models import Contacto, PalabraEmpresa, Tercero

pytestmark = pytest.mark.django_db

FICHERO = "agenda.csv"
CSV = (
    "First Name,Middle Name,Last Name,Organization Name,E-mail 1 - Value\n"
    "David,,López,,\n"  # 2: nombre de pila que se repite: no es candidata
    "David,,Sanz,,\n"  # 3
    "Jordi,,Puig Obrasur,,\n"  # 4: empresa al final
    "OBRASUR,,Marta Gil,,\n"  # 5: al principio y en mayúsculas
    "Raúl,,Obrasur montador,,\n"  # 6: con el cargo pegado
    "Juan,,Obrasur Tecnisol,,\n"  # 7: dos empresas en el nombre
    "Ana,,Tecnisol,,\n"  # 8
    "Iker,,Zubeldia OBRASUR,,\n"  # 9: apellido poco común + empresa
    "Mikel,,Zubeldia,,\n"  # 10: el apellido poco común se repite
    "Toni,,Pintores Pladur UTE,,\n"  # 11: solo palabras genéricas
    "Pepe,,Albor,,\n"  # 12: palabra distintiva de un tercero que ya existe
    "Sonia,,Pintores Ruiz,,\n"  # 13: palabra genérica del mismo tercero
    "Laura,,Prieto,Laura Prieto,\n"  # 14: la organización es su propio nombre
    "Luis,,Gil,Montajes Albor S.L.,\n"  # 15: organización con forma jurídica
    "Eva,,Mora,,eva@correo-libre.example\n"  # 16: dominio genérico
    "Hormigones,,,,\n"  # 17: una palabra que sale una sola vez
    "Obrasur,,,,\n"  # 18: solo la empresa: el contacto no se queda sin nombre
).encode()

ELEGIDAS = {"p:obrasur": "Obrasur", "p:tecnisol": "Tecnisol", "p:albor": "Pintores Albor SL"}


@pytest.fixture
def terceros_existentes(nuevo_tercero):
    albor = nuevo_tercero("Pintores Albor SL")  # «Pintores» es genérica; «Albor», distintiva
    libre = nuevo_tercero("Proveedor con correo genérico SL", email="info@correo-libre.example")
    return albor, libre


@pytest.fixture(autouse=True)
def correo_libre_generico(monkeypatch):
    monkeypatch.setattr(dominios, "HUELLAS",
                        dominios.HUELLAS | {dominios.huella("correo-libre.example")})  # fmt: skip


def _filas(vista):
    return {f.indice + 2: f for f in vista.filas}


def _vista(actor, **opciones):
    return importar.preparar_contactos(CSV, FICHERO, actor, **opciones)


def _candidatas(vista):
    return {c.clave: c for c in vista.candidatas}


# ── Piezas sueltas ─────────────────────────────────────────────────────────────


def test_dominios_genericos():
    assert len(dominios.HUELLAS) > 20  # la lista de serie
    assert dominios.es_generico("correo-libre.example")
    assert dominios.es_generico("CORREO-LIBRE.EXAMPLE")
    assert dominios.es_generico("buzon.correo-libre.example")  # subdominio
    assert not dominios.es_generico("obrasnorte.example")


def test_nombres_apellidos_cargos_y_genericas():
    assert contactos_csv.solo_nombres(("miguel", "angel"))
    assert contactos_csv.solo_nombres(("jordi", "puig"))
    assert not contactos_csv.solo_nombres(("obrasur",))
    no_distintivas = (
        "david puig montador pintores pladur ute constructora particular lote grup "
        "enc seg sl slu 12345 ab"
    ).split()
    for palabra in no_distintivas:
        assert not contactos_csv.distintiva(palabra), palabra
    assert contactos_csv.distintiva("obrasur") and contactos_csv.distintiva("zubeldia")
    assert contactos_csv.palabras_distintivas("Pintores Albor, S.L.") == ["albor"]
    assert contactos_csv.quitar_cargos("Obrasur montador Raúl") == ("Obrasur Raúl", "Montador")
    assert contactos_csv.quitar_cargos("Toni jefe de obra") == ("Toni", "Jefe de obra")
    assert contactos_csv.quitar_cargos("Encargado") == ("Encargado", "")  # nunca sin nombre
    assert contactos_csv.es_la_persona("Laura Prieto", "Laura Prieto")
    assert not contactos_csv.es_la_persona("Obrasur", "Laura Prieto")


def test_asignar_sin_uniones_en_cadena():
    elegidas = {"p:obrasur": "A", "p:tecnisol": "B"}
    una = contactos_csv.asignar("Pinturas Obrasur SL Raúl", "", elegidas)
    assert (una.empresas, una.nombre, una.quitado) == (["A"], "Raúl", "Pinturas Obrasur SL")
    dos = contactos_csv.asignar("Juan Obrasur Tecnisol", "", elegidas)
    assert (dos.empresas, dos.nombre) == (["A", "B"], "Juan")  # por elegir, sin juntarlas
    sola = contactos_csv.asignar("Obrasur", "", elegidas)
    assert (sola.empresas, sola.nombre, sola.quitado) == (["A"], "Obrasur", "")
    org = contactos_csv.asignar("Luis Gil", "Tecnisol Levante", elegidas)
    assert (org.empresas, org.nombre) == (["B"], "Luis Gil")
    assert contactos_csv.asignar("Luis Gil", "", elegidas).empresas == []


# ── Paso «Empresas» ────────────────────────────────────────────────────────────


def test_candidatas_palabras_sueltas_de_mas_a_menos(terceros_existentes, gerente):
    vista = _vista(gerente)
    candidatas = _candidatas(vista)
    claves = [c.clave for c in vista.candidatas]
    assert claves[:4] == ["p:obrasur", "p:albor", "p:tecnisol", "p:zubeldia"]
    assert candidatas["p:obrasur"].candidata.contactos == 6
    assert candidatas["p:obrasur"].candidata.texto == "Obrasur"  # no «OBRASUR»
    # Ni nombres, ni apellidos, ni cargos, ni genéricas, ni parejas de palabras
    fuera = ["p:david", "p:puig", "p:montador", "p:pintores", "p:pladur", "p:ute",
             "p:montajes", "p:prieto", "p:obrasur tecnisol", "p:zubeldia obrasur"]  # fmt: skip
    for clave in fuera:
        assert clave not in candidatas, clave
    # Organizaciones del CSV, salvo la que es la propia persona
    assert "o:montajes albor" in candidatas and "o:laura prieto" not in candidatas
    # Las de un solo contacto, plegadas
    assert [c.clave for c in vista.candidatas_sueltas] == ["p:hormigones"]


def test_por_defecto_no_se_une_nada(terceros_existentes, gerente):
    albor, _ = terceros_existentes
    vista = _vista(gerente, paso="empresas")
    candidatas = _candidatas(vista)
    # Solo las organizaciones vienen marcadas; las palabras, no
    assert [c.clave for c in vista.candidatas if c.elegida] == ["o:montajes albor"]
    # El tercero con palabra genérica se propone por su palabra distintiva, sin marcarla
    assert candidatas["p:albor"].nombre == "Pintores Albor SL"
    assert candidatas["p:albor"].enlazaria == albor
    filas = _filas(vista)
    for n, nombre in [(4, "Jordi Puig Obrasur"), (7, "Juan Obrasur Tecnisol"),
                      (11, "Toni Pintores Pladur UTE"), (13, "Sonia Pintores Ruiz")]:  # fmt: skip
        assert (filas[n].datos["nombre"], filas[n].empresa) == (nombre, "ninguna"), n
    assert filas[15].nueva.nombre == "Montajes Albor S.L."


def test_elegidas_cada_palabra_en_su_empresa(terceros_existentes, gerente):
    albor, _ = terceros_existentes
    vista = _vista(gerente, empresas=ELEGIDAS)
    empresas = {e.nombre: e for e in vista.empresas}
    assert sorted(empresas) == ["Obrasur", "Pintores Albor SL", "Tecnisol"]
    # Sin uniones en cadena: el contacto con dos empresas no las junta
    assert empresas["Obrasur"].candidatas == ["Obrasur"]
    assert empresas["Tecnisol"].candidatas == ["Tecnisol"]
    assert (empresas["Obrasur"].contactos, empresas["Tecnisol"].contactos) == (6, 2)
    assert empresas["Pintores Albor SL"].tercero == albor
    filas = _filas(vista)
    casos = [(4, "Jordi Puig", "Obrasur"), (5, "Marta Gil", "OBRASUR"), (6, "Raúl", "Obrasur"),
             (9, "Iker Zubeldia", "OBRASUR")]  # fmt: skip
    for n, nombre, quitado in casos:
        d = filas[n].datos
        assert (d["nombre"], d["quitado"], filas[n].empresa) == (nombre, quitado, "n:obrasur"), n
    assert filas[6].datos["cargo"] == "Montador"
    assert filas[8].empresa == "n:tecnisol" and filas[8].datos["nombre"] == "Ana"
    # Dos empresas distintas: por elegir, con las dos como opciones
    assert filas[7].por_elegir and filas[7].datos["nombre"] == "Juan"
    salen = dict(filas[7].opciones)["Salen en el contacto"]
    assert salen == [("n:obrasur", "Nueva: «Obrasur»"), ("n:tecnisol", "Nueva: «Tecnisol»")]
    assert vista.filas_por_elegir == [7] and not vista.se_puede_importar
    # Tercero existente con palabra genérica: enlaza solo por la distintiva
    assert filas[12].tercero == albor and filas[12].datos["nombre"] == "Pepe"
    for n in (11, 13):
        assert filas[n].empresa == "ninguna", n
    # Apellido poco común sin marcar: sigue en el nombre
    assert filas[10].datos["nombre"] == "Mikel Zubeldia" and filas[10].empresa == "ninguna"
    # Solo la empresa: se asigna, pero el contacto conserva su nombre
    assert (filas[18].datos["nombre"], filas[18].empresa) == ("Obrasur", "n:obrasur")
    assert filas[14].datos["organizacion_descartada"] == "Laura Prieto"
    assert filas[16].empresa == "ninguna"  # correo genérico: no enlaza por dominio
    # La organización sin marcar no da empresa, pero su palabra elegida sí
    assert filas[15].tercero == albor and filas[15].datos["nombre"] == "Luis Gil"


def test_unir_varias_con_el_mismo_nombre(terceros_existentes, gerente):
    albor, _ = terceros_existentes
    empresas = ELEGIDAS | {"o:montajes albor": "pintores albor, s.l."}
    vista = _vista(gerente, empresas=empresas)
    unida = next(e for e in vista.empresas if e.tercero == albor)
    assert unida.candidatas == ["Albor", "Montajes Albor S.L."] and unida.contactos == 2
    assert _filas(vista)[15].tercero == albor
    # Dos palabras con el mismo nombre nuevo: una sola empresa
    vista = _vista(gerente, empresas={"p:obrasur": "Obrasur Tecnisol",
                                      "p:tecnisol": "Obrasur Tecnisol"})  # fmt: skip
    assert [(e.nombre, e.candidatas) for e in vista.empresas] == [
        ("Obrasur Tecnisol", ["Obrasur", "Tecnisol"])
    ]
    assert _filas(vista)[7].empresa == "n:obrasur tecnisol"  # ya no hay dos


def test_importar_pide_elegir_y_recuerda_lo_elegido(terceros_existentes, gerente):
    with pytest.raises(ValidationError, match="fila 7"):
        importar.importar_contactos(CSV, FICHERO, gerente, empresas=ELEGIDAS)
    ajustes = {5: {"empresa": "n:tecnisol"}}  # fila 7
    resumen = importar.importar_contactos(CSV, FICHERO, gerente, empresas=ELEGIDAS,
                                          ajustes=ajustes)  # fmt: skip
    assert (resumen.creados, resumen.empresas) == (17, 2)
    obrasur = Tercero.objects.get(razon_social="Obrasur")
    assert sorted(obrasur.contactos.values_list("nombre", flat=True)) == [
        "Iker Zubeldia", "Jordi Puig", "Marta Gil", "Obrasur", "Raúl"]  # fmt: skip
    assert Contacto.objects.get(nombre="Juan").tercero.razon_social == "Tecnisol"
    # Se recuerda lo marcado, con la empresa creada
    recordadas = {p.clave: p for p in PalabraEmpresa.objects.filter(usuario=gerente)}
    assert sorted(recordadas) == ["p:albor", "p:obrasur", "p:tecnisol"]
    assert recordadas["p:obrasur"].tercero == obrasur

    # La siguiente importación lo propone ya marcado y enlazado
    vista = _vista(gerente, paso="empresas")
    candidatas = _candidatas(vista)
    assert candidatas["p:obrasur"].elegida and candidatas["p:obrasur"].recordada
    assert candidatas["p:obrasur"].empresa.tercero == obrasur
    assert not candidatas["p:zubeldia"].elegida
    # Desmarcar la olvida
    Contacto.objects.all().delete()
    importar.importar_contactos(CSV, FICHERO, gerente, empresas={"p:albor": "Pintores Albor SL"})
    assert list(PalabraEmpresa.objects.values_list("clave", flat=True)) == ["p:albor"]


# ── Por pantalla ───────────────────────────────────────────────────────────────


def test_pasos_por_pantalla(empresa, cliente_con_rol, terceros_existentes, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    cliente = cliente_con_rol("Gerencia")
    url = "/terceros/contactos/importar/"
    html = cliente.post(url, {"fichero": SimpleUploadedFile(FICHERO, CSV)}).content.decode()
    assert 'aria-current="step">1. Columnas' in html and "Jordi Puig Obrasur" in html
    html = cliente.post(url, {"desde": "columnas", "paso": "empresas"}).content.decode()
    assert 'aria-current="step">2. Empresas' in html and 'data-envio-filas="candidatas"' in html
    assert 'data-fila="p:obrasur"' in html and 'name="es:p:pintores"' not in html
    assert "se enlazaría con Pintores Albor SL" in html
    # Como el script: solo las palabras cambiadas, en un campo JSON
    marcadas = {"p:obrasur": {"es": "on", "emp": "Obrasur"},
                "p:tecnisol": {"es": "on", "emp": "Tecnisol"}}  # fmt: skip
    datos = {"desde": "empresas", "paso": "contactos", "candidatas": json.dumps(marcadas)}
    html = cliente.post(url, datos).content.decode()
    assert 'aria-current="step">3. Contactos' in html and 'data-envio-filas="filas"' in html
    assert "Elige la empresa de la fila 7" in html and "— Por elegir —" in html
    # Lo elegido queda en el servidor: no viaja oculto
    assert 'name="es:p:tecnisol"' not in html
    respuesta = cliente.post(url, {"desde": "contactos", "filas": "{}", "confirmar": ""})
    assert "Elige la empresa de la fila 7" in respuesta.content.decode()
    # Una sola fila tocada
    filas = {"5": {"accion": "crear", "empresa": "n:obrasur", "nombre": "Juan",
                   "nombre_propuesto": "Juan"}}  # fmt: skip
    datos = {"desde": "contactos", "filas": json.dumps(filas), "confirmar": ""}
    respuesta = cliente.post(url, datos, follow=True)
    assert "Contactos importados: 17 nuevos" in respuesta.content.decode()
    assert Contacto.objects.get(nombre="Juan").tercero.razon_social == "Obrasur"


def test_cambios_no_validos_por_pantalla(empresa, cliente_con_rol, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    cliente = cliente_con_rol("Gerencia")
    url = "/terceros/contactos/importar/"
    cliente.post(url, {"fichero": SimpleUploadedFile(FICHERO, CSV)})
    for malo in ("no es json", "[1, 2]", '{"3": "crear"}'):
        respuesta = cliente.post(url, {"desde": "contactos", "filas": malo, "confirmar": ""})
        assert respuesta.status_code == 200
        assert "Los cambios enviados no se entienden" in respuesta.content.decode()
    assert not Contacto.objects.exists()


def test_subida_caducada(empresa, cliente_con_rol, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    cliente = cliente_con_rol("Gerencia")
    url = "/terceros/contactos/importar/"
    cliente.post(url, {"fichero": SimpleUploadedFile(FICHERO, CSV)})
    sesion = cliente.session
    sesion["importacion_contactos"]["creado"] = "2020-01-01T00:00:00+00:00"
    sesion.save()
    respuesta = cliente.post(url, {"desde": "columnas", "paso": "empresas"})
    assert respuesta.status_code == 302 and respuesta.url.endswith("/importar/")
    assert list((tmp_path / "importaciones" / "contactos").iterdir()) == []


# ── Nombre de pila que también es palabra de una empresa ──────────────────────

CSV_DUDA = (
    b"Nombre,Apellidos,Empresa\n"
    b"Joan,Serra,Bernat Ejemplo SL\n"  # 2: la empresa, en la organización
    b"Bernat,Romero,\n"  # 3: ¿Bernat es la empresa o su nombre?
    b"Marc,Vidal Bernat,\n"  # 4: no está al principio: es la empresa
)


def test_nombre_de_pila_que_tambien_es_empresa(gerente):
    vista = importar.preparar_contactos(CSV_DUDA, FICHERO, gerente)
    candidatas = _candidatas(vista)
    # «Bernat» es nombre de pila, pero sale en una organización: se puede marcar
    assert candidatas["p:bernat"].candidata.nombre_de_pila
    empresas = {"p:bernat": "Bernat Ejemplo SL", "o:bernat ejemplo": "Bernat Ejemplo SL"}
    filas = _filas(importar.preparar_contactos(CSV_DUDA, FICHERO, gerente, empresas=empresas))
    assert filas[2].empresa == "n:bernat ejemplo"
    assert (filas[4].empresa, filas[4].datos["nombre"]) == ("n:bernat ejemplo", "Marc Vidal")
    duda = filas[3]
    assert duda.por_elegir and duda.duda == "Bernat" and duda.datos["nombre"] == "Bernat Romero"
    opciones = dict(duda.opciones)["¿«Bernat» es la empresa o su nombre?"]
    assert opciones == [("n:bernat ejemplo", "Es la empresa «Bernat Ejemplo SL»"),
                        ("es_nombre", "Es su nombre (Bernat)")]  # fmt: skip
    # «Es su nombre»: sin empresa y con el nombre entero
    ajustes = {1: {"empresa": "es_nombre"}}
    duda = _filas(importar.preparar_contactos(CSV_DUDA, FICHERO, gerente, empresas=empresas,
                                              ajustes=ajustes))[3]  # fmt: skip
    assert (duda.empresa, duda.datos["nombre"], duda.seleccion) == (
        "ninguna", "Bernat Romero", "es_nombre")  # fmt: skip
    # «Es la empresa»: a la empresa y fuera del nombre
    ajustes = {1: {"empresa": "n:bernat ejemplo"}}
    duda = _filas(importar.preparar_contactos(CSV_DUDA, FICHERO, gerente, empresas=empresas,
                                              ajustes=ajustes))[3]  # fmt: skip
    assert (duda.empresa, duda.datos["nombre"]) == ("n:bernat ejemplo", "Romero")
