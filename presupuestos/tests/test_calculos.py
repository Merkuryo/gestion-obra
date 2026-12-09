"""Cálculo de la partida con números concretos.

Parámetros como los de la hoja ÍNDICE de la plantilla de cálculo de referencia: 31 km a la obra,
0,50 €/km, 2 operarios desplazados y coste día de 189 € (coste hora 23,625 € × 8 h). La partida es
inventada: 1.000 m² de pintura con la mano de obra a 2,00 €/m² y 0,25 L/m² de pintura a 3,00 €/L
con un 10 % de merma; desvío 2 % y beneficio 10 %.

    rendimiento     = 189 / 2,00 = 94,5 m²/día          días-hombre = 1.000 / 94,5 = 10,5820
    materiales      = 0,25 × 1,10 × 3,00 = 0,825         → 0,83
    desplazamiento  = (10,5820 / 2) × 31 × 2 × 0,50 / 1.000 = 0,1640 → 0,16
    coste directo   = 0,83 + 2,00 + 0,16 = 2,99
    desvío 2 %      = 0,0598 → 0,06                      coste total = 3,05
    beneficio 10 %  = 0,305 → 0,31                       precio = 3,36 €/m² · importe 3.360,00 €
"""

from decimal import Decimal

from presupuestos.calculos import (
    RENDIMIENTO,
    SUBCONTRATA,
    Parametros,
    Partida,
    Recurso,
    calcular_partida,
)

D = Decimal


def _parametros(**cambios):
    datos = dict(coste_hora=D("23.625"), jornada=D("8"), km=D("31"), importe_km=D("0.50"),
                 operarios_desplazados=2, pct_desvio=D("2"), pct_beneficio=D("10"))  # fmt: skip
    return Parametros(**(datos | cambios))


def _pintura(**cambios):
    datos = dict(
        medicion=D("1000"),
        precio_mo_ud=D("2.00"),
        recursos=[Recurso(consumo=D("0.25"), precio=D("3.00"), merma_pct=D("10"))],
    )
    return Partida(**(datos | cambios))


def test_partida_con_los_parametros_de_la_plantilla():
    c = calcular_partida(_pintura(), _parametros())
    assert c.coste_dia == D("189.00")
    assert c.rendimiento == D("94.5000")
    assert c.horas_ud == D("0.0847")
    assert round(c.dias_hombre, 4) == D("10.5820")
    assert c.materiales == D("0.83")
    assert c.mano_obra == D("2.00")
    assert c.desplazamiento == D("0.16")
    assert c.coste_directo == D("2.99")
    assert c.desvio == D("0.06")
    assert c.coste_total == D("3.05")
    assert c.beneficio == D("0.31")
    assert c.precio == D("3.36")
    assert c.importe == D("3360.00")
    assert c.k == D("1.1237")
    assert c.pct_mano_obra == D("59.52") and c.pct_materiales == D("24.70")
    assert c.avisos == []


def test_doble_entrada_rendimiento_da_el_mismo_precio():
    por_rendimiento = calcular_partida(_pintura(modo_mo=RENDIMIENTO, precio_mo_ud=None,
                                                rendimiento=D("94.5")), _parametros())  # fmt: skip
    assert por_rendimiento.precio_mo_ud == D("2.0000")
    assert por_rendimiento.precio == D("3.36")


def test_gasto_financiero_sobre_los_materiales_y_margenes_opcionales():
    c = calcular_partida(_pintura(), _parametros(pct_financiero=D("5"), pct_comercial=D("3"),
                                                 pct_departamento=D("1")))  # fmt: skip
    assert c.financiero == D("0.04")  # 5 % de 0,83
    assert c.coste_directo == D("3.03")
    assert c.desvio == D("0.06") and c.coste_total == D("3.09")
    assert (c.beneficio, c.comercial, c.departamento) == (D("0.31"), D("0.09"), D("0.03"))
    assert c.precio == D("3.52")


def test_tiempo_de_viaje_y_peajes_en_el_desplazamiento():
    # 0,1640 + 10,5820 días × 1 h × 23,625 €/h / 1.000 (0,2500) + 5,2910 × 6 € / 1.000 (0,0317)
    c = calcular_partida(_pintura(), _parametros(horas_viaje=D("1"), peajes_dia=D("6")))
    assert c.desplazamiento == D("0.45")


def test_sin_desplazamiento_ni_mano_de_obra():
    c = calcular_partida(_pintura(precio_mo_ud=None), _parametros())
    assert c.mano_obra == D("0") and c.desplazamiento == D("0") and c.horas_ud == D("0")
    assert c.coste_directo == D("0.83")


def test_subcontrata_es_coste_directo_y_lleva_su_estructura_preparada():
    subcontrata = Recurso(tipo=SUBCONTRATA, consumo=D("1"), precio=D("10"))
    c = calcular_partida(_pintura(precio_mo_ud=None, recursos=[subcontrata]), _parametros())
    assert c.subcontrata == D("10.00") and c.estructura_subcontrata == D("0")
    c = calcular_partida(_pintura(precio_mo_ud=None, recursos=[subcontrata]),
                         _parametros(pct_estructura_subcontrata=D("4")))  # fmt: skip
    assert c.estructura_subcontrata == D("0.40") and c.coste_directo == D("10.40")


def test_avisos_en_tres_niveles_con_precio_fijado():
    assert calcular_partida(_pintura(precio_fijado=D("2.90")), _parametros()).nivel == "rojo"
    assert calcular_partida(_pintura(precio_fijado=D("3.00")), _parametros()).nivel == "naranja"
    amarillo = calcular_partida(_pintura(precio_fijado=D("3.20")), _parametros())
    assert amarillo.nivel == "amarillo"
    assert (
        amarillo.avisos[0].texto == "Beneficio por debajo del objetivo (4,92 % frente a 10,00 %)."
    )
    assert calcular_partida(_pintura(precio_fijado=D("3.40")), _parametros()).avisos == []


def test_aviso_si_el_precio_por_hora_implicito_no_cubre_el_coste_hora():
    # Con 2,90 €/m², para la mano de obra quedan 2,90 − 0,99 = 1,91 €/m² ÷ 0,0847 h = 22,55 €/h
    c = calcular_partida(_pintura(precio_fijado=D("2.90")), _parametros())
    textos = [a.texto for a in c.avisos]
    assert (
        "El precio deja 22,55 €/h para la mano de obra, por debajo del coste hora (23,63 €/h)."
        in textos
    )


def test_sin_coste_hora_avisa():
    c = calcular_partida(_pintura(), _parametros(coste_hora=None))
    assert c.mano_obra == D("2.00") and c.desplazamiento == D("0")
    assert c.avisos[0].texto.startswith("Sin coste hora vigente")
