"""Lector del PDF del cliente: el libro del proyecto con texto digital, en el formato de los
programas de presupuestos (capítulos «01», partidas «01.01», la unidad delante del resumen,
cifras a la derecha con punto de miles y coma decimal y cabecera repetida en cada página).

Sin Django y sin leer el fichero: trabaja con lo que saca `importadores/pdf_fichero.py`.

- `detectar_secciones(primeras_lineas)`: las secciones del libro por el título de la primera
  línea de cada página. Un título solo cuenta si se repite en páginas seguidas (o si ocupa una
  sola página justo detrás de otra sección): así no engañan los títulos sueltos de un anejo.
- `leer(paginas)`: capítulos, subcapítulos y partidas de las páginas elegidas (cada una con la
  clase de su sección) a partir de las palabras con su posición. Si en la línea de la partida
  el resumen va en negrita y sigue texto normal, ese texto es el principio del texto largo.
  Las columnas salen de la fila de cabecera de cada página (CÓDIGO, RESUMEN, CANTIDAD…), no
  del texto plano.
- `revisar(elementos, …)`: los avisos de cada fila y el cuadre de los capítulos con el
  RESUMEN DE PRESUPUESTO; se vuelve a llamar cada vez que el usuario corrige algo.

Los números se guardan como texto («3435.24», el de `Decimal`) para poder pasarlos a JSON.
"""

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from core.unidades import normalizar_unidad

# ── Secciones ──────────────────────────────────────────────────────────────────

PRESUPUESTO, MEDICIONES, COMBINADA, RESUMEN, CUADRO = (
    "presupuesto", "mediciones", "combinada", "resumen", "cuadro")  # fmt: skip
CLASES = [
    (PRESUPUESTO, "Presupuesto"),
    (MEDICIONES, "Mediciones"),
    (COMBINADA, "Presupuesto y mediciones"),
    (RESUMEN, "Resumen de presupuesto"),
    (CUADRO, "Cuadro de precios o de descompuestos (no se lee)"),
]
SE_LEEN = (PRESUPUESTO, MEDICIONES, COMBINADA, RESUMEN)
CON_PARTIDAS = (PRESUPUESTO, MEDICIONES, COMBINADA)

TITULOS = {
    "MEDICIONES": MEDICIONES,
    "ESTADO DE MEDICIONES": MEDICIONES,
    "PRESUPUESTO": PRESUPUESTO,
    "PRESUPUESTOS PARCIALES": PRESUPUESTO,
    "PRESUPUESTO Y MEDICIONES": COMBINADA,
    "MEDICIONES Y PRESUPUESTO": COMBINADA,
    "CUADRO DE PRECIOS N1": CUADRO,
    "CUADRO DE PRECIOS N2": CUADRO,
    "CUADRO DE DESCOMPUESTOS": CUADRO,
    "RESUMEN DE PRESUPUESTO": RESUMEN,
}


def _sin_tildes(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c))


def normalizar_titulo(texto: str) -> str:
    """«Cuadro de precios nº 1» → «CUADRO DE PRECIOS N1»."""
    t = _sin_tildes(texto).upper()  # «º» queda como «O»
    t = re.sub(r"\bN\s*[O°]?\s*\.?\s*(\d)", r"N\1", t)
    return " ".join(t.split()).strip(" .:")


def titulo_de(linea: str):
    """(título normalizado, clase) si la línea es uno de los títulos de sección; si no, None."""
    titulo = normalizar_titulo(linea)
    clase = TITULOS.get(titulo)
    return (titulo, clase) if clase else None


@dataclass
class Seccion:
    titulo: str
    clase: str
    desde: int  # páginas, desde 1
    hasta: int

    @property
    def paginas(self):
        return self.hasta - self.desde + 1


def detectar_secciones(primeras_lineas: list[str]) -> list[Seccion]:
    """Secciones por la primera línea de cada página (la página 1 es primeras_lineas[0])."""
    tramos = []
    for numero, linea in enumerate(primeras_lineas, start=1):
        encontrado = titulo_de(linea)
        if not encontrado:
            continue
        titulo, clase = encontrado
        if tramos and tramos[-1].titulo == titulo and tramos[-1].hasta == numero - 1:
            tramos[-1].hasta = numero
        else:
            tramos.append(Seccion(titulo, clase, numero, numero))
    secciones = []
    for tramo in tramos:
        seguida = bool(secciones) and secciones[-1].hasta == tramo.desde - 1
        if tramo.paginas > 1 or seguida:
            secciones.append(tramo)
    return secciones


