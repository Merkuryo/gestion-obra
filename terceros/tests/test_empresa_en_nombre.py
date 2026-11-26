"""Empresa dentro del nombre del contacto y dominios genéricos, con un CSV inventado."""

import pytest

from importadores import contactos_csv
from terceros import dominios, importar
from terceros.models import Contacto, Tercero

pytestmark = pytest.mark.django_db

FICHERO = "agenda.csv"
CSV = (
    "First Name,Middle Name,Last Name,Organization Name,E-mail 1 - Value\n"
    "Pedro,,Sanz Montajes Albor,,pedro@albor.example\n"  # 2: empresa que ya existe, al final
    "MONTAJES ALBOR,,Marta Gil,,\n"  # 3: la misma, al principio y en mayúsculas
    "Raúl,,Ortega Obrasur,,\n"  # 4: se repite en el fichero
    "Inés,,Vidal OBRASUR,,\n"  # 5
    "Sara,Ruiz,Hormigones Tajo,,\n"  # 6: en el segundo nombre y apellido
    "Juan,,Pérez Gil,,\n"  # 7: nada
    "Eva,,Mora,,eva@correo-libre.example\n"  # 8: dominio genérico
    "Luis,,Gil,Montajes Albor S.L.,\n"  # 9: organización con forma jurídica
).encode()


@pytest.fixture
def terceros_existentes(nuevo_tercero):
    albor = nuevo_tercero("Montajes Albor SL")
    tajo = nuevo_tercero("Hormigones Tajo, S.A.")
    libre = nuevo_tercero("Proveedor con correo genérico SL", email="info@correo-libre.example")
    return albor, tajo, libre


@pytest.fixture
def correo_libre_generico(monkeypatch):
    monkeypatch.setattr(dominios, "HUELLAS",
                        dominios.HUELLAS | {dominios.huella("correo-libre.example")})  # fmt: skip


def _filas(vista):
    return {f.indice + 2: f for f in vista.filas}


def test_dominios_genericos(correo_libre_generico):
    assert len(dominios.HUELLAS) > 20  # la lista de serie
    assert dominios.es_generico("correo-libre.example")
    assert dominios.es_generico("CORREO-LIBRE.EXAMPLE")
    assert dominios.es_generico("buzon.correo-libre.example")  # subdominio
    assert not dominios.es_generico("obrasnorte.example")


def test_claves_y_separar():
    assert contactos_csv.clave_empresa("Hormigones Tajo, S.A.") == ("hormigones", "tajo")
    assert contactos_csv.clave_empresa("Obras S. L.") == ("obras",)
    claves = {("montajes", "albor"): "albor"}
    assert contactos_csv.separar_empresa("Pedro Sanz Montajes Albor", claves) == (
        "albor",
        "Pedro Sanz",
        "Montajes Albor",
    )
    assert contactos_csv.separar_empresa("Montajes Albor", claves) is None  # sin nombre, no
    repetidas = contactos_csv.empresas_repetidas(
        ["Raúl Ortega Obrasur", "Inés Vidal OBRASUR", "Ana Pérez García", "Eva Gil"]
    )
    assert repetidas == {("obrasur",): "Obrasur"}


def test_empresa_detectada_en_el_nombre(terceros_existentes, gerente, correo_libre_generico):
    albor, tajo, libre = terceros_existentes
    filas = _filas(importar.preparar_contactos(CSV, FICHERO, gerente))
    assert (filas[2].datos["nombre"], filas[2].datos["quitado"], filas[2].tercero) == (
        "Pedro Sanz",
        "Montajes Albor",
        albor,
    )
    assert (filas[3].datos["nombre"], filas[3].tercero) == ("Marta Gil", albor)
    assert (filas[4].datos["nombre"], filas[4].datos["empresa"], filas[4].empresa) == (
        "Raúl Ortega",
        "Obrasur",
        "nueva",
    )
    assert (filas[5].datos["nombre"], filas[5].empresa) == ("Inés Vidal", "nueva")
    assert (filas[6].datos["nombre"], filas[6].tercero) == ("Sara Ruiz", tajo)
    assert (filas[7].datos["nombre"], filas[7].empresa, filas[7].datos["quitado"]) == (
        "Juan Pérez Gil",
        "ninguna",
        "",
    )
    # El correo genérico no propone la empresa que lo tiene
    assert filas[8].empresa == "ninguna"
    assert (filas[9].datos["nombre"], filas[9].tercero) == ("Luis Gil", albor)


def test_sin_lista_de_genericos_el_dominio_si_propone(terceros_existentes, gerente):
    libre = terceros_existentes[2]
    assert _filas(importar.preparar_contactos(CSV, FICHERO, gerente))[8].tercero == libre


