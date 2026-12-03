"""Lectura del Excel del cliente con las partidas de su presupuesto, sin Django.

Suele ser la exportación de un programa de presupuestos o una hoja hecha a mano: una fila de
cabecera y, debajo, capítulos, partidas (código, unidad, resumen, a veces texto largo,
medición, precio e importe del proyectista) y, a veces, las líneas de medición de cada
partida (comentario, uds, largo, ancho, alto, parcial).

- `abrir(origen)`: los nombres de las hojas (`ExcelAntiguo` si es un .xls, `ExcelIlegible` si
  no se puede abrir). `origen` es la ruta del fichero o su contenido (bytes).
- `leer_hoja(origen, nombre)`: los valores de una hoja (el valor calculado de las fórmulas) y
  las fórmulas que no lo tienen guardado (el fichero no se guardó desde una hoja de cálculo
  que calcule). No se calcula nada ni se ejecutan macros.
- `detectar_cabecera`, `proponer_columnas`, `puntuar`: la fila de cabecera, qué columna es cada
  campo (por el nombre de la cabecera) y qué hoja tiene más partidas.
- `cabeceras` y `casar_mapeo`: el mapeo de un cliente guardado por el texto de la cabecera (y
  la letra solo si la cabecera está vacía) y aplicado a un Excel nuevo aunque cambien de sitio
  las columnas.
- `interpretar(hoja, fila_cabecera, columnas)`: los mismos elementos que el lector del PDF
  (`importadores.pdf_cliente.Lectura`), así que la revisión y la importación son las mismas.

Reglas de las filas (debajo de la cabecera):
- con código y sin unidad, medición ni precio → capítulo (su importe, si lo trae, es el total
  con el que se comprueba la suma de sus partidas);
- con código o con unidad → partida;
- sin código, con alguna cifra de detalle (uds, largo, ancho, alto, parcial) → línea de
  medición de la partida de encima (sin parcial, el producto de lo que haya);
- sin código y solo con texto en mayúsculas → capítulo sin código;
- sin código y solo con texto → sigue el texto largo de la partida de encima;
- sin código, con texto y medición, y sin columnas de detalle → línea de medición con ese
  parcial;
- «Total…» o «Suma y sigue» sin código → total del capítulo abierto, no es una partida.
Una partida sin medición pero con líneas de medición toma su suma (con aviso). Si la hoja no
trae ningún código, se proponen siguiendo los capítulos (01, 01.01…) y se pueden cambiar en
la revisión; si solo faltan en algunas filas, se avisa en cada una.
"""

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal

from core import unidades
from core.numeros import leer_numero
from core.textos import contar

from .pdf_cliente import Elemento, Lectura, es, unir_lineas

MAX_FILAS = 50_000
MAX_COLUMNAS = 60
FILAS_CABECERA = 40  # la cabecera se busca en las primeras filas
MIN_ETIQUETAS = 3  # una fila es la cabecera si reconoce al menos tantas columnas
FILAS_COLUMNAS = 400  # filas que se miran para saber qué columnas tienen algo
FILAS_RESUMEN = 2000  # filas que se cuentan para proponer la hoja
MAX_RESUMEN = 255
RESUMEN_CORTO = 120  # con una sola columna de texto más larga, el resumen es su primera frase
_FIN_DE_FRASE = re.compile(r"(?<=\w\w\w)\.(?=\s|$)")  # no «Ud.» ni «p.p.»

CAMPOS = [
    ("codigo", "Código"),
    ("unidad", "Unidad"),
    ("resumen", "Resumen"),
    ("texto", "Texto largo"),
    ("medicion", "Medición"),
    ("precio", "Precio"),
    ("importe", "Importe"),
    ("comentario", "Comentario de la medición"),
    ("uds", "Uds"),
    ("largo", "Largo"),
    ("ancho", "Ancho"),
    ("alto", "Alto"),
    ("parcial", "Parcial"),
]
ETIQUETAS = dict(CAMPOS)
DE_PARTIDA = ("codigo", "unidad", "resumen", "texto", "medicion", "precio", "importe")
DE_DETALLE = ("comentario", "uds", "largo", "ancho", "alto", "parcial")
CIFRAS_DETALLE = ("uds", "largo", "ancho", "alto", "parcial")
IMPORTES = ("precio", "importe")  # solo los ve quien ve importes

