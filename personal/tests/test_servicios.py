"""Ausencias, contador de vacaciones, calendario de cada operario con los festivos locales de su
obra, asignación a obra y vistas semanales."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from estructura.models import CalendarioLaboral, FestivoOficial
from personal import servicios
from personal.calendario import Calendarios
from personal.models import Ausencia

pytestmark = pytest.mark.django_db
D = Decimal
f = datetime.date


def _ausencia(persona, desde, hasta, actor, tipo=Ausencia.VACACIONES, nota=""):
    return servicios.guardar_ausencia(Ausencia(personal=persona, tipo=tipo, desde=desde,
                                               hasta=hasta, nota=nota), actor)  # fmt: skip


def test_contador_de_vacaciones(calendario, nueva_persona, gerente):
    """22 días por convenio: 10 colectivos en agosto, 5 en junio (disfrutados a 1 de julio) y 4
    en diciembre (planificados): quedan 3. Si se planifican 5 más, avisa de 2 de más."""
    ana = nueva_persona("Ana Ejemplo")
    assert _ausencia(ana, f(2026, 6, 1), f(2026, 6, 7), gerente) == []  # con fin de semana
    assert _ausencia(ana, f(2026, 12, 21), f(2026, 12, 24), gerente) == []
    v = servicios.vacaciones(ana, 2026, hoy=f(2026, 7, 1))
    assert (v.derecho, v.colectivas, v.disfrutadas, v.planificadas, v.pendientes) == (
        22, 10, 5, 14, 3)  # fmt: skip
    avisos = _ausencia(ana, f(2026, 11, 2), f(2026, 11, 6), gerente)
    assert avisos == ["Ana Ejemplo tiene 22 días de vacaciones en 2026 y con esta lleva 24: 2 de "
                      "más."]  # fmt: skip
    # Una baja no cuenta como vacaciones
    _ausencia(ana, f(2026, 3, 2), f(2026, 3, 4), gerente, tipo=Ausencia.ENFERMEDAD)
    assert servicios.vacaciones(ana, 2026, hoy=f(2026, 7, 1)).pendientes == -2
    # Derecho propio y en proporción a los días de alta
    ana.dias_vacaciones = 25
    assert servicios.derecho_vacaciones(ana, 2026)[0] == 25
    luis = nueva_persona("Luis Prueba", fecha_alta=f(2026, 7, 1))
    assert servicios.derecho_vacaciones(luis, 2026) == (
        11,
        "convenio (calendario 2026), en proporción a 184 días de alta",
    )  # 22 × 184 / 365


def test_ausencias_sin_solaparse_y_dentro_del_alta(calendario, nueva_persona, gerente,
                                                   usuario_con_rol):  # fmt: skip
    ana = nueva_persona("Ana Ejemplo", fecha_baja=f(2026, 10, 1))
    _ausencia(ana, f(2026, 3, 2), f(2026, 3, 6), gerente, tipo=Ausencia.PERMISO)
    with pytest.raises(ValidationError, match="Se solapa"):
        _ausencia(ana, f(2026, 3, 6), f(2026, 3, 9), gerente)
    with pytest.raises(ValidationError, match="causa baja"):
        _ausencia(ana, f(2026, 9, 28), f(2026, 10, 2), gerente)
    with pytest.raises(ValidationError, match="Termina antes"):
        _ausencia(ana, f(2026, 5, 5), f(2026, 5, 4), gerente)
    with pytest.raises(PermissionDenied):  # la oficina técnica no lleva el personal
        _ausencia(ana, f(2026, 5, 4), f(2026, 5, 5), usuario_con_rol("Oficina técnica"))


def test_festivos_locales_del_municipio_de_la_obra(calendario, nueva_persona, nueva_obra,
                                                   empresa, gerente):  # fmt: skip
    """Asignada a una obra de Villa Ejemplo, su festivo local cuenta y el de la empresa no."""
    empresa.poblacion = "Pueblo Demo"
    empresa.save()
    for dia, municipio in ((f(2026, 5, 15), "Villa Ejemplo"), (f(2026, 5, 18), "Pueblo Demo")):
        FestivoOficial.objects.create(fecha=dia, ambito=FestivoOficial.LOCAL, municipio=municipio,
                                      descripcion=f"Fiesta de {municipio}")  # fmt: skip
    CalendarioLaboral.objects.get(anio=2026).dias_no_laborables.create(
        fecha=f(2026, 5, 20), tipo="local", descripcion="Romería de Pueblo Demo")  # fmt: skip
    obra = nueva_obra(poblacion="Villa Ejemplo")
    ana, luis = nueva_persona("Ana Ejemplo"), nueva_persona("Luis Prueba")
    servicios.asignar(ana, obra, f(2026, 5, 11), f(2026, 5, 29), gerente)
    calendarios = Calendarios(f(2026, 5, 11), f(2026, 5, 22))
    de_ana = {d.fecha: d for d in calendarios.de(ana)}
    de_luis = {d.fecha: d for d in calendarios.de(luis)}
    assert de_ana[f(2026, 5, 15)].festivo == "Fiesta de Villa Ejemplo"
    assert de_ana[f(2026, 5, 18)].laborable and de_ana[f(2026, 5, 20)].laborable
    assert de_ana[f(2026, 5, 18)].texto() == obra.codigo
    assert de_luis[f(2026, 5, 15)].laborable
    assert de_luis[f(2026, 5, 18)].festivo == "Fiesta de Pueblo Demo"
    assert de_luis[f(2026, 5, 20)].festivo == "Romería de Pueblo Demo"
    assert de_luis[f(2026, 5, 19)].texto() == "Sin obra"


def test_festivos_autonomicos_de_la_comunidad_de_la_obra(calendario, nueva_persona, nueva_obra,
                                                         empresa, gerente, client):  # fmt: skip
    """La empresa en Madrid; una obra en Toledo (Castilla-La Mancha): quien está asignado a
    ella tiene los festivos de Castilla-La Mancha y no los de Madrid."""
    from obras import estados

    empresa.comunidad_autonoma = "madrid"
    empresa.save()
    for dia, comunidad in ((f(2026, 5, 15), "castilla_la_mancha"), (f(2026, 5, 18), "madrid")):
        FestivoOficial.objects.create(fecha=dia, ambito=FestivoOficial.AUTONOMICO,
                                      comunidad=comunidad,
                                      descripcion=f"Día de {comunidad}")  # fmt: skip
    CalendarioLaboral.objects.get(anio=2026).dias_no_laborables.create(
        fecha=f(2026, 5, 20), tipo="autonomico",
        descripcion="Autonómico escrito a mano")  # fmt: skip
    obra = nueva_obra()
    estados.guardar_ubicacion(obra, "", "Villa Ejemplo", "toledo", gerente)
    assert obra.comunidad_autonoma == "castilla_la_mancha"
    ana, luis = nueva_persona("Ana Ejemplo"), nueva_persona("Luis Prueba")
    servicios.asignar(ana, obra, f(2026, 5, 11), f(2026, 5, 29), gerente)
    calendarios = Calendarios(f(2026, 5, 11), f(2026, 5, 22))
    de_ana = {d.fecha: d for d in calendarios.de(ana)}
    de_luis = {d.fecha: d for d in calendarios.de(luis)}
    assert de_ana[f(2026, 5, 15)].festivo == "Día de castilla_la_mancha"
    assert de_ana[f(2026, 5, 18)].laborable and de_ana[f(2026, 5, 20)].laborable
    assert de_luis[f(2026, 5, 15)].laborable
    assert de_luis[f(2026, 5, 18)].festivo == "Día de madrid"
    assert de_luis[f(2026, 5, 20)].festivo == "Autonómico escrito a mano"
    # La ubicación se cambia desde la ficha de la obra
    client.force_login(gerente)
    respuesta = client.post(f"/obras/{obra.pk}/ubicacion/", {
        "direccion": "Calle Ejemplo 1", "poblacion": "Villa Ejemplo",
        "provincia": "madrid"})  # fmt: skip
    obra.refresh_from_db()
    assert respuesta.status_code == 302 and obra.comunidad_autonoma == "madrid"
    assert "Cambiar la ubicación" in client.get(f"/obras/{obra.pk}/").content.decode()


def test_asignar_a_obra_por_fechas(calendario, nueva_persona, nueva_obra, gerente,
                                   usuario_con_rol):  # fmt: skip
    from obras.models import Obra

    obra, otra = nueva_obra("Reforma Ejemplo"), nueva_obra("Nave Demo")
    ana = nueva_persona("Ana Ejemplo")
    asignacion = servicios.asignar(ana, obra, f(2026, 3, 2), f(2026, 3, 31), gerente, "Tabiquería")
    with pytest.raises(ValidationError, match="se solapan"):
        servicios.asignar(ana, otra, f(2026, 3, 30), None, gerente)
    sin_fin = servicios.asignar(ana, otra, f(2026, 4, 1), None, gerente)
    with pytest.raises(ValidationError, match="se solapan"):
        servicios.asignar(ana, obra, f(2026, 9, 1), f(2026, 9, 30), gerente)
    servicios.cambiar_asignacion(sin_fin, f(2026, 4, 1), f(2026, 6, 30), "", gerente)
    servicios.asignar(ana, obra, f(2026, 9, 1), f(2026, 9, 30), gerente)
    with pytest.raises(ValidationError, match="se incorporó"):
        servicios.asignar(nueva_persona("Luis Prueba", fecha_alta=f(2026, 6, 1)), obra,
                          f(2026, 5, 1), None, gerente)  # fmt: skip
    cerrada = nueva_obra("Antigua Demo", estado=Obra.CERRADA)
    with pytest.raises(ValidationError, match="cerrada"):
        servicios.asignar(ana, cerrada, f(2026, 11, 2), None, gerente)
    jefe = usuario_con_rol("Jefe de obra")
    obra.asignados.add(jefe)
    with pytest.raises(PermissionDenied):  # asigna en sus obras, no en las demás
        servicios.asignar(ana, otra, f(2026, 11, 2), None, jefe)
    servicios.asignar(ana, obra, f(2026, 11, 2), f(2026, 11, 30), jefe)
    servicios.asignar(ana, obra, f(2026, 12, 1), None, usuario_con_rol("Administración"))
    assert asignacion.history.first().history_user == gerente
    servicios.quitar_asignacion(asignacion, gerente)
    assert not ana.asignaciones.filter(pk=asignacion.pk).exists()


def test_semanas_por_obra_y_por_persona(calendario, nueva_persona, nueva_obra, gerente):
    obra, otra = nueva_obra("Reforma Ejemplo"), nueva_obra("Nave Demo")
    ana, luis = nueva_persona("Ana Ejemplo"), nueva_persona("Luis Prueba")
    nueva_persona("Marta Demo", tipo="estructura")  # no es personal de obra
    servicios.asignar(ana, obra, f(2026, 3, 2), f(2026, 3, 4), gerente)
    servicios.asignar(ana, otra, f(2026, 3, 5), None, gerente)
    servicios.asignar(luis, obra, f(2026, 3, 2), None, gerente)
    _ausencia(luis, f(2026, 3, 4), f(2026, 3, 4), gerente, tipo=Ausencia.ACCIDENTE)
    lunes = servicios.lunes_de(f(2026, 3, 4))
    assert lunes == f(2026, 3, 2)
    filas = servicios.semana_de_obra(obra, lunes)
    assert [str(fila.persona) for fila in filas] == ["Ana Ejemplo", "Luis Prueba"]
    assert [d.texto() for d in filas[0].dias] == [obra.codigo, obra.codigo, obra.codigo,
                                                  otra.codigo, otra.codigo, "", ""]  # fmt: skip
    assert filas[1].dias[2].texto() == "Baja por accidente"
    assert filas[1].dias[2].texto(ve_tipo=False) == "Ausente"
    assert not filas[1].dias[2].trabaja and filas[1].dias[3].trabaja
    assert [str(fila.persona) for fila in servicios.semana_del_personal(lunes)] == [
        "Ana Ejemplo", "Luis Prueba"]  # fmt: skip
    # Una semana sin nadie en la obra
    assert servicios.semana_de_obra(obra, f(2026, 1, 5)) == []
