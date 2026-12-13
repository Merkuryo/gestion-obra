"""Coste hora en tiempo real y cierre mensual con números concretos.

Calendario de 2026 sin festivos y con 21 días de vacaciones: 261 días de lunes a viernes − 21 =
240 días × 8 h = 1.920 h al año por operario → 160 h al mes (media anual).
Tres operarios a 2.500 €/mes, una administrativa a 2.800 €/mes, alquiler de 1.200 €/mes y un
seguro de 2.400 €/año (200 €/mes): 11.700 €/mes ÷ 480 h = 24,375 €/h.
"""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from estructura import calculos, servicios
from estructura.models import CalendarioLaboral, GastoEstructura, Personal

D = Decimal
HOY = datetime.date(2026, 10, 15)


f = datetime.date


def _calendario(**cambios):
    datos = {"anio": 2026, "jornada": D("8"), "dias_vacaciones": 21}
    return {2026: calculos.Calendario(**(datos | cambios))}


def _plantilla():
    alta = datetime.date(2026, 1, 1)
    return [
        *[calculos.Persona(f"Operario {i}", D("1"), alta, nominas=[(alta, D("2500"))])
          for i in range(3)],
        calculos.Persona("Administrativa", D("0"), alta, nominas=[(alta, D("2800"))]),
    ]  # fmt: skip


def _gastos():
    desde = datetime.date(2026, 1, 1)
    return [calculos.Gasto(D("1200"), "mensual", desde),
            calculos.Gasto(D("2400"), "anual", desde)]  # fmt: skip


def test_calendario_horas_del_anio():
    cal = _calendario()[2026]
    assert cal.laborables(datetime.date(2026, 1, 1), datetime.date(2026, 12, 31)) == 261
    assert cal.dias_laborables_anio == 240
    assert cal.horas_anio_operario == D("1920")
    festivos = calculos.Calendario(
        2026, D("8"), 21, frozenset({datetime.date(2026, 1, 1), datetime.date(2026, 8, 15)})
    )
    # el 15 de agosto de 2026 es sábado: solo resta el 1 de enero
    assert festivos.dias_laborables_anio == 239
    assert festivos.laborables_mes(9) == 22


def test_coste_hora_con_numeros_concretos():
    resultado = calculos.coste_hora(HOY, _calendario(), _plantilla(), _gastos())
    assert resultado.costes == D("11700.00")
    assert resultado.horas_productivas == D("480.00")
    assert resultado.coste_hora == D("24.3750")
    assert resultado.coste_dia == D("195.00")
    assert resultado.nominas_productivas == D("7500.00")
    assert resultado.nominas_estructura == D("2800.00")
    assert resultado.personas_estructura == D("1")


def test_mismo_coste_hora_en_agosto_y_en_septiembre():
    agosto = calculos.coste_hora(datetime.date(2026, 8, 10), _calendario(), _plantilla(),
                                 _gastos())  # fmt: skip
    septiembre = calculos.coste_hora(datetime.date(2026, 9, 10), _calendario(), _plantilla(),
                                     _gastos())  # fmt: skip
    assert agosto.coste_hora == septiembre.coste_hora == D("24.3750")


def test_alta_de_no_productivo_sube_y_de_productivo_baja():
    base = calculos.coste_hora(HOY, _calendario(), _plantilla(), _gastos()).coste_hora
    tecnico = calculos.Persona("Técnico", D("0"), HOY, nominas=[(HOY, D("3000"))])
    con_tecnico = calculos.coste_hora(HOY, _calendario(), [*_plantilla(), tecnico], _gastos())
    assert con_tecnico.coste_hora == D("30.6250")  # 14.700 / 480
    operario = calculos.Persona("Operario 4", D("1"), HOY, nominas=[(HOY, D("2500"))])
    con_operario = calculos.coste_hora(HOY, _calendario(), [*_plantilla(), operario], _gastos())
    assert con_operario.coste_hora == D("22.1875")  # 14.200 / 640
    assert con_tecnico.coste_hora > base > con_operario.coste_hora


