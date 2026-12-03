"""Lector del Excel del cliente (importadores/excel_cliente.py), con libros generados aquí con
openpyxl y datos inventados (importadores/tests/excel_muestra.py)."""

from decimal import Decimal as D

import pytest

from importadores import excel_cliente as ec
from importadores import pdf_cliente as pc
from importadores.tests import excel_muestra as m


def _leer(contenido, hoja=None):
    nombre = hoja or ec.abrir(contenido)[0]
    datos = ec.leer_hoja(contenido, nombre)
    fila = ec.detectar_cabecera(datos.filas)
    columnas = ec.proponer_columnas(datos.filas[fila])
    return datos, fila, columnas, ec.interpretar(datos, fila, columnas)


def _por_codigo(lectura):
    return {e.codigo: e for e in lectura.elementos}


@pytest.mark.parametrize("cabecera, campo", [
    ("Código", "codigo"), ("CÓD.", "codigo"), ("Nº", "codigo"), ("Ud.", "unidad"),
    ("Unidad de medida", "unidad"), ("Resumen", "resumen"), ("Descripción", "descripcion"),
    ("Texto largo", "texto"), ("Medición", "medicion"), ("CANTIDAD", "medicion"),
    ("Precio unitario (€)", "precio"), ("P.U.", "precio"), ("Importe total", "importe"),
    ("Nº Uds.", "uds"), ("Longitud", "largo"), ("Anchura", "ancho"), ("Altura", "alto"),
    ("Parciales", "parcial"), ("Medición total m2", "medicion"), ("Fecha", None), ("", None),
])  # fmt: skip
def test_campo_por_el_nombre_de_la_cabecera(cabecera, campo):
    assert ec.campo_de(ec.normalizar_cabecera(cabecera)) == campo


def test_descripcion_es_el_resumen_o_el_texto_largo():
    assert ec.proponer_columnas(["Código", "Descripción", "Ud", "Cantidad"]) == {
        "codigo": 0, "resumen": 1, "unidad": 2, "medicion": 3}  # fmt: skip
    assert ec.proponer_columnas(["Código", "Resumen", "Descripción"])["texto"] == 2


def test_cabecera_debajo_de_filas_de_titulo_y_celdas_combinadas():
    datos, fila, columnas, lectura = _leer(m.presupuesto())
    assert fila == 3  # la fila 4 de la hoja
    assert columnas == {"codigo": 0, "unidad": 1, "resumen": 2, "texto": 3, "medicion": 4,
                        "precio": 5, "importe": 6}  # fmt: skip
    assert datos.filas[0][0] == "PRESUPUESTO DE EJECUCIÓN MATERIAL"  # la celda combinada


def test_capitulos_partidas_numeros_como_texto_y_formulas():
    _, _, _, lectura = _leer(m.presupuesto())
    tipos = [(e.tipo, e.codigo) for e in lectura.elementos]
    assert tipos == [("capitulo", "01"), ("partida", "01.01"), ("partida", "01.02"),
                     ("capitulo", "02"), ("partida", "02.01"), ("partida", "02.02")]  # fmt: skip
    p = _por_codigo(lectura)
    assert (p["01.01"].unidad, p["01.01"].medicion, p["01.01"].precio) == ("m³", "100", "12.5")
    assert p["01.01"].texto.startswith("Excavación en zanja en terreno compacto")
    assert p["01.02"].unidad == "m²"  # «M2»
    # «1.234,56» y «1,50» escritos como texto; el importe es una fórmula con su valor
    assert (p["02.01"].medicion, p["02.01"].precio, p["02.01"].importe) == (
        "1234.56", "1.50", "1851.84")  # fmt: skip
    assert p["02.02"].precio == "551.26"  # «551.26» como texto: punto decimal sin ambigüedad
    assert (p["01.01"].fila, p["02.02"].fila) == (6, 10)
    assert lectura.totales_capitulo == {"01": "1500", "02": "2403.1"}  # «Total…» no es partida
    assert lectura.con_precios and lectura.origen_totales == "fila"