# Nombres de cabecera (sin tildes, en minúsculas, sin signos) de cada campo
SINONIMOS = {
    "codigo": ["codigo", "cod", "codigo partida", "codigo de partida", "referencia", "ref",
               "clave", "n", "no", "num", "numero", "item"],
    "unidad": ["ud", "u", "un", "und", "unid", "unidad", "unidad de medida", "ud medida",
               "ud med"],
    "resumen": ["resumen", "titulo", "descripcion corta", "nombre", "denominacion",
                "texto corto", "resumen partida"],
    "texto": ["texto", "texto largo", "descripcion larga", "descripcion completa",
              "texto completo", "descripcion detallada", "texto descriptivo"],
    "medicion": ["medicion", "mediciones", "cantidad", "cant", "medicion total",
                 "total medicion", "cantidad total", "med"],
    "precio": ["precio", "precio unitario", "p unitario", "pu", "p u", "precio ud",
               "precio unidad", "precio unit", "importe unitario", "coste unitario"],
    "importe": ["importe", "importe total", "total", "precio total", "total importe",
                "presupuesto"],
    "comentario": ["comentario", "comentarios", "observaciones", "descripcion medicion",
                   "linea de medicion", "ubicacion"],
    "uds": ["uds", "n uds", "no uds", "num uds", "unidades", "n unidades", "n de uds"],
    "largo": ["largo", "longitud", "long", "l"],
    "ancho": ["ancho", "anchura", "a"],
    "alto": ["alto", "altura", "alt", "h"],
    "parcial": ["parcial", "parciales", "subtotal", "cantidad parcial"],
}  # fmt: skip
# «Descripción» es el resumen si no hay columna de resumen y, si la hay, el texto largo
DESCRIPCION = ["descripcion", "concepto", "descripcion partida", "descripcion de la partida",
               "designacion"]  # fmt: skip
_EXACTO = {s: c for c, lista in SINONIMOS.items() for s in lista}
_EXACTO.update({s: "descripcion" for s in DESCRIPCION})
_TOTAL = re.compile(r"^(total|suma y sigue|suma)\b")
_CODIGO = re.compile(r"^[A-Za-z]{0,4}\d[\w]*([.\-/][\w]+)*\.?$")


class ExcelIlegible(Exception):
    """El fichero no es un Excel que se pueda abrir."""


class ExcelAntiguo(ExcelIlegible):
    """Un .xls (formato anterior a 2007): hay que guardarlo como .xlsx."""


# ── Abrir el fichero ───────────────────────────────────────────────────────────