def test_alta_futura_no_cuenta_hoy_y_la_baja_deja_de_contar_desde_su_fecha():
    dentro_de_15 = HOY + datetime.timedelta(days=15)
    futuro = calculos.Persona("Operario 4", D("1"), dentro_de_15,
                              nominas=[(dentro_de_15, D("2500"))])  # fmt: skip
    plantilla = [*_plantilla(), futuro]
    assert calculos.coste_hora(HOY, _calendario(), plantilla, _gastos()).coste_hora == D("24.3750")
    assert calculos.coste_hora(dentro_de_15, _calendario(), plantilla,
                               _gastos()).coste_hora == D("22.1875")  # fmt: skip
    con_baja = _plantilla()
    con_baja[3].baja = HOY
    assert calculos.coste_hora(HOY - datetime.timedelta(days=1), _calendario(), con_baja,
                               _gastos()).coste_hora == D("24.3750")  # fmt: skip
    assert calculos.coste_hora(HOY, _calendario(), con_baja,
                               _gastos()).coste_hora == D("18.5417")  # 8.900 / 480 # fmt: skip


def test_personal_mixto_cuenta_por_su_porcentaje():
    mixto = calculos.Persona("Encargado", D("0.5"), datetime.date(2026, 1, 1),
                             nominas=[(datetime.date(2026, 1, 1), D("3200"))])  # fmt: skip
    resultado = calculos.coste_hora(HOY, _calendario(), [*_plantilla(), mixto], _gastos())
    assert resultado.operarios_productivos == D("3.5")
    assert resultado.nominas_productivas == D("9100.00")
    assert resultado.horas_productivas == D("560.00")
    assert resultado.coste_hora == D("26.6071")  # 14.900 / 560


def test_prorrateo_de_gastos():
    desde = datetime.date(2026, 3, 10)
    assert calculos.Gasto(D("900"), "trimestral", desde).mensual == D("300")
    puntual = calculos.Gasto(D("1800"), "puntual", desde, prorrateo_meses=3)
    assert puntual.mensual == D("600")
    assert [puntual.vigente_en(datetime.date(2026, m, 1)) for m in (2, 3, 4, 5, 6)] == [
        False, True, True, True, False]  # fmt: skip
    con_fin = calculos.Gasto(D("100"), "mensual", desde, datetime.date(2026, 6, 30))
    assert con_fin.vigente_en(datetime.date(2026, 6, 30))
    assert not con_fin.vigente_en(datetime.date(2026, 7, 1))


def test_sin_calendario_o_sin_productivos_no_hay_coste_hora():
    sin_calendario = calculos.coste_hora(HOY, {}, _plantilla(), _gastos())
    assert sin_calendario.coste_hora is None
    assert sin_calendario.avisos == ["Falta el calendario laboral de 2026."]
    sin_operarios = calculos.coste_hora(HOY, _calendario(), _plantilla()[3:], _gastos())
    assert sin_operarios.coste_hora is None


def test_cierre_compara_el_real_del_mes_con_el_vigente_usado():
    """Sin cambios de personal ni de gastos, el real (con la parte del año de las horas) es el
    vigente. Septiembre, sin vacaciones, trabaja 22 días: más horas que la media."""
    cierre = calculos.cierre(2026, 9, _calendario(), _plantilla(), _gastos())
    assert cierre.nominas_productivas == D("7500.00")
    assert cierre.gastos_estructura == D("1400.00")
    assert cierre.horas_teoricas == D("480.00")  # 1.920 h ÷ 12 × 3 operarios
    assert cierre.dias_laborables == 22
    # 22 días − su parte de las 21 de vacaciones (21 × 22 / 261 = 1,77) = 20,23 × 8 h × 3
    assert cierre.horas_efectivas == D("485.52")
    assert cierre.pct_horas_efectivas == D("101.15")
    assert cierre.coste_hora_previsto == D("24.3750")  # vigente usado en el mes
    assert cierre.coste_hora_real == D("24.3750")  # 11.700 / 480
    assert cierre.desviacion_pct == D("0.00")


