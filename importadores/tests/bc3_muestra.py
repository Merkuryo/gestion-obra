"""BC3 de presupuesto generados en el test, con datos inventados.

`generar(arbol)` escribe un BC3 (FIEBDC-3/2016, ANSI) a partir de una lista de capítulos y
partidas:

    {"capitulo": "01", "titulo": "Demoliciones", "hijos": [...]}
    {"codigo": "DEM010", "unidad": "m2", "resumen": "…", "precio": "8.50", "medicion": "12",
     "texto": "…", "lineas": [(tipo, comentario, uds, largo, ancho, alto), …],
     "total_m": "12", "descompuesto": [("MO1", "0.2"), ("MT1", "1.5")]}

El precio de cada capítulo es la suma de medición × precio de lo que cuelga de él.
"""

from demo import escritores

PROPIETARIO, PROGRAMA, TITULO = (
    "CONSTRUCTORA INVENTADA",
    "Programa inventado 2.0",
    "Proyecto de ejemplo",
)
RECURSOS = [("MO1", "h", "Oficial de primera", "22.50", "mano_obra"),
            ("MT1", "kg", "Material inventado", "1.10", "material")]  # fmt: skip
DESCOMPUESTO = [("MO1", "0.2"), ("MT1", "1.5")]


def generar(arbol, *, raiz="PRY##", titulo=TITULO, tipo_informacion="2",
            con_descompuestos=True) -> bytes:  # fmt: skip
    return escritores.bc3(arbol, recursos=RECURSOS, descompuesto_defecto=DESCOMPUESTO, raiz=raiz,
                          titulo=titulo, propietario=PROPIETARIO, programa=PROGRAMA,
                          tipo_informacion=tipo_informacion,
                          con_descompuestos=con_descompuestos)  # fmt: skip


def arbol_base():
    """Dos capítulos (uno con subcapítulo), cuatro partidas, una con líneas de medición."""
    return [
        {"capitulo": "01", "titulo": "Demoliciones", "hijos": [
            {"codigo": "DEM010", "unidad": "m2", "resumen": "Demolición de tabique",
             "precio": "8.50", "medicion": "12.5", "texto": "Demolición de tabique de "
             "ladrillo con medios manuales, incluso carga de escombros.",
             "lineas": [("", "Planta baja", "2", "3", "", "2"),
                        ("", "Planta primera", "1", "0.5", "", "1")]},
            {"codigo": "DEM020", "unidad": "ud", "resumen": "Desmontaje de puerta",
             "precio": "25", "medicion": "4"},
        ]},
        {"capitulo": "02", "titulo": "Albañilería", "hijos": [
            {"capitulo": "02.01", "titulo": "Tabiques", "hijos": [
                {"codigo": "ALB010", "unidad": "m2", "resumen": "Tabique de ladrillo hueco",
                 "precio": "19.40", "medicion": "30"},
            ]},
            {"codigo": "ALB020", "unidad": "m2", "resumen": "Enlucido de yeso",
             "precio": "11.20", "medicion": "80"},
        ]},
    ]  # fmt: skip


def presupuesto(**opciones) -> bytes:
    return generar(arbol_base(), **opciones)
