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

from importadores import nombres_comunes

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
# Es habitual guardar el contacto como «Nombre Apellido Empresa», «Empresa Nombre» o con el
# cargo pegado («Empresa montador»), con la organización vacía. Se buscan las empresas en todo
# el fichero: palabras o parejas de palabras que se repiten en varios contactos, en cualquier
# posición, que no son nombres de pila, apellidos ni cargos (importadores/nombres_comunes.py).
# Las variantes de la misma empresa se unen; cada empresa se busca después en todos los
# contactos y gana la coincidencia más larga.

FORMAS_JURIDICAS = {"sl", "sa", "slu", "sll", "slp", "sau", "scoop", "coop", "cb", "sc", "scl",
                    "sal", "srl"}  # fmt: skip
PARECIDO_VARIANTES = 0.85
LARGO_CANDIDATAS = 2  # palabras o parejas de palabras


def _palabra(texto: str) -> str:
    return normalizar(texto).replace(".", "").strip(",;:()-")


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


def _valida(clave) -> bool:
    if not clave or clave[0] in nombres_comunes.UNIONES or clave[-1] in nombres_comunes.UNIONES:
        return False
    if len(clave) == 1 and len(clave[0]) < 3:
        return False
    if solo_nombres(clave) or " ".join(clave) in nombres_comunes.CARGOS:
        return False
    return not any(p in nombres_comunes.CARGOS for p in clave)


def _gramas(nombre, largo=LARGO_CANDIDATAS):
    """[(clave, texto)] de las palabras y parejas de palabras de un nombre que podrían ser una
    empresa (no son nombres, apellidos, cargos ni uniones sueltas)."""
    originales, normales = palabras(nombre)
    salida = []
    for n in range(1, largo + 1):
        for i in range(len(normales) - n + 1):
            clave = tuple(normales[i : i + n])
            if _valida(clave):
                salida.append((clave, " ".join(originales[i : i + n])))
    return salida


def _genericas(clave) -> bool:
    return all(p in nombres_comunes.GENERICAS or p in nombres_comunes.UNIONES for p in clave)


def _limpia(clave) -> bool:
    """Sin nombres de pila ni apellidos: «Obrasur» sí; «Puig Obrasur», no (es apellido y
    empresa juntos)."""
    comunes = nombres_comunes.NOMBRES | nombres_comunes.APELLIDOS
    return not any(p in comunes for p in clave)


def unir_variantes(pesos: dict, fijas=frozenset()) -> dict:
    """{clave: clave raíz} juntando las variantes de la misma empresa:
    - el mismo nombre sin espacios («Obra Sur» = «Obrasur»);
    - muy parecido (≥ 0,85: «Ferralla Arcos» / «Ferrallas Arcos»);
    - una contenida en otra, si la corta no es solo palabras genéricas («Albor» y «Albor
      Levante»): las palabras de más son de lugar o sobran.
    Devuelve el grupo de cada clave (una clave cualquiera del grupo, la misma para todas); la
    canónica la elige `detectar_empresas`."""
    import difflib

    claves = list(pesos)
    padre = {k: k for k in claves}

    def raiz(k):
        while padre[k] != k:
            padre[k] = padre[padre[k]]
            k = padre[k]
        return k

    juntas = {k: "".join(k) for k in claves}
    # Solo se comparan las que comparten una palabra o el principio (si no, con miles de
    # contactos serían millones de parejas)
    bloques = {}
    for k in claves:
        for clave_bloque in {*k, juntas[k][:4]}:
            bloques.setdefault(clave_bloque, []).append(k)
    for grupo in bloques.values():
        for i, a in enumerate(grupo):
            for b in grupo[i + 1 :]:
                if raiz(a) == raiz(b):
                    continue
                ja, jb = juntas[a], juntas[b]
                union = ja == jb
                # El parecido no puede pasar de 2·corta/(suma): si no llega, ni se calcula
                cabe = 2 * min(len(ja), len(jb)) / (len(ja) + len(jb)) >= PARECIDO_VARIANTES
                if not union and cabe and min(len(ja), len(jb)) >= 5:
                    comparador = difflib.SequenceMatcher(None, ja, jb)
                    union = comparador.quick_ratio() >= PARECIDO_VARIANTES and (
                        comparador.ratio() >= PARECIDO_VARIANTES
                    )
                if not union:
                    corta, larga = (a, b) if len(a) <= len(b) else (b, a)
                    union = (len(corta) < len(larga) and _dentro(corta, larga)
                             and not _genericas(corta))  # fmt: skip
                if union:
                    padre[raiz(a)] = raiz(b)
    return {k: raiz(k) for k in claves}


@dataclass
class EmpresaDetectada:
    clave: tuple = ()  # la canónica del grupo (o la propia, si se ha separado)
    variante: tuple = ()  # la que se ha encontrado en esta fila
    quitado: str = ""  # lo que se quita del nombre
    nombre: str = ""  # el nombre que queda


