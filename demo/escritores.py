"""Escritores de documentos con el formato de los que llegan de los clientes, sin librerías
especiales: PDF de un libro de proyecto (texto en Helvetica, una orden por celda), Excel
(openpyxl), BC3 (FIEBDC-3/2016) y la plantilla de cálculo de pintura.

Los usan los datos de demostración (demo/documentos.py) y las muestras de los tests.
"""

import io
import re
import zipfile
import zlib
from decimal import ROUND_HALF_UP, Decimal

import openpyxl

from importadores.plantilla import FILA_TITULOS

# ── PDF ────────────────────────────────────────────────────────────────────────

# Anchos de Helvetica (milésimas del tamaño) para alinear a la derecha; lo demás, 556
ANCHOS = {
    **dict.fromkeys("0123456789", 556), ",": 278, ".": 278, "-": 333, " ": 278, "%": 889,
    "A": 667, "B": 667, "C": 722, "D": 722, "E": 667, "F": 611, "G": 778, "H": 722, "I": 278,
    "J": 500, "K": 667, "L": 556, "M": 833, "N": 722, "O": 778, "P": 667, "Q": 778, "R": 722,
    "S": 667, "T": 611, "U": 722, "V": 667, "W": 944, "X": 667, "Y": 667, "Z": 611, "Ó": 778,
    "Í": 278, "Á": 667, "É": 667, "/": 278,
    "a": 556, "b": 556, "c": 500, "d": 556, "e": 556, "f": 278, "g": 556, "h": 556, "i": 222,
    "j": 222, "k": 500, "l": 222, "m": 833, "n": 556, "o": 556, "p": 556, "q": 556, "r": 333,
    "s": 500, "t": 278, "u": 556, "v": 500, "w": 722, "x": 500, "y": 500, "z": 500, "á": 556,
    "é": 556, "í": 278, "ó": 556, "ú": 556, "ñ": 556, "(": 333, ")": 333, ":": 278, ";": 278,
    "ª": 370, "º": 365, "²": 333, "³": 333, "×": 584, "·": 278,
}  # fmt: skip
TAMANO = 8
TAMANO_CABECERA = 6.5  # la fila de cabecera, más pequeña (como en los libros reales)
ANCHO, ALTO = 595, 842


def ancho(texto, tamano=TAMANO):
    return sum(ANCHOS.get(c, 556) for c in texto) * tamano / 1000


def partir(texto, maximo, tamano=TAMANO) -> list[str]:
    """El texto en líneas que no pasan de `maximo` puntos de ancho (cortando entre palabras)."""
    lineas, actual = [], ""
    for palabra in texto.split():
        candidata = f"{actual} {palabra}".strip()
        if actual and ancho(candidata, tamano) > maximo:
            lineas.append(actual)
            actual = palabra
        else:
            actual = candidata
    if actual:
        lineas.append(actual)
    return lineas


def _cadena(texto):
    datos = texto.encode("cp1252")
    return datos.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def pdf(paginas, *, comprimir=False) -> bytes:
    """paginas: [[(x, top, texto[, tamaño[, negrita]]), …], …]; una página vacía lleva solo
    un rectángulo (como un escaneado: sin texto). Con `comprimir`, el contenido de cada página
    va comprimido (un libro largo pesa poco)."""
    objetos = []
    n = len(paginas)
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(n))
    objetos.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objetos.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    for fuente in (b"Helvetica", b"Helvetica-Bold"):
        objetos.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /" + fuente
                       + b" /Encoding /WinAnsiEncoding >>")  # fmt: skip
    for i, celdas in enumerate(paginas):
        contenido = b"0.5 g 50 50 495 742 re f\n" if not celdas else b""
        for x, top, texto, *resto in celdas:
            tamano = resto[0] if resto else TAMANO
            fuente = b"F2" if len(resto) > 1 and resto[1] else b"F1"
            y = ALTO - top - tamano * 0.75
            contenido += (b"BT /%s %.1f Tf %.2f %.2f Td (" % (fuente, tamano, x, y)
                          + _cadena(texto) + b") Tj ET\n")  # fmt: skip
        objetos.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {ANCHO} {ALTO}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {6 + 2 * i} 0 R >>".encode()
        )
        filtro = b""
        if comprimir:
            contenido, filtro = zlib.compress(contenido, 9), b" /Filter /FlateDecode"
        objetos.append(b"<< /Length %d%s >>\nstream\n" % (len(contenido), filtro) + contenido
                       + b"\nendstream")  # fmt: skip
    salida = b"%PDF-1.4\n"
    posiciones = []
    for numero, objeto in enumerate(objetos, start=1):
        posiciones.append(len(salida))
        salida += b"%d 0 obj\n" % numero + objeto + b"\nendobj\n"
    xref = len(salida)
    salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    salida += b"".join(b"%010d 00000 n \n" % p for p in posiciones)
    salida += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objetos) + 1, xref)  # fmt: skip
    return salida


