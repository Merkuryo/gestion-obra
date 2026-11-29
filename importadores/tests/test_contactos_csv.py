"""Lector de contactos en CSV, con ficheros inventados."""

from importadores import traducciones
from importadores.contactos_csv import (
    etiquetas_de_telefono,
    extraer,
    leer_csv,
    proponer_mapeo,
)

# Exportación de una agenda de contactos (cabeceras en inglés, teléfonos con su tipo aparte)
AGENDA = (
    "First Name,Last Name,Organization Name,Organization Title,E-mail 1 - Type,"
    "E-mail 1 - Value,Phone 1 - Type,Phone 1 - Value,Phone 2 - Type,Phone 2 - Value,Notes\n"
    "Ana,Ruiz,Obras del Norte,Jefa de obra,* Work,ana@obrasnorte.example,Work,910 000 001,"
    "Mobile,600 000 001,Lleva la obra del polígono\n"
    "Luis,,,,* Home,luis@correo.example ::: luis2@correo.example,Mobile,611 000 002,,,\n"
)
# Hoja de cálculo en castellano, con punto y coma y en Windows-1252
HOJA = (
    "Nombre;Empresa;Cargo;Teléfono;Móvil;Correo electrónico\r\n"
    "María Pérez;Reformas Peñalara;Técnica de estudios;925 000 003;;maria@penalara.example\r\n"
).encode("cp1252")


def test_agenda_exportada():
    r = leer_csv(("﻿" + AGENDA).encode("utf-8"))
    assert (r.separador, r.codificacion, len(r.filas), r.errores) == (",", "utf-8-sig", 2, [])
    mapeo = proponer_mapeo(r.cabeceras)
    assert mapeo == {"nombre": [0], "segundo": [], "apellidos": [1], "empresa": [2], "cargo": [3],
                     "email": [5], "telefono": [7, 9], "movil": [], "notas": [10]}  # fmt: skip
    tipos = etiquetas_de_telefono(r.cabeceras)
    ana = extraer(r.filas[0], mapeo, tipos)
    assert ana == {"nombre": "Ana Ruiz", "empresa": "Obras del Norte", "cargo": "Jefa de obra",
                   "email": "ana@obrasnorte.example", "telefono": "910 000 001",
                   "movil": "600 000 001", "notas": "Lleva la obra del polígono"}  # fmt: skip
    luis = extraer(r.filas[1], mapeo, tipos)
    # Varios valores en una celda: el primero; su único teléfono es un móvil
    assert (luis["nombre"], luis["email"], luis["movil"], luis["telefono"]) == (
        "Luis",
        "luis@correo.example",
        "611 000 002",
        "",
    )


def test_hoja_en_castellano_con_punto_y_coma_y_tildes():
    r = leer_csv(HOJA)
    assert (r.separador, r.codificacion) == (";", "cp1252")
    mapeo = proponer_mapeo(r.cabeceras)
    assert mapeo == {"nombre": [0], "segundo": [], "apellidos": [], "empresa": [1], "cargo": [2],
                     "email": [5], "telefono": [3], "movil": [4], "notas": []}  # fmt: skip
    maria = extraer(r.filas[0], mapeo)
    assert (maria["nombre"], maria["empresa"], maria["telefono"], maria["movil"]) == (
        "María Pérez",
        "Reformas Peñalara",
        "925 000 003",
        "",
    )


def test_tabuladores_filas_cortas_y_vacias():
    r = leer_csv(b"Nombre\tEmail\nAna\n\n\t\nLuis\tluis@x.example\textra\n")
    assert r.separador == "\t"
    assert r.filas == [["Ana", ""], ["Luis", "luis@x.example"]]


def test_errores():
    assert leer_csv(b"").errores == ["El fichero está vacío."]
    assert "No hay contactos" in leer_csv(b"Nombre,Email\n").errores[0]


