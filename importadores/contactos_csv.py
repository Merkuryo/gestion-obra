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

from importadores import nombres_comunes, traducciones

MAX_FILAS = 5000

# Dato → palabras de la cabecera que lo delatan (sin tildes, en minúsculas). Se prueban en
# orden: la primera regla que casa con una cabecera se queda esa columna.
DATOS = {
    "nombre": "Nombre",
    "segundo": "Segundo nombre",
    "apellidos": "Apellidos",
    "empresa": "Empresa",
    "cargo": "Cargo",
    "email": "Correo",
    "telefono": "Teléfono",
    "movil": "Móvil",
    "notas": "Notas",
}
REGLAS = [
    ("segundo", r"middle name|additional name|segundo nombre"),
    ("apellidos", r"apellido|last name|family name|surname"),
    ("nombre", r"^(nombre completo|full name|display name|name|nombre)$"
               r"|first name|given name|^nombre de pila"),
    ("empresa", r"organi[sz]ation (\d+ - )?name|^organi[sz]ation$|^company$|^empresa"
                r"|^compania|^organizacion"),
    ("cargo", r"organi[sz]ation (\d+ - )?title|job title|^cargo|puesto|^profession"),
    ("email", r"e-?mail|correo"),
    ("movil", r"mobile|movil|celular|\bcell"),
    ("telefono", r"phone|telefono|tel\b|tlf"),
    ("notas", r"^notes?$|^notas?$|observaciones|comentarios"),
]  # fmt: skip
# Cabeceras que nunca se proponen: la pronunciación del nombre, el nombre que acompaña al
# correo, faxes y teléfonos que no son de la persona
_SALTAR = re.compile(r"phonetic|yomi|pronunciacion|display name$|fax|pager|telex|tty|"
                     r"callback|radio phone|assistant|asistente")  # fmt: skip
# Columnas con la etiqueta de cada teléfono («Phone 1 - Label: Mobile»)
_ETIQUETA = re.compile(r"(phone|telefono) (\d+) - (type|tipo|label|etiqueta)$")
# Un «número» que es solo una extensión corta
_EXTENSION = re.compile(r"^\D*(\d{3,4})\D*$")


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
            if i in usadas or not cabecera or _SALTAR.search(cabecera):
                continue
            if cabecera.endswith(("- type", "- tipo", "- label", "- etiqueta")):
                continue
            if dato == "email" and "display name" in cabecera:
                continue
            if re.search(patron, cabecera):
                mapeo[dato].append(i)
                usadas.add(i)
    return mapeo


def etiquetas_de_telefono(cabeceras) -> dict:
    """{columna del número: columna de su etiqueta} en las agendas que dicen el tipo de cada
    teléfono en otra columna («Phone 1 - Label», «Phone 1 - Value»)."""
    normales = [normalizar(c) for c in cabeceras]
    pares = {}
    for i, cabecera in enumerate(normales):
        etiqueta = _ETIQUETA.search(cabecera)
        if etiqueta:
            prefijo = f"{etiqueta.group(1)} {etiqueta.group(2)} - "
            for j, otra in enumerate(normales):
                if otra.startswith(prefijo) and ("value" in otra or "valor" in otra):
                    pares[j] = i
    return pares


def _valores(celda: str) -> list:
    """Varios valores en una celda («a@x.es ::: b@y.es»), por separado."""
    return [v.strip() for v in re.split(r"\s*:::\s*", celda or "") if v.strip()]


def _primero(fila, columnas):
    for i in columnas:
        if 0 <= i < len(fila) and fila[i]:
            valores = _valores(fila[i])
            if valores:
                return valores[0]
    return ""


def _telefonos(fila, mapeo, etiquetas) -> list:
    """[(MOVIL o FIJO, número)] de las columnas de teléfono y móvil, en orden. El tipo sale de
    la etiqueta del teléfono si la hay; si no, de la columna (móvil o teléfono)."""
    moviles = set(mapeo.get("movil", []))
    salida = []
    for columna in sorted(moviles | set(mapeo.get("telefono", []))):
        if columna >= len(fila):
            continue
        numeros = _valores(fila[columna])
        columna_etiqueta = etiquetas.get(columna)
        nombres = []
        if columna_etiqueta is not None and columna_etiqueta < len(fila):
            nombres = _valores(fila[columna_etiqueta])
        for k, numero in enumerate(numeros):
            etiqueta = nombres[k] if k < len(nombres) else (nombres[0] if nombres else "")
            tipo = traducciones.tipo_de_telefono(etiqueta)
            salida.append((tipo or (traducciones.MOVIL if columna in moviles
                                    else traducciones.FIJO), numero))  # fmt: skip
    return salida