def test_importes_que_no_cuadran():
    _, _, _, lectura = _leer(m.presupuesto(importe_02=2500))
    elementos = [vars(e) for e in lectura.elementos]
    elementos[2]["importe"] = "300"  # 01.02: 50 × 5 = 250
    revision = pc.revisar(elementos, totales_capitulo=lectura.totales_capitulo,
                          origen_totales="fila")  # fmt: skip
    assert ("El importe del documento (300,00) no es medición × precio (250,00)."
            in revision.avisos[2])  # fmt: skip
    assert revision.avisos[3] == ["La suma de sus partidas (2.403,10) no cuadra con su fila en el "
                                  "Excel (2.500,00)."]  # fmt: skip
    # 01: 1.250 + 300 no es su fila (1.500); 02: 2.403,10 no es 2.500
    cuadres = {c.codigo: (c.cuadra, c.origen) for c in revision.cuadres}
    assert cuadres == {"01": (False, "fila"), "02": (False, "fila")}


def test_lineas_de_medicion_y_texto_que_sigue():
    _, _, columnas, lectura = _leer(m.con_detalle())
    assert {"comentario", "uds", "largo", "ancho", "alto", "parcial"} <= set(columnas)
    p = _por_codigo(lectura)
    assert [d["comentario"] for d in p["03.01"].detalle] == ["Baño 1", "Baño 2"]
    assert p["03.01"].detalle[1]["parcial"] == "15.0"  # sin parcial: 1 × 6 × 2,5
    # Sin medición: la suma de las líneas, con aviso; el texto sigue en otra fila
    assert (p["03.02"].medicion, p["03.02"].medicion_de_detalle) == ("25", True)
    assert p["03.02"].detalle[1]["largo"] == "2.5"  # «2,5» como texto
    assert p["03.02"].texto == "Guarnecido de yeso maestreado en paredes y techos."
    revision = pc.revisar([vars(e) for e in lectura.elementos])
    indices = {e.codigo: i for i, e in enumerate(lectura.elementos)}
    assert revision.avisos[indices["03.02"]] == [
        "Sin medición en el documento: se toma la suma de sus líneas de medición (25,000)."
    ]
    # Medición y detalle que no cuadran: avisa y manda la medición del Excel
    assert revision.avisos[indices["03.03"]] == [
        "Las líneas de medición suman 8,000: se importa la medición de la partida."
    ]
    assert p["03.03"].medicion == "10"
    assert revision.avisos[indices["03.01"]] == []


def test_varias_hojas_propone_la_de_las_partidas():
    contenido = m.varias_hojas()
    assert ec.abrir(contenido) == ["Portada", "Resumen", "Partidas"]
    assert [(h["nombre"], h["partidas"], h["mas"]) for h in ec.resumen_hojas(contenido)] == [
        ("Portada", 0, False), ("Resumen", 0, False), ("Partidas", 2, False)]  # fmt: skip


def test_hecho_a_mano_sin_codigos_se_numeran_por_capitulo():
    _, _, columnas, lectura = _leer(m.a_mano())
    assert columnas == {"resumen": 0, "unidad": 1, "medicion": 2}
    resumen = [(e.tipo, e.codigo, e.resumen, e.medicion) for e in lectura.elementos]
    assert resumen == [("capitulo", "01", "CIMENTACIÓN", ""),
                       ("partida", "01.01", "Hormigón de limpieza", "4.5"),
                       ("partida", "01.02", "Zapatas de hormigón armado", "12"),
                       ("capitulo", "02", "ESTRUCTURA", ""),
                       ("partida", "02.01", "Forjado unidireccional", "140")]  # fmt: skip
    # Un solo aviso arriba, ninguno por fila
    assert lectura.avisos == [ec.SIN_CODIGOS]
    assert all(e.avisos_lectura == [] for e in lectura.elementos)
    assert not lectura.con_precios
    assert pc.padres([vars(e) for e in lectura.elementos]) == [None, 0, 0, None, 3]


