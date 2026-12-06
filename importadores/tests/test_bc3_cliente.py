"""El BC3 del cliente pasado a la lectura común (importadores/bc3_cliente.py), con BC3 generados
en el test (importadores/tests/bc3_muestra.py, datos inventados)."""

import pytest

from importadores import bc3_cliente as bc
from importadores import pdf_cliente
from importadores.tests import bc3_muestra as m


def _leer(arbol=None, **opciones):
    lectura, descompuestos = bc.leer(m.generar(arbol or m.arbol_base(), **opciones))
    return lectura.como_dict(), descompuestos


def _partida(lectura, codigo):
    return next(e for e in lectura["elementos"] if e["codigo"] == codigo)


def _una(**partida):
    datos = {"codigo": "P01", "unidad": "m2", "resumen": "Partida inventada", "precio": "10",
             "medicion": "5", **partida}  # fmt: skip
    return [{"capitulo": "01", "titulo": "Único", "hijos": [datos]}]


def test_arbol_con_capitulos_subcapitulos_y_partidas_en_orden():
    lectura, descompuestos = _leer()
    filas = [(e["tipo"], e["codigo"], e["resumen"], e["nivel"]) for e in lectura["elementos"]]
    assert filas == [
        ("capitulo", "01", "Demoliciones", 1),
        ("partida", "DEM010", "Demolición de tabique", 2),
        ("partida", "DEM020", "Desmontaje de puerta", 2),
        ("capitulo", "02", "Albañilería", 1),
        ("capitulo", "02.01", "Tabiques", 2),
        ("partida", "ALB010", "Tabique de ladrillo hueco", 3),
        ("partida", "ALB020", "Enlucido de yeso", 2),
    ]
    # ALB020 viene detrás del subcapítulo, pero cuelga del capítulo 02 (lo dice el árbol)
    assert pdf_cliente.padres(lectura["elementos"]) == [None, 0, 0, None, 3, 4, 3]
    assert descompuestos == 2 and lectura["avisos"] == []


def test_partida_con_medicion_precio_texto_y_lineas_de_medicion():
    lectura, _ = _leer()
    e = _partida(lectura, "DEM010")
    assert (e["unidad"], e["medicion"], e["precio"]) == ("m2", "12.5", "8.50")
    assert e["texto"].startswith("Demolición de tabique de ladrillo con medios manuales")
    assert e["detalle"] == [
        {"comentario": "Planta baja", "uds": "2", "largo": "3", "ancho": "", "alto": "2",
         "parcial": "12"},
        {"comentario": "Planta primera", "uds": "1", "largo": "0.5", "ancho": "", "alto": "1",
         "parcial": "0.5"},
    ]  # fmt: skip
    assert _partida(lectura, "DEM020")["detalle"] == []


def test_totales_por_capitulo_y_de_la_raiz_cuadran():
    lectura, _ = _leer()
    assert lectura["totales_capitulo"] == {"01": "206.25", "02": "1478.00", "02.01": "582.00"}
    assert lectura["total_resumen"] == "1684.25" and lectura["origen_totales"] == "bc3"
    revision = pdf_cliente.revisar(lectura["elementos"],
                                   totales_capitulo=lectura["totales_capitulo"],
                                   origen_totales="bc3")  # fmt: skip
    assert all(c.cuadra for c in revision.cuadres) and len(revision.cuadres) == 3
    assert revision.filas_con_aviso == 0 and revision.total_calculado == "1684.25"


def test_medicion_del_m_que_no_cuadra_con_la_de_la_partida():
    lectura, _ = _leer(_una(medicion="5", total_m="6", lineas=[("", "Zona", "6", "", "", "")]))
    e = _partida(lectura, "P01")
    assert e["medicion"] == "5"
    assert e["avisos_lectura"] == ["Su medición (~M) dice 6,000: se importa la de la partida en "
                                   "su capítulo (5,000)."]  # fmt: skip
    avisos = pdf_cliente.revisar(lectura["elementos"]).avisos[1]
    assert "Las líneas de medición suman 6,000: se importa la medición de la partida." in avisos


def test_sin_rendimiento_en_el_capitulo_se_toma_el_total_del_m():
    datos = m.generar(_una(medicion="7.25", total_m="7.25")).decode("cp1252")
    datos = datos.replace("P01\\1\\7.25\\", "P01\\1\\\\")  # ~D sin rendimiento
    lectura, _ = bc.leer(datos.encode("cp1252"))
    e = lectura.elementos[1]
    assert (e.medicion, e.avisos_lectura) == ("7.25", [])


def test_subtotales_y_formulas_del_m():
    lineas = [("", "Zona A", "2", "3", "", ""), ("", "Zona B", "1", "4", "", ""),
              ("1", "planta baja", "", "", "", ""), ("", "Zona C", "1", "5", "", ""),
              ("2", "", "", "", "", ""), ("3", "a*b+2", "", "", "", "")]  # fmt: skip
    lectura, _ = _leer(_una(medicion="15", lineas=lineas))
    detalle = _partida(lectura, "P01")["detalle"]
    assert detalle[2] == {"comentario": "Subtotal: planta baja", "parcial": "10", "subtotal": True}
    assert detalle[4] == {"comentario": "Subtotal", "parcial": "15", "subtotal": True}
    assert detalle[5] == {"comentario": "Fórmula: a*b+2"}
    # los subtotales no se suman otra vez: 6 + 4 + 5 = 15, sin aviso
    assert pdf_cliente.revisar(lectura["elementos"]).avisos[1] == []


