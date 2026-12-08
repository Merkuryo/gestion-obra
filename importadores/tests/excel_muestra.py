"""Libros de Excel de muestra para los tests, generados con openpyxl y con datos inventados.

Se escriben con demo/escritores.py (`con_valores` pone el valor calculado de las fórmulas).
"""

from demo.escritores import con_valores, libro

__all__ = ["con_valores", "libro"]

CABECERA = ["Código", "Ud", "Resumen", "Descripción", "Medición", "Precio", "Importe"]


def presupuesto(*, importe_02=2403.1, cabecera=None, hoja="Presupuesto") -> bytes:
    """Como la exportación de un programa de presupuestos: dos filas de título (una combinada),
    cabecera en la fila 4, capítulos con su importe, partidas con texto largo, números como
    texto («1.234,56», «18.5») y una fórmula con su valor calculado (G8)."""
    filas = [
        ["PRESUPUESTO DE EJECUCIÓN MATERIAL"],
        ["Obra: Nave de ejemplo en polígono inventado"],
        [],
        cabecera or CABECERA,
        ["01", None, "MOVIMIENTO DE TIERRAS", None, None, None, 1500],
        ["01.01", "m3", "Excavación en zanja", "Excavación en zanja en terreno compacto, con "
         "medios mecánicos y carga sobre camión.", 100, 12.5, 1250],
        ["01.02", "M2", "Refino de taludes", None, 50, 5, 250],
        ["02", None, "ALBAÑILERÍA", None, None, None, importe_02],
        ["02.01", "m2", "Tabique de ladrillo", "Tabique de ladrillo hueco doble de 7 cm.",
         "1.234,56", "1,50", "=E9*F9"],
        ["02.02", "ud", "Ayudas a instalaciones", None, 1, "551.26", 551.26],
        [],
        ["", None, "Total presupuesto", None, None, None, 3903.1],
    ]  # fmt: skip
    contenido = libro({hoja: filas}, combinar={hoja: ["A1:G1"]})
    return con_valores(contenido, {"G9": "1851.84"})


DETALLE = ["Código", "Ud", "Resumen", "Comentario", "Uds", "Largo", "Ancho", "Alto", "Parcial",
           "Cantidad", "Precio", "Importe"]  # fmt: skip


def con_detalle() -> bytes:
    """Partidas con sus líneas de medición debajo; una sin medición (se suma el detalle), otra
    con medición que no cuadra con su detalle y texto largo que sigue en otra fila."""
    filas = [
        DETALLE,
        ["03", None, "REVESTIMIENTOS"],
        ["03.01", "m2", "Alicatado de baños", None, None, None, None, None, None, 30, 20, 600],
        [None, None, None, "Baño 1", 2, 3, None, 2.5, 15],
        [None, None, None, "Baño 2", 1, 6, None, 2.5],
        ["03.02", "m2", "Guarnecido de yeso", None, None, None, None, None, None, None, 9, None],
        [None, None, "Guarnecido de yeso maestreado en paredes y techos."],
        [None, None, None, "Salón", 1, 5, 4, None, 20],
        [None, None, None, "Pasillo", 1, "2,5", 2, None, 5],
        ["03.03", "m2", "Pintura plástica", None, None, None, None, None, None, 10, 4, 40],
        [None, None, None, "Fachada", 1, 4, None, 2, 8],
    ]  # fmt: skip
    return libro({"Mediciones": filas})


def varias_hojas() -> bytes:
    """Una portada, un resumen y las partidas en la tercera hoja."""
    return libro({
        "Portada": [["Proyecto de ejemplo"], ["Fecha", "01/01/2027"]],
        "Resumen": [["Capítulo", "Importe"], ["01", 1500], ["02", 2403.1]],
        "Partidas": [CABECERA, ["01", None, "VARIOS"],
                     ["01.01", "ud", "Partida uno", None, 2, 10, 20],
                     ["01.02", "ud", "Partida dos", None, 3, 10, 30]],
    })  # fmt: skip


def a_mano() -> bytes:
    """Hecho a mano: capítulos sin código en mayúsculas, partidas sin código y sin precios."""
    return libro({"Hoja1": [
        ["Descripción", "Unidad", "Cantidad"],
        ["CIMENTACIÓN"],
        ["Hormigón de limpieza", "m3", 4.5],
        ["Zapatas de hormigón armado", "m3", 12],
        ["ESTRUCTURA"],
        ["Forjado unidireccional", "m2", 140],
    ]})  # fmt: skip


def formula_sin_valor() -> bytes:
    """Una medición con fórmula que no se ha calculado nunca."""
    return libro({"Presupuesto": [CABECERA, ["01.01", "ud", "Partida", None, "=2*3", 10, 60]]})


def xls_antiguo() -> bytes:
    """El principio de un .xls (formato de 1997-2003)."""
    return b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 504
