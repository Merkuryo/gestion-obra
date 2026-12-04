"""Lector del PDF del cliente con PDF propios e inventados (importadores/tests/pdf_muestra.py)."""

from decimal import Decimal as D

import pytest

from importadores import pdf_cliente as pc
from importadores import pdf_fichero as pf
from importadores.tests import pdf_muestra


def _leer(contenido, elegidas):
    return pc.leer(pf.paginas(contenido, elegidas)).como_dict()


def _libro(**kwargs):
    contenido = pdf_muestra.libro(**kwargs)
    primeras, _ = pf.recorrer_paginas(contenido)
    secciones = pc.detectar_secciones(primeras)
    elegidas = [(n, s.clase) for s in secciones if s.clase in pc.SE_LEEN
                for n in range(s.desde, s.hasta + 1)]  # fmt: skip
    return _leer(contenido, elegidas)


def _por_codigo(lectura):
    return {e["codigo"]: e for e in lectura["elementos"]}


def _revisar(lectura, **kwargs):
    return pc.revisar(lectura["elementos"], totales_resumen=lectura["totales_resumen"],
                      totales_capitulo=lectura["totales_capitulo"], **kwargs)  # fmt: skip


# ── Títulos y secciones ────────────────────────────────────────────────────────


@pytest.mark.parametrize("texto, esperado", [
    ("MEDICIONES", ("MEDICIONES", pc.MEDICIONES)),
    ("Presupuesto y mediciones", ("PRESUPUESTO Y MEDICIONES", pc.COMBINADA)),
    ("MEDICIONES Y PRESUPUESTO", ("MEDICIONES Y PRESUPUESTO", pc.COMBINADA)),
    ("Cuadro de precios nº 1", ("CUADRO DE PRECIOS N1", pc.CUADRO)),
    ("CUADRO DE PRECIOS Nº2", ("CUADRO DE PRECIOS N2", pc.CUADRO)),
    ("RESUMEN DE PRESUPUESTO", ("RESUMEN DE PRESUPUESTO", pc.RESUMEN)),
    ("MANO DE OBRA (PRESUPUESTO)", None),
    ("Presupuesto de ejecución material", None),
])  # fmt: skip
def test_titulos(texto, esperado):
    assert pc.titulo_de(texto) == esperado


def test_secciones_del_libro_sin_falsos_titulos():
    primeras, sin_texto = pf.recorrer_paginas(pdf_muestra.libro())
    assert len(primeras) == 12 and sin_texto == []
    assert primeras[2] == "MANO DE OBRA (PRESUPUESTO)"
    secciones = pc.detectar_secciones(primeras)
    # La página 2 empieza por «PRESUPUESTO» pero está sola; las 3-4 son de un anejo. El
    # RESUMEN ocupa una página, pero va justo detrás de otra sección.
    assert [(s.titulo, s.clase, s.desde, s.hasta) for s in secciones] == [
        ("MEDICIONES", pc.MEDICIONES, 6, 7),
        ("PRESUPUESTO", pc.PRESUPUESTO, 8, 9),
        ("CUADRO DE DESCOMPUESTOS", pc.CUADRO, 10, 11),
        ("RESUMEN DE PRESUPUESTO", pc.RESUMEN, 12, 12),
    ]
    assert pc.propuesta(secciones) == {0, 1, 3}  # el cuadro de descompuestos no se lee


def test_titulo_de_una_pagina_suelto_no_cuenta():
    primeras = ["", "RESUMEN DE PRESUPUESTO", "", "MEDICIONES", "MEDICIONES", "PRESUPUESTO"]
    assert [(s.desde, s.hasta) for s in pc.detectar_secciones(primeras)] == [(4, 5), (6, 6)]


# ── Números y texto ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("texto, esperado", [
    ("3.435,24", D("3435.24")), ("6,00", D("6.00")), ("2", D("2")), ("1.000", D("1000")),
    ("105.049,52", D("105049.52")), ("-12,5", D("-12.5")), ("1.2", None), ("12a", None),
    ("1,2,3", None), ("", None),
])  # fmt: skip
def test_numeros_del_documento(texto, esperado):
    assert pc.numero(texto) == esperado