def test_codigo_repetido_en_dos_capitulos():
    arbol = _una()
    arbol.append({"capitulo": "02", "titulo": "Otro", "hijos": [
        {"codigo": "P01", "unidad": "m2", "resumen": "Partida inventada", "precio": "10",
         "medicion": "3"}]})  # fmt: skip
    lectura, _ = _leer(arbol)
    medidas = [e["medicion"] for e in lectura["elementos"] if e["tipo"] == "partida"]
    assert medidas == ["5", "3"]
    avisos = pdf_cliente.revisar(lectura["elementos"]).avisos
    assert "Código repetido en el documento." in avisos[1] and avisos[3][-1] == avisos[1][-1]


def test_partida_sin_precio_y_sin_descompuestos():
    lectura, descompuestos = _leer(_una(precio=None), con_descompuestos=False)
    assert descompuestos == 0 and not lectura["con_precios"]
    assert _partida(lectura, "P01")["precio"] == ""


def test_sin_raiz_se_monta_desde_los_capitulos():
    lectura, _ = _leer(raiz="")
    assert [e["codigo"] for e in lectura["elementos"]][:3] == ["01", "DEM010", "DEM020"]
    assert lectura["total_resumen"] == ""
    assert any("No hay concepto raíz" in a for a in lectura["avisos"])


def test_un_banco_de_precios_no_es_un_presupuesto():
    datos = m.generar(_una(medicion="1"), tipo_informacion="1")  # rendimiento 1 y sin ~M
    with pytest.raises(bc.NoEsPresupuesto, match="impórtalo en Banco de precios"):
        bc.leer(datos)


def test_fichero_que_no_es_bc3():
    with pytest.raises(bc.Bc3Ilegible, match="No se puede leer el BC3"):
        bc.leer(b"esto no es un BC3")


@pytest.mark.parametrize(("inicio", "es"), [
    (b"~V|EMPRESA|FIEBDC-3/2016|", True), (b"\xef\xbb\xbf\r\n~V|X|", True),
    (b"~K|2\\2|", True), (b"%PDF-1.7", False), (b"PK\x03\x04", False), (b"~", False),
])  # fmt: skip
def test_reconoce_un_bc3_por_el_principio(inicio, es):
    assert bc.es_bc3(inicio) is es


def _con_sueltos(*codigos):
    """El BC3 base con conceptos que no cuelgan de ningún sitio."""
    sueltos = "".join(f"~C|{c}|h|Concepto suelto|18|01012026|1|\r\n" for c in codigos)
    return m.presupuesto().replace(b"~C|MO1|", sueltos.encode("cp1252") + b"~C|MO1|", 1)


def test_conceptos_que_no_se_usan_se_nombran():
    lectura, _ = bc.leer(_con_sueltos("MO.AYU"))
    avisos = lectura.como_dict()["avisos"]
    assert avisos[0] == ("El BC3 trae 1 concepto que no se usa en el presupuesto (MO.AYU); no "
                         "se importa.")  # fmt: skip
    assert not any("cuelga" in a for a in avisos)
    lectura, _ = bc.leer(_con_sueltos("MO.AYU", "MT.ARE"))
    assert lectura.como_dict()["avisos"][0] == (
        "El BC3 trae 2 conceptos que no se usan en el presupuesto (MO.AYU, MT.ARE); no se "
        "importan.")  # fmt: skip
    # los descompuestos de las partidas sí se usan
    assert all("MO1" not in a for a in lectura.como_dict()["avisos"])


def test_se_nombran_como_mucho_diez_conceptos_sueltos():
    codigos = [f"S{n:02d}" for n in range(12)]
    aviso = bc.leer(_con_sueltos(*codigos))[0].como_dict()["avisos"][0]
    assert aviso.startswith("El BC3 trae 12 conceptos") and "S09…); no se importan." in aviso
    assert "S10" not in aviso


@pytest.mark.parametrize(("calculado", "documento", "partidas", "cuadra", "redondeo"), [
    ("100.00", "100.00", 1, True, ""),
    ("100.01", "100.00", 1, True, "0,01"),
    ("100.02", "100.00", 1, False, ""),
    ("14971.52", "14971.51", 4, True, "0,01"),
    ("100.00", "100.04", 4, True, "0,04"),
    ("100.00", "100.05", 4, False, ""),
])  # fmt: skip
def test_cuadra_con_redondeo_de_hasta_un_centimo_por_partida(calculado, documento, partidas,
                                                              cuadra, redondeo):  # fmt: skip
    c = pdf_cliente.Cuadre(0, "01", "Capítulo", calculado, documento, "bc3", partidas)
    assert (c.cuadra, c.redondeo) == (cuadra, redondeo)


def test_el_total_cuadra_con_la_misma_regla_que_los_capitulos():
    elementos = bc.leer(m.presupuesto())[0].como_dict()["elementos"]
    revision = pdf_cliente.revisar(elementos, totales_resumen={})
    assert revision.total_partidas == 4
    assert revision.cuadre_total("1684.26").redondeo == "0,01"
    assert revision.cuadre_total("1684.29").cuadra
    assert not revision.cuadre_total("1684.30").cuadra
    assert revision.cuadre_total("") is None
