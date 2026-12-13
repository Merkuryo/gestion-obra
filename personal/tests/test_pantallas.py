"""Pantallas del personal en obra: semana, calendario de cada persona, ausencias en su ficha,
pestaña Personal de la obra con la asignación y el cierre con las ausencias reales."""

import datetime

import pytest

from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from personal import servicios
from personal.models import AsignacionObra, Ausencia

pytestmark = pytest.mark.django_db
f = datetime.date


@pytest.fixture
def equipo(calendario, nueva_persona, nueva_obra, gerente):
    obra = nueva_obra("Reforma Ejemplo")
    ana, luis = nueva_persona("Ana Ejemplo", categoria="Oficial"), nueva_persona("Luis Prueba")
    hoy = datetime.date.today()
    servicios.asignar(ana, obra, hoy - datetime.timedelta(days=30), None, gerente)
    return obra, ana, luis


def test_semana_calendario_y_ausencias(equipo, client, gerente):
    obra, ana, luis = equipo
    client.force_login(gerente)
    html = client.get("/personal/", **EN).content.decode()
    _sin_ingles(html, "semana del personal")
    _comprobar_pantalla(html, "semana del personal")
    assert "Ana Ejemplo" in html and "Luis Prueba" in html and obra.codigo in html
    html = client.get(f"/personal/{ana.pk}/calendario/?mes=2026-08", **EN).content.decode()
    _sin_ingles(html, "calendario de una persona")
    _comprobar_pantalla(html, "calendario de una persona")
    assert "Vacaciones colectivas" in html and "Derecho: <strong>22</strong>" in html
    # Ausencias desde la ficha de la persona
    html = client.get(f"/costes/personal/{ana.pk}/", **EN).content.decode()
    _sin_ingles(html, "ficha de la persona con ausencias")
    assert "Ausencias y vacaciones" in html and "Añadir" in html
    respuesta = client.post(f"/personal/{ana.pk}/ausencias/", {
        "ausencia-tipo": "vacaciones", "ausencia-desde": "2026-06-01",
        "ausencia-hasta": "2026-06-30", "ausencia-nota": ""}, follow=True)  # fmt: skip
    texto = respuesta.content.decode()
    # 22 laborables de junio + 10 colectivas = 32, frente a 22: avisa, pero la guarda
    assert "guardada" in texto and "lleva 32: 10 de más" in texto
    ausencia = Ausencia.objects.get()
    assert servicios.vacaciones(ana, 2026).total == 32
    client.post(f"/personal/ausencias/{ausencia.pk}/borrar/")
    assert not Ausencia.objects.exists()


def test_pestana_personal_de_la_obra_y_asignar(equipo, client, gerente, usuario_con_rol):
    obra, ana, luis = equipo
    client.force_login(gerente)
    url = f"/obras/{obra.pk}/?pestana=personal"
    html = client.get(url, **EN).content.decode()
    _sin_ingles(html, "pestaña personal")
    _comprobar_pantalla(html, "pestaña personal")
    assert "Asignar una persona" in html and "Ana Ejemplo" in html
    datos = {"asignar-personal": str(luis.pk), "asignar-desde": "2026-12-14",
             "asignar-hasta": "", "asignar-nota": "Remates"}  # fmt: skip
    assert client.post(f"/obras/{obra.pk}/personal/asignar/", datos).status_code == 302
    nueva = AsignacionObra.objects.get(personal=luis)
    assert (nueva.desde, nueva.hasta, nueva.nota) == (f(2026, 12, 14), None, "Remates")
    html = client.post(f"/obras/{obra.pk}/personal/asignar/", datos).content.decode()
    assert "se solapan" in html  # vuelve a la pestaña con el error
    respuesta = client.post(f"/asignaciones/{nueva.pk}/", {
        "accion": "cambiar", f"a{nueva.pk}-desde": "2026-12-14",
        f"a{nueva.pk}-hasta": "2026-12-31", f"a{nueva.pk}-nota": "Remates"})  # fmt: skip
    assert respuesta.status_code == 302
    nueva.refresh_from_db()
    assert nueva.hasta == f(2026, 12, 31)
    client.post(f"/asignaciones/{nueva.pk}/", {"accion": "quitar"})
    assert not AsignacionObra.objects.filter(pk=nueva.pk).exists()
    # El jefe de obra asigna en sus obras; el encargado ve la pestaña de las suyas, sin asignar
    for rol, asigna in (("Jefe de obra", True), ("Encargado", False)):
        usuario = usuario_con_rol(rol)
        client.force_login(usuario)
        assert client.get(url).status_code == 404  # no es suya
        obra.asignados.add(usuario)
        html = client.get(url).content.decode()
        assert "Ana Ejemplo" in html and ("Asignar una persona" in html) == asigna
        respuesta = client.post(f"/obras/{obra.pk}/personal/asignar/",
                                {**datos, "asignar-desde": "2027-01-04"})  # fmt: skip
        assert respuesta.status_code == (302 if asigna else 403)
        if asigna:
            client.get(respuesta.url)  # se lleva el mensaje
        AsignacionObra.objects.filter(personal=luis, desde=f(2027, 1, 4)).delete()
        html = client.get("/personal/").content.decode()
        assert obra.codigo in html and "Luis Prueba" not in html  # solo sus obras
        assert client.get(f"/personal/{ana.pk}/calendario/").status_code == 403


def test_el_cierre_usa_las_ausencias_reales(equipo, gerente):
    from estructura import servicios as estructura

    obra, ana, luis = equipo
    baja = Ausencia(personal=luis, tipo=Ausencia.ENFERMEDAD, desde=f(2026, 9, 14),
                    hasta=f(2026, 9, 15))  # fmt: skip
    servicios.guardar_ausencia(baja, gerente)
    cierre = estructura.proponer_cierre(2026, 9, gerente)
    assert cierre.con_ausencias and cierre.dias_ausencia == 2
    assert not estructura.proponer_cierre(2026, 10, gerente).con_ausencias