def test_cierre_con_las_ausencias_reales_en_lugar_del_reparto():
    """Septiembre: un operario de vacaciones del 7 al 11 (5 días) y otro de baja el 14 y el 15:
    (22 − 5 + 22 − 2 + 22) días × 8 h = 472 h, frente a las 480 de la parte del año."""
    plantilla = _plantilla()
    plantilla[0].ausencias = frozenset(_dias(f(2026, 9, 5), f(2026, 9, 13)))  # con fin de semana
    plantilla[1].ausencias = frozenset({f(2026, 9, 14), f(2026, 9, 15)})
    plantilla[3].ausencias = frozenset({f(2026, 9, 1)})  # la de estructura no cuenta horas
    cierre = calculos.cierre(2026, 9, _calendario(), plantilla, _gastos())
    assert (cierre.con_ausencias, cierre.dias_ausencia) == (True, D("7.00"))
    assert cierre.horas_efectivas == D("472.00")
    assert cierre.pct_horas_efectivas == D("98.33")
    assert cierre.coste_hora_real == D("24.3750")  # el coste hora real no cambia
    # En octubre no hay ausencias: el reparto de siempre
    assert calculos.cierre(2026, 10, _calendario(), plantilla, _gastos()).con_ausencias is False


def _dias(desde, hasta):
    return {desde + datetime.timedelta(days=n) for n in range((hasta - desde).days + 1)}


def _con_vacaciones(periodos, **cambios):
    """Calendario con vacaciones colectivas en los periodos [(desde, hasta)] dados."""
    dias = frozenset().union(*(_dias(d, h) for d, h in periodos))
    return _calendario(vacaciones=dias, **cambios)


EN_JULIO = [(f(2026, 7, 3), f(2026, 7, 31))]  # 21 laborables
EN_AGOSTO = [(f(2026, 8, 3), f(2026, 8, 31))]  # 21 laborables
# Repartidas sin cierre colectivo: dos días laborables al principio de cada mes (21 en el año)
REPARTIDAS = [(f(2026, 1, 1), f(2026, 1, 2)), (f(2026, 2, 2), f(2026, 2, 3)),
              (f(2026, 3, 2), f(2026, 3, 3)), (f(2026, 4, 1), f(2026, 4, 2)),
              (f(2026, 5, 4), f(2026, 5, 5)), (f(2026, 6, 1), f(2026, 6, 2)),
              (f(2026, 7, 1), f(2026, 7, 2)), (f(2026, 8, 3), f(2026, 8, 4)),
              (f(2026, 9, 1), f(2026, 9, 2)), (f(2026, 10, 1), f(2026, 10, 2)),
              (f(2026, 11, 2), f(2026, 11, 2))]  # fmt: skip
CASOS_VACACIONES = {"julio": EN_JULIO, "agosto": EN_AGOSTO, "repartidas": REPARTIDAS}


def test_las_vacaciones_colectivas_cuentan_dentro_de_las_del_anio():
    cal = _con_vacaciones(EN_AGOSTO)[2026]
    assert cal.vacaciones_mes(8) == 21 and cal.dias_trabajo_mes(8) == 0
    assert cal.vacaciones_anio == 21 and cal.horas_anio_operario == D("1920")  # no dos veces
    julio = _con_vacaciones(EN_JULIO)[2026]
    assert julio.vacaciones_mes(7) == 21 and julio.vacaciones_mes(8) == 0
    assert julio.horas_anio_operario == D("1920")  # caigan donde caigan, las mismas horas
    mas = _con_vacaciones([*EN_AGOSTO, (f(2026, 12, 28), f(2026, 12, 28))])[2026]
    assert mas.vacaciones_anio == 22  # más colectivas que las del convenio: mandan ellas
    assert mas.horas_anio_operario == D("1912")