def propuesta(secciones: list[Seccion]) -> set[int]:
    """Índices de las secciones que se marcan al principio: el presupuesto (o la sección
    combinada), las mediciones y el resumen; si no hay presupuesto, las mediciones."""
    return {i for i, s in enumerate(secciones) if s.clase in SE_LEEN}


# ── Páginas y líneas ───────────────────────────────────────────────────────────


@dataclass
class Palabra:
    texto: str
    x0: float
    x1: float
    top: float
    relleno: bool = False  # llevaba puntos de relleno («DEMOLICIONES.......»)
    negrita: bool = False


@dataclass
class Pagina:
    numero: int
    clase: str
    alto: float
    palabras: list  # [{"text", "x0", "x1", "top", "negrita"}], como las da pdfplumber


_PUNTOS = re.compile(r"\.{3,}")
_PIE = re.compile(r"^(p[aá]g(ina)?\.?\s*)?\d+(\s*(de|/)\s*\d+)?$", re.IGNORECASE)
_NUMERO = re.compile(r"^-?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?$")
_CODIGO = re.compile(r"^[\w.\-/]*\d[\w.\-/]*$")
_VINETA = "•·-–*"
TOLERANCIA_LINEA = 2.5
TOLERANCIA_COLUMNA = 12  # pt entre el borde derecho de una cifra y el de su cabecera
HUECO_CIFRAS = 8  # pt mínimos entre el texto y la primera cifra de la línea
HUECO_UNIDAD = 5  # pt entre la unidad y el resumen («ud   Desmontaje…»)
BANDA_PIE = 0.08  # parte de abajo de la página donde van los pies


def numero(texto: str) -> Decimal | None:
    """Número en formato español del documento («3.435,24», «6,00», «2»); None si no lo es.
    El punto es siempre de miles (en un PDF de presupuesto no hay decimales con punto)."""
    texto = (texto or "").strip()
    if not _NUMERO.match(texto):
        return None
    return Decimal(texto.replace(".", "").replace(",", "."))


def _palabras(pagina: Pagina) -> list[Palabra]:
    salida = []
    for p in pagina.palabras:
        texto = p["text"]
        relleno = bool(_PUNTOS.search(texto))
        if relleno:
            texto = _PUNTOS.sub("", texto).strip()
            texto = texto.rstrip(".") if not numero(texto) else texto
        if texto:
            salida.append(Palabra(texto, float(p["x0"]), float(p["x1"]), float(p["top"]),
                                  relleno, bool(p.get("negrita"))))  # fmt: skip
    return salida


def _lineas(palabras: list[Palabra]) -> list[list[Palabra]]:
    lineas = []
    for palabra in sorted(palabras, key=lambda p: (p.top, p.x0)):
        if lineas and abs(lineas[-1][0].top - palabra.top) <= TOLERANCIA_LINEA:
            lineas[-1].append(palabra)
        else:
            lineas.append([palabra])
    return [sorted(linea, key=lambda p: p.x0) for linea in lineas]


def _texto(palabras) -> str:
    return " ".join(p.texto for p in palabras)


# ── Columnas ───────────────────────────────────────────────────────────────────

# Etiqueta de la cabecera → columna. Las cortas, exactas; las largas, por el principio
# («PRECIO/UD.», «CANTIDADUD.»).
ETIQUETAS_EXACTAS = {"UD": "unidad", "UDS": "uds", "N": "uds", "%": "pct"}
ETIQUETAS = [
    ("CODIGO", "codigo"), ("CAPITULO", "codigo"), ("RESUMEN", "resumen"),
    ("DESCRIPCION", "resumen"), ("CONCEPTO", "resumen"), ("UNIDADES", "uds"),
    ("LONGITUD", "largo"), ("LARGO", "largo"), ("ANCHURA", "ancho"), ("ANCHO", "ancho"),
    ("ALTURA", "alto"), ("ALTO", "alto"), ("PARCIAL", "parcial"), ("CANTIDAD", "cantidad"),
    ("MEDICION", "cantidad"), ("PRECIO", "precio"), ("IMPORTE", "importe"), ("TOTAL", "importe"),
]  # fmt: skip
NUMERICAS = ("uds", "largo", "ancho", "alto", "parcial", "cantidad", "precio", "importe", "pct")
DETALLE = ("uds", "largo", "ancho", "alto", "parcial")