def extraer(fila, mapeo, etiquetas=None) -> dict:
    """Los datos de un contacto de la fila según el mapeo.

    Teléfonos: por su etiqueta (`etiquetas_de_telefono`) o su columna, el primer móvil va a
    `movil` y el primer fijo a `telefono`; los demás, a las notas («Otro teléfono: …»), y los
    que son solo una extensión corta, también («Ext. 2302»)."""
    datos = {dato: _primero(fila, mapeo.get(dato, [])) for dato in DATOS}
    datos["telefono"] = datos["movil"] = ""
    notas, vistos = [], set()
    for tipo, numero in _telefonos(fila, mapeo, etiquetas or {}):
        extension = _EXTENSION.match(numero)
        cifras = re.sub(r"\D", "", numero)
        cifras = re.sub(r"^(0034|34)(?=\d{9}$)", "", cifras)  # +34 600… = 600…
        if extension:
            notas.append(f"Ext. {extension.group(1)}")
        elif cifras in vistos:
            continue
        elif not datos[tipo]:
            datos[tipo] = numero
        else:
            notas.append(f"Otro teléfono: {numero}")
        vistos.add(cifras)
    if notas:
        datos["notas"] = "\n".join([datos["notas"], *notas] if datos["notas"] else notas)
    partes = (datos.pop("nombre"), datos.pop("segundo"), datos.pop("apellidos"))
    datos["nombre"] = " ".join(p for p in partes if p)
    return datos


# ── Empresa dentro del nombre ──────────────────────────────────────────────────
#
# Es habitual guardar el contacto como «Nombre Apellido Empresa», «Empresa Nombre» o con el
# cargo pegado («Empresa montador»), con la organización vacía. La app no decide sola qué es
# una empresa: `candidatas` lista las palabras sueltas que podrían serlo (no son nombres de
# pila, apellidos, cargos ni palabras genéricas: importadores/nombres_comunes.py) y las
# organizaciones; el usuario marca cuáles lo son y con qué empresa, y `asignar` busca en cada
# contacto las palabras elegidas. Cada palabra es de una sola empresa: nada se une en cadena.

FORMAS_JURIDICAS = {"sl", "sa", "slu", "sll", "slp", "sau", "scoop", "coop", "cb", "sc", "scl",
                    "sal", "srl"}  # fmt: skip
PALABRA, ORGANIZACION = "p:", "o:"  # prefijos de la clave de una candidata


def _palabra(texto: str) -> str:
    return normalizar(texto).replace(".", "").strip(",;:()-_/'\"")


def palabras(texto: str) -> tuple[list, list]:
    """(palabras tal cual, palabras sin tildes ni mayúsculas) de un nombre."""
    originales = [t for t in (texto or "").split() if _palabra(t)]
    return originales, [_palabra(t) for t in originales]


def clave_empresa(nombre: str) -> tuple:
    """Palabras de un nombre de empresa sin tildes, mayúsculas, puntos ni forma jurídica:
    «Obras del Norte, S.L.» → ("obras", "del", "norte")."""
    lista = list(palabras(nombre)[1])
    while lista:
        if lista[-1] in FORMAS_JURIDICAS:
            lista.pop()
        elif len(lista) >= 2 and lista[-2] + lista[-1] in FORMAS_JURIDICAS:
            del lista[-2:]
        else:
            break
    return tuple(lista)


def solo_nombres(clave) -> bool:
    """¿Son solo nombres de pila, apellidos o uniones («Miguel Ángel», «García Pla»)?"""
    comunes = nombres_comunes.NOMBRES | nombres_comunes.APELLIDOS | nombres_comunes.UNIONES
    return all(p in comunes for p in clave)