def detectar_empresas(filas, fijas=None, separar=frozenset(), minimo=2):
    """Empresas de cada contacto en todo el fichero.

    `filas`: [(nombre ya sin cargos, organización o "")]. `fijas`: {clave: texto} de las
    empresas que ya existen. `separar`: grupos (clave canónica unida por espacios) cuyas
    variantes el usuario no quiere juntas.

    Devuelve ([EmpresaDetectada por fila], {clave: texto}). Una palabra o pareja de palabras es
    empresa si su grupo de variantes sale en `minimo` contactos o más, o si es de una empresa
    que ya existe o de una organización. En cada contacto gana la coincidencia más larga; la
    canónica de cada grupo es la variante que más contactos tienen como coincidencia (a
    igualdad, la más larga) o la que ya existe."""
    fijas = fijas or {}
    textos, filas_de = {}, {}
    organizaciones = set()
    for fila, (nombre, organizacion) in enumerate(filas):
        for clave, texto in _gramas(nombre):
            textos.setdefault(clave, texto)
            filas_de.setdefault(clave, set()).add(fila)
        clave = clave_empresa(organizacion)
        if clave:
            organizaciones.add(clave)
            textos.setdefault(clave, organizacion)
            filas_de.setdefault(clave, set()).add(fila)
    for clave, texto in fijas.items():
        textos[clave] = texto
        filas_de.setdefault(clave, set())
    grupo_de = unir_variantes({k: len(v) for k, v in filas_de.items()}, frozenset(fijas))
    miembros = {}
    for clave, grupo in grupo_de.items():
        miembros.setdefault(grupo, []).append(clave)
    validos = set()
    for lista in miembros.values():
        contactos = set().union(*(filas_de[k] for k in lista))
        if len(contactos) >= minimo or any(k in fijas or k in organizaciones for k in lista):
            validos.update(k for k in lista if _limpia(k) or k in fijas or k in organizaciones)
    # Coincidencia más larga en cada contacto
    indice = indice_de_claves(validos)
    halladas = []
    for nombre, organizacion in filas:
        _, normales = palabras(nombre)
        clave_org = clave_empresa(organizacion)
        if clave_org:
            encontrada = buscar_empresa(normales, [clave_org])
            halladas.append((clave_org, encontrada))
        else:
            # Primero una que deje nombre; si no hay, la empresa es todo el nombre
            encontrada = buscar_empresa(normales, indice, dejar=1) or buscar_empresa(
                normales, indice
            )
            halladas.append((encontrada[0] if encontrada else (), encontrada))
    # Canónica de cada grupo: la que ya existe o la más hallada
    cuenta = {}
    for clave, _ in halladas:
        if clave:
            cuenta[clave] = cuenta.get(clave, 0) + 1
    canonica = {}
    for grupo, lista in miembros.items():
        candidatas_grupo = [k for k in lista if k in validos] or lista
        canonica[grupo] = max(candidatas_grupo, key=lambda k: (
            k in fijas, cuenta.get(k, 0), len(k), len("".join(k))))  # fmt: skip

    resultado = []
    for (nombre, _), (clave, encontrada) in zip(filas, halladas, strict=True):
        detectada = EmpresaDetectada(nombre=nombre)
        if encontrada is not None:
            originales, _ = palabras(nombre)
            _, i, j = encontrada
            resto = originales[:i] + originales[j:]
            if resto:  # el contacto nunca se queda sin nombre
                detectada.quitado = " ".join(originales[i:j])
                detectada.nombre = " ".join(resto)
        if clave:
            final = canonica.get(grupo_de.get(clave, clave), clave)
            if " ".join(final) in separar:
                final = clave
            detectada.clave, detectada.variante = final, clave
        resultado.append(detectada)
    return resultado, textos


def indice_de_claves(claves) -> dict:
    """{primera palabra: [claves]}, para buscar muchas claves en muchos nombres deprisa."""
    indice = {}
    for clave in claves:
        if clave:
            indice.setdefault(clave[0], []).append(clave)
    return indice


def buscar_empresa(normales, claves, dejar=0):
    """(clave, inicio, fin) de la coincidencia más larga de `claves` (o de un índice de
    `indice_de_claves`) dentro de las palabras, en cualquier posición, que deje al menos
    `dejar` palabras de nombre; o None."""
    indice = claves if isinstance(claves, dict) else indice_de_claves(claves)
    mejor = None
    for i, palabra in enumerate(normales):
        for clave in indice.get(palabra, ()):
            n = len(clave)
            if len(normales) - n < dejar or tuple(normales[i : i + n]) != clave:
                continue
            peso = (n, len("".join(clave)))
            if mejor is None or peso > mejor[0]:
                mejor = (peso, clave, i, i + n)
    return None if mejor is None else mejor[1:]