def _etiqueta(texto: str) -> str | None:
    t = _sin_tildes(texto).upper().strip(".:")
    if t in ETIQUETAS_EXACTAS:
        return ETIQUETAS_EXACTAS[t]
    for etiqueta, columna in ETIQUETAS:
        if t.startswith(etiqueta):
            return columna
    return None


@dataclass
class Columnas:
    x0: dict  # columna → x0 de su cabecera
    x1: dict  # columna → x1 de su cabecera

    @property
    def resumen(self) -> float:
        return self.x0.get("resumen", 0)

    @property
    def derecha(self) -> float:
        return max((self.x1[c] for c in self.x1 if c in NUMERICAS), default=10_000)

    def de_cifra(self, palabra: Palabra) -> str | None:
        """La columna numérica de una cifra (alineada a la derecha con su cabecera)."""
        candidatas = [(abs(self.x1[c] - palabra.x1), c) for c in self.x1 if c in NUMERICAS]
        if not candidatas:
            return None
        distancia, columna = min(candidatas)
        return columna if distancia <= TOLERANCIA_COLUMNA else None


def _cabecera(linea: list[Palabra]) -> Columnas | None:
    """Columnas si la línea es la fila de cabecera (CÓDIGO o CAPÍTULO y alguna más)."""
    x0, x1 = {}, {}
    for palabra in linea:
        columna = _etiqueta(palabra.texto)
        if columna and columna not in x0:
            x0[columna], x1[columna] = palabra.x0, palabra.x1
    if "codigo" in x0 and len(x0) >= 3 and any(c in x0 for c in NUMERICAS):
        x0.setdefault("resumen", x1["codigo"] + 1)
        return Columnas(x0, x1)
    return None


# ── Líneas de contenido ────────────────────────────────────────────────────────


@dataclass
class Linea:
    pagina: int
    codigo: str = ""
    unidad: str = ""
    texto: str = ""
    resto: str = ""  # en la línea de una partida, lo que sigue al resumen en negrita
    cifras: dict = field(default_factory=dict)  # columna → Decimal


def _partir(linea: list[Palabra], columnas: Columnas, pagina: int) -> Linea:
    """Código, unidad, texto y cifras (por columnas) de una línea de contenido."""
    palabras = [p for p in linea if p.x0 <= columnas.derecha + 4]  # fuera de la tabla, nada
    resultado = Linea(pagina)
    if palabras and palabras[0].x1 < columnas.resumen - 1 and _CODIGO.match(palabras[0].texto):
        resultado.codigo = palabras.pop(0).texto
    # Cifras: el bloque final de números, separado del texto
    final = len(palabras)
    while final > 0:
        palabra = palabras[final - 1]
        if (palabra.relleno or numero(palabra.texto) is None
                or columnas.de_cifra(palabra) is None):  # fmt: skip
            break
        final -= 1
    if final < len(palabras) and final > 0:
        anterior, primera = palabras[final - 1], palabras[final]
        if primera.x0 - anterior.x1 < HUECO_CIFRAS and not anterior.relleno:
            final = len(palabras)  # un número dentro del texto («… de 4»)
    for palabra in palabras[final:]:
        resultado.cifras[columnas.de_cifra(palabra)] = numero(palabra.texto)
    texto = palabras[:final]
    # Unidad: en su columna, o la primera palabra tras el código separada del resumen
    if "unidad" in columnas.x0 and texto and texto[0].x1 < columnas.resumen - 1:
        resultado.unidad = texto.pop(0).texto
    elif resultado.codigo and texto:
        candidata = texto[0]
        hueco = texto[1].x0 - candidata.x1 if len(texto) > 1 else 0
        reconocida = normalizar_unidad(candidata.texto)[1]
        if len(candidata.texto) <= 6 and (
            hueco >= HUECO_UNIDAD or (reconocida and resultado.cifras)
        ):
            resultado.unidad = texto.pop(0).texto
    # Resumen en negrita seguido del texto largo en la misma línea: la negrita es el resumen
    # (no se corta por el primer punto: hay resúmenes con «Ud.» o «p.p.»)
    if resultado.codigo and texto and texto[0].negrita and not all(p.negrita for p in texto):
        corte = next(i for i, p in enumerate(texto) if not p.negrita)
        texto, resto = texto[:corte], texto[corte:]
        resultado.resto = _texto(resto)
    resultado.texto = _texto(texto)
    return resultado