def distintiva(palabra: str) -> bool:
    """¿Puede una palabra (ya normalizada) distinguir a una empresa? No si es un nombre de
    pila, un apellido, un cargo, una palabra genérica, una unión, una forma jurídica, una
    cifra o tiene menos de 3 letras."""
    return (
        len(palabra) >= 3
        and not palabra.isdigit()
        and palabra not in nombres_comunes.NOMBRES
        and palabra not in nombres_comunes.APELLIDOS
        and palabra not in nombres_comunes.CARGOS
        and palabra not in nombres_comunes.GENERICAS
        and palabra not in nombres_comunes.UNIONES
        and palabra not in FORMAS_JURIDICAS
    )


def palabras_distintivas(texto: str) -> list:
    """Las palabras distintivas de un nombre de empresa, sin repetir y en orden."""
    return list(dict.fromkeys(p for p in palabras(texto)[1] if distintiva(p)))


def _cargo_en(palabras_normales, i):
    """Largo de la palabra o frase de cargo que empieza en la posición `i` (0 si no hay)."""
    for largo in (3, 2, 1):
        if " ".join(palabras_normales[i : i + largo]) in nombres_comunes.CARGOS:
            return largo
    return 0


def quitar_cargos(nombre: str) -> tuple[str, str]:
    """(nombre sin palabras de cargo, cargo). «Obrasur montador Raúl» → («Obrasur Raúl»,
    «Montador»). Si no quedara nombre, se deja como estaba."""
    originales, normales = palabras(nombre)
    quedan, cargo, i = [], [], 0
    while i < len(normales):
        largo = _cargo_en(normales, i)
        if largo:
            cargo.extend(originales[i : i + largo])
            i += largo
        else:
            quedan.append(originales[i])
            i += 1
    if not quedan:
        return " ".join(originales), ""
    texto = " ".join(cargo).lower()
    return " ".join(quedan), texto[:1].upper() + texto[1:]


def es_la_persona(organizacion: str, nombre: str) -> bool:
    """¿La «organización» es en realidad el nombre de la persona (o lo contiene, o al revés)?"""
    org, persona = clave_empresa(organizacion), tuple(palabras(nombre)[1])
    if not org or not persona:
        return False
    return _dentro(org, persona) or _dentro(persona, org)


def _dentro(corta, larga) -> bool:
    n = len(corta)
    return any(tuple(larga[i : i + n]) == tuple(corta) for i in range(len(larga) - n + 1))


@dataclass
class Candidata:
    """Una palabra (`p:obrasur`) o una organización del fichero (`o:montajes albor`) que puede
    ser una empresa."""

    clave: str
    texto: str  # cómo se escribe (la forma más habitual en el fichero)
    contactos: int = 0
    en_nombre: int = 0  # contactos que la llevan en el nombre
    en_organizacion: int = 0  # … y en la organización
    organizaciones: dict = field(default_factory=dict)  # {organización que la lleva: veces}
    nombre_de_pila: bool = False  # también es un nombre de pila habitual

    @property
    def es_organizacion(self):
        return self.clave.startswith(ORGANIZACION)

    @property
    def organizacion_habitual(self):
        """La organización del fichero en la que más sale (para proponerla como nombre)."""
        if not self.organizaciones:
            return ""
        return max(self.organizaciones, key=lambda o: (self.organizaciones[o], len(o)))


def _forma_habitual(formas: dict) -> str:
    """La forma más repetida, mejor si no está toda en mayúsculas («Obrasur» antes que
    «OBRASUR»)."""
    texto = max(formas, key=lambda f: (not f.isupper(), formas[f], f))
    return texto.capitalize() if texto.isupper() or texto.islower() else texto