@pytest.mark.parametrize("caso", CASOS_VACACIONES)
def test_sin_cambios_ningun_mes_se_desvia(caso):
    """Con vacaciones en julio, en agosto o repartidas: sin cambios de personal ni de gastos,
    todos los meses dan desviación 0; el que tiene vacaciones, horas por debajo del 100 %."""
    cal = _con_vacaciones(CASOS_VACACIONES[caso])
    horas_del_anio = D("0")
    for mes in range(1, 13):
        cierre = calculos.cierre(2026, mes, cal, _plantilla(), _gastos())
        assert cierre.coste_hora_real == cierre.coste_hora_previsto == D("24.3750"), mes
        assert cierre.desviacion_pct == D("0.00"), mes
        assert calculos.SIN_VACACIONES not in cierre.avisos
        horas_del_anio += cierre.horas_efectivas
    # Los meses suman justo las horas del año: 240 días × 8 h × 3 operarios
    assert horas_del_anio == D("5760.00")
    if caso != "repartidas":  # el mes del cierre colectivo rinde menos que la media
        mes = 7 if caso == "julio" else 8
        assert calculos.cierre(2026, mes, cal, _plantilla(), _gastos()).pct_horas_efectivas < 100


def test_el_vigente_y_el_cierre_usan_las_mismas_horas_del_anio():
    cal = _con_vacaciones(EN_JULIO, coef_productividad=D("90"))
    vigente = calculos.coste_hora(f(2026, 7, 10), cal, _plantilla(), _gastos())
    cierre = calculos.cierre(2026, 7, cal, _plantilla(), _gastos())
    assert vigente.horas_productivas == cierre.horas_teoricas == D("432.00")  # 1.920 × 0,9 ÷ 12 × 3
    assert cal[2026].horas_productivas_anio == D("1728.0")


def test_sin_vacaciones_en_el_calendario_avisa():
    cierre = calculos.cierre(2026, 9, _calendario(), _plantilla(), _gastos())
    assert calculos.SIN_VACACIONES in cierre.avisos
    assert cierre.pct_horas_efectivas > 100 and cierre.desviacion_pct == D("0.00")


def test_coeficiente_de_productividad():
    cal = _calendario(coef_productividad=D("80"))
    assert cal[2026].horas_mes_operario == D("128")
    resultado = calculos.coste_hora(HOY, cal, _plantilla(), _gastos())
    assert resultado.horas_productivas == D("384.00")
    assert resultado.coste_hora == D("30.4688")  # 11.700 / 384
    cierre = calculos.cierre(2026, 9, cal, _plantilla(), _gastos())
    assert cierre.horas_efectivas == D("388.41")  # 20,23 × 8 × 0,8 × 3


def test_cierre_con_alta_a_mitad_de_mes_cuenta_por_dias():
    alta = datetime.date(2026, 9, 16)  # 15 de los 30 días de septiembre
    nuevo = calculos.Persona("Operario 4", D("1"), alta, nominas=[(alta, D("2400"))])
    cierre = calculos.cierre(2026, 9, _calendario(), [*_plantilla(), nuevo], _gastos(),
                             otros_costes=D("300"))  # fmt: skip
    assert cierre.nominas_productivas == D("8700.00")
    assert cierre.operarios_productivos == D("3.50")
    assert cierre.horas_teoricas == D("560.00")  # 160 × 3,5
    assert cierre.horas_efectivas == D("566.44")  # 20,23 × 8 × 3,5
    assert cierre.coste_hora_real == D("23.5714")  # (8.700 + 2.800 + 1.400 + 300) / 560
    # previsto: 15 días a 24,375 y 15 a 14.100 / 640 = 22,0313 → media 23,2032
    assert cierre.coste_hora_previsto == D("23.2032")
    assert cierre.desviacion_pct == D("1.59")  # sube: el nuevo cuesta más por hora que la media