def unir_lineas(lineas: list[str]) -> str:
    """Texto largo de varias líneas: une con espacio, quita los guiones de corte (solo un
    «-» al final de línea tras una letra, con minúscula en la línea siguiente: «me-» + «dios»)
    y deja en su línea las viñetas."""
    texto = ""
    for linea in lineas:
        linea = linea.strip()
        if not linea:
            continue
        if not texto:
            texto = linea
        elif linea[0] in _VINETA:
            texto += "\n" + linea
        elif re.search(r"[^\W\d_]-$", texto) and linea[0].islower():
            texto = texto[:-1] + linea
        else:
            texto += " " + linea
    return texto


# ── Lectura ────────────────────────────────────────────────────────────────────


@dataclass
class Elemento:
    tipo: str  # «capitulo» o «partida»
    codigo: str = ""
    resumen: str = ""  # el título, en un capítulo
    unidad: str = ""
    texto: str = ""
    medicion: str = ""
    precio: str = ""
    importe: str = ""
    pagina: int = 0
    detalle: list = field(default_factory=list)  # [{comentario, uds, largo, ancho, alto, parcial}]
    medicion_mediciones: str = ""  # el total de la partida en MEDICIONES
    solo_en_mediciones: bool = False
    falta_en_mediciones: bool = False
    incluir: bool = True
    fila: int = 0  # en un Excel, la fila de la hoja
    avisos_lectura: list = field(default_factory=list)  # lo que no se ha podido leer bien
    medicion_de_detalle: bool = False  # la medición es la suma de las líneas de medición
    nivel: int = 0  # en un BC3, la profundidad en el árbol (0 = por el código)
    _lineas: list = field(default_factory=list, repr=False)


def _d(valor) -> str:
    return "" if valor is None else str(valor)


class _Seccion:
    """Lee las líneas de una sección (presupuesto, mediciones o combinada)."""

    def __init__(self, clase):
        self.clase = clase
        self.elementos: list[Elemento] = []
        self.totales: dict = {}  # código de capítulo → importe de su línea TOTAL
        self.partida: Elemento | None = None
        self.en_detalle = False

    def linea(self, linea: Linea):
        cifras = linea.cifras
        primera = normalizar_titulo(linea.texto.split(" ", 1)[0]) if linea.texto else ""
        if not linea.codigo and primera.startswith("TOTAL"):
            resto = linea.texto.split()[1:]
            if resto and normalizar_titulo(resto[0]) in ("CAPITULO", "SUBCAPITULO"):
                resto = resto[1:]
            importe = cifras.get("importe", next(reversed(cifras.values()), None))
            if resto and _CODIGO.match(resto[0]) and importe is not None:
                self.totales[resto[0]] = _d(importe)
            self.partida = None
            return
        if primera.startswith("SUMA") and not linea.codigo:
            return  # «Suma y sigue»
        if linea.codigo:
            if linea.unidad or "precio" in cifras or "importe" in cifras:
                self._nueva_partida(linea)
            else:
                self.partida = None
                self.elementos.append(Elemento("capitulo", linea.codigo, linea.texto,
                                               pagina=linea.pagina))  # fmt: skip
            return
        if self.partida is None:
            return
        self._de_partida(linea)

    def _nueva_partida(self, linea):
        partida = Elemento("partida", linea.codigo, linea.texto, linea.unidad,
                           pagina=linea.pagina)  # fmt: skip
        self.elementos.append(partida)
        self.partida, self.en_detalle = partida, False
        if linea.resto:
            partida._lineas.append(linea.resto)
        self._cifras(linea.cifras)

    def _cifras(self, cifras):
        p = self.partida
        if "cantidad" in cifras and ("precio" in cifras or "importe" in cifras
                                     or self.clase == PRESUPUESTO):  # fmt: skip
            p.medicion = _d(cifras["cantidad"])
        elif "cantidad" in cifras:
            p.medicion_mediciones = _d(cifras["cantidad"])
        if "precio" in cifras:
            p.precio = _d(cifras["precio"])
        if "importe" in cifras:
            p.importe = _d(cifras["importe"])

    def _de_partida(self, linea):
        cifras, p = linea.cifras, self.partida
        de_detalle = any(c in cifras for c in DETALLE)
        solo_cantidad = set(cifras) == {"cantidad"}
        if self.clase != PRESUPUESTO and (de_detalle or (solo_cantidad and linea.texto)):
            p.detalle.append({
                "comentario": linea.texto,
                **{c: _d(cifras.get(c)) for c in ("uds", "largo", "ancho", "alto")},
                "parcial": _d(cifras.get("parcial", cifras.get("cantidad"))),
            })  # fmt: skip
            self.en_detalle = True
        elif cifras and not linea.texto and (solo_cantidad or "precio" in cifras
                                             or "importe" in cifras):  # fmt: skip
            self._cifras(cifras)  # subtotal, o cantidad, precio e importe al final
        elif linea.texto and self.en_detalle and self.clase != PRESUPUESTO:
            p.detalle.append({"comentario": linea.texto, "uds": "", "largo": "", "ancho": "",
                              "alto": "", "parcial": ""})  # fmt: skip
        elif linea.texto:
            p._lineas.append(linea.texto)
            if cifras:
                self._cifras(cifras)

    def cerrar(self):
        for e in self.elementos:
            e.texto = unir_lineas(e._lineas)
            e._lineas = []
            if self.clase == MEDICIONES and e.tipo == "partida":
                if not e.medicion_mediciones and e.detalle:
                    suma = _suma_detalle(e.detalle)
                    e.medicion_mediciones = _d(suma)
                e.medicion = e.medicion_mediciones


