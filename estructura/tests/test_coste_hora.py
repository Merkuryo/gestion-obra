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
    cierre = calculos.cierre(2026, 9, _calendario(), _plantilla(), _gastos())
    assert cierre.nominas_productivas == D("7500.00")
    assert cierre.gastos_estructura == D("1400.00")
    assert cierre.horas_teoricas == D("480.00")
    assert cierre.dias_laborables == 22
    assert cierre.horas_efectivas == D("528.00")  # horas reales: 22 días × 8 h × 3 operarios
    assert cierre.pct_horas_efectivas == D("110.00")
    assert cierre.coste_hora_previsto == D("24.3750")  # vigente usado en el mes
    assert cierre.coste_hora_real == D("22.1591")  # 11.700 / 528
    assert cierre.desviacion_pct == D("-9.09")


def test_coeficiente_de_productividad():
    cal = _calendario(coef_productividad=D("80"))
    assert cal[2026].horas_mes_operario == D("128")
    resultado = calculos.coste_hora(HOY, cal, _plantilla(), _gastos())
    assert resultado.horas_productivas == D("384.00")
    assert resultado.coste_hora == D("30.4688")  # 11.700 / 384
    cierre = calculos.cierre(2026, 9, cal, _plantilla(), _gastos())
    assert cierre.horas_efectivas == D("422.40")  # 22 × 8 × 0,8 × 3


def test_cierre_con_alta_a_mitad_de_mes_cuenta_por_dias():
    alta = datetime.date(2026, 9, 16)  # 15 de los 30 días de septiembre
    nuevo = calculos.Persona("Operario 4", D("1"), alta, nominas=[(alta, D("2400"))])
    cierre = calculos.cierre(2026, 9, _calendario(), [*_plantilla(), nuevo], _gastos(),
                             otros_costes=D("300"))  # fmt: skip
    assert cierre.nominas_productivas == D("8700.00")
    assert cierre.operarios_productivos == D("3.50")
    assert cierre.horas_teoricas == D("560.00")
    assert cierre.horas_efectivas == D("616.00")  # 22 × 8 × 3,5
    assert cierre.coste_hora_real == D("21.4286")  # (8.700 + 2.800 + 1.400 + 300) / 616
    # previsto: 15 días a 24,375 y 15 a 14.100 / 640 = 22,0313 → media 23,2032
    assert cierre.coste_hora_previsto == D("23.2032")
    assert cierre.desviacion_pct == D("-7.65")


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
    assert filas[1]["estructura"] == "800.00" and filas[1]["coste_hora"] == "15.9091"
    assert filas[2]["estructura"] == "1000.00" and filas[2]["coste_hora"] == "14.2045"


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
    assert cierre.coste_hora_real == D("22.1591") and cierre.desviacion_pct == D("-9.09")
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
    assert servicios.aviso_desviacion(hoy) is None  # 24,375 frente a 22,1591: +10 %
    servicios.guardar_personal(Personal(nombre="Técnico", tipo=Personal.ESTRUCTURA,
                                        fecha_alta=datetime.date(2026, 10, 1)), estructura,
                               coste_mensual=D("3000"))  # fmt: skip
    aviso = servicios.aviso_desviacion(servicios.coste_hora_a_fecha(HOY))
    assert aviso.startswith("El coste hora vigente difiere un 38,21 %")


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