def test_sin_codigos_ni_capitulos_y_mas_de_99_partidas():
    filas = [["Descripción", "Ud", "Cantidad"]] + [[f"Partida {i}", "ud", 1] for i in range(120)]
    _, _, _, lectura = _leer(m.libro({"H": filas}))
    codigos = [e.codigo for e in lectura.elementos]
    assert codigos[:2] == ["001", "002"] and codigos[-1] == "120"
    filas = [["Descripción", "Ud", "Cantidad"], ["Uno", "ud", 1], ["Dos", "ud", 2]]
    _, _, _, lectura = _leer(m.libro({"H": filas}))
    assert [e.codigo for e in lectura.elementos] == ["01", "02"]


def test_codigos_que_faltan_en_algunas_filas_avisan_en_cada_una():
    filas = [m.CABECERA, ["01", None, "VARIOS"], ["01.01", "ud", "Con código", None, 1],
             [None, "ud", "Sin código", None, 2], [None, None, "OTROS"]]  # fmt: skip
    _, _, _, lectura = _leer(m.libro({"H": filas}))
    assert [(e.codigo, e.avisos_lectura) for e in lectura.elementos] == [
        ("01", []), ("01.01", []), ("", ["Partida sin código."]),
        ("", ["Capítulo sin código."])]  # fmt: skip
    assert lectura.avisos == []


def test_formula_sin_valor_calculado():
    datos, _, _, lectura = _leer(m.formula_sin_valor())
    assert datos.sin_valor == {(1, 4)}
    partida = lectura.elementos[0]
    assert partida.medicion == ""
    assert partida.avisos_lectura == ["Fórmula sin valor en medición."]
    assert lectura.avisos == [
        "1 celda de la columna Medición (E2) es una fórmula sin valor guardado: abre el Excel en "
        "tu hoja de cálculo, guárdalo y súbelo otra vez (si no, esas cifras quedan vacías)."
    ]


def test_formulas_sin_valor_un_solo_aviso_por_columna_y_no_si_no_se_usa():
    filas = [m.CABECERA] + [[f"01.0{i}", "ud", "P", None, 2, 10, f"=E{i + 1}*F{i + 1}"]
                            for i in range(1, 9)]  # fmt: skip
    datos = ec.leer_hoja(m.libro({"H": filas}), "H")
    columnas = ec.proponer_columnas(datos.filas[0])
    lectura = ec.interpretar(datos, 0, columnas)
    assert lectura.avisos == [
        "8 celdas de la columna Importe (G2–G9) son fórmulas sin valor guardado: abre el Excel en "
        "tu hoja de cálculo, guárdalo y súbelo otra vez (si no, esas cifras quedan vacías)."
    ]
    assert {tuple(e.avisos_lectura) for e in lectura.elementos} == {
        ("Fórmula sin valor en importe.",)
    }
    # Con la columna del importe desmarcada, nada
    sin_importe = {c: j for c, j in columnas.items() if c != "importe"}
    lectura = ec.interpretar(datos, 0, sin_importe)
    assert lectura.avisos == [] and all(not e.avisos_lectura for e in lectura.elementos)


def test_una_sola_columna_de_texto_largo_resumen_es_la_primera_frase():
    largo = (
        "Ud. de tabique de ladrillo hueco doble incluso p.p. de mermas y roturas. Recibido "
        "con mortero de cemento M-7,5, replanteo, nivelación y aplomado, según el proyecto."
    )
    corto = "Pintura plástica lisa en paredes. Dos manos."
    sin_punto = "Alicatado con azulejo cerámico " * 6
    filas = [["Código", "Descripción", "Ud", "Cantidad"], ["01.01", largo, "m2", 10],
             ["01.02", corto, "m2", 5], ["01.03", sin_punto, "m2", 1]]  # fmt: skip
    _, _, _, lectura = _leer(m.libro({"H": filas}))
    p = _por_codigo(lectura)
    # Ni «Ud.» ni «p.p.» cortan la frase
    assert p["01.01"].resumen == ("Ud. de tabique de ladrillo hueco doble incluso p.p. de mermas "
                                  "y roturas.")  # fmt: skip
    assert p["01.01"].texto == largo
    assert (p["01.02"].resumen, p["01.02"].texto) == (corto, "")  # 120 o menos: tal cual
    assert len(p["01.03"].resumen) <= 120 and p["01.03"].resumen.endswith("…")
    assert p["01.03"].texto == sin_punto.strip()