def test_reparto_por_secciones_por_horas():
    alta = datetime.date(2026, 1, 1)
    personas = [calculos.Persona("A", D("1"), alta, nominas=[(alta, D("2000"))], seccion=1),
                calculos.Persona("B", D("1"), alta, nominas=[(alta, D("2000"))], seccion=2),
                calculos.Persona("C", D("1"), alta, nominas=[(alta, D("2000"))], seccion=2),
                calculos.Persona("Of", D("0"), alta, nominas=[(alta, D("1500"))])]  # fmt: skip
    gastos = [calculos.Gasto(D("300"), "mensual", alta, seccion=1)]
    cierre = calculos.cierre(2026, 9, _calendario(), personas, gastos)
    filas = {f["seccion"]: f for f in cierre.por_seccion}
    # común (1.500) por horas: 1/3 a la sección 1, 2/3 a la 2
    assert filas[1]["estructura"] == "800.00" and filas[1]["coste_hora"] == "17.5000"  # 2.800 / 160
    assert (
        filas[2]["estructura"] == "1000.00" and filas[2]["coste_hora"] == "15.6250"
    )  # 5.000 / 320


# ── Con base de datos ─────────────────────────────────────────────────────────


@pytest.fixture
def estructura(db, empresa, usuario_con_rol):
    usuario = usuario_con_rol("Gerencia")
    servicios.guardar_calendario(CalendarioLaboral(anio=2026, dias_vacaciones=21), "", usuario)
    alta = datetime.date(2026, 1, 1)
    for i in range(3):
        servicios.guardar_personal(Personal(nombre=f"Operario {i}", fecha_alta=alta), usuario,
                                   coste_mensual=D("2500"))  # fmt: skip
    servicios.guardar_personal(
        Personal(nombre="Administrativa", tipo=Personal.ESTRUCTURA, fecha_alta=alta),
        usuario,
        coste_mensual=D("2800"),
    )
    for concepto, importe, periodicidad in (("Alquiler", "1200", "mensual"),
                                            ("Seguro", "2400", "anual")):  # fmt: skip
        servicios.guardar_gasto(GastoEstructura(categoria="local", concepto=concepto,
                                                importe=D(importe), periodicidad=periodicidad,
                                                vigente_desde=alta), usuario)  # fmt: skip
    return usuario


def test_coste_hora_a_fecha_con_lo_registrado(estructura):
    assert servicios.coste_hora_a_fecha(HOY).coste_hora == D("24.3750")
    persona = Personal.objects.get(nombre="Operario 0")
    servicios.cambiar_nomina(persona, datetime.date(2026, 10, 1), D("2980"), estructura)
    assert servicios.coste_hora_a_fecha(datetime.date(2026, 9, 30)).coste_hora == D("24.3750")
    assert servicios.coste_hora_a_fecha(HOY).coste_hora == D("25.3750")


def test_festivos_escritos_a_mano(estructura):
    calendario = CalendarioLaboral.objects.get(anio=2026)
    texto = "01/01/2026 Año Nuevo\n06/01/2026 Reyes\n24/06/2026 local Fiesta mayor\n"
    servicios.guardar_calendario(calendario, texto, estructura)
    assert calendario.dias_no_laborables.count() == 3
    assert servicios.texto_dias(calendario).splitlines()[2] == "24/06/2026 local Fiesta mayor"
    with pytest.raises(ValidationError) as error:
        servicios.leer_dias("31/02/2026 mal\n01/01/2025 otro año\n", 2026)
    assert len(error.value.message_dict["dias"]) == 2