def test_guiones_de_corte_solo_al_final_de_linea_y_con_minuscula():
    assert pc.unir_lineas(["con me-", "dios manuales"]) == "con medios manuales"
    assert pc.unir_lineas(["perfil M-7,5 y PP-STULZ-", "TWRE-10"]) == (
        "perfil M-7,5 y PP-STULZ- TWRE-10"
    )
    assert pc.unir_lineas(["tramo 1-", "dos"]) == "tramo 1- dos"  # tras una cifra, no
    assert pc.unir_lineas(["Incluye:", "• Remates", "- Juntas"]) == "Incluye:\n• Remates\n- Juntas"


# ── Libro completo: mediciones, presupuesto y resumen ──────────────────────────


def test_libro_partidas_capitulos_y_textos():
    lectura = _libro()
    elementos = lectura["elementos"]
    assert [(e["tipo"], e["codigo"]) for e in elementos] == [
        ("capitulo", "01"), ("partida", "01.01"), ("partida", "01.02"), ("partida", "01.03"),
        ("capitulo", "02"), ("capitulo", "02.01"), ("partida", "02.01.01"),
        ("partida", "02.01.02"), ("partida", "02.02"),
    ]  # fmt: skip
    p = _por_codigo(lectura)
    assert p["01"]["resumen"] == "DEMOLICIONES" and p["02.01"]["resumen"] == "Lucernarios"
    assert (p["01.01"]["unidad"], p["01.01"]["resumen"]) == ("ud", "Desmontaje de carpintería")
    assert (p["01.01"]["medicion"], p["01.01"]["precio"], p["01.01"]["importe"]) == (
        "6.00", "45.20", "271.20")  # fmt: skip
    assert p["02.01.01"]["precio"] == "1234.56" and p["02.01.01"]["importe"] == "88888.32"
    # Texto largo: sin guiones de corte, «M-7,5» intacto, y el de 01.02 cruza de página sin
    # la cabecera ni el número de página
    assert p["01.01"]["texto"] == (
        "Desmontaje de carpintería metálica existente con medios manuales, incluso retirada "
        "de vidrios y herrajes, y carga sobre camión. Perfil tipo M-7,5 recuperable."
    )
    assert p["01.02"]["texto"] == (
        "Demolición de solera de hormigón en masa de hasta 15 cm de espesor con martillo "
        "neumático, incluso corte previo con disco y retirada de escombros a contenedor."
    )
    assert p["02.01.01"]["texto"].endswith("estanco. Incluye:\n• Remates perimetrales\n"
                                           "• Juntas de dilatación")  # fmt: skip
    for e in elementos:
        assert "CÓDIGO" not in e["texto"] and "POLÍGONO NORTE" not in e["texto"]
    assert lectura["con_precios"] and lectura["con_mediciones"] and lectura["avisos"] == []


def test_libro_mediciones_casadas_por_codigo():
    p = _por_codigo(_libro())
    assert p["01.01"]["detalle"] == [
        {"comentario": "Ventanas fachada PP-ABC-10", "uds": "4", "largo": "", "ancho": "",
         "alto": "", "parcial": "4.00"},
        {"comentario": "Puerta de paso", "uds": "2", "largo": "", "ancho": "", "alto": "",
         "parcial": "2.00"},
    ]  # fmt: skip
    assert p["01.02"]["detalle"][0] | {} == {"comentario": "Zona de taller", "uds": "1",
                                            "largo": "25.00", "ancho": "20.00", "alto": "",
                                            "parcial": "500.00"}  # fmt: skip
    assert p["01.01"]["medicion_mediciones"] == "6.00"
    # Manda el presupuesto: lo que solo está en mediciones entra sin marcar, en su capítulo
    assert p["01.03"]["solo_en_mediciones"] and not p["01.03"]["incluir"]
    assert p["01.03"]["medicion"] == "8.00" and p["01.03"]["precio"] == ""
    assert p["02.02"]["falta_en_mediciones"] and p["02.02"]["incluir"]


def test_libro_avisos_y_cuadre_con_el_resumen():
    lectura = _libro()
    assert lectura["totales_resumen"] == {"01": "7382.60", "02": "90988.32"}
    assert lectura["totales_capitulo"] == {"01": "7382.60", "02.01": "90388.32",
                                           "02": "90988.32"}  # fmt: skip
    assert lectura["total_resumen"] == "98370.92"
    revision = _revisar(lectura)
    con_aviso = {lectura["elementos"][i]["codigo"]: a for i, a in revision.avisos.items() if a}
    assert con_aviso == {
        "01.03": ["Está en MEDICIONES pero no en el PRESUPUESTO: manda el presupuesto, no se "
                  "importa si no la marcas."],
        "02.02": ["No está en MEDICIONES."],
    }  # fmt: skip
    # 02.02 va detrás del subcapítulo 02.01, pero es del capítulo 02
    assert [(c.codigo, c.origen, c.cuadra) for c in revision.cuadres] == [
        ("01", "resumen", True),
        ("02", "resumen", True),
        ("02.01", "total", True),
    ]
    assert revision.total_calculado == "98370.92"


