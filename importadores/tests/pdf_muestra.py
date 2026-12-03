"""PDF pequeños, con datos inventados, que imitan el libro de un proyecto: cabecera repetida en
cada página, cifras alineadas a la derecha con su columna, partidas que cruzan de página,
guiones de corte, números 1.234,56, subcapítulos, mediciones con detalle, un falso título y el
resumen con puntos de relleno.

Se escriben a mano (sin librerías): texto en Helvetica, una orden por celda.
"""

# Anchos de Helvetica (milésimas del tamaño) para alinear a la derecha; lo demás, 556
ANCHOS = {
    **dict.fromkeys("0123456789", 556), ",": 278, ".": 278, "-": 333, " ": 278, "%": 889,
    "A": 667, "B": 667, "C": 722, "D": 722, "E": 667, "F": 611, "G": 778, "H": 722, "I": 278,
    "J": 500, "K": 667, "L": 556, "M": 833, "N": 722, "O": 778, "P": 667, "Q": 778, "R": 722,
    "S": 667, "T": 611, "U": 722, "V": 667, "W": 944, "X": 667, "Y": 667, "Z": 611, "Ó": 778,
    "Í": 278, "Á": 667, "É": 667, "/": 278,
}  # fmt: skip
TAMANO = 8
TAMANO_CABECERA = 6.5  # la fila de cabecera, más pequeña (como en los libros reales)
ANCHO, ALTO = 595, 842


def ancho(texto, tamano=TAMANO):
    return sum(ANCHOS.get(c, 556) for c in texto) * tamano / 1000


