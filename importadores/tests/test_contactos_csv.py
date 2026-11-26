"""Lector de contactos en CSV, con ficheros inventados."""

from importadores.contactos_csv import extraer, leer_csv, moviles_por_tipo, proponer_mapeo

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
    tipos = moviles_por_tipo(r.cabeceras)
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