def test_total_de_capitulo_que_no_cuadra_con_el_resumen():
    lectura = _libro(total_02="90.000,00")
    revision = _revisar(lectura)
    indice = next(i for i, e in enumerate(lectura["elementos"]) if e["codigo"] == "02")
    assert revision.avisos[indice] == [
        "La suma de sus partidas (90.988,32) no cuadra con el RESUMEN (90.000,00)."
    ]


def test_solo_mediciones_sin_precios():
    contenido = pdf_muestra.solo_mediciones()
    primeras, _ = pf.recorrer_paginas(contenido)
    assert [s.clase for s in pc.detectar_secciones(primeras)] == [pc.MEDICIONES]
    lectura = _leer(contenido, [(1, pc.MEDICIONES), (2, pc.MEDICIONES)])
    p = _por_codigo(lectura)
    assert [e["codigo"] for e in lectura["elementos"]] == [
        "01",
        "01.01",
        "01.02",
        "01.03",
        "02",
        "02.01",
        "02.01.01",
        "02.01.02",
    ]
    # La unidad, tal cual (se normaliza al guardar)
    assert (p["01.02"]["unidad"], p["01.02"]["medicion"], p["01.02"]["precio"]) == (
        "m2", "573.50", "")  # fmt: skip
    assert p["01.01"]["texto"].startswith("Desmontaje de carpintería metálica existente con medios")
    assert len(p["02.01.01"]["detalle"]) == 1
    assert not lectura["con_precios"] and lectura["con_mediciones"]
    elementos = lectura["elementos"]
    assert not any(e["solo_en_mediciones"] or e["falta_en_mediciones"] for e in elementos)
    assert _revisar(lectura).cuadres == []  # sin precios no hay nada que cuadrar
    assert _revisar(lectura).filas_con_aviso == 0


def test_presupuesto_y_mediciones_en_una_seccion():
    contenido = pdf_muestra.combinada()
    primeras, _ = pf.recorrer_paginas(contenido)
    assert [(s.titulo, s.clase) for s in pc.detectar_secciones(primeras)] == [
        ("PRESUPUESTO Y MEDICIONES", pc.COMBINADA)
    ]
    lectura = _leer(contenido, [(1, pc.COMBINADA), (2, pc.COMBINADA)])
    p = _por_codigo(lectura)
    assert (p["01.02"]["medicion"], p["01.02"]["precio"], p["01.02"]["importe"]) == (
        "573.50", "12.40", "7111.40")  # fmt: skip
    # El detalle sigue en la página siguiente
    assert [d["comentario"] for d in p["01.02"]["detalle"]] == ["Taller", "Almacén"]
    assert p["01.01"]["detalle"][1]["parcial"] == "2.00"
    assert lectura["con_precios"] and lectura["con_mediciones"]
    revision = _revisar(lectura)
    assert revision.filas_con_aviso == 0 and [c.cuadra for c in revision.cuadres] == [True]


def test_resumen_en_negrita_y_texto_largo_en_la_misma_linea():
    lectura = _leer(pdf_muestra.resumen_en_negrita(), [(1, pc.PRESUPUESTO)])
    p = _por_codigo(lectura)
    # La negrita es el resumen; lo que sigue en letra normal, el principio del texto largo
    assert p["01.01"]["resumen"] == "Tabique de ladrillo hueco doble."
    assert p["01.01"]["texto"] == (
        "Tabique de ladrillo cerámico hueco doble de 8 cm, recibido con mortero M-7,5."
    )
    assert (p["01.01"]["medicion"], p["01.01"]["importe"]) == ("59.28", "1096.68")
    # Sin cortar por los puntos del propio resumen
    assert p["01.02"]["resumen"] == "Ud. de remate p.p. de piezas"
    assert p["01.02"]["texto"] == "Remate de huecos con piezas especiales."
    # Sin negrita, como antes: todo al resumen (se corrige en la revisión)
    assert p["01.03"]["resumen"] == "Guarnecido de yeso. Guarnecido de yeso de 15 mm"
    assert p["01.03"]["texto"] == "maestreado en paredes."
    # Toda la línea en negrita: todo es el resumen
    assert p["01.04"]["resumen"] == "Enlucido de yeso fino"
    assert p["01.04"]["texto"] == "Enlucido de yeso fino en techos."