def test_cierre_solo_gerencia_y_reabrir_con_motivo(estructura, usuario_con_rol):
    cierre = servicios.proponer_cierre(2026, 9, estructura)
    assert cierre.coste_hora_real == D("24.3750") and cierre.desviacion_pct == D("0.00")
    administracion = usuario_con_rol("Administración")
    with pytest.raises(ValidationError):
        servicios.cerrar_mes(cierre, administracion)
    cerrado = servicios.cerrar_mes(cierre, estructura)
    assert cerrado.cerrado and cerrado.cerrado_por == estructura
    with pytest.raises(ValidationError):
        servicios.proponer_cierre(2026, 9, estructura)
    with pytest.raises(ValidationError):
        servicios.reabrir_mes(cerrado, estructura, "")
    reabierto = servicios.reabrir_mes(cerrado, estructura, "Faltaba una factura")
    assert reabierto.estado == reabierto.REABIERTO
    assert reabierto.history.first().history_change_reason == "Reabierto: Faltaba una factura"


def test_aviso_de_desviacion_frente_al_ultimo_cierre(estructura):
    servicios.cerrar_mes(servicios.proponer_cierre(2026, 9, estructura), estructura)
    hoy = servicios.coste_hora_a_fecha(HOY)
    assert servicios.aviso_desviacion(hoy) is None  # 24,375 frente a 24,375
    servicios.guardar_personal(Personal(nombre="Técnico", tipo=Personal.ESTRUCTURA,
                                        fecha_alta=datetime.date(2026, 10, 1)), estructura,
                               coste_mensual=D("3000"))  # fmt: skip
    aviso = servicios.aviso_desviacion(servicios.coste_hora_a_fecha(HOY))
    assert aviso.startswith("El coste hora vigente difiere un 25,64 %")


def test_historial_del_coste_hora_vigente(estructura):
    from estructura.models import RegistroCosteHora

    ultimo = RegistroCosteHora.objects.first()
    assert ultimo.coste_hora == servicios.coste_hora_vigente().coste_hora
    assert ultimo.motivo == "Gasto de estructura «Seguro»: alta"
    antes = RegistroCosteHora.objects.count()
    servicios.coste_hora_vigente()  # nada ha cambiado: no se registra
    assert RegistroCosteHora.objects.count() == antes
    persona = Personal.objects.get(nombre="Operario 0")
    servicios.cambiar_nomina(persona, datetime.date(2026, 1, 1), D("2600"), estructura)
    ultimo = RegistroCosteHora.objects.first()
    assert ultimo.motivo == "Nómina de Operario 0 desde el 01/01/2026"
    assert ultimo.creado_por == estructura


def test_coste_hora_manual_provisional_hasta_que_se_puede_calcular(db, empresa, usuario_con_rol):
    from estructura.models import RegistroCosteHora

    assert servicios.coste_hora_vigente().coste_hora is None
    empresa.coste_hora_manual = D("22.5000")
    empresa.save()
    coste = servicios.coste_hora_vigente()
    assert (coste.coste_hora, coste.origen) == (D("22.5000"), "manual")
    assert coste.avisos[0] == "Coste hora manual: introduce tus costes para calcularlo."
    assert RegistroCosteHora.objects.first().motivo == "Coste hora manual provisional de Empresa"
    # En cuanto hay calendario y productivos, manda el calculado
    usuario = usuario_con_rol("Gerencia")
    servicios.guardar_calendario(CalendarioLaboral(anio=HOY.year), "", usuario)
    servicios.guardar_personal(Personal(nombre="Operario", fecha_alta=datetime.date(2026, 1, 1)),
                               usuario, coste_mensual=D("3000"))  # fmt: skip
    coste = servicios.coste_hora_vigente()
    assert coste.origen == "calculado" and coste.coste_hora != D("22.5000")
    assert not any("manual" in aviso for aviso in coste.avisos)