def test_resumen_de_empresas_detectadas(terceros_existentes, gerente, correo_libre_generico):
    albor, tajo, _ = terceros_existentes
    vista = importar.preparar_contactos(CSV, FICHERO, gerente)
    resumen = [(g["texto"], g["contactos"], g["propuesta"]) for g in vista.empresas_detectadas]
    assert resumen == [
        ("Montajes Albor", 3, f"t{albor.pk}"),
        ("Obrasur", 2, "nueva"),
        ("Hormigones Tajo", 1, f"t{tajo.pk}"),
    ]
    grupo = vista.empresas_detectadas[1]
    assert ("nueva", "Crear «Obrasur»") in grupo["opciones"]
    assert (f"t{albor.pk}", "Enlazar con Montajes Albor SL") in grupo["opciones"]


def test_elegir_para_todos_los_contactos_de_una_empresa(terceros_existentes, gerente,
                                                        correo_libre_generico):  # fmt: skip
    albor = terceros_existentes[0]
    # La fila de Raúl dice «sin empresa», pero lo elegido para el grupo manda
    ajustes = {2: {"empresa": "ninguna"}}
    vista = importar.preparar_contactos(CSV, FICHERO, gerente, ajustes=ajustes,
                                        grupos={"obrasur": f"t{albor.pk}"})  # fmt: skip
    filas = _filas(vista)
    assert filas[4].tercero == albor and filas[5].tercero == albor
    vista = importar.preparar_contactos(CSV, FICHERO, gerente, grupos={"obrasur": "ninguna"})
    assert _filas(vista)[4].empresa == "ninguna"
    # «Como en cada fila» no cambia nada
    vista = importar.preparar_contactos(CSV, FICHERO, gerente, ajustes=ajustes,
                                        grupos={"obrasur": ""})  # fmt: skip
    assert _filas(vista)[4].empresa == "ninguna" and _filas(vista)[5].empresa == "nueva"


def test_nombre_corregido_a_mano(terceros_existentes, gerente, correo_libre_generico):
    ajustes = {
        0: {"nombre": "Pedro Sanz Montes", "nombre_propuesto": "Pedro Sanz"},  # cambiado
        1: {"nombre": "Marta Gil", "nombre_propuesto": "Marta Gil"},  # igual: no cuenta
    }
    filas = _filas(importar.preparar_contactos(CSV, FICHERO, gerente, ajustes=ajustes))
    assert filas[2].datos["nombre"] == "Pedro Sanz Montes"
    assert filas[3].datos["nombre"] == "Marta Gil"


def test_importar_con_empresas_detectadas(terceros_existentes, gerente, correo_libre_generico):
    albor = terceros_existentes[0]
    resumen = importar.importar_contactos(CSV, FICHERO, gerente)
    assert (resumen.creados, resumen.empresas) == (8, 1)
    obrasur = Tercero.objects.get(razon_social="Obrasur")
    assert sorted(obrasur.contactos.values_list("nombre", flat=True)) == [
        "Inés Vidal",
        "Raúl Ortega",
    ]
    assert sorted(albor.contactos.values_list("nombre", flat=True)) == [
        "Luis Gil",
        "Marta Gil",
        "Pedro Sanz",
    ]
    assert Contacto.objects.get(nombre="Eva Mora").tercero is None


def test_pantalla_con_empresas_detectadas(terceros_existentes, cliente_con_rol, settings,
                                          tmp_path, correo_libre_generico):  # fmt: skip
    from django.core.files.uploadedfile import SimpleUploadedFile

    settings.MEDIA_ROOT = tmp_path
    cliente = cliente_con_rol("Administración")
    subida = {"fichero": SimpleUploadedFile(FICHERO, CSV)}
    html = cliente.post("/terceros/contactos/importar/", subida).content.decode()
    assert "Empresas detectadas" in html and 'name="grupo:obrasur"' in html
    assert "Quitado del nombre: «Montajes Albor»" in html
    assert 'name="nombre_0" value="Pedro Sanz"' in html
    assert "Segundo nombre" in html


def test_un_apellido_compartido_no_es_una_empresa():
    nombres = ["Ana Pérez Gil", "Pedro Ruiz Gil", "Marta Gil"]  # «Gil» hace de apellido
    assert contactos_csv.empresas_repetidas(nombres) == {}
    # Con la prueba en otro contacto (p. ej. uno que ya tenía empresa), tampoco
    assert contactos_csv.empresas_repetidas(["Ana Pérez Gil", "Pedro Ruiz Gil"],
                                            otros_nombres=["Luis Gil"]) == {}  # fmt: skip
    # Sin ninguna pista, dos contactos que acaban igual se proponen (se ve y se cambia)
    assert contactos_csv.empresas_repetidas(["Ana Pérez Gil", "Pedro Ruiz Gil"]) == {
        ("gil",): "Gil"
    }