def test_pagina_sin_cabecera_de_columnas():
    contenido = pdf_muestra.pdf([pdf_muestra.pagina_suelta("PRESUPUESTO", "01 Algo")])
    lectura = _leer(contenido, [(1, pc.PRESUPUESTO)])
    assert lectura["elementos"] == []
    assert lectura["avisos"] == [
        "Página 1: no se encuentra la fila de cabecera (CÓDIGO, RESUMEN, CANTIDAD…); no se lee.",
        "No se ha encontrado ninguna partida en las páginas elegidas.",
    ]


# ── Revisión ───────────────────────────────────────────────────────────────────


def _partida(**datos):
    base = {"tipo": "partida", "codigo": "", "unidad": "ud", "medicion": "1", "precio": "",
            "importe": "", "detalle": [], "incluir": True}  # fmt: skip
    return base | datos


def test_avisos_de_cada_fila():
    elementos = [
        {"tipo": "capitulo", "codigo": "01", "resumen": "Varios"},
        _partida(codigo="01.01", medicion=""),
        _partida(codigo="01.02", unidad="saco"),
        _partida(codigo="01.02"),
        _partida(codigo="01.03", unidad=""),
        _partida(codigo="01.04", medicion="2", precio="10", importe="25"),
        _partida(codigo="01.05", medicion="3", medicion_mediciones="3",
                 detalle=[{"parcial": "1"}, {"parcial": "1"}]),
        _partida(codigo="01.06", medicion="5", medicion_mediciones="4"),
    ]  # fmt: skip
    revision = pc.revisar(elementos, existentes={"01.04"})
    assert revision.avisos == {
        0: [],
        1: ["Sin medición."],
        2: ["Unidad no reconocida: «saco».", "Código repetido en el documento."],
        3: ["Código repetido en el documento."],
        4: ["Sin unidad."],
        5: ["Ya hay una línea con este código en el presupuesto.",
            "El importe del documento (25,00) no es medición × precio (20,00)."],
        6: ["Las líneas de medición suman 2,000: se importa la medición de la partida."],
        7: ["En MEDICIONES la medición es 4,000."],
    }  # fmt: skip
    assert revision.existentes == {5} and revision.filas_con_aviso == 7


def test_repetido_solo_entre_las_que_se_importan():
    elementos = [_partida(codigo="01.01"), _partida(codigo="01.01", incluir=False)]
    assert pc.revisar(elementos).avisos == {0: [], 1: []}


def test_padres_por_nivel_y_por_codigo():
    elementos = [
        {"tipo": "capitulo", "codigo": "01"}, _partida(codigo="01.01"),
        {"tipo": "capitulo", "codigo": "02"}, {"tipo": "capitulo", "codigo": "02.01"},
        _partida(codigo="02.01.01"), _partida(codigo="02.02"), _partida(codigo="X"),
        {"tipo": "capitulo", "codigo": ""},
    ]  # fmt: skip
    assert pc.padres(elementos) == [None, 0, None, 2, 3, 2, 2, None]


# ── Fichero: escaneados, miniaturas y recorte ──────────────────────────────────


def test_escaneado_sin_texto():
    primeras, sin_texto = pf.recorrer_paginas(pdf_muestra.escaneado(3))
    assert primeras == ["", "", ""] and sin_texto == [1, 2, 3]


def test_miniatura_y_recorte():
    contenido = pdf_muestra.libro()
    png = pf.miniatura(contenido, 8, ancho=120)
    assert png.startswith(b"\x89PNG")
    rango = pf.recortar(contenido, [8, 9, 12])
    assert pf.numero_de_paginas(rango) == 3
    primeras, _ = pf.recorrer_paginas(rango)
    assert primeras == ["PRESUPUESTO", "PRESUPUESTO", "RESUMEN DE PRESUPUESTO"]
    with pytest.raises(IndexError):
        pf.miniatura(contenido, 13)


def test_no_es_pdf():
    assert pf.es_pdf(b"%PDF-1.7\n") and not pf.es_pdf(b"PK\x03\x04")
    with pytest.raises(pf.PdfIlegible):
        pf.numero_de_paginas(b"%PDF-1.4 roto")