# Exportación de una agenda de Google (cabeceras de ahora: «Phone N - Label»)
GOOGLE = (
    "First Name,Middle Name,Last Name,Phonetic First Name,Name Prefix,Nickname,File As,"
    "Organization Name,Organization Title,Organization Department,Notes,Labels,"
    "E-mail 1 - Label,E-mail 1 - Value,Phone 1 - Label,Phone 1 - Value,Phone 2 - Label,"
    "Phone 2 - Value,Phone 3 - Label,Phone 3 - Value,Phone 4 - Label,Phone 4 - Value,"
    "Address 1 - City\n"
    # Móvil y trabajo; un segundo móvil (WhatsApp) va a notas; una extensión sola, también
    "Ana,,Ruiz,Ana,Sra.,,,Obras del Norte,Jefa de obra,,Obra del polígono,* myContacts,"
    "* Work,ana@obrasnorte.example,Work,910 000 001,Mobile,600 000 001,WhatsApp,"
    "622 000 003,Work,2302,Madrid\n"
    # Etiquetas en español y catalán; dos fijos: el segundo, a notas
    "Jordi,,Puig,,,,,,,,,,,,Mòbil,633 000 004,Casa,930 000 005,Trabajo,930 000 006,,,\n"
    # Varios números en una celda con la misma etiqueta; uno repetido no se duplica
    "Luis,,Gil,,,,,,,,,,,,Mobile,611 000 002 ::: 611 000 007,Main,+34 611 000 002,,,,,\n"
)
# Exportación de Outlook: los teléfonos van por columnas y «Title» es el tratamiento
OUTLOOK = (
    "First Name,Middle Name,Last Name,Title,Suffix,E-mail Address,E-mail Display Name,"
    "Business Phone,Home Phone,Mobile Phone,Business Fax,Company Main Phone,Job Title,"
    "Company,Notes\n"
    "Eva,,Sanz,Sra.,,eva@x.example,Eva Sanz (eva@x.example),910 000 008,,600 000 009,"
    "910 000 099,910 000 010,Encargada,Reformas Peñalara,\n"
)


def test_agenda_de_google_telefonos_por_etiqueta():
    r = leer_csv(GOOGLE.encode())
    mapeo = proponer_mapeo(r.cabeceras)
    assert (mapeo["nombre"], mapeo["segundo"], mapeo["apellidos"]) == ([0], [1], [2])
    assert (mapeo["empresa"], mapeo["cargo"], mapeo["notas"]) == ([7], [8], [10])
    assert (mapeo["email"], mapeo["telefono"], mapeo["movil"]) == ([13], [15, 17, 19, 21], [])
    etiquetas = etiquetas_de_telefono(r.cabeceras)
    assert etiquetas == {15: 14, 17: 16, 19: 18, 21: 20}
    ana, jordi, luis = (extraer(f, mapeo, etiquetas) for f in r.filas)
    assert (ana["telefono"], ana["movil"]) == ("910 000 001", "600 000 001")
    assert ana["notas"] == "Obra del polígono\nOtro teléfono: 622 000 003\nExt. 2302"
    assert ana["nombre"] == "Ana Ruiz"  # sin la pronunciación ni el tratamiento
    assert (jordi["movil"], jordi["telefono"], jordi["notas"]) == (
        "633 000 004", "930 000 005", "Otro teléfono: 930 000 006")  # fmt: skip
    assert (luis["movil"], luis["telefono"], luis["notas"]) == (
        "611 000 002",
        "",
        "Otro teléfono: 611 000 007",
    )


def test_agenda_de_outlook():
    r = leer_csv(OUTLOOK.encode())
    mapeo = proponer_mapeo(r.cabeceras)
    assert mapeo["cargo"] == [12] and mapeo["empresa"] == [13]  # no «Title» ni «Company Main Phone»
    assert mapeo["email"] == [5] and mapeo["movil"] == [9]
    assert mapeo["telefono"] == [7, 8, 11]  # sin el fax
    eva = extraer(r.filas[0], mapeo, etiquetas_de_telefono(r.cabeceras))
    assert (eva["telefono"], eva["movil"], eva["notas"]) == (
        "910 000 008", "600 000 009", "Otro teléfono: 910 000 010")  # fmt: skip


def test_cabeceras_traducidas():
    e = traducciones.etiqueta_cabecera
    assert e("First Name") == "Nombre (First Name)"
    assert e("Last Name") == "Apellidos (Last Name)"
    assert e("Organization Name") == "Empresa (Organization Name)"
    assert e("Organization Title") == "Cargo (Organization Title)"
    assert e("E-mail 1 - Value") == "Correo 1 (E-mail 1 - Value)"
    assert e("Phone 1 - Value") == "Teléfono 1 (Phone 1 - Value)"
    assert e("Phone 2 - Label") == "Teléfono 2: tipo (Phone 2 - Label)"
    assert e("Address 1 - Postal Code") == "Dirección 1: código postal (Address 1 - Postal Code)"
    assert e("Organization 1 - Title") == "Cargo 1 (Organization 1 - Title)"
    assert e("Notes") == "Notas (Notes)"
    assert e("Mobile Phone") == "Móvil (Mobile Phone)"
    # Ya en español o desconocidas: tal cual
    assert e("Nombre") == "Nombre" and e("Teléfono") == "Teléfono"
    assert e("Columna rara") == "Columna rara"
    assert traducciones.tipo_de_telefono("* Mobile") == "movil"
    assert traducciones.tipo_de_telefono("Mòbil") == "movil"
    assert traducciones.tipo_de_telefono("Work Mobile") == "movil"
    assert traducciones.tipo_de_telefono("Particular") == "telefono"
    assert traducciones.tipo_de_telefono("Pager") == "telefono"
    assert traducciones.tipo_de_telefono("") == ""