def tipo_de_fichero(inicio: bytes) -> str | None:
    """«xlsx» (también .xlsm: un zip), «xls» (el formato antiguo) o None."""
    if inicio[:4] == b"PK\x03\x04":
        return "xlsx"
    if inicio[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "xls"
    return None


def _bytes(origen) -> bytes:
    if isinstance(origen, bytes):
        return origen
    with open(origen, "rb") as fichero:
        return fichero.read()


def _libro(contenido: bytes, *, data_only=True):
    import openpyxl

    tipo = tipo_de_fichero(contenido[:8])
    if tipo == "xls":
        raise ExcelAntiguo("Es un Excel antiguo (.xls): ábrelo en tu hoja de cálculo, guárdalo "
                           "como .xlsx y súbelo otra vez.")  # fmt: skip
    if tipo != "xlsx":
        raise ExcelIlegible("El fichero no es un Excel (.xlsx o .xlsm).")
    try:
        return openpyxl.load_workbook(io.BytesIO(contenido), read_only=True,
                                      data_only=data_only, keep_links=False)  # fmt: skip
    except (zipfile.BadZipFile, KeyError, OSError, ValueError, TypeError) as error:
        raise ExcelIlegible("No se puede abrir el Excel: puede estar dañado o protegido con "
                            "contraseña.") from error  # fmt: skip
    except Exception as error:  # openpyxl lanza de todo con un fichero raro
        raise ExcelIlegible("No se puede abrir el Excel.") from error


def abrir(origen) -> list[str]:
    """Los nombres de las hojas de cálculo del libro (sin las de gráficos)."""
    libro = _libro(_bytes(origen))
    try:
        return [h.title for h in libro.worksheets]
    finally:
        libro.close()


@dataclass
class Hoja:
    nombre: str
    filas: list  # [[valor de cada columna]] desde la fila 1
    sin_valor: set = field(default_factory=set)  # (fila, columna) desde 0: fórmula sin valor
    cortada: bool = False  # tiene más de MAX_FILAS filas


def _valores(libro, nombre, max_filas):
    hoja = libro[nombre]
    hoja.reset_dimensions()  # algunos programas guardan mal las dimensiones de la hoja
    filas = []
    for fila in hoja.iter_rows(values_only=True, max_col=MAX_COLUMNAS):
        if len(filas) >= max_filas:
            return filas, True
        filas.append(list(fila))
    return filas, False


def leer_hoja(origen, nombre: str, *, max_filas: int = MAX_FILAS, formulas=True) -> Hoja:
    """Sin `formulas`, no se buscan las fórmulas sin valor (más rápido: para puntuar)."""
    contenido = _bytes(origen)
    libro = _libro(contenido)
    try:
        if nombre not in libro.sheetnames:
            raise ExcelIlegible(f"El Excel no tiene la hoja «{nombre}».")
        filas, cortada = _valores(libro, nombre, max_filas)
    finally:
        libro.close()
    while filas and all(_vacio(v) for v in filas[-1]):
        filas.pop()
    sin_valor = set()
    if formulas and any(v is None for fila in filas for v in fila):
        formulas = _libro(contenido, data_only=False)
        try:
            con_formula, _ = _valores(formulas, nombre, len(filas))
        finally:
            formulas.close()
        for i, fila in enumerate(con_formula):
            for j, valor in enumerate(fila):
                if (isinstance(valor, str) and valor.startswith("=") and i < len(filas)
                        and j < len(filas[i]) and filas[i][j] is None):  # fmt: skip
                    sin_valor.add((i, j))
    return Hoja(nombre, filas, sin_valor, cortada)


# ── Valores de las celdas ──────────────────────────────────────────────────────


def _vacio(valor) -> bool:
    return valor is None or (isinstance(valor, str) and not valor.strip())


def _decimal_de_float(valor: float) -> Decimal:
    numero = Decimal(repr(round(valor, 6)))
    return numero.quantize(Decimal(1)) if numero == numero.to_integral() else numero.normalize()


def texto(valor, *, lineas=False) -> str:
    """El texto de una celda: los números sin «.0», las fechas en dd/mm/aaaa."""
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    if isinstance(valor, float):
        return str(_decimal_de_float(valor))
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, time):
        return valor.strftime("%H:%M")
    valor = str(valor)
    if lineas:
        return "\n".join(" ".join(x.split()) for x in valor.strip().splitlines()).strip()
    return " ".join(valor.split())


def numero(valor) -> Decimal | None:
    """El número de una celda; ValueError (en español) si no lo es. Los números escritos como
    texto se leen como en España (`core.numeros.leer_numero`): «1.234,56», «1234.56»."""
    if _vacio(valor):
        return None
    if isinstance(valor, bool) or isinstance(valor, (datetime, date, time)):
        raise ValueError(f"«{texto(valor)}» no es un número.")
    if isinstance(valor, int):
        return Decimal(valor)
    if isinstance(valor, float):
        return _decimal_de_float(valor)
    return leer_numero(str(valor))


# ── Cabecera y columnas ────────────────────────────────────────────────────────


def normalizar_cabecera(valor) -> str:
    """«Código», «CÓD.», «Nº Uds.» → «codigo», «cod», «n uds»: sin tildes, en minúsculas y
    sin signos."""
    cadena = texto(valor).replace("º", "").replace("°", "").replace("€", " ")
    cadena = unicodedata.normalize("NFKD", cadena)
    cadena = "".join(c for c in cadena if not unicodedata.combining(c)).casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", cadena).split())


