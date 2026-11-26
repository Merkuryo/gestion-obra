"""Lector de contactos en CSV (exportados de una agenda de contactos o de una hoja de cálculo).

Sin Django. `leer_csv(bytes)` detecta la codificación (UTF-8, con o sin BOM, o Windows-1252) y
el separador (coma, punto y coma o tabulador), y devuelve las cabeceras, las filas y una
propuesta de qué columna es cada dato (`proponer_mapeo`), que el usuario puede cambiar.

Las agendas suelen partir el nombre (nombre y apellidos) y repetir columnas numeradas
(«E-mail 1 - Value», «Phone 2 - Value»…): se toma la primera que tenga valor de cada dato.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field

MAX_FILAS = 5000

# Dato → palabras de la cabecera que lo delatan (sin tildes, en minúsculas). Se prueban en
# orden: la primera regla que casa con una cabecera se queda esa columna.
DATOS = {
    "nombre": "Nombre",
    "segundo": "Segundo nombre",
    "apellidos": "Apellidos",
    "empresa": "Empresa",
    "cargo": "Cargo",
    "email": "Email",
    "telefono": "Teléfono",
    "movil": "Móvil",
    "notas": "Notas",
}
REGLAS = [
    ("segundo", r"middle name|additional name|segundo nombre"),
    ("apellidos", r"apellido|last name|family name|surname"),
    ("nombre", r"^(nombre completo|full name|display name|name|nombre)$"
               r"|first name|given name|^nombre de pila"),
    ("empresa", r"organi[sz]ation name|^organi[sz]ation$|^company|^empresa|^compania"
                r"|^organizacion"),
    ("cargo", r"title|job|cargo|puesto"),
    ("email", r"e-?mail|correo"),
    ("movil", r"mobile|movil|celular"),
    ("telefono", r"phone|telefono|tel\b|tlf"),
    ("notas", r"^notes?$|^notas?$|observaciones|comentarios"),
]  # fmt: skip
# Columnas de tipo («Phone 1 - Type: Mobile») para reconocer el móvil en agendas que separan
# el valor del tipo
_TIPO = re.compile(r"(phone|telefono) (\d+) - (type|tipo)")


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(texto.casefold().split())


@dataclass
class ResultadoCSV:
    cabeceras: list = field(default_factory=list)
    filas: list = field(default_factory=list)  # listas de textos, ya sin espacios de más
    separador: str = ","
    codificacion: str = "utf-8"
    errores: list = field(default_factory=list)
    avisos: list = field(default_factory=list)


def _decodificar(datos: bytes) -> tuple[str, str]:
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            return datos.decode(codificacion), codificacion
        except UnicodeDecodeError:
            continue
    return datos.decode("latin-1"), "latin-1"


def leer_csv(datos: bytes) -> ResultadoCSV:
    r = ResultadoCSV()
    if not datos or not datos.strip():
        r.errores.append("El fichero está vacío.")
        return r
    texto, r.codificacion = _decodificar(datos)
    # El separador, por la cabecera: el que más se repite en ella (fuera de comillas)
    cabecera = next((linea for linea in texto.splitlines() if linea.strip()), "")
    cabecera = re.sub(r'"[^"]*"', "", cabecera)
    r.separador = max(",;\t", key=lambda s: (cabecera.count(s), s == ","))
    filas = list(csv.reader(io.StringIO(texto), delimiter=r.separador))
    filas = [[c.strip() for c in fila] for fila in filas if any(c.strip() for c in fila)]
    if len(filas) < 2:
        r.errores.append("No hay contactos: hace falta una fila de cabecera y al menos otra.")
        return r
    r.cabeceras, r.filas = filas[0], filas[1:]
    if len(r.filas) > MAX_FILAS:
        r.avisos.append(f"El fichero tiene {len(r.filas)} filas: se leen las {MAX_FILAS} primeras.")
        r.filas = r.filas[:MAX_FILAS]
    ancho = len(r.cabeceras)
    r.filas = [(fila + [""] * ancho)[:ancho] for fila in r.filas]
    return r


def proponer_mapeo(cabeceras) -> dict:
    """{dato: [índices de columna]} propuesto por el nombre de la cabecera. Un dato puede tener
    varias columnas (p. ej. «E-mail 1» y «E-mail 2»): vale la primera con valor."""
    mapeo = {dato: [] for dato in DATOS}
    usadas = set()
    normales = [normalizar(c) for c in cabeceras]
    for dato, patron in REGLAS:
        for i, cabecera in enumerate(normales):
            if i in usadas or not cabecera:
                continue
            if _TIPO.search(cabecera) or cabecera.endswith(("- type", "- tipo", "- label")):
                continue
            if re.search(patron, cabecera):
                mapeo[dato].append(i)
                usadas.add(i)
    return mapeo


def moviles_por_tipo(cabeceras) -> dict:
    """{columna de valor: columna de tipo} para agendas que dicen el tipo de cada teléfono en
    otra columna («Phone 1 - Type», «Phone 1 - Value»)."""
    normales = [normalizar(c) for c in cabeceras]
    pares = {}
    for i, cabecera in enumerate(normales):
        tipo = _TIPO.search(cabecera)
        if tipo:
            prefijo = f"{tipo.group(1)} {tipo.group(2)} - "
            for j, otra in enumerate(normales):
                if otra.startswith(prefijo) and ("value" in otra or "valor" in otra):
                    pares[j] = i
    return pares


def _primero(fila, columnas):
    for i in columnas:
        if 0 <= i < len(fila) and fila[i]:
            # Varios valores en una celda («a@x.es ::: b@y.es»): el primero
            return re.split(r"\s*:::\s*", fila[i])[0].strip()
    return ""


def extraer(fila, mapeo, tipos=None) -> dict:
    """Los datos de un contacto de la fila según el mapeo. Con `tipos`, un teléfono cuyo tipo
    dice «móvil» va a `movil` si no hay columna de móvil con valor."""
    datos = {dato: _primero(fila, mapeo.get(dato, [])) for dato in DATOS}
    if tipos and not datos["movil"]:
        for valor, tipo in tipos.items():
            if valor in mapeo.get("telefono", []) and valor < len(fila) and fila[valor]:
                if re.search(r"mobile|movil|celular", normalizar(fila[tipo])):
                    datos["movil"] = _primero(fila, [valor])
                    if datos["telefono"] == datos["movil"]:
                        otros = [c for c in mapeo["telefono"] if c != valor]
                        datos["telefono"] = _primero(fila, otros)
                    break
    partes = (datos.pop("nombre"), datos.pop("segundo"), datos.pop("apellidos"))
    nombre = " ".join(p for p in partes if p)
    datos["nombre"] = nombre
    return datos


# ── Empresa dentro del nombre ──────────────────────────────────────────────────
#
# Es habitual guardar el contacto como «Nombre Apellido Empresa» o «Empresa Nombre», con la
# organización vacía. Se busca la empresa al principio o al final del nombre: una de las que ya
# hay (por su nombre sin la forma jurídica) o una que se repite en varios contactos del fichero.

FORMAS_JURIDICAS = {"sl", "sa", "slu", "sll", "slp", "sau", "scoop", "coop", "cb", "sc", "scl",
                    "sal", "srl"}  # fmt: skip
UNIONES = {"de", "del", "la", "las", "los", "el", "y", "e"}


def _palabra(texto: str) -> str:
    return normalizar(texto).replace(".", "").strip(",;:()")


def clave_empresa(nombre: str) -> tuple:
    """Palabras de un nombre de empresa sin tildes, mayúsculas, puntos ni forma jurídica:
    «Obras del Norte, S.L.» → ("obras", "del", "norte")."""
    palabras = [p for p in (_palabra(t) for t in (nombre or "").split()) if p]
    while palabras:
        if palabras[-1] in FORMAS_JURIDICAS:
            palabras.pop()
        elif len(palabras) >= 2 and palabras[-2] + palabras[-1] in FORMAS_JURIDICAS:
            del palabras[-2:]
        else:
            break
    return tuple(palabras)


def separar_empresa(nombre: str, claves: dict, minimo=1):
    """Si el nombre empieza o acaba por una de las `claves` ({clave: valor}), devuelve (valor,
    nombre sin ella, lo que se quita); si no, None. Gana la clave más larga y deja al menos
    `minimo` palabras de nombre."""
    originales = (nombre or "").split()
    palabras = [_palabra(t) for t in originales]
    for clave in sorted(claves, key=len, reverse=True):
        n = len(clave)
        if not n or len(palabras) - n < minimo:
            continue
        if tuple(palabras[:n]) == clave:
            return claves[clave], " ".join(originales[n:]), " ".join(originales[:n])
        if tuple(palabras[-n:]) == clave:
            return claves[clave], " ".join(originales[:-n]), " ".join(originales[-n:])
    return None


def apellidos(nombres) -> set:
    """Palabras que hacen de apellido en algún nombre: la última de un nombre de dos palabras
    y las del medio de uno de tres o más. Una palabra así no es una empresa repetida (dos
    contactos que se apellidan igual)."""
    vistas = set()
    for nombre in nombres:
        palabras = [_palabra(t) for t in (nombre or "").split()]
        if len(palabras) == 2:
            vistas.add(palabras[1])
        vistas.update(palabras[1:-1])
    return vistas


def empresas_repetidas(nombres, minimo_filas=2, largo_maximo=3, otros_nombres=()) -> dict:
    """{clave: texto} de las empresas que aparecen al principio o al final del nombre en
    `minimo_filas` contactos o más, dejando al menos nombre y apellido. El texto es el de la
    primera vez que sale. No cuenta una sola palabra que en algún nombre (de `nombres` o de
    `otros_nombres`) hace de apellido."""
    de_apellido = apellidos([*nombres, *otros_nombres])
    vistas, textos = {}, {}
    for fila, nombre in enumerate(nombres):
        originales = (nombre or "").split()
        palabras = [_palabra(t) for t in originales]
        for n in range(1, largo_maximo + 1):
            if len(palabras) - n < 2:
                break
            for lado, clave, texto in (
                ("inicio", tuple(palabras[:n]), originales[:n]),
                ("final", tuple(palabras[-n:]), originales[-n:]),
            ):
                if all(p in UNIONES or p in FORMAS_JURIDICAS for p in clave):
                    continue
                if n == 1 and (len(clave[0]) < 3 or clave[0] in de_apellido):
                    continue
                vistas.setdefault((lado, clave), set()).add(fila)
                textos.setdefault(clave, " ".join(texto))
    repetidas = {k: filas for k, filas in vistas.items() if len(filas) >= minimo_filas}
    # Una parte de otra más larga que sale en los mismos contactos no cuenta por separado
    # («Levante» dentro de «Obras Levante»)
    resultado = {}
    for (lado, clave), filas in repetidas.items():
        contenida = any(
            otro_lado == lado and len(otra) > len(clave) and otras == filas
            and (otra[-len(clave):] == clave if lado == "final" else otra[: len(clave)] == clave)
            for (otro_lado, otra), otras in repetidas.items()
        )  # fmt: skip
        if not contenida:
            resultado[clave] = textos[clave]
    return resultado