def _suma_detalle(detalle) -> Decimal | None:
    """Suma de los parciales (los subtotales del BC3 no cuentan: repiten lo de encima)."""
    parciales = [Decimal(d["parcial"]) for d in detalle
                 if d.get("parcial") and not d.get("subtotal")]  # fmt: skip
    return sum(parciales, Decimal(0)) if parciales else None


@dataclass
class Lectura:
    elementos: list = field(default_factory=list)
    totales_resumen: dict = field(default_factory=dict)  # capítulo → importe en el RESUMEN
    totales_capitulo: dict = field(default_factory=dict)  # capítulo → su línea TOTAL
    total_resumen: str = ""  # el total del RESUMEN (ejecución material)
    con_precios: bool = False
    con_mediciones: bool = False
    avisos: list = field(default_factory=list)  # generales, no de una fila
    origen_totales: str = "total"  # de dónde salen los totales_capitulo: «total» o «fila»

    def como_dict(self) -> dict:
        datos = asdict(self)
        for e in datos["elementos"]:
            e.pop("_lineas", None)
        return datos


def _pies_repetidos(paginas: list[Pagina]) -> set[str]:
    """Textos (sin cifras) que se repiten abajo en la mitad o más de las páginas."""
    cuentas = {}
    for pagina in paginas:
        vistos = set()
        for linea in _lineas(_palabras(pagina)):
            if linea[0].top > pagina.alto * (1 - BANDA_PIE):
                vistos.add(re.sub(r"\d+", "#", _texto(linea)))
        for texto in vistos:
            cuentas[texto] = cuentas.get(texto, 0) + 1
    minimo = max(3, (len(paginas) + 1) // 2)
    return {t for t, n in cuentas.items() if n >= minimo}


def _contenido(paginas: list[Pagina], avisos: list):
    """(clase, Linea) de cada línea de contenido, sin cabeceras ni pies de página."""
    pies = _pies_repetidos(paginas)
    columnas, cabeceras = None, set()
    for pagina in paginas:
        lineas = _lineas(_palabras(pagina))
        propias = None
        for i, linea in enumerate(lineas[:15]):
            propias = _cabecera(linea)
            if propias:
                cabeceras.update(_texto(x) for x in lineas[: i + 1])
                lineas = lineas[i + 1 :]
                break
        if propias:
            columnas = propias
        elif columnas is None:
            avisos.append(f"Página {pagina.numero}: no se encuentra la fila de cabecera "
                          "(CÓDIGO, RESUMEN, CANTIDAD…); no se lee.")  # fmt: skip
            continue
        else:  # sin cabecera: las columnas de la anterior, sin repetir su encabezado
            lineas = [x for x in lineas if _texto(x) not in cabeceras]
        for linea in lineas:
            texto = _texto(linea)
            if linea[0].top > pagina.alto * (1 - BANDA_PIE) and (
                _PIE.match(texto) or re.sub(r"\d+", "#", texto) in pies
            ):
                continue
            yield pagina.clase, _partir(linea, columnas, pagina.numero)


def _leer_resumen(lineas, lectura):
    for linea in lineas:
        importe = linea.cifras.get("importe")
        if importe is None and linea.cifras:
            valores = list(linea.cifras.values())
            importe = valores[-2] if "pct" in linea.cifras and len(valores) > 1 else valores[-1]
        if importe is None:
            continue
        if linea.codigo:
            lectura.totales_resumen[linea.codigo] = _d(importe)
        elif normalizar_titulo(linea.texto).startswith(("PRESUPUESTO DE EJECUCION MATERIAL",
                                                         "TOTAL EJECUCION MATERIAL")):  # fmt: skip
            lectura.total_resumen = _d(importe)


def leer(paginas: list[Pagina]) -> Lectura:
    """Lee las páginas elegidas. Si hay presupuesto (o sección combinada), las partidas salen
    de ahí y las mediciones se casan por código; si solo hay mediciones, salen de ellas, sin
    precio."""
    lectura = Lectura()
    secciones = {c: _Seccion(c) for c in CON_PARTIDAS}
    resumen = []
    actual = None
    for clase, linea in _contenido([p for p in paginas if p.clase in SE_LEEN], lectura.avisos):
        if clase == RESUMEN:
            resumen.append(linea)
            continue
        if clase != actual:  # una sección no sigue la partida de otra
            for s in secciones.values():
                s.partida = None
            actual = clase
        secciones[clase].linea(linea)
    for s in secciones.values():
        s.cerrar()
    _leer_resumen(resumen, lectura)
    principal = secciones[PRESUPUESTO].elementos + secciones[COMBINADA].elementos
    mediciones = secciones[MEDICIONES].elementos
    for s in secciones.values():
        lectura.totales_capitulo.update(s.totales)
    if principal:
        lectura.elementos = _casar(principal, mediciones)
        lectura.con_precios = True
        lectura.con_mediciones = bool(mediciones) or any(e.detalle for e in principal)
    else:
        lectura.elementos = mediciones
        lectura.con_mediciones = bool(mediciones)
    if not any(e.tipo == "partida" for e in lectura.elementos):
        lectura.avisos.append("No se ha encontrado ninguna partida en las páginas elegidas.")
    return lectura


def _casar(principal: list[Elemento], mediciones: list[Elemento]) -> list[Elemento]:
    """Las mediciones, en las partidas del presupuesto con el mismo código. Manda el
    presupuesto: lo que solo está en mediciones entra sin marcar, detrás de su capítulo."""
    if not mediciones:
        return principal
    de_mediciones = {e.codigo: e for e in mediciones if e.tipo == "partida"}
    codigos = {e.codigo for e in principal if e.tipo == "partida"}
    for e in principal:
        if e.tipo != "partida":
            continue
        m = de_mediciones.get(e.codigo)
        if m is None:
            e.falta_en_mediciones = True
            continue
        if not e.detalle:
            e.detalle = m.detalle
        e.medicion_mediciones = m.medicion_mediciones
        if not e.texto:
            e.texto = m.texto
    elementos = list(principal)
    for m in mediciones:
        if m.tipo != "partida" or m.codigo in codigos:
            continue
        m.solo_en_mediciones, m.incluir, m.precio, m.importe = True, False, "", ""
        prefijo = m.codigo.rsplit(".", 1)[0] if "." in m.codigo else ""
        sitio = len(elementos)
        if prefijo:
            for i, e in enumerate(elementos):
                if e.codigo == prefijo or e.codigo.startswith(prefijo + "."):
                    sitio = i + 1
        elementos.insert(sitio, m)
    return elementos


# ── Revisión: avisos y cuadre ──────────────────────────────────────────────────


def nivel(elemento: dict) -> int:
    """Profundidad de un capítulo por su código: «01» → 1, «02.01» → 2 (o la que trae el BC3,
    que conoce el árbol)."""
    if elemento.get("nivel"):
        return elemento["nivel"]
    codigo = (elemento.get("codigo") or "").strip(".")
    return len(codigo.split(".")) if codigo else 1


def padres(elementos: list[dict]) -> list[int | None]:
    """Índice del capítulo del que cuelga cada elemento (None = raíz). Una partida cuelga del
    último capítulo abierto, salvo que su código diga que es de uno de más arriba («02.02»
    detrás del subcapítulo «02.01» es del capítulo «02»). En un BC3, cada elemento trae su
    nivel: una partida de nivel n cuelga del capítulo abierto de nivel n - 1."""
    pila, salida = [], []  # pila de (nivel, índice, código)
    for i, e in enumerate(elementos):
        if e["tipo"] == "partida" and e.get("nivel"):
            while pila and pila[-1][0] >= e["nivel"]:
                pila.pop()
            salida.append(pila[-1][1] if pila else None)
            continue
        if e["tipo"] == "capitulo":
            n = nivel(e)
            while pila and pila[-1][0] >= n:
                pila.pop()
            salida.append(pila[-1][1] if pila else None)
            pila.append((n, i, (e.get("codigo") or "").strip(".")))
            continue
        codigo = (e.get("codigo") or "").strip(".")
        prefijo = codigo.rsplit(".", 1)[0] if "." in codigo else ""
        if prefijo and any(c == prefijo for _, _, c in pila):
            while pila[-1][2] != prefijo:
                pila.pop()
        salida.append(pila[-1][1] if pila else None)
    return salida


def _dec(texto) -> Decimal | None:
    return Decimal(texto) if texto not in (None, "") else None


def _cent(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def importe_de(e: dict) -> Decimal | None:
    """El importe de la partida: el del documento o, si no lo trae, medición × precio."""
    importe = _dec(e.get("importe"))
    if importe is not None:
        return importe
    medicion, precio = _dec(e.get("medicion")), _dec(e.get("precio"))
    if medicion is not None and precio is not None:
        return _cent(medicion * precio)
    return None


IMPORTE, MEDICION = 2, 3  # decimales con que se enseñan importes y precios, y mediciones
REDONDEO = Decimal("0.01")  # lo que puede bailar el importe redondeado de cada partida


def es(valor, decimales: int | None = None) -> str:
    """Número para un aviso, en formato español: 1.234,56. Con `decimales`, siempre con esos
    (importes y precios con 2, mediciones con 3, como en el editor)."""
    if valor in (None, ""):
        return "—"
    valor = Decimal(valor)
    if decimales is not None:
        valor = valor.quantize(Decimal(1).scaleb(-decimales), rounding=ROUND_HALF_UP)
    entero, _, decimales = f"{abs(valor):f}".partition(".")
    grupos = f"{int(entero):,}".replace(",", ".")
    texto = f"{grupos},{decimales}" if decimales else grupos
    return f"-{texto}" if valor < 0 else texto


@dataclass
class Cuadre:
    indice: int | None  # la fila del capítulo
    codigo: str
    titulo: str
    calculado: str
    documento: str  # el del RESUMEN (o el TOTAL del capítulo si no hay RESUMEN)
    origen: str  # «resumen», «total» (PDF), «fila» (Excel) o «bc3»
    partidas: int = 1  # las que suma: cada una puede traer su importe redondeado

    @property
    def diferencia(self) -> Decimal:
        return abs(Decimal(self.calculado or 0) - Decimal(self.documento or 0))

    @property
    def cuadra(self) -> bool:
        """Cuadra si la diferencia no pasa de 0,01 por partida (el redondeo de cada importe)."""
        return self.diferencia <= REDONDEO * max(1, self.partidas)

    @property
    def redondeo(self) -> str:
        """«0,01» si cuadra por redondeo (con alguna diferencia); vacío si no."""
        return es(self.diferencia, IMPORTE) if self.cuadra and self.diferencia else ""


@dataclass
class Revision:
    avisos: dict  # índice → [textos]
    cuadres: list  # [Cuadre]
    existentes: set  # índices con un código que ya está en la versión
    total_calculado: str = ""
    total_partidas: int = 0  # las que suman el total

    def cuadre_total(self, documento: str) -> Cuadre | None:
        """El total calculado frente al del documento, con la misma regla que los capítulos."""
        if not documento:
            return None
        return Cuadre(None, "", "Total", self.total_calculado, documento, "",
                      self.total_partidas)  # fmt: skip

    @property
    def filas_con_aviso(self) -> int:
        return len([i for i, a in self.avisos.items() if a])


FUENTES = {"resumen": "el RESUMEN", "total": "su línea TOTAL", "fila": "su fila en el Excel",
           "bc3": "su importe en el BC3"}  # fmt: skip


def revisar(elementos: list[dict], *, totales_resumen=None, totales_capitulo=None,
            existentes=frozenset(), origen_totales="total") -> Revision:  # fmt: skip
    """Avisos de cada fila y cuadre de los capítulos. `existentes`: códigos que ya tienen
    líneas en la versión del presupuesto. `origen_totales`: de dónde salen los
    `totales_capitulo` (la línea TOTAL del PDF o la fila del capítulo en el Excel)."""
    totales_resumen, totales_capitulo = totales_resumen or {}, totales_capitulo or {}
    avisos = {i: [] for i in range(len(elementos))}
    ya, repetidas = set(), {}
    for i, e in enumerate(elementos):
        if e["tipo"] == "partida" and e.get("incluir") and e.get("codigo"):
            repetidas.setdefault(e["codigo"], []).append(i)
    for i, e in enumerate(elementos):
        a = avisos[i]
        a.extend(e.get("avisos_lectura") or [])
        if e["tipo"] != "partida":
            continue
        if e.get("solo_en_mediciones"):
            a.append("Está en MEDICIONES pero no en el PRESUPUESTO: manda el presupuesto, no "
                     "se importa si no la marcas.")  # fmt: skip
        if e.get("falta_en_mediciones"):
            a.append("No está en MEDICIONES.")
        if not e.get("medicion"):
            a.append("Sin medición.")
        elif e.get("medicion_de_detalle"):
            a.append(f"Sin medición en el documento: se toma la suma de sus líneas de medición "
                     f"({es(e['medicion'], MEDICION)}).")  # fmt: skip
        if not e.get("unidad"):
            a.append("Sin unidad.")
        elif not normalizar_unidad(e["unidad"])[1]:
            a.append(f"Unidad no reconocida: «{e['unidad']}».")
        if len(repetidas.get(e.get("codigo"), [])) > 1:
            a.append("Código repetido en el documento.")
        if e.get("codigo") and e["codigo"] in existentes:
            ya.add(i)
            a.append("Ya hay una línea con este código en el presupuesto.")
        medicion, en_mediciones = _dec(e.get("medicion")), _dec(e.get("medicion_mediciones"))
        if (medicion is not None and en_mediciones is not None and medicion != en_mediciones
                and not e.get("solo_en_mediciones")):  # fmt: skip
            a.append(f"En MEDICIONES la medición es {es(en_mediciones, MEDICION)}.")
        suma = _suma_detalle(e.get("detalle") or [])
        total = en_mediciones if en_mediciones is not None else medicion
        if (suma is not None and total is not None and _cent(suma) != _cent(total)
                and not e.get("medicion_de_detalle")):  # fmt: skip
            a.append(f"Las líneas de medición suman {es(suma, MEDICION)}: se importa la "
                     "medición de la partida.")  # fmt: skip
        importe, precio = _dec(e.get("importe")), _dec(e.get("precio"))
        if importe is not None and precio is not None and medicion is not None:
            calculo = _cent(medicion * precio)
            if abs(calculo - importe) > Decimal("0.01"):
                a.append(f"El importe del documento ({es(importe, IMPORTE)}) no es medición × "
                         f"precio ({es(calculo, IMPORTE)}).")  # fmt: skip
    cuadres, total = _cuadres(elementos, totales_resumen, totales_capitulo, origen_totales)
    for c in cuadres:
        if c.indice is not None and not c.cuadra:
            fuente = FUENTES[c.origen]
            calculado, documento = es(c.calculado, IMPORTE), es(c.documento, IMPORTE)
            avisos[c.indice].append(f"La suma de sus partidas ({calculado}) no cuadra con "
                                    f"{fuente} ({documento}).")  # fmt: skip
    partidas = sum(1 for e in elementos
                   if e["tipo"] == "partida" and not e.get("solo_en_mediciones"))  # fmt: skip
    return Revision(avisos, cuadres, ya, _d(total), partidas)


def _cuadres(elementos, totales_resumen, totales_capitulo, origen_totales="total"):
    if not any(e.get("importe") or e.get("precio") for e in elementos):
        return [], None
    suyos = padres(elementos)
    sumas, cuantas = {}, {}
    total = Decimal(0)
    for i, e in enumerate(elementos):
        if e["tipo"] != "partida" or e.get("solo_en_mediciones"):
            continue
        importe = importe_de(e) or Decimal(0)
        total += importe
        padre = suyos[i]
        while padre is not None:
            sumas[padre] = sumas.get(padre, Decimal(0)) + importe
            cuantas[padre] = cuantas.get(padre, 0) + 1
            padre = suyos[padre]
    cuadres = []
    for i, e in enumerate(elementos):
        if e["tipo"] != "capitulo" or not e.get("codigo"):
            continue
        codigo = e["codigo"]
        documento, origen = totales_resumen.get(codigo), "resumen"
        if documento is None:
            documento, origen = totales_capitulo.get(codigo), origen_totales
        if documento is None:
            continue
        cuadres.append(Cuadre(i, codigo, e.get("resumen", ""), _d(sumas.get(i, Decimal(0))),
                              documento, origen, cuantas.get(i, 1)))  # fmt: skip
    vistos = {c.codigo for c in cuadres}
    for codigo, documento in totales_resumen.items():
        if codigo not in vistos:  # en el RESUMEN, pero no entre lo leído
            cuadres.append(Cuadre(None, codigo, "", "0", documento, "resumen"))
    return cuadres, total
