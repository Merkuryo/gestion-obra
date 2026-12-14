"""Partes de trabajo (varias personas, avisos, entrada y salida al registro), mano de obra de la
obra (horas × coste hora del día o real del mes cerrado), horas objetivo por partida y registro
de jornada con totales y CSV."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from jornada import servicios
from jornada.models import Fichaje, HorasParte
from personal import servicios as personal

pytestmark = pytest.mark.django_db
D = Decimal
f = datetime.date
t = datetime.time
HOY = f(2026, 12, 10)


def _fila(persona, horas, **datos):
    return servicios.FilaParte(persona, D(horas) if horas else None, **datos)


@pytest.fixture
def equipo(calendario, nueva_persona, nueva_obra, gerente):
    obra, otra = nueva_obra("Reforma Ejemplo"), nueva_obra("Nave Demo")
    ana, luis = nueva_persona("Ana Ejemplo"), nueva_persona("Luis Prueba")
    personal.asignar(ana, obra, f(2026, 11, 2), None, gerente)
    return obra, otra, ana, luis


def test_parte_con_varias_personas_y_avisos(equipo, gerente, usuario_con_rol):
    obra, otra, ana, luis = equipo
    dia = f(2026, 12, 9)
    filas = [_fila(ana, "8", entrada=t(8, 0), salida=t(16, 30), nota="Tabiques"),
             _fila(luis, "4")]  # fmt: skip
    parte, avisos = servicios.guardar_parte(obra, dia, filas, gerente, "Llueve", hoy=HOY)
    assert avisos == ["Luis Prueba no está asignado a ninguna obra el 09/12/2026."]
    assert parte.horas.count() == 2 and parte.nota == "Llueve"
    fichaje = Fichaje.objects.get(personal=ana, fecha=dia)
    assert (fichaje.obra, fichaje.horas) == (obra, D("8.50"))
    # Las filas propuestas para corregirlo: las dos que tiene, con la entrada y salida de Ana
    propuestas = servicios.filas_propuestas(obra, dia)
    assert [(p.personal, p.horas, p.entrada) for p in propuestas] == [
        (ana, D("8.00"), t(8, 0)), (luis, D("4.00"), None)]  # fmt: skip
    # Sin Luis y con 6 h para Ana: se queda una línea; en la otra obra, 7 h más → aviso de 13 h
    servicios.guardar_parte(obra, dia, [_fila(ana, "6"), _fila(luis, "")], gerente, hoy=HOY)
    assert [(str(h.personal), h.horas) for h in parte.horas.all()] == [("Ana Ejemplo",
                                                                        D("6.00"))]  # fmt: skip
    _parte, avisos = servicios.guardar_parte(otra, dia, [_fila(ana, "7")], gerente, hoy=HOY)
    assert avisos == [
        f"Ana Ejemplo está asignado a {obra.codigo} el 09/12/2026, no a esta obra.",
        "Ana Ejemplo suma 13 h el 09/12/2026 entre todas las obras.",
    ]
    with pytest.raises(ValidationError, match="aún no ha llegado"):
        servicios.guardar_parte(obra, f(2026, 12, 11), [_fila(ana, "8")], gerente, hoy=HOY)
    with pytest.raises(ValidationError, match="al menos una persona"):
        servicios.guardar_parte(obra, f(2026, 12, 7), [_fila(ana, "")], gerente, hoy=HOY)
    with pytest.raises(ValidationError, match="dos veces"):
        servicios.guardar_parte(obra, dia, [_fila(ana, "2"), _fila(ana, "3")], gerente, hoy=HOY)
    # El encargado rellena los partes de sus obras, no los de las demás
    encargado = usuario_con_rol("Encargado")
    with pytest.raises(PermissionDenied):
        servicios.guardar_parte(obra, dia, [_fila(ana, "8")], encargado, hoy=HOY)
    obra.asignados.add(encargado)
    del encargado._permisos_efectivos
    servicios.guardar_parte(obra, dia, [_fila(ana, "8")], encargado, hoy=HOY)
    assert HorasParte.objects.get(parte__obra=obra).history.first().history_user == encargado


def test_mano_obra_con_el_coste_hora_del_dia_o_el_real_del_mes(equipo, gerente):
    from estructura.models import CierreMensual

    obra, _otra, ana, _luis = equipo
    assert servicios.mano_obra(obra) is None
    servicios.guardar_parte(obra, f(2026, 11, 10), [_fila(ana, "8")], gerente, hoy=HOY)
    servicios.guardar_parte(obra, f(2026, 12, 1), [_fila(ana, "4")], gerente, hoy=HOY)
    vigente = servicios.costes_hora([f(2026, 12, 1)])[f(2026, 12, 1)]
    assert vigente[1] == "provisional" and vigente[0] > 0
    CierreMensual.objects.create(anio=2026, mes=11, estado=CierreMensual.CERRADO,
                                 coste_hora_real=D("30.0000"))  # fmt: skip
    mano = servicios.mano_obra(obra)
    assert mano.horas == D("12.00")
    assert mano.coste == servicios.r2(D("240") + 4 * vigente[0])  # noviembre real: 8 h × 30
    assert mano.provisional
    meses = [(m, o) for m, _h, _c, o in mano.por_mes]
    assert meses == [(f(2026, 11, 1), "real"), (f(2026, 12, 1), "provisional")]
    # Corregir un parte del mes cerrado: con motivo, que queda en el historial
    with pytest.raises(ValidationError, match="escribe el motivo"):
        servicios.guardar_parte(obra, f(2026, 11, 10), [_fila(ana, "6")], gerente, hoy=HOY)
    parte, _ = servicios.guardar_parte(obra, f(2026, 11, 10), [_fila(ana, "6")], gerente,
                                       hoy=HOY, motivo="Eran 6 h")  # fmt: skip
    horas = HorasParte.objects.get(parte=parte)
    assert horas.horas == D("6")
    assert horas.history.first().history_change_reason == "Corrección con el mes cerrado: Eran 6 h"
    assert servicios.mano_obra(obra).horas == D("10.00")


def test_registro_de_jornada_con_totales_y_csv(equipo, gerente, usuario_con_rol):
    obra, otra, ana, luis = equipo
    for dia, entrada, salida, donde in ((f(2026, 12, 1), t(8), t(14), obra),
                                        (f(2026, 12, 1), t(15), t(17, 30), obra),
                                        (f(2026, 12, 9), t(7, 30), t(15, 30), otra)):  # fmt: skip
        servicios.guardar_fichaje(Fichaje(personal=ana, fecha=dia, entrada=entrada,
                                          salida=salida, obra=donde), gerente)  # fmt: skip
    with pytest.raises(ValidationError, match="Se solapa"):
        servicios.guardar_fichaje(Fichaje(personal=ana, fecha=f(2026, 12, 1), entrada=t(13),
                                          salida=t(16), obra=obra), gerente)  # fmt: skip
    with pytest.raises(ValidationError, match="después de la entrada"):
        servicios.guardar_fichaje(Fichaje(personal=luis, fecha=f(2026, 12, 2), entrada=t(13),
                                          salida=t(12)), gerente)  # fmt: skip
    registro = servicios.registro_mes([ana, luis], 2026, 12)
    dias = [(d.fecha, d.total) for d in registro[0].dias]
    assert dias == [(f(2026, 12, 1), D("8.50")), (f(2026, 12, 9), D("8.00"))]
    assert registro[0].semanas == [(f(2026, 11, 30), D("8.50")), (f(2026, 12, 7), D("8.00"))]
    assert (registro[0].total, registro[1].total) == (D("16.50"), D("0"))
    texto = servicios.csv_registro(registro, 2026, 12)
    assert texto.startswith("Nombre;Primer apellido;Segundo apellido;NIF;Fecha;")
    assert "Ana;Ejemplo;;;01/12/2026;15:00;17:30;2,5;" in texto
    assert "Ana;Ejemplo;;;Total 12/2026;;;16,5;;" in texto
    # El jefe de obra solo registra en sus obras, y solo ve a la gente de sus obras
    jefe = usuario_con_rol("Jefe de obra")
    with pytest.raises(ValidationError, match="Elige la obra"):
        servicios.guardar_fichaje(Fichaje(personal=ana, fecha=f(2026, 12, 2), entrada=t(8),
                                          salida=t(9)), jefe)  # fmt: skip
    with pytest.raises(PermissionDenied):
        servicios.guardar_fichaje(Fichaje(personal=ana, fecha=f(2026, 12, 2), entrada=t(8),
                                          salida=t(9), obra=obra), jefe)  # fmt: skip
    assert list(servicios.personas_del_registro(jefe, 2026, 12)) == []
    obra.asignados.add(jefe)
    del jefe._permisos_efectivos
    assert list(servicios.personas_del_registro(jefe, 2026, 12)) == [ana]


def test_quitar_asignacion_con_horas_no_se_puede(equipo, gerente):
    obra, _otra, ana, _luis = equipo
    asignacion = ana.asignaciones.get()
    servicios.guardar_parte(obra, f(2026, 12, 1), [_fila(ana, "8")], gerente, hoy=HOY)
    with pytest.raises(ValidationError, match="partes de trabajo"):
        personal.quitar_asignacion(asignacion, gerente)