def test_filas_alrededor_de_la_cabecera_con_numeros_en_formato_de_espana():
    datos = ec.leer_hoja(m.presupuesto(), "Presupuesto")
    filas = {f["numero"]: f["celdas"] for f in ec.muestra(datos, 3)}
    assert filas[6][4:7] == ["100", "12,5", "1.250"]
    assert filas[9][4:7] == ["1.234,56", "1,50", "1.851,84"]  # texto tal cual; fórmula, valor


def test_numero_ambiguo_y_texto_que_no_es_numero():
    contenido = m.libro({"H": [m.CABECERA, ["01.01", "ud", "Uno", None, "1.234", "abc", None]]})
    _, _, _, lectura = _leer(contenido)
    avisos = lectura.elementos[0].avisos_lectura
    assert avisos[0].startswith("Medición: «1.234» puede ser 1,234 o 1234")
    assert avisos[1].startswith("Precio: No se entiende el número «abc»")
    assert (lectura.elementos[0].medicion, lectura.elementos[0].precio) == ("", "")


def test_filas_vacias_resumen_largo_y_cifras_antes_de_la_primera_partida():
    largo = "Partida con un resumen muy largo " * 12
    contenido = m.libro({"H": [m.CABECERA, [None, None, None, None, 5], [], [None] * 7,
                               ["01.01", "ud", largo, None, 1, 2, 2]]})  # fmt: skip
    _, _, _, lectura = _leer(contenido)
    partida = lectura.elementos[0]
    assert len(partida.resumen) <= 120 and partida.resumen.endswith("…")
    assert partida.texto == largo.strip()
    assert lectura.avisos == ["1 fila con cifras antes de la primera partida: no se leen."]


def test_mapeo_guardado_por_cabecera_aunque_cambien_de_sitio():
    datos = ec.leer_hoja(m.presupuesto(), "Presupuesto")
    guardado = ec.cabeceras(datos, 3, {"codigo": 0, "unidad": 1, "medicion": 4})
    assert guardado == {"codigo": {"cabecera": "codigo", "texto": "Código", "letra": "A"},
                        "unidad": {"cabecera": "ud", "texto": "Ud", "letra": "B"},
                        "medicion": {"cabecera": "medicion", "texto": "Medición",
                                     "letra": "E"}}  # fmt: skip
    assert ec.cabecera_para_ver(guardado["medicion"]) == "Medición"
    otra = ["Ud", "Medición", "Código", "Resumen"]
    nuevo = ec.leer_hoja(m.libro({"P": [["Título"], otra]}), "P")
    assert ec.casar_mapeo(nuevo, guardado, 3) == (1, {"codigo": 2, "unidad": 0, "medicion": 1}, [])
    # Cabeceras cambiadas: dice cuáles faltan
    cambiada = ec.leer_hoja(m.libro({"P": [["Ref.", "Unidad", "Cantidad"]]}), "P")
    assert ec.casar_mapeo(cambiada, guardado, 3)[2] == ["codigo", "unidad", "medicion"]


def test_xls_antiguo_y_fichero_que_no_es_excel():
    with pytest.raises(ec.ExcelAntiguo, match=r"Excel antiguo \(\.xls\)"):
        ec.abrir(m.xls_antiguo())
    with pytest.raises(ec.ExcelIlegible, match="no es un Excel"):
        ec.abrir(b"%PDF-1.4")
    with pytest.raises(ec.ExcelIlegible, match="dañado"):
        ec.abrir(b"PK\x03\x04roto")


def test_texto_y_numero_de_las_celdas():
    assert ec.texto(12.0) == "12" and ec.texto(1.1) == "1.1" and ec.texto(None) == ""
    assert ec.numero(59.279999999999994) == D("59.28") and ec.numero(3) == D(3)
    assert ec.numero("1.234,56") == D("1234.56") and ec.numero("  ") is None
    with pytest.raises(ValueError):
        ec.numero(True)
    assert ec.letra(0) == "A" and ec.letra(27) == "AB"