def test_la_mano_de_obra_propia_del_banco_sigue_al_coste_hora(estructura):
    from catalogos import servicios as catalogos
    from catalogos.models import LineaDescompuesto, Partida, Recurso

    banco = catalogos.banco_propio()
    propia = catalogos.guardar_recurso(
        Recurso(
            banco=banco,
            codigo="MO-OPERARIO",
            resumen="Operario",
            unidad="h",
            tipo=Recurso.MANO_OBRA,
            precio=D("20"),
            usa_coste_hora=True,
        ),
        estructura,
    )
    assert propia.precio == D("24.3750")  # toma el vigente al guardarse
    autonomo = catalogos.guardar_recurso(
        Recurso(banco=banco, codigo="MO-AUT", resumen="Autónomo por horas", unidad="h",
                tipo=Recurso.MANO_OBRA, precio=D("30")), estructura)  # fmt: skip
    partida = Partida.objects.create(banco=banco, codigo="P", resumen="Prueba", unidad="m²")
    LineaDescompuesto.objects.create(partida=partida, recurso=propia, rendimiento=D("2"))
    LineaDescompuesto.objects.create(partida=partida, recurso=autonomo, rendimiento=D("1"))
    persona = Personal.objects.get(nombre="Operario 0")
    servicios.cambiar_nomina(persona, datetime.date(2026, 1, 1), D("2980"), estructura)
    propia.refresh_from_db()
    autonomo.refresh_from_db()
    partida.refresh_from_db()
    assert propia.precio == D("25.3750") and propia.fuente_precio == catalogos.FUENTE_COSTE_HORA
    assert autonomo.precio == D("30")  # precio fijo: no cambia
    assert partida.precio == D("80.75")  # 2 × 25,375 + 30


def test_solo_la_mano_de_obra_usa_el_coste_hora(estructura):
    from catalogos import servicios as catalogos
    from catalogos.models import Recurso

    with pytest.raises(ValidationError):
        catalogos.guardar_recurso(
            Recurso(codigo="MT", resumen="Pintura", unidad="l", precio=D("3"), usa_coste_hora=True),
            estructura,
        )


def test_vacaciones_colectivas_en_el_calendario_y_aviso_en_el_cierre(estructura, client):
    from django.urls import reverse

    calendario = CalendarioLaboral.objects.get(anio=2026)
    texto = "06/07/2026-17/07/2026 Verano\n28/12/2026 Navidad"
    servicios.guardar_calendario(calendario, "", estructura, texto)
    assert calendario.periodos_vacaciones.count() == 2
    assert len(servicios.Datos().calendarios[2026].vacaciones) == 13
    cierre = servicios.proponer_cierre(2026, 7, estructura)
    assert cierre.dias_laborables == 13  # 23 laborables − 10 de vacaciones
    assert cierre.desviacion_pct == D("0.00")
    url = reverse("estructura:cierre", args=[2026, 7])
    client.force_login(estructura)
    assert "Sin vacaciones en el calendario" not in client.get(url).content.decode()
    servicios.guardar_calendario(calendario, "", estructura, "")
    html = client.get(url).content.decode()
    assert "Sin vacaciones en el calendario: las horas del mes pueden salir por encima" in html


@pytest.mark.parametrize("texto, error", [
    ("01/08/2026-31/07/2026", "termina antes de empezar"),
    ("01/08/2025-03/08/2025", "ha de ser de 2026"),
    ("03/08/2026-07/08/2026\n05/08/2026", "se solapa"),
    ("agosto", "no empieza por una fecha"),
])  # fmt: skip
def test_periodos_de_vacaciones_mal_escritos(texto, error):
    from estructura import calendario

    with pytest.raises(ValidationError) as fallo:
        calendario.leer_periodos(texto, 2026)
    assert error in fallo.value.message_dict["vacaciones"][0]