def campo_de(cabecera: str) -> str | None:
    """El campo que propone un texto de cabecera ya normalizado (o «descripcion»)."""
    if not cabecera:
        return None
    if cabecera in _EXACTO:
        return _EXACTO[cabecera]
    for sinonimo, campo in sorted(_EXACTO.items(), key=lambda x: -len(x[0])):
        if len(sinonimo) >= 4 and cabecera.startswith(sinonimo + " "):
            return campo  # «precio unitario eur», «medicion total m2»
    return None


def proponer_columnas(fila: list) -> dict:
    """{campo: índice de columna} propuesto por los textos de la fila de cabecera."""
    columnas, descripciones = {}, []
    for j, valor in enumerate(fila):
        campo = campo_de(normalizar_cabecera(valor))
        if campo == "descripcion":
            descripciones.append(j)
        elif campo and campo not in columnas:
            columnas[campo] = j
    for j in descripciones:
        for campo in ("resumen", "texto"):
            if campo not in columnas:
                columnas[campo] = j
                break
    return columnas


def detectar_cabecera(filas: list) -> int | None:
    """Índice (desde 0) de la fila de cabecera: la primera de las que más columnas reconocen,
    con al menos MIN_ETIQUETAS."""
    mejor, indice = MIN_ETIQUETAS - 1, None
    for i, fila in enumerate(filas[:FILAS_CABECERA]):
        reconocidas = len(proponer_columnas(fila))
        if reconocidas > mejor:
            mejor, indice = reconocidas, i
    return indice


def letra(indice: int) -> str:
    """0 → «A», 27 → «AB»."""
    salida = ""
    indice += 1
    while indice:
        indice, resto = divmod(indice - 1, 26)
        salida = chr(65 + resto) + salida
    return salida


def resumen_hojas(origen) -> list[dict]:
    """[{"nombre", "partidas", "mas"}] de cada hoja: sus filas con código (o unidad) y
    medición entre las primeras FILAS_RESUMEN («mas»: la hoja sigue), para proponer la que
    tiene las partidas."""
    contenido = _bytes(origen)
    salida = []
    for nombre in abrir(contenido):
        hoja = leer_hoja(contenido, nombre, max_filas=FILAS_RESUMEN, formulas=False)
        salida.append({"nombre": nombre, "partidas": puntuar(hoja), "mas": hoja.cortada})
    return salida


def puntuar(hoja: Hoja) -> int:
    """Filas con código (o unidad) y medición, para proponer la hoja con las partidas."""
    filas = hoja.filas
    cabecera = detectar_cabecera(filas)
    if cabecera is None:
        return 0
    columnas = proponer_columnas(filas[cabecera])
    if "medicion" not in columnas or not ({"codigo", "unidad"} & set(columnas)):
        return 0
    cuenta = 0
    for fila in filas[cabecera + 1 :]:
        clave = texto(_celda(fila, columnas.get("codigo"))) or texto(
            _celda(fila, columnas.get("unidad"))
        )
        try:
            medicion = numero(_celda(fila, columnas.get("medicion")))
        except ValueError:
            medicion = None
        cuenta += bool(clave) and medicion is not None
    return cuenta


def cabeceras(hoja: Hoja, fila_cabecera: int, columnas: dict) -> dict:
    """El mapeo para guardarlo por cliente: {campo: {"cabecera": normalizada (para comparar),
    "texto": como está en el Excel (para enseñarla), "letra"}}. `fila_cabecera` desde 0."""
    fila = hoja.filas[fila_cabecera] if fila_cabecera < len(hoja.filas) else []
    return {campo: {"cabecera": normalizar_cabecera(_celda(fila, j)),
                    "texto": texto(_celda(fila, j))[:80], "letra": letra(j)}
            for campo, j in columnas.items()}  # fmt: skip


def cabecera_para_ver(datos: dict) -> str:
    """El texto de la cabecera guardada tal como estaba en el Excel (o la letra)."""
    return datos.get("texto") or datos.get("cabecera") or f"columna {datos.get('letra', '')}"


def _indice_de_letra(letras: str) -> int:
    indice = 0
    for c in letras:
        indice = indice * 26 + ord(c) - 64
    return indice - 1