def _cadena(texto):
    datos = texto.encode("cp1252")
    return datos.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def pdf(paginas) -> bytes:
    """paginas: [[(x, top, texto[, tamaño[, negrita]]), …], …]; una página vacía lleva solo
    un rectángulo (como un escaneado: sin texto)."""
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
        objetos.append(b"<< /Length %d >>\nstream\n" % len(contenido) + contenido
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


# ── Hojas con el formato de los programas de presupuestos ──────────────────────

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
OBRA = "REFORMA DE NAVE PARA TALLER EN POLÍGONO NORTE"
ARRIBA, ABAJO, PASO = 66, 770, 11


class Hoja:
    """Páginas de una sección con su cabecera; las filas pasan a la página siguiente."""

    def __init__(self, titulo, tipo, *, primera=1):
        self.titulo, self.columnas = titulo, COLUMNAS[tipo]
        # En el resumen, el importe deja sitio a la columna del porcentaje; en la combinada, las
        # columnas van más juntas para que quepan todas
        self.derecha = {**DERECHA, **DERECHA_TIPO.get(tipo, {})}
        self.codigo = "CAPÍTULO" if tipo == "RESUMEN" else "CÓDIGO"
        self.paginas, self.primera = [], primera
        self._nueva()

    def _nueva(self):
        self.top = ARRIBA
        numero = str(self.primera + len(self.paginas))
        celdas = [(X_CODIGO, 16, self.titulo), (X_CODIGO, 32, OBRA),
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


TEXTO_01_01 = [
    "Desmontaje de carpintería metálica existente con me-",
    "dios manuales, incluso retirada de vidrios y herrajes, y car-",
    "ga sobre camión. Perfil tipo M-7,5 recuperable.",
]
TEXTO_01_02 = [
    "Demolición de solera de hormigón en masa de hasta 15 cm de",
    "espesor con martillo neumático, incluso corte previo con dis-",
    "co y retirada de escombros a contenedor.",
]
TEXTO_02_01_01 = [
    "Suministro y colocación de lucernario de policarbonato celu-",
    "lar de 16 mm con perfilería de aluminio, totalmente estanco.",
    "Incluye:",
    "• Remates perimetrales",
    "• Juntas de dilatación",
]


def _seccion_mediciones(hoja):
    hoja.capitulo("01", "DEMOLICIONES")
    hoja.partida("01.01", "ud", "Desmontaje de carpintería")
    hoja.texto(*TEXTO_01_01)
    hoja.detalle("Ventanas fachada PP-ABC-10", UDS="4", CANTIDAD="4,00")
    hoja.detalle("Puerta de paso", UDS="2", CANTIDAD="2,00")
    hoja.cifras(CANTIDAD="6,00")
    hoja.partida("01.02", "m2", "Demolición de solera")
    hoja.texto(*TEXTO_01_02)
    hoja.detalle("Zona de taller", UDS="1", LONGITUD="25,00", ANCHURA="20,00",
                 CANTIDAD="500,00")  # fmt: skip
    hoja.detalle("Almacén", UDS="1", LONGITUD="10,50", ANCHURA="7,00", CANTIDAD="73,50")
    hoja.cifras(CANTIDAD="573,50")
    hoja.partida("01.03", "ud", "Retirada de luminaria")  # no está en el PRESUPUESTO
    hoja.detalle("", UDS="8", CANTIDAD="8,00")
    hoja.cifras(CANTIDAD="8,00")
    hoja.saltar_pagina()
    hoja.capitulo("02", "CUBIERTAS")
    hoja.capitulo("02.01", "Lucernarios")
    hoja.partida("02.01.01", "m2", "Lucernario de policarbonato")
    hoja.texto(*TEXTO_02_01_01)
    hoja.detalle("Nave", UDS="3", LONGITUD="12,00", ANCHURA="2,00", CANTIDAD="72,00")
    hoja.cifras(CANTIDAD="72,00")
    hoja.partida("02.01.02", "ml", "Canalón de chapa")
    hoja.texto("Canalón de chapa galvanizada de 0,8 mm.")
    hoja.detalle("Fachada norte", UDS="2", LONGITUD="40,00", CANTIDAD="80,00")
    hoja.cifras(CANTIDAD="80,00")


def _seccion_presupuesto(hoja):
    hoja.capitulo("01", "DEMOLICIONES")
    hoja.partida("01.01", "ud", "Desmontaje de carpintería", CANTIDAD="6,00",
                 PRECIO="45,20", IMPORTE="271,20")  # fmt: skip
    hoja.texto(*TEXTO_01_01)
    hoja.partida("01.02", "m2", "Demolición de solera", CANTIDAD="573,50", PRECIO="12,40",
                 IMPORTE="7.111,40")  # fmt: skip
    # El texto de 01.02 cruza de página
    hoja.texto(*TEXTO_01_02[:2])
    hoja.saltar_pagina()
    hoja.texto(*TEXTO_01_02[2:])
    hoja.total("01", "7.382,60")
    hoja.capitulo("02", "CUBIERTAS")
    hoja.capitulo("02.01", "Lucernarios")
    hoja.partida("02.01.01", "m2", "Lucernario de policarbonato", CANTIDAD="72,00",
                 PRECIO="1.234,56", IMPORTE="88.888,32")  # fmt: skip
    hoja.texto(*TEXTO_02_01_01)
    hoja.partida("02.01.02", "ml", "Canalón de chapa", CANTIDAD="80,00", PRECIO="18,75",
                 IMPORTE="1.500,00")  # fmt: skip
    hoja.texto("Canalón de chapa galvanizada de 0,8 mm.")
    hoja.total("02.01", "90.388,32")
    hoja.partida("02.02", "pa", "Ayudas de albañilería", CANTIDAD="1,00", PRECIO="600,00",
                 IMPORTE="600,00")  # fmt: skip
    hoja.total("02", "90.988,32")


def _resumen(primera, totales):
    hoja = Hoja("RESUMEN DE PRESUPUESTO", "RESUMEN", primera=primera)
    titulos = {"01": "DEMOLICIONES", "02": "CUBIERTAS"}
    for codigo, importe in totales.items():
        hoja.fila((X_CODIGO, codigo), (X_RESUMEN, titulos[codigo] + "." * 70),
                  cifras={"IMPORTE": importe, "%": "50,00"})  # fmt: skip
    hoja.fila((300, "PRESUPUESTO DE EJECUCIÓN MATERIAL"), cifras={"IMPORTE": "98.370,92"})
    return hoja.paginas


def libro(*, total_02="90.988,32") -> bytes:
    """Libro de 12 páginas: portada (1), memoria con una página que empieza por
    «PRESUPUESTO» suelta (2) y un anejo con «MANO DE OBRA (PRESUPUESTO)» (3-4), relleno (5),
    MEDICIONES (6-7), PRESUPUESTO (8-9), CUADRO DE DESCOMPUESTOS (10-11) y RESUMEN (12)."""
    paginas = [
        pagina_suelta("PROYECTO DE " + OBRA, "Documento 4: presupuesto"),
        pagina_suelta("PRESUPUESTO", "El presupuesto se ha calculado con precios de mercado."),
        pagina_suelta("MANO DE OBRA (PRESUPUESTO)", "Oficial 1ª   h   25,00"),
        pagina_suelta("MANO DE OBRA (PRESUPUESTO)", "Peón   h   20,00"),
        pagina_suelta("PLIEGO DE CONDICIONES", "Artículo 1."),
    ]
    mediciones = Hoja("MEDICIONES", "MEDICIONES", primera=1)
    _seccion_mediciones(mediciones)
    presupuesto = Hoja("PRESUPUESTO", "PRESUPUESTO", primera=1)
    _seccion_presupuesto(presupuesto)
    cuadro = [pagina_suelta("CUADRO DE DESCOMPUESTOS", "01.01 ud Desmontaje"),
              pagina_suelta("CUADRO DE DESCOMPUESTOS", "02.01.01 m2 Lucernario")]  # fmt: skip
    resumen = _resumen(1, {"01": "7.382,60", "02": total_02})
    return pdf(paginas + mediciones.paginas + presupuesto.paginas + cuadro + resumen)


def solo_mediciones() -> bytes:
    """Lo habitual cuando el cliente pide oferta: MEDICIONES sin precios (2 páginas)."""
    hoja = Hoja("MEDICIONES", "MEDICIONES")
    _seccion_mediciones(hoja)
    return pdf(hoja.paginas)


def combinada() -> bytes:
    """«PRESUPUESTO Y MEDICIONES»: el detalle y, al final de cada partida, la cantidad, el
    precio y el importe (2 páginas)."""
    hoja = Hoja("PRESUPUESTO Y MEDICIONES", "COMBINADA")
    hoja.capitulo("01", "DEMOLICIONES")
    hoja.partida("01.01", "ud", "Desmontaje de carpintería")
    hoja.texto(*TEXTO_01_01)
    hoja.detalle("Ventanas", UDS="4", PARCIALES="4,00")
    hoja.detalle("Puertas", UDS="2", PARCIALES="2,00")
    hoja.cifras(CANTIDAD="6,00", PRECIO="45,20", IMPORTE="271,20")
    hoja.partida("01.02", "m2", "Demolición de solera")
    hoja.texto(*TEXTO_01_02)
    hoja.detalle("Taller", UDS="1", LONGITUD="25,00", ANCHURA="20,00", PARCIALES="500,00")
    hoja.saltar_pagina()
    hoja.detalle("Almacén", UDS="1", LONGITUD="10,50", ANCHURA="7,00", PARCIALES="73,50")
    hoja.cifras(CANTIDAD="573,50", PRECIO="12,40", IMPORTE="7.111,40")
    hoja.total("01", "7.382,60")
    return pdf(hoja.paginas)


def escaneado(paginas=3) -> bytes:
    return pdf([[] for _ in range(paginas)])


def resumen_en_negrita() -> bytes:
    """PRESUPUESTO de una página donde el resumen va en negrita y, en la misma línea, empieza
    el texto largo en letra normal; una partida sin negrita y otra con toda la línea en
    negrita, como en otros programas."""
    hoja = Hoja("PRESUPUESTO", "PRESUPUESTO")
    hoja.capitulo("01", "ALBAÑILERÍA")

    def partida(codigo, unidad, negrita, normal, **cifras):
        celdas = [(X_CODIGO, codigo), (X_RESUMEN, unidad)]
        x = X_UNIDAD_RESUMEN
        if negrita:
            celdas.append((x, negrita, True))
            x += ancho(negrita) * 1.1 + 3
        if normal:
            celdas.append((x, normal))
        hoja.fila(*celdas, cifras=cifras)

    partida(
        "01.01",
        "m2",
        "Tabique de ladrillo hueco doble.",
        "Tabique de ladrillo cerámico",
        CANTIDAD="59,28",
        PRECIO="18,50",
        IMPORTE="1.096,68",
    )
    hoja.texto("hueco doble de 8 cm, recibido con mortero M-7,5.")
    partida(
        "01.02",
        "ud",
        "Ud. de remate p.p. de piezas",
        "Remate de huecos con",
        CANTIDAD="2,00",
        PRECIO="30,00",
        IMPORTE="60,00",
    )
    hoja.texto("piezas especiales.")
    partida(
        "01.03",
        "m2",
        "",
        "Guarnecido de yeso. Guarnecido de yeso de 15 mm",
        CANTIDAD="124,80",
        PRECIO="9,00",
        IMPORTE="1.123,20",
    )
    hoja.texto("maestreado en paredes.")
    partida(
        "01.04", "m2", "Enlucido de yeso fino", "", CANTIDAD="10,00", PRECIO="3,00", IMPORTE="30,00"
    )
    hoja.texto("Enlucido de yeso fino en techos.")
    return pdf(hoja.paginas)
