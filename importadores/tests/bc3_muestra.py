"""BC3 de presupuesto generados en el test, con datos inventados.

`generar(arbol)` escribe un BC3 (FIEBDC-3/2016, ANSI) a partir de una lista de capítulos y
partidas:

    {"capitulo": "01", "titulo": "Demoliciones", "hijos": [...]}
    {"codigo": "DEM010", "unidad": "m2", "resumen": "…", "precio": "8.50", "medicion": "12",
     "texto": "…", "lineas": [(tipo, comentario, uds, largo, ancho, alto), …],
     "total_m": "12", "descompuesto": [("MO1", "0.2"), ("MT1", "1.5")]}

El precio de cada capítulo es la suma de medición × precio de lo que cuelga de él.
"""

from decimal import ROUND_HALF_UP, Decimal

V = (
    r"~V|CONSTRUCTORA INVENTADA|FIEBDC-3/2016\01112026|Programa inventado 2.0|"
    r"Proyecto de ejemplo\|ANSI||2|||"
)
K = r"~K|2\2\2\3\2\2\2\2\EUR\|0\13\6\0\21|3\2\\3\3\\2\2\2\2\2\2\2\2\EUR\|"
RECURSOS = [r"~C|MO1|h|Oficial de primera|22.50|01012026|1|",
            r"~C|MT1|kg|Material inventado|1.10|01012026|3|"]  # fmt: skip
DESCOMPUESTO = [("MO1", "0.2"), ("MT1", "1.5")]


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


def generar(arbol, *, raiz="PRY##", titulo="Proyecto de ejemplo", tipo_informacion="2",
            con_descompuestos=True) -> bytes:  # fmt: skip
    cabecera = V.replace("||2|||", f"||{tipo_informacion}|||")
    lineas = [cabecera, K]
    total = sum((_importe(n) for n in arbol), Decimal(0))
    if raiz:
        lineas.append(f"~C|{raiz}||{titulo}|{total}|01112026|0|")
        hijos = "".join(f"{_codigo_d(n)}\\1\\1\\" for n in arbol)
        lineas.append(f"~D|{raiz}|{hijos}|")
    if con_descompuestos:
        lineas += RECURSOS

    def escribir(nodo, padre):
        if "capitulo" in nodo:
            codigo = f"{nodo['capitulo']}#"
            lineas.append(f"~C|{codigo}||{nodo['titulo']}|{_importe(nodo)}|01112026|0|")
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
                      f"{_num(nodo.get('precio'))}|01112026|0|")  # fmt: skip
        descompuesto = nodo.get("descompuesto", DESCOMPUESTO)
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


def _codigo_d(nodo):
    return f"{nodo['capitulo']}#" if "capitulo" in nodo else nodo["codigo"]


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