def casar_mapeo(hoja: Hoja, guardado: dict, fila_guardada: int):
    """Busca en la hoja las cabeceras de un mapeo guardado. Devuelve (fila de cabecera desde 0,
    {campo: columna} de lo encontrado, [campos que faltan]). Mira primero la fila guardada y,
    si no, las primeras filas de la hoja."""
    candidatas = [fila_guardada] + [i for i in range(min(len(hoja.filas), FILAS_CABECERA))
                                    if i != fila_guardada]  # fmt: skip
    mejor = None
    for i in candidatas:
        if i < 0 or i >= len(hoja.filas):
            continue
        en_fila = {}
        for j, valor in enumerate(hoja.filas[i]):
            en_fila.setdefault(normalizar_cabecera(valor), j)
        columnas, faltan = {}, []
        for campo, datos in guardado.items():
            if datos.get("cabecera"):
                j = en_fila.get(datos["cabecera"])
            else:
                j = _indice_de_letra(datos.get("letra") or "A")
            if j is None:
                faltan.append(campo)
            else:
                columnas[campo] = j
        if mejor is None or len(faltan) < len(mejor[2]):
            mejor = (i, columnas, faltan)
        if not faltan:
            break
    return mejor or (fila_guardada, {}, list(guardado))


# ── Interpretar las filas ──────────────────────────────────────────────────────


def _celda(fila, j):
    return fila[j] if j is not None and j < len(fila) else None


def _sin_tildes(cadena: str) -> str:
    cadena = unicodedata.normalize("NFKD", cadena)
    return "".join(c for c in cadena if not unicodedata.combining(c)).casefold()


def _d(valor) -> str:
    return "" if valor is None else str(valor)


def _producto(cifras):
    presentes = [c for c in cifras if c is not None]
    if not presentes:
        return None
    total = Decimal(1)
    for c in presentes:
        total *= c
    return total


SIN_CODIGOS = (
    "La hoja no trae códigos: se numeran al importar (capítulos 01, 02…; partidas 01.01, "
    "01.02… dentro de su capítulo). Puedes cambiarlos en la revisión."
)


def _codigos(lectura: Lectura):
    """Si la hoja no trae ningún código, los propone siguiendo los capítulos (un solo aviso
    arriba); si solo faltan en algunas filas, avisa en cada una."""
    elementos = lectura.elementos
    if not elementos:
        return
    if any(e.codigo for e in elementos):
        for e in elementos:
            if not e.codigo:
                e.avisos_lectura.append("Capítulo sin código." if e.tipo == "capitulo"
                                        else "Partida sin código.")  # fmt: skip
        return
    lectura.avisos.append(SIN_CODIGOS)
    tramos = []  # [(capítulo o None, [partidas])]
    for e in elementos:
        if e.tipo == "capitulo" or not tramos:
            tramos.append((e if e.tipo == "capitulo" else None, []))
        if e.tipo == "partida":
            tramos[-1][1].append(e)
    con_capitulo = [t for t in tramos if t[0] is not None]
    ancho = max(2, len(str(len(con_capitulo))))
    numero = 0
    for capitulo, partidas in tramos:
        prefijo = ""
        if capitulo is not None:
            numero += 1
            capitulo.codigo = f"{numero:0{ancho}d}"
            prefijo = capitulo.codigo + "."
        cifras = max(2, len(str(len(partidas))))
        for k, partida in enumerate(partidas, start=1):
            partida.codigo = f"{prefijo}{k:0{cifras}d}"


def _es_titulo(cadena: str) -> bool:
    """Un texto en mayúsculas en una fila sin código ni cifras: el título de un capítulo."""
    letras = [c for c in cadena if c.isalpha()]
    return len(letras) >= 3 and all(c.isupper() for c in letras)


def _cortar(cadena: str, maximo: int) -> str:
    return cadena[: maximo - 1].rsplit(" ", 1)[0] + "…"


def primera_frase(cadena: str) -> str:
    """Hasta el primer punto de fin de frase (no el de «Ud.» o «p.p.»), con RESUMEN_CORTO
    caracteres como mucho (si no, cortada por una palabra)."""
    final = _FIN_DE_FRASE.search(cadena)
    if final and final.end() <= RESUMEN_CORTO:
        return cadena[: final.end()]
    return _cortar(cadena, RESUMEN_CORTO)