def candidatas(filas, tambien=frozenset()) -> list[Candidata]:
    """Palabras y organizaciones que pueden ser empresas, con cuántos contactos las llevan, de
    más a menos. `filas`: [(nombre ya sin cargos, organización o "")].

    - Palabras sueltas distintivas del nombre o de la organización (sin parejas: así ninguna
      empresa se junta con un apellido o con otra empresa). Un nombre de pila habitual solo
      si sale en una organización del fichero o en `tambien` (palabras de los nombres de los
      terceros): «Bernat» de «Bernat Ejemplo SL».
    - Organizaciones enteras (por si ninguna de sus palabras es distintiva: «Construcciones
      García SL»)."""
    de_empresa = set(tambien)
    for _, organizacion in filas:
        de_empresa.update(palabras(organizacion)[1])
    de_empresa &= nombres_comunes.NOMBRES
    por_clave, formas = {}, {}
    for nombre, organizacion in filas:
        originales, normales = palabras(nombre)
        org_originales, org_normales = palabras(organizacion)
        vistas = set()
        for origen, lista_o, lista_n in (("nombre", originales, normales),
                                         ("org", org_originales, org_normales)):  # fmt: skip
            for original, normal in zip(lista_o, lista_n, strict=True):
                if not distintiva(normal) and normal not in de_empresa:
                    continue
                clave = PALABRA + normal
                nueva = Candidata(clave, "", nombre_de_pila=normal in de_empresa)
                c = por_clave.setdefault(clave, nueva)
                formas.setdefault(clave, {}).setdefault(original.strip(",;:()"), 0)
                formas[clave][original.strip(",;:()")] += 1
                if (clave, origen) not in vistas:
                    vistas.add((clave, origen))
                    if origen == "nombre":
                        c.en_nombre += 1
                    else:
                        c.en_organizacion += 1
                        c.organizaciones[organizacion] = c.organizaciones.get(organizacion, 0) + 1
                if clave not in vistas:
                    vistas.add(clave)
                    c.contactos += 1
        clave_org = clave_empresa(organizacion)
        if clave_org:
            clave = ORGANIZACION + " ".join(clave_org)
            c = por_clave.setdefault(clave, Candidata(clave, ""))
            formas.setdefault(clave, {}).setdefault(organizacion, 0)
            formas[clave][organizacion] += 1
            c.contactos += 1
            c.en_organizacion += 1
    for clave, c in por_clave.items():
        c.texto = _forma_habitual(formas[clave])
    return sorted(por_clave.values(), key=lambda c: (-c.contactos, c.es_organizacion, c.clave))


@dataclass
class Asignacion:
    empresas: list  # las empresas elegidas que salen en el contacto (más de una: por elegir)
    nombre: str  # el nombre del contacto sin las palabras de empresa
    quitado: str = ""  # lo que se ha quitado del nombre
    duda: str = ""  # palabra del principio que es empresa elegida y también nombre de pila
    empresa_duda: object = None  # la empresa de esa palabra


def asignar(nombre: str, organizacion: str, elegidas: dict, es_nombre=False) -> Asignacion:
    """Empresas de un contacto según las candidatas elegidas ({clave: empresa}), sin repetir y
    en el orden en que salen. Más de una = el usuario elige.

    El nombre queda sin las palabras elegidas como empresa (de cualquiera de ellas: no son de
    la persona) y, si había alguna, sin las genéricas o la forma jurídica que las acompañan
    («Pinturas Obrasur SL Raúl» → «Raúl»). Si no quedara nombre, se deja entero: el contacto
    nunca se queda sin nombre.

    Si la primera palabra es una empresa elegida y también un nombre de pila habitual
    («Bernat Romero», con la empresa «Bernat Ejemplo»), queda en `duda` para que elija el
    usuario; con `es_nombre`, esa palabra es su nombre y no cuenta como empresa."""
    originales, normales = palabras(nombre)
    duda, empresa_duda = "", None
    if (len(normales) > 1 and PALABRA + normales[0] in elegidas
            and normales[0] in nombres_comunes.NOMBRES):  # fmt: skip
        duda, empresa_duda = originales[0], elegidas[PALABRA + normales[0]]
    saltar = {0} if duda and es_nombre else set()
    claves = [PALABRA + p for i, p in enumerate(normales) if i not in saltar]
    claves += [PALABRA + p for p in palabras(organizacion)[1]]
    clave_org = clave_empresa(organizacion)
    if clave_org:
        claves.append(ORGANIZACION + " ".join(clave_org))
    empresas = list(dict.fromkeys(elegidas[c] for c in claves if c in elegidas))
    quitar = {i for i, p in enumerate(normales) if PALABRA + p in elegidas and i not in saltar}
    if quitar:
        sobrantes = nombres_comunes.GENERICAS | FORMAS_JURIDICAS
        quitar |= {i for i, p in enumerate(normales) if p in sobrantes}
    resto = [o for i, o in enumerate(originales) if i not in quitar]
    if quitar and resto:
        nombre_final = " ".join(resto)
        quitado = " ".join(o for i, o in enumerate(originales) if i in quitar)
    else:
        nombre_final, quitado = " ".join(originales), ""
    return Asignacion(empresas, nombre_final, quitado, duda, empresa_duda)