def test_festivos_oficiales_que_aplican_a_la_empresa(estructura, empresa):
    from estructura import calendario
    from estructura.models import FestivoOficial

    empresa.comunidad_autonoma, empresa.poblacion = "cataluna", "Villaejemplo"
    empresa.save()
    texto = ("06/01/2026 nacional Epifanía\n"
             "24/06/2026 autonómico Cataluña | San Juan\n"
             "19/03/2026 autonómico Comunitat Valenciana | San José\n"
             "16/09/2026 local villaejemplo | Fiesta mayor\n"
             "08/09/2026 local Otro Pueblo Demo | Fiesta")  # fmt: skip
    calendario.guardar_festivos(2026, texto, estructura)
    assert FestivoOficial.objects.count() == 5
    aplican = {f.descripcion for f in calendario.festivos_aplicables(2026)}
    assert aplican == {"Epifanía", "San Juan", "Fiesta mayor"}
    no_laborables = servicios.Datos().calendarios[2026].no_laborables
    assert f(2026, 6, 24) in no_laborables and f(2026, 3, 19) not in no_laborables
    # Se corrige en la misma lista: lo que se quita se borra, con historial
    calendario.guardar_festivos(2026, "\n".join(texto.splitlines()[:2]), estructura)
    assert FestivoOficial.objects.count() == 2
    assert calendario.texto_festivos(2026).splitlines()[1] == (
        "24/06/2026 autonómico Cataluña | San Juan")  # fmt: skip
    with pytest.raises(ValidationError) as fallo:
        calendario.leer_festivos("24/06/2026 autonómico Atlántida | Nada\n01/05/2026 regional",
                                 2026)  # fmt: skip
    assert len(fallo.value.message_dict["festivos"]) == 2


def test_pantalla_de_festivos_oficiales(estructura, usuario_con_rol, client):
    from django.urls import reverse

    url = reverse("estructura:festivos", args=[2026])
    client.force_login(estructura)
    respuesta = client.post(url, {"festivos": "01/05/2026 nacional Fiesta del Trabajo"})
    assert respuesta.status_code == 302
    html = client.get(url).content.decode()
    assert "Fiesta del Trabajo" in html and "Aplica" in html
    from core.tests.test_anchura import _comprobar_pantalla

    _comprobar_pantalla(html, "Festivos oficiales")
    error = client.post(url, {"festivos": "31/02/2026 nacional"}).content.decode()
    assert "no empieza por una fecha válida" in error
    client.force_login(usuario_con_rol("Oficina técnica"))
    assert client.post(url, {"festivos": ""}).status_code == 403


def test_vacaciones_sin_periodo_repartidas_por_meses():
    """Como en la demo: 22 días de convenio, 15 en periodos colectivos (8 en agosto y 7 en
    diciembre). Los 7 que faltan se reparten entre los 12 meses por sus días disponibles: los
    cierres suman las horas del año y, sin cambios, cada mes da desviación 0."""
    periodos = [(f(2026, 8, 10), f(2026, 8, 19)), (f(2026, 12, 21), f(2026, 12, 29))]
    cal = _con_vacaciones(periodos, dias_vacaciones=22)
    anio = cal[2026]
    assert anio.vacaciones_mes_anio == 15 and anio.vacaciones_sin_periodo == 7
    repartidas = sum(anio.vacaciones_repartidas_mes(m) for m in range(1, 13))
    assert repartidas.quantize(D("0.0001")) == 7
    dias = sum(anio.dias_trabajo_mes(m) for m in range(1, 13))
    assert dias.quantize(D("0.0001")) == anio.dias_laborables_anio
    horas = D("0")
    for mes in range(1, 13):
        cierre = calculos.cierre(2026, mes, cal, _plantilla(), _gastos())
        assert cierre.desviacion_pct == D("0.00"), mes
        horas += cierre.horas_efectivas
    esperado = anio.horas_anio_operario * 3  # 239 días × 8 h × 3 operarios
    assert abs(horas - esperado) <= D("0.06")  # solo el redondeo a céntimos de cada mes
    assert calculos.cierre(2026, 8, cal, _plantilla(), _gastos()).pct_horas_efectivas < 100