# Hojas con el formato de los programas de presupuestos

X_CODIGO, X_RESUMEN, X_UNIDAD_RESUMEN = 68, 125, 142
# Borde derecho de cada columna de cifras
DERECHA = {"UDS": 320, "LONGITUD": 360, "ANCHURA": 397, "ALTURA": 428, "PARCIALES": 428,
           "CANTIDAD": 473, "PRECIO": 522, "IMPORTE": 578, "%": 581}  # fmt: skip
DERECHA_TIPO = {
    "RESUMEN": {"IMPORTE": 545},
    "COMBINADA": {"UDS": 300, "LONGITUD": 340, "ANCHURA": 377, "PARCIALES": 425, "CANTIDAD": 470},
}
COLUMNAS = {
    "PRESUPUESTO": ["CANTIDAD", "PRECIO", "IMPORTE"],
    "MEDICIONES": ["UDS", "LONGITUD", "ANCHURA", "ALTURA", "CANTIDAD"],
    "COMBINADA": ["UDS", "LONGITUD", "ANCHURA", "PARCIALES", "CANTIDAD", "PRECIO", "IMPORTE"],
    "RESUMEN": ["IMPORTE", "%"],
}
ARRIBA, ABAJO, PASO = 66, 770, 11


class Hoja:
    """Páginas de una sección con su cabecera; las filas pasan a la página siguiente."""

    def __init__(self, titulo, tipo, *, obra, primera=1):
        self.titulo, self.columnas, self.obra = titulo, COLUMNAS[tipo], obra
        # En el resumen, el importe deja sitio a la columna del porcentaje; en la combinada, las
        # columnas van más juntas para que quepan todas
        self.derecha = {**DERECHA, **DERECHA_TIPO.get(tipo, {})}
        self.codigo = "CAPÍTULO" if tipo == "RESUMEN" else "CÓDIGO"
        self.paginas, self.primera = [], primera
        self._nueva()

    def _nueva(self):
        self.top = ARRIBA
        numero = str(self.primera + len(self.paginas))
        celdas = [(X_CODIGO, 16, self.titulo), (X_CODIGO, 32, self.obra),
                  (X_CODIGO, 45, self.codigo, TAMANO_CABECERA),
                  (X_RESUMEN, 45, "RESUMEN", TAMANO_CABECERA),
                  (578 - ancho(numero), 818, numero)]  # fmt: skip
        for c in self.columnas:
            celdas.append((self.derecha[c] - ancho(c, TAMANO_CABECERA), 45, c, TAMANO_CABECERA))
        self.paginas.append(celdas)

    def fila(self, *celdas, cifras=None, salto=PASO):
        """Una fila: celdas [(x, texto[, negrita])] y cifras {columna: texto} alineadas a la
        derecha."""
        if self.top > ABAJO:
            self._nueva()
        pagina = self.paginas[-1]
        for x, texto, *negrita in celdas:
            pagina.append((x, self.top, texto, TAMANO, bool(negrita and negrita[0])))
        for columna, texto in (cifras or {}).items():
            pagina.append((self.derecha[columna] - ancho(texto), self.top, texto))
        self.top += salto

    def saltar_pagina(self):
        self._nueva()

    def capitulo(self, codigo, titulo):
        self.fila((X_CODIGO, codigo), (X_RESUMEN, titulo), salto=16)

    def partida(self, codigo, unidad, resumen, **cifras):
        self.fila((X_CODIGO, codigo), (X_RESUMEN, unidad), (X_UNIDAD_RESUMEN, resumen),
                  cifras=cifras)  # fmt: skip

    def texto(self, *lineas):
        for linea in lineas:
            self.fila((X_RESUMEN, linea))

    def detalle(self, comentario, **cifras):
        self.fila((X_RESUMEN, comentario), cifras=cifras, salto=9)

    def cifras(self, **cifras):
        self.fila(cifras=cifras, salto=14)

    def total(self, codigo, importe):
        self.fila((170, "TOTAL"), (200, codigo + "." * 60), cifras={"IMPORTE": importe},
                  salto=16)  # fmt: skip


