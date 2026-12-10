"""Análisis del coste hora y simulador con números concretos (sin base de datos).

Ejemplo de test_coste_hora: 3 operarios a 2.500 €/mes, una administrativa a 2.800 €/mes,
alquiler de 1.200 €/mes y seguro de 2.400 €/año → 11.700 €/mes ÷ 480 h = 24,375 €/h.
"""

import dataclasses
import datetime
from decimal import Decimal

from estructura import calculos
from estructura.tests.test_coste_hora import HOY, _calendario, _gastos, _plantilla

D = Decimal


def _con_claves():
    personas = [dataclasses.replace(p, clave=i) for i, p in enumerate(_plantilla(), start=1)]
    gastos = [dataclasses.replace(g, clave=i) for i, g in enumerate(_gastos(), start=1)]
    return personas, gastos


def _simular(**cambios):
    personas, gastos = _con_claves()
    return calculos.simular(HOY, _calendario(), personas, gastos, calculos.Cambios(**cambios))


def test_descomposicion_suma_el_coste_hora():
    coste = calculos.coste_hora(HOY, _calendario(), _plantilla(), _gastos())
    a = calculos.analizar(coste)
    assert a.operario_h == D("15.6250")  # 7.500 / 480
    assert a.estructura_personal_h == D("5.8333")  # 2.800 / 480
    assert a.resto_estructura_h == D("2.9167")  # 1.400 / 480
    assert a.operario_h + a.estructura_h == coste.coste_hora == D("24.3750")
    assert a.peso_estructura_pct == D("35.90")  # 4.200 / 11.700
    assert a.ratio_personas == D("0.3333")  # 1 de estructura por 3 operarios
    assert a.ratio_coste == D("0.5600")  # 4.200 / 7.500
    assert a.horas_por_persona_estructura == D("480.00")
    assert a.diferencia_referencia is None


def test_precio_hora_de_referencia():
    coste = calculos.coste_hora(HOY, _calendario(), _plantilla(), _gastos())
    a = calculos.analizar(coste, referencia=D("30"))
    assert a.diferencia_referencia == D("5.6250")
    assert a.diferencia_referencia_pct == D("23.08")
    # con 30 €/h, cada hora deja 14,375 € sobre el operario: 4.200 € / 14,375 = 292,17 h
    assert a.horas_para_absorber == D("292.17")
    assert a.margen_estructura_h == D("14.3750")  # lo que deja cada hora para la estructura
    por_debajo = calculos.analizar(coste, referencia=D("15"))
    assert por_debajo.diferencia_referencia == D("-9.3750")
    assert por_debajo.horas_para_absorber is None  # no cubre ni el operario


def test_sin_productivos_no_hay_descomposicion():
    solo_estructura = [p for p in _plantilla() if p.dedicacion == 0]
    a = calculos.analizar(calculos.coste_hora(HOY, _calendario(), solo_estructura, _gastos()))
    assert a.operario_h is None and a.ratio_personas is None


def test_simulador_dos_operarios_mas_baja_el_coste_hora():
    s = _simular(operarios_nuevos=2)  # al coste medio de los productivos: 2.500
    assert s.vigente.coste_hora == D("24.3750")
    assert s.simulado.coste_hora == D("20.8750")  # 16.700 / 800
    assert s.diferencia == D("-3.5000")
    assert s.diferencia_pct == D("-14.36")
    assert _simular(operarios_nuevos=2, coste_operario=D("3000")).simulado.coste_hora == D(
        "22.1250")  # 17.700 / 800  # fmt: skip


def test_simulador_quitar_personas_y_gastos():
    assert _simular(quitar_personas=frozenset({4})).simulado.coste_hora == D("18.5417")
    assert _simular(quitar_gastos=frozenset({1})).simulado.coste_hora == D("21.8750")
    sin_productivos = _simular(quitar_personas=frozenset({1, 2, 3}))
    assert sin_productivos.simulado.coste_hora is None
    assert "No hay personal productivo de alta en esa fecha." in sin_productivos.simulado.avisos


def test_simulador_estructura_sueldos_y_gastos():
    assert _simular(estructura_nuevos=1).simulado.coste_hora == D("30.2083")  # 14.500 / 480
    assert _simular(pct_sueldos_productivos=D("10")).simulado.coste_hora == D("25.9375")
    assert _simular(pct_sueldos_estructura=D("-10")).simulado.coste_hora == D("23.7917")
    nuevo = _simular(gastos_nuevos=[("Furgoneta", D("600"), "mensual")])
    assert nuevo.simulado.coste_hora == D("25.6250")  # 12.300 / 480
    assert _simular(gastos_nuevos=[("Revisión", D("1200"), "anual")]).simulado.coste_hora == (
        D("24.5833"))  # fmt: skip


def test_simulador_vacaciones_y_jornada_con_la_misma_funcion_de_horas():
    vacaciones = _simular(dias_vacaciones=30)
    # 261 − 30 = 231 días × 8 h ÷ 12 = 154 h por operario y mes
    assert vacaciones.simulado.horas_productivas == D("462.00")
    assert vacaciones.simulado.coste_hora == D("25.3247")
    cal = dataclasses.replace(_calendario()[2026], dias_vacaciones=30)
    assert vacaciones.simulado.horas_productivas == calculos.r2(cal.horas_mes_operario * 3)
    assert _simular(jornada=D("9")).simulado.coste_hora == D("21.6667")  # 11.700 / 540


def test_simulador_avisa_si_los_periodos_colectivos_suman_mas():
    agosto = frozenset(datetime.date(2026, 8, d) for d in range(3, 29))  # 20 laborables
    agosto |= frozenset(datetime.date(2026, 12, d) for d in range(21, 32))  # 9 laborables
    personas, gastos = _con_claves()
    cals = _calendario(vacaciones=agosto)
    s = calculos.simular(HOY, cals, personas, gastos, calculos.Cambios(dias_vacaciones=22))
    assert s.avisos == ["Los periodos de vacaciones colectivas del calendario ya suman 29 días: "
                        "se cuentan esos."]  # fmt: skip


def test_simulador_sin_cambios_da_el_vigente_y_no_toca_los_datos():
    personas, gastos = _con_claves()
    s = calculos.simular(HOY, _calendario(), personas, gastos, calculos.Cambios())
    assert s.simulado.coste_hora == s.vigente.coste_hora and s.diferencia == 0
    calculos.simular(HOY, _calendario(), personas, gastos,
                     calculos.Cambios(pct_sueldos_productivos=D("50")))  # fmt: skip
    assert personas[0].nominas[0][1] == D("2500")


def test_simulador_sin_media_pide_el_coste():
    solo_productivos = [p for p in _con_claves()[0] if p.dedicacion > 0]
    s = calculos.simular(HOY, _calendario(), solo_productivos, _gastos(),
                         calculos.Cambios(estructura_nuevos=1))  # fmt: skip
    assert s.simulado.coste_hora == s.vigente.coste_hora
    assert s.avisos and "escribe su coste" in s.avisos[0]