def _partir_resumen(resumen: str, largo: str):
    """(resumen, texto largo) de la partida. Con las dos columnas, cada una a lo suyo. Con una
    sola columna de texto de más de RESUMEN_CORTO caracteres, el resumen propuesto es su
    primera frase y el texto largo, el texto entero (se corrigen en la revisión)."""
    if resumen and largo:
        return (resumen if len(resumen) <= MAX_RESUMEN else _cortar(resumen, MAX_RESUMEN)), largo
    entero = resumen or largo
    if len(entero) <= RESUMEN_CORTO:
        return entero.split("\n")[0], largo
    return primera_frase(" ".join(entero.split())), entero


def interpretar(hoja: Hoja, fila_cabecera: int, columnas: dict, *,
                limite: int | None = None) -> Lectura:  # fmt: skip
    """Capítulos, partidas y líneas de medición de las filas que hay debajo de la cabecera
    (`fila_cabecera` desde 0). Con `limite`, solo esas filas (la vista previa)."""
    lectura = Lectura()
    filas = hoja.filas[fila_cabecera + 1 :]
    if limite is not None:
        filas = filas[:limite]
    partida = capitulo = None
    sueltas = 0
    sin_valor = {}  # campo → filas con una fórmula sin valor guardado en su columna
    for desplazamiento, fila in enumerate(filas):
        i = fila_cabecera + 1 + desplazamiento
        n = i + 1  # la fila como la numera la hoja de cálculo
        avisos = []

        def celda(campo, i=i, fila=fila, avisos=avisos, n=n):
            j = columnas.get(campo)
            if j is not None and (i, j) in hoja.sin_valor:
                sin_valor.setdefault(campo, []).append(n)
                avisos.append(f"Fórmula sin valor en {ETIQUETAS[campo].lower()}.")
            return _celda(fila, j)

        def cifra(campo, avisos=avisos):
            try:
                return numero(celda(campo))
            except ValueError as error:
                avisos.append(f"{ETIQUETAS[campo]}: {error}")
                return None

        codigo = texto(celda("codigo"))
        ud = texto(celda("unidad"))
        resumen = texto(celda("resumen"))
        largo = texto(celda("texto"), lineas=True)
        comentario = texto(celda("comentario"))
        medicion, precio, importe = cifra("medicion"), cifra("precio"), cifra("importe")
        detalle = {c: cifra(c) for c in CIFRAS_DETALLE}
        con_detalle = any(v is not None for v in detalle.values())
        letrero = resumen or largo or comentario
        if not (codigo or ud or letrero or medicion is not None or precio is not None
                or importe is not None or con_detalle or avisos):  # fmt: skip
            continue  # fila vacía
        if not codigo and _TOTAL.match(_sin_tildes(letrero)):
            if capitulo is not None and importe is not None:
                lectura.totales_capitulo.setdefault(capitulo.codigo, str(importe))
            continue
        if codigo or ud:
            if codigo and not ud and medicion is None and precio is None and not con_detalle:
                capitulo = Elemento("capitulo", codigo=codigo, resumen=(letrero or largo)[:255],
                                    fila=n, avisos_lectura=avisos)  # fmt: skip
                if importe is not None:
                    lectura.totales_capitulo[codigo] = str(importe)
                lectura.elementos.append(capitulo)
                partida = None
                continue
            resumen, largo = _partir_resumen(resumen, largo)
            partida = Elemento("partida", codigo=codigo, resumen=resumen,
                               unidad=unidades.unidad(ud), texto=largo, medicion=_d(medicion),
                               precio=_d(precio), importe=_d(importe), fila=n,
                               avisos_lectura=avisos)  # fmt: skip
            lectura.elementos.append(partida)
            continue
        if not largo and not con_detalle and medicion is None and _es_titulo(letrero):
            capitulo = Elemento("capitulo", resumen=letrero[:255], fila=n,
                                avisos_lectura=avisos)  # fmt: skip
            lectura.elementos.append(capitulo)
            partida = None
            continue
        if partida is None:
            if con_detalle or medicion is not None:
                sueltas += 1
            continue
        if con_detalle or medicion is not None:
            parcial = detalle["parcial"]
            if not con_detalle:
                parcial = medicion
            elif parcial is None:
                parcial = _producto([detalle[c] for c in ("uds", "largo", "ancho", "alto")])
            partida.detalle.append({
                "comentario": comentario or resumen or largo.replace("\n", " "),
                **{c: _d(detalle[c]) for c in ("uds", "largo", "ancho", "alto")},
                "parcial": _d(parcial),
            })  # fmt: skip
            partida.avisos_lectura.extend(avisos)
            continue
        partida.texto = unir_lineas([x for x in (partida.texto, largo or resumen or comentario)
                                     if x])  # fmt: skip
        partida.avisos_lectura.extend(avisos)
    for e in lectura.elementos:
        if e.tipo == "partida" and not e.medicion and e.detalle:
            parciales = [Decimal(d["parcial"]) for d in e.detalle if d["parcial"]]
            if parciales:
                e.medicion = str(sum(parciales))
                e.medicion_de_detalle = True
    _codigos(lectura)
    lectura.con_precios = any(e.precio or e.importe for e in lectura.elementos
                              if e.tipo == "partida")  # fmt: skip
    lectura.con_mediciones = any(e.detalle for e in lectura.elementos)
    lectura.origen_totales = "fila"
    if sueltas:
        lectura.avisos.append(f"{contar(sueltas, 'fila', 'filas')} con cifras antes de la "
                              "primera partida: no se leen.")  # fmt: skip
    for campo, filas_sin in sin_valor.items():
        lectura.avisos.append(_aviso_sin_valor(campo, letra(columnas[campo]), filas_sin))
    if hoja.cortada:
        lectura.avisos.append(f"La hoja tiene más de {MAX_FILAS:,} filas: solo se han leído "
                              "las primeras.".replace(",", "."))  # fmt: skip
    return lectura