def pagina_suelta(*lineas):
    return [(X_CODIGO, 16 + 12 * i, texto) for i, texto in enumerate(lineas)]


# ── Excel ──────────────────────────────────────────────────────────────────────


def libro(hojas: dict, *, combinar=None, anchos=None) -> bytes:
    """{nombre de la hoja: [filas]} → .xlsx. `combinar`: {hoja: ["A1:C1"]}; `anchos`:
    {hoja: {"C": 50}}."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for nombre, filas in hojas.items():
        ws = wb.create_sheet(nombre)
        for fila in filas:
            ws.append(list(fila))
        for rango in (combinar or {}).get(nombre, []):
            ws.merge_cells(rango)
        for columna, valor in (anchos or {}).get(nombre, {}).items():
            ws.column_dimensions[columna].width = valor
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def con_valores(contenido: bytes, valores: dict, hoja: int = 1) -> bytes:
    """Pone el valor calculado de las fórmulas: {"G5": "250"} en la hoja número `hoja`
    (openpyxl guarda las fórmulas sin su valor; así quedan como las deja una hoja de cálculo)."""
    origen = zipfile.ZipFile(io.BytesIO(contenido))
    salida = io.BytesIO()
    nombre = f"xl/worksheets/sheet{hoja}.xml"
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as destino:
        for item in origen.infolist():
            datos = origen.read(item.filename)
            if item.filename == nombre:
                xml = datos.decode()
                for celda, valor in valores.items():
                    xml, n = re.subn(rf'(<c r="{celda}"[^>]*>)(<f>[^<]*</f>)<v\s*/>',
                                     rf"\1\2<v>{valor}</v>", xml)  # fmt: skip
                    assert n == 1, celda
                datos = xml.encode()
            destino.writestr(item, datos)
    return salida.getvalue()


# ── BC3 ────────────────────────────────────────────────────────────────────────

K = r"~K|2\2\2\3\2\2\2\2\EUR\|0\13\6\0\21|3\2\\3\3\\2\2\2\2\2\2\2\2\EUR\|"
TIPOS_RECURSO_BC3 = {"mano_obra": "1", "maquinaria": "2", "material": "3"}


def _cent(valor):
    return valor.quantize(Decimal("0.01"), ROUND_HALF_UP)


def _importe(nodo) -> Decimal:
    if "capitulo" in nodo:
        return sum((_importe(h) for h in nodo["hijos"]), Decimal(0))
    if nodo.get("precio") in (None, "") or nodo.get("medicion") in (None, ""):
        return Decimal(0)
    return _cent(Decimal(nodo["medicion"]) * Decimal(nodo["precio"]))


def _num(valor):
    return "" if valor is None else str(valor)


def _codigo_d(nodo):
    return f"{nodo['capitulo']}#" if "capitulo" in nodo else nodo["codigo"]


def bc3(arbol, *, recursos, descompuesto_defecto=(), raiz="PRY##", titulo="Proyecto",
        propietario="Constructora", programa="Programa de mediciones 2.0", fecha="01112026",
        tipo_informacion="2", con_descompuestos=True) -> bytes:  # fmt: skip
    """Un BC3 (FIEBDC-3/2016, ANSI) a partir de una lista de capítulos y partidas:

        {"capitulo": "01", "titulo": "Demoliciones", "hijos": [...]}
        {"codigo": "DEM010", "unidad": "m2", "resumen": "…", "precio": "8.50",
         "medicion": "12", "texto": "…", "lineas": [(tipo, comentario, uds, largo, ancho,
         alto), …], "total_m": "12", "descompuesto": [("MO1", "0.2"), ("MT1", "1.5")]}

    `recursos`: [(código, unidad, resumen, precio, tipo)] con el tipo de Recurso
    (mano_obra, maquinaria o material). El precio de cada capítulo es la suma de medición ×
    precio de lo que cuelga de él. `fecha`: ddmmaaaa."""
    cabecera = (rf"~V|{propietario}|FIEBDC-3/2016\{fecha}|{programa}|{titulo}\|ANSI||"
                f"{tipo_informacion}|||")  # fmt: skip
    lineas = [cabecera, K]
    total = sum((_importe(n) for n in arbol), Decimal(0))
    if raiz:
        lineas.append(f"~C|{raiz}||{titulo}|{total}|{fecha}|0|")
        hijos = "".join(f"{_codigo_d(n)}\\1\\1\\" for n in arbol)
        lineas.append(f"~D|{raiz}|{hijos}|")
    if con_descompuestos:
        lineas += [f"~C|{c}|{u}|{r}|{p}|{fecha}|{TIPOS_RECURSO_BC3[t]}|"
                   for c, u, r, p, t in recursos]  # fmt: skip

    def escribir(nodo, padre):
        if "capitulo" in nodo:
            codigo = f"{nodo['capitulo']}#"
            lineas.append(f"~C|{codigo}||{nodo['titulo']}|{_importe(nodo)}|{fecha}|0|")
            partes = []
            for h in nodo["hijos"]:
                rendimiento = "1" if "capitulo" in h else _num(h.get("medicion"))
                partes.append(f"{_codigo_d(h)}\\1\\{rendimiento}\\")
            lineas.append(f"~D|{codigo}|{''.join(partes)}|")
            for h in nodo["hijos"]:
                escribir(h, codigo)
            return
        c = nodo["codigo"]
        lineas.append(f"~C|{c}|{nodo.get('unidad', 'm2')}|{nodo['resumen']}|"
                      f"{_num(nodo.get('precio'))}|{fecha}|0|")  # fmt: skip
        descompuesto = nodo.get("descompuesto", descompuesto_defecto)
        if con_descompuestos and descompuesto:
            partes = "".join(f"{r}\\1\\{rend}\\" for r, rend in descompuesto)
            lineas.append(f"~D|{c}|{partes}|")
        if nodo.get("texto"):
            lineas.append(f"~T|{c}|{nodo['texto']}|")
        if nodo.get("lineas") is not None or nodo.get("total_m") is not None:
            grupos = "".join(
                f"{t}\\{com}\\{_num(u)}\\{_num(la)}\\{_num(an)}\\{_num(al)}\\"
                for t, com, u, la, an, al in nodo.get("lineas") or []
            )
            total_m = nodo.get("total_m", nodo.get("medicion"))
            lineas.append(f"~M|{padre}\\{c}|1\\|{_num(total_m)}|{grupos}|")

    for nodo in arbol:
        escribir(nodo, raiz or "")
    return ("\r\n".join(lineas) + "\r\n").encode("cp1252")


# ── Plantilla de cálculo (hojas de partida de pintura) ─────────────────────────


def _hoja_partida(libro, nombre, medicion, mo, materiales, fijaciones, transportes, total,
                  coste_dia, coste_dia_formula):  # fmt: skip
    h = libro.create_sheet(nombre)
    h["C6"], h["D6"], h["E6"], h["F6"] = "M2 Obra", medicion, "Pvp. M Obra", mo
    h["G6"], h["H6"] = "% Venta", 0.1
    h["G8"], h["H8"], h["F8"] = "% Obras", 0, 0
    if coste_dia_formula:
        h["C9"] = f"={coste_dia}/F6"
    else:
        h["C9"] = round(coste_dia / mo, 4)
    titulos = {"B": "MATERIALES", "G": "PVP. T", "M": "CONSUMO", "N": "MERMA 10%"}
    for columna, texto in titulos.items():
        h[f"{columna}{FILA_TITULOS}"] = texto
    for fila, (material, precio, dto, consumo) in enumerate(materiales, start=14):
        h[f"B{fila}"], h[f"G{fila}"], h[f"I{fila}"] = material, precio, dto
        h[f"M{fila}"], h[f"N{fila}"] = consumo, round(consumo * 1.1, 6)
        h[f"A{fila}"] = f"=N{fila}"
    h["G36"], h["H36"] = "FIJACIONES", fijaciones
    h["G37"], h["H37"] = "TRANSPORTES", transportes
    h["G38"], h["H38"] = "MANO DE OBRA", "=+F6"
    h["G39"], h["H39"] = "GASTOS DE EMPRESA", "=ROUND(+(H34+H36+H37+H38)*(0.14),2)"
    h["J39"] = "=ROUND(+(J34+J36+J37+J38)*(0.14),2)"
    h["G41"], h["H41"], h["J41"] = "GASTO FINANCIERO SOBRE LOS MATERIALES", "=+H34*F8", "=+J34*H8"
    h["G47"], h["H47"], h["K47"] = "TOTAL VENTA M2", round(total / medicion, 2), total
    h["G53"], h["F53"] = "KILOS", "=A14*D6"
    h["G54"], h["F54"] = "SACOS", "=+A15*D6/(25)"
    return h


def plantilla(partidas, biblioteca=(), *, coste_dia=189, coste_dia_formula=True,
              fila_duplicada=False) -> bytes:  # fmt: skip
    """La plantilla de cálculo con una hoja por partida: (nombre, medición, mano de obra por
    unidad, materiales [(nombre, precio, dto, consumo)], fijaciones, transportes, total).
    `biblioteca`: hojas detrás de «MATERIAL». `fila_duplicada`: el resumen con la primera
    partida repetida (como la deja a veces la macro)."""
    libro_ = openpyxl.Workbook()
    indice = libro_.active
    indice.title = "ÍNDICE"
    for celda, valor in {"F6": 20, "F7": 0, "F8": 0.4, "F9": 2}.items():
        indice[celda] = valor
    libro_.create_sheet("Hoja1")
    for datos in partidas:
        _hoja_partida(libro_, *datos, coste_dia, coste_dia_formula)
    libro_.create_sheet("Hoja2")

    resumen = libro_.create_sheet("RESUMEN")
    for fila, texto in {4: "MANO DE OBRA", 5: "MATERIALES", 8: "COSTE DIRECTO",
                        10: "Desplazamiento a obra", 13: "COSTE INDIRECTO"}.items():  # fmt: skip
        resumen[f"A{fila}"] = texto
    resumen["A15"], resumen["F15"] = "COSTE TOTAL", sum(p[-1] for p in partidas)

    rp = libro_.create_sheet("RESUMEN PARTIDAS")
    for col, texto in zip("ABCDEFK", ["UD", "DESCIPCIÓN", "MATERIAL", "M.OBRA", "DESPLAZ",
                                      "C. DIRECTO", "TOTAL"], strict=True):  # fmt: skip
        rp[f"{col}5"] = texto
    filas = [(p[0], p[-1]) for p in partidas]
    if fila_duplicada:
        filas.insert(0, (f"{partidas[0][0]} (2)", partidas[0][-1]))
    for fila, (nombre, total) in enumerate(filas, start=6):
        rp[f"B{fila}"], rp[f"K{fila}"] = nombre, total

    libro_.create_sheet("MATERIAL")["A1"] = "MATERIAL"
    for datos in biblioteca:
        _hoja_partida(libro_, *datos, coste_dia, coste_dia_formula)
    libro_.create_sheet("NOTAS")["A1"] = "Hoja de notas sin formato de partida"

    salida = io.BytesIO()
    libro_.save(salida)
    return salida.getvalue()
