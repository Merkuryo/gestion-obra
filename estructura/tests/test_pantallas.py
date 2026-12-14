"""Pantallas de Costes: quién ve qué y que se pueda dar de alta todo desde ellas."""

import datetime
from decimal import Decimal

import pytest

from estructura import servicios
from estructura.models import CalendarioLaboral, CierreMensual, GastoEstructura, Personal

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def datos(empresa, gerente):
    usuario = gerente
    servicios.guardar_calendario(CalendarioLaboral(anio=2026, dias_vacaciones=21),
                                 "01/01/2026 Año Nuevo", usuario)  # fmt: skip
    alta = datetime.date(2026, 1, 1)
    persona = servicios.guardar_personal(Personal(nombre="Operario Ejemplo", fecha_alta=alta),
                                         usuario, coste_mensual=D("2500"))  # fmt: skip
    gasto = servicios.guardar_gasto(GastoEstructura(categoria="local", concepto="Alquiler nave",
                                                    importe=D("1200"), vigente_desde=alta),
                                    usuario)  # fmt: skip
    cierre = servicios.proponer_cierre(2026, 9, usuario)
    return {"persona": persona, "gasto": gasto, "cierre": cierre,
            "calendario": CalendarioLaboral.objects.get()}  # fmt: skip


def _urls(datos):
    return [
        "/costes/",
        "/costes/?fecha=2026-03-01",
        "/costes/cierres/",
        "/costes/cierres/2026/9/",
        "/costes/gastos/",
        "/costes/gastos/nuevo/",
        f"/costes/gastos/{datos['gasto'].pk}/",
        "/costes/personal/",
        "/costes/personal/nueva/",
        f"/costes/personal/{datos['persona'].pk}/",
        "/costes/calendario/",
        "/costes/calendario/nuevo/",
        f"/costes/calendario/{datos['calendario'].pk}/",
    ]


def test_gerencia_ve_todas_las_pantallas(cliente_con_rol, datos):
    cliente = cliente_con_rol("Gerencia")
    for url in _urls(datos):
        assert cliente.get(url).status_code == 200, url
    html = cliente.get("/costes/").content.decode()
    assert "€/h" in html and "Nóminas y Seguridad Social del personal productivo" in html


@pytest.mark.parametrize("rol", ["Oficina técnica", "Jefe de obra"])
def test_tecnicos_ven_el_coste_hora_sin_desglose_ni_personal(cliente_con_rol, datos, rol):
    cliente = cliente_con_rol(rol)
    html = cliente.get("/costes/").content.decode()
    assert "€/h" in html and "Nóminas y Seguridad Social" not in html
    assert "Nóminas productivas" not in cliente.get("/costes/cierres/2026/9/").content.decode()
    for url in ("/costes/gastos/", "/costes/personal/", "/costes/calendario/"):
        assert cliente.get(url).status_code == 403, url
    assert cliente.post("/costes/cierres/2026/9/", {"accion": "recalcular"}).status_code == 403


def test_encargado_sin_acceso(cliente_con_rol, datos):
    cliente = cliente_con_rol("Encargado")
    for url in _urls(datos):
        assert cliente.get(url).status_code == 403, url
    assert "/costes/" not in cliente.get("/").content.decode()


def test_nominas_solo_con_su_permiso(cliente_con_rol, datos):
    from core.models import Rol

    Rol.objects.filter(nombre="Administración").update(ver_nominas=False)
    cliente = cliente_con_rol("Administración")
    html = cliente.get(f"/costes/personal/{datos['persona'].pk}/").content.decode()
    assert "Cambiar la nómina" not in html and "2.500,00" not in html
    html = cliente.get("/costes/personal/nueva/").content.decode()
    assert "Coste empresa mensual" not in html and "bruto anual" not in html
    html = cliente_con_rol("Gerencia").get(f"/costes/personal/{datos['persona'].pk}/")
    assert "2.500,00" in html.content.decode()