def _aviso_sin_valor(campo, columna, filas) -> str:
    celdas = (f"{columna}{filas[0]}" if len(filas) == 1
              else f"{columna}{filas[0]}–{columna}{filas[-1]}")  # fmt: skip
    nombre = ETIQUETAS[campo]
    if len(filas) == 1:
        cuantas = f"1 celda de la columna {nombre} ({celdas}) es una fórmula"
    else:
        cuantas = f"{len(filas)} celdas de la columna {nombre} ({celdas}) son fórmulas"
    return (f"{cuantas} sin valor guardado: abre el Excel en tu hoja de cálculo, guárdalo y "
            "súbelo otra vez (si no, esas cifras quedan vacías).")  # fmt: skip


def _para_ver(valor) -> str:
    """Una celda como se ve en la hoja: los números en formato de España."""
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return es(numero(valor))
    return texto(valor)


def muestra(hoja: Hoja, fila_cabecera: int | None, antes=3, despues=6) -> list[dict]:
    """Las filas de alrededor de la cabecera, como se ven en la hoja (para elegir la fila de
    cabecera y las columnas): [{"numero", "celdas": [texto], "cabecera": bool}]."""
    centro = fila_cabecera or 0
    desde = max(0, centro - antes)
    filas = hoja.filas[desde : centro + despues + 1]
    ancho = max((len(f) for f in filas), default=0)
    while ancho and all(_vacio(_celda(f, ancho - 1)) for f in filas):
        ancho -= 1
    return [{"numero": desde + k + 1, "cabecera": desde + k == fila_cabecera,
             "celdas": [_para_ver(_celda(f, j))[:60] for j in range(ancho)]}
            for k, f in enumerate(filas)]  # fmt: skip


def columnas_de(hoja: Hoja, fila_cabecera: int | None) -> list[tuple[int, str]]:
    """[(índice, «B · Resumen»)] de las columnas con algo escrito, para los desplegables."""
    fila = hoja.filas[fila_cabecera] if fila_cabecera is not None and hoja.filas else []
    ancho = max((len(f) for f in hoja.filas[:FILAS_COLUMNAS]), default=0)
    salida = []
    for j in range(ancho):
        if all(_vacio(_celda(f, j)) for f in hoja.filas[:FILAS_COLUMNAS]):
            continue
        cabecera = texto(_celda(fila, j))[:40]
        salida.append((j, f"{letra(j)} · {cabecera}" if cabecera else letra(j)))
    return salida
