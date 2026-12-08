"""PDF pequeños, con datos inventados, que imitan el libro de un proyecto: cabecera repetida en
cada página, cifras alineadas a la derecha con su columna, partidas que cruzan de página,
guiones de corte, números 1.234,56, subcapítulos, mediciones con detalle, un falso título y el
resumen con puntos de relleno.

Se escriben con demo/escritores.py (texto en Helvetica, una orden por celda).
"""

from demo import escritores
from demo.escritores import X_CODIGO, X_RESUMEN, X_UNIDAD_RESUMEN, ancho, pagina_suelta, pdf

OBRA = "REFORMA DE NAVE PARA TALLER EN POLÍGONO NORTE"
__all__ = ["X_CODIGO", "X_RESUMEN", "X_UNIDAD_RESUMEN", "ancho", "pagina_suelta", "pdf"]


class Hoja(escritores.Hoja):
    def __init__(self, titulo, tipo, *, primera=1):
        super().__init__(titulo, tipo, obra=OBRA, primera=primera)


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