def test_alta_de_gasto_persona_y_calendario_desde_las_pantallas(cliente_con_rol, datos):
    cliente = cliente_con_rol("Administración")
    respuesta = cliente.post(
        "/costes/gastos/nuevo/",
        {
            "categoria": "seguros",
            "concepto": "Seguro de responsabilidad civil",
            "importe": "1.800,00",
            "periodicidad": "anual",
            "prorrateo_meses": "1",
            "vigente_desde": "2026-01-01",
        },
    )
    assert respuesta.status_code == 302
    assert GastoEstructura.objects.get(concepto__startswith="Seguro").importe == D("1800")
    respuesta = cliente.post("/costes/personal/nueva/", {
        "nombre": "Peón", "tipo": "mixto", "fecha_alta": "2026-06-01",
        "coste_mensual": "2100"})  # fmt: skip
    assert "dedicación" in respuesta.content.decode().lower()  # mixto sin % de obra
    assert "primer apellido" in respuesta.content.decode().lower()  # obligatorio en la ficha
    cliente.post("/costes/personal/nueva/", {
        "nombre": "Peón", "primer_apellido": "Prueba", "tipo": "mixto", "pct_obra": "50",
        "fecha_alta": "2026-06-01", "coste_mensual": "2100"})  # fmt: skip
    persona = Personal.objects.get(nombre="Peón", primer_apellido="Prueba")
    assert str(persona) == "Peón Prueba"
    assert persona.nominas.get().coste_mensual == D("2100")
    cliente.post(f"/costes/personal/{persona.pk}/nomina/", {"vigente_desde": "2026-09-01",
                                                          "coste_mensual": "2200,00"})  # fmt: skip
    assert persona.nominas.count() == 2
    # Coste empresa calculado desde el bruto anual y la SS de la empresa: 30.000 × 1,315 / 12
    cliente.post(f"/costes/personal/{persona.pk}/nomina/", {"vigente_desde": "2026-10-01",
                                                          "bruto_anual": "30000",
                                                          "pct_ss_empresa": "31,5"})  # fmt: skip
    assert persona.nominas.last().coste_mensual == D("3287.50")
    respuesta = cliente.post(f"/costes/personal/{persona.pk}/nomina/",
                             {"vigente_desde": "2026-11-01"}, follow=True)  # fmt: skip
    assert "Escribe el coste empresa mensual o calcúlalo." in respuesta.content.decode()
    respuesta = cliente.post("/costes/calendario/nuevo/", {
        "anio": "2027", "jornada_horas": "8", "dias_vacaciones": "22", "coef_productividad": "100",
        "dias": "01/01/2027 Año Nuevo\n32/01/2027 mal"})  # fmt: skip
    assert "Línea 2" in respuesta.content.decode()


def test_cerrar_solo_gerencia_desde_la_pantalla(cliente_con_rol, datos):
    administracion = cliente_con_rol("Administración")
    html = administracion.get("/costes/cierres/2026/9/").content.decode()
    assert "Recalcular" in html and "Cerrar el mes" not in html
    administracion.post("/costes/cierres/2026/9/", {"accion": "cerrar"})
    assert not CierreMensual.objects.get().cerrado
    gerencia = cliente_con_rol("Gerencia")
    gerencia.post("/costes/cierres/2026/9/", {"accion": "cerrar"})
    assert CierreMensual.objects.get().cerrado
    assert "Reabrir el mes" in gerencia.get("/costes/cierres/2026/9/").content.decode()
    gerencia.post("/costes/cierres/2026/9/", {"accion": "reabrir", "motivo": "Factura tardía"})
    assert CierreMensual.objects.get().estado == CierreMensual.REABIERTO


def test_preparar_el_cierre_del_mes_anterior(cliente_con_rol, datos):
    cliente = cliente_con_rol("Administración")
    html = cliente.get("/costes/cierres/").content.decode()
    assert "Preparar el cierre de noviembre de 2026" in html or "Preparar el cierre de" in html
    respuesta = cliente.post("/costes/cierres/2026/8/", {"accion": "recalcular"})
    assert respuesta.status_code == 302
    assert CierreMensual.objects.filter(anio=2026, mes=8).exists()
