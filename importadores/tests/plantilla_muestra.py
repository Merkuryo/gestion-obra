"""Plantilla de cálculo de muestra con datos inventados, con el mismo formato de celdas que la
plantilla real y sus defectos (los que la app debe detectar y corregir).

Se genera en el momento con openpyxl: las celdas de datos llevan valores y las que sirven para
detectar los defectos llevan la fórmula (openpyxl no calcula, así que no guarda su valor).
"""

from demo import escritores

PARTIDAS = [
    # nombre, medición, MO/ud, materiales (nombre, precio, dto, consumo), fijaciones,
    # transportes, total K47
    ("PINTURA INTERIOR", 100, 2.1, [("Pintura plástica blanca", 3.0, 0, 0.25)], 0, 0, 400),
    ("ESMALTE METAL", 20, 12.9,
     [("Imprimación antioxidante", 8.0, 0.1, 0.2), ("Esmalte brillo", 10.0, 0, 0.15)],
     0.5, 0.25, 600),
    ("EFECTO PIZARRA", 10, 8.5,
     [("Ejecto pizarra", 11.0, 0, 0.1), ("pintura  plástica BLANCA", 3.0, 0, 0.05)], 0, 0, 300),
]  # fmt: skip
BIBLIOTECA = [("BARNIZ MADERA", 50, 15, [("Efecto pizarra", 11.0, 0, 0.12)], 0, 0, 999)]


def crear_plantilla(partidas=PARTIDAS, biblioteca=BIBLIOTECA, coste_dia_formula=True) -> bytes:
    """Con la fila duplicada de la macro en «RESUMEN PARTIDAS»."""
    return escritores.plantilla(partidas, biblioteca, coste_dia_formula=coste_dia_formula,
                                fila_duplicada=True)  # fmt: skip
