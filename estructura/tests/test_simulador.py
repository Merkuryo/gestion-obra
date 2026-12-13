"""Pantallas del análisis del coste hora y del simulador: permisos, precio hora de referencia,
simulación con partida tipo y escenarios guardados (sin tocar los costes reales)."""

import datetime
from decimal import Decimal

import pytest
from django.utils import timezone

from estructura import analisis, servicios
from estructura.models import (
    CalendarioLaboral,
    EscenarioCosteHora,
    GastoEstructura,
    Personal,
    PrecioHoraReferencia,
    RegistroCosteHora,
)

pytestmark = pytest.mark.django_db
D = Decimal
ALTA = datetime.date(2026, 1, 1)
HOY = datetime.date(2026, 3, 10)


@pytest.fixture(autouse=True)
def hoy(monkeypatch):
    """Un día fijo de 2026 (el calendario de los datos es de 2026)."""
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: HOY)


@pytest.fixture
def datos(empresa, gerente):
    servicios.guardar_calendario(CalendarioLaboral(anio=2026, dias_vacaciones=21), "", gerente)
    operarios = [servicios.guardar_personal(Personal(nombre=f"Operario Demo {i}",
                                                     fecha_alta=ALTA),
                                            gerente, coste_mensual=D("2500"))
                 for i in range(3)]  # fmt: skip
    administrativa = servicios.guardar_personal(
        Personal(nombre="Administrativa Demo", tipo=Personal.ESTRUCTURA, fecha_alta=ALTA),
        gerente, coste_mensual=D("2800"),
    )  # fmt: skip
    alquiler = servicios.guardar_gasto(GastoEstructura(categoria="local", concepto="Alquiler nave",
                                                       importe=D("1200"), vigente_desde=ALTA),
                                       gerente)  # fmt: skip
    return {"operarios": operarios, "administrativa": administrativa, "alquiler": alquiler}


@pytest.fixture
def partida():
    from catalogos import servicios as catalogos
    from catalogos.models import LineaDescompuesto, Partida, Recurso

    banco = catalogos.banco_propio()
    mo = Recurso.objects.create(banco=banco, codigo="MO-1", resumen="Oficial pintor", unidad="h",
                                tipo=Recurso.MANO_OBRA, precio=D("20"), usa_coste_hora=True)  # fmt: skip  # noqa: E501
    pintura = Recurso.objects.create(banco=banco, codigo="MT-1", resumen="Pintura plástica",
                                     unidad="l", precio=D("3"))  # fmt: skip
    p = Partida.objects.create(banco=banco, codigo="P-1", resumen="Pintura dos manos",
                               unidad="m²")  # fmt: skip
    LineaDescompuesto.objects.create(partida=p, recurso=mo, rendimiento=D("0.1"))
    LineaDescompuesto.objects.create(partida=p, recurso=pintura, rendimiento=D("0.25"))
    return p


def test_permisos_de_las_pantallas(cliente_con_rol, datos):
    for rol in ("Gerencia", "Administración"):
        cliente = cliente_con_rol(rol)
        assert cliente.get("/costes/analisis/").status_code == 200, rol
        assert cliente.get("/costes/simulador/").status_code == 200, rol
        assert 'href="/costes/simulador/"' in cliente.get("/costes/").content.decode(), rol
    for rol in ("Oficina técnica", "Jefe de obra", "Encargado"):
        cliente = cliente_con_rol(rol)
        assert cliente.get("/costes/analisis/").status_code == 403, rol
        assert cliente.get("/costes/simulador/").status_code == 403, rol
        assert cliente.post("/costes/simulador/", {"accion": "simular"}).status_code == 403


def test_analisis_con_la_descomposicion_y_la_referencia(cliente_con_rol, datos):
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get("/costes/analisis/").content.decode()
    # 3 × 2.500 + 2.800 + 1.200 = 11.500 €/mes entre 480 h (3 × 1.920 / 12)
    assert "23,96" in html and "15,63" in html and "5,83" in html and "2,50" in html
    assert "Aún no hay un precio hora de referencia" in html
    respuesta = cliente.post("/costes/analisis/", {"importe": "30", "vigente_desde": "01/03/2026",
                                                   "descripcion": "Precio de mercado"})  # fmt: skip
    assert respuesta.status_code == 302
    referencia = PrecioHoraReferencia.objects.get()
    assert (
        referencia.importe == D("30") and referencia.history.first().history_change_reason == "Alta"
    )
    html = cliente.get("/costes/analisis/").content.decode()
    assert "6,04 €/h por encima" in html
    # (2.800 + 1.200) / (30 − 15,625) = 278,26 h; hoy, 3 × 1.920 / 12 = 480 h
    assert (
        "A 30,00 €/h, cada hora productiva deja 14,38 € para la estructura: hacen falta "
        "<strong>278 h</strong> al mes para pagarla; hoy tenéis 480 h."
    ) in html


def test_administracion_ve_pero_no_guarda(cliente_con_rol, datos):
    cliente = cliente_con_rol("Administración")
    html = cliente.get("/costes/analisis/").content.decode()
    assert "Guardar referencia" not in html
    assert (
        cliente.post(
            "/costes/analisis/", {"importe": "30", "vigente_desde": "01/03/2026"}
        ).status_code
        == 403
    )
    html = cliente.get("/costes/simulador/").content.decode()
    assert "Simular</button>" not in html and "Guardar escenario" not in html
    assert cliente.post("/costes/simulador/", {"accion": "simular"}).status_code == 403
    assert (
        cliente.post("/costes/simulador/", {"accion": "guardar", "nombre": "X"}).status_code == 403
    )
    assert not EscenarioCosteHora.objects.exists()


def test_simular_dos_operarios_mas_baja_el_coste_y_la_partida(cliente_con_rol, datos, partida,
                                                             gerente):  # fmt: skip
    cliente = cliente_con_rol("Gerencia")
    analisis.guardar_referencia(PrecioHoraReferencia(importe=D("30"), vigente_desde=ALTA),
                                gerente)  # fmt: skip
    registros = RegistroCosteHora.objects.count()
    html = cliente.post("/costes/simulador/", {
        "accion": "simular", "operarios_nuevos": "2", "partida": str(partida.pk),
    }).content.decode()  # fmt: skip
    # vigente 23,96 €/h; con 5 operarios: (5 × 2.500 + 2.800 + 1.200) / 800 h = 20,63 €/h
    assert "23,96 €/h" in html and "20,63 €/h" in html and "-3,33 €/h" in html
    assert "Partida tipo: P-1 Pintura dos manos" in html
    # vigente: 4.000 € / 14,375 = 278 h de 480; con los cambios, las mismas 278 h de 800
    assert "hoy tenéis 480 h." in html
    assert (
        "Con los cambios, a 30,00 €/h, cada hora productiva deja 14,38 € para la estructura: "
        "hacen falta <strong>278 h</strong> al mes para pagarla; habría 800 h."
    ) in html
    resultado = analisis.simular(analisis.cambios_de({"operarios_nuevos": 2}), partida)
    assert resultado.partida_simulada.mano_obra < resultado.partida_vigente.mano_obra
    assert resultado.partida_simulada.mano_obra == D("2.06")  # 0,1 h × 20,625
    assert resultado.partida_simulada.precio_calculado < resultado.partida_vigente.precio_calculado
    # nada real cambia
    assert Personal.objects.count() == 4 and RegistroCosteHora.objects.count() == registros


def test_quitar_personas_y_gastos_sueldos_y_vacaciones(datos):
    cambios = analisis.cambios_de({
        "quitar_personas": [datos["administrativa"].pk], "quitar_gastos": [datos["alquiler"].pk],
    })  # fmt: skip
    assert analisis.simular(cambios).simulacion.simulado.coste_hora == D("15.6250")
    sueldos = analisis.cambios_de({"pct_sueldos_productivos": "10"})
    assert analisis.simular(sueldos).simulacion.simulado.coste_hora == D("25.5208")
    vacaciones = analisis.simular(analisis.cambios_de({"dias_vacaciones": 30}))
    assert vacaciones.simulacion.simulado.horas_anio_operario == D("1848")


def _cliente(usuario):
    from django.test import Client

    cliente = Client()
    cliente.force_login(usuario)
    return cliente


def test_guardar_y_abrir_un_escenario(usuario_con_rol, datos, partida):
    cliente = _cliente(usuario_con_rol("Gerencia"))
    respuesta = cliente.post("/costes/simulador/", {
        "accion": "guardar", "nombre": "Empresa más grande", "notas": "Dos operarios más",
        "operarios_nuevos": "2", "gasto_1_concepto": "Furgoneta", "gasto_1_importe": "600",
        "gasto_1_periodicidad": "mensual", "partida": str(partida.pk),
    })  # fmt: skip
    escenario = EscenarioCosteHora.objects.get()
    assert (
        respuesta.status_code == 302
        and respuesta["Location"] == f"/costes/simulador/{escenario.pk}/"
    )
    assert escenario.cambios == {
        "operarios_nuevos": 2,
        "gastos_nuevos": [{"concepto": "Furgoneta", "importe": "600", "periodicidad": "mensual"}],
    }
    assert escenario.partida == partida
    assert escenario.history.first().history_change_reason == "Alta"
    # Al abrirlo se ve el resultado, también para Administración (solo lectura)
    administracion = _cliente(usuario_con_rol("Administración"))
    for c in (cliente, administracion):
        html = c.get(f"/costes/simulador/{escenario.pk}/").content.decode()
        assert "Escenario «Empresa más grande»" in html and "21,38 €/h" in html
    # Eliminar: solo quien edita
    url = f"/costes/simulador/{escenario.pk}/eliminar/"
    assert administracion.post(url).status_code == 403
    assert cliente.post(url).status_code == 302
    assert not EscenarioCosteHora.objects.exists()


def test_nombre_de_escenario_obligatorio_y_unico(cliente_con_rol, datos):
    cliente = cliente_con_rol("Gerencia")
    html = cliente.post("/costes/simulador/", {"accion": "guardar", "nombre": ""}).content.decode()
    assert "obligatorio" in html and not EscenarioCosteHora.objects.exists()
    cliente.post("/costes/simulador/", {"accion": "guardar", "nombre": "Uno"})
    html = cliente.post(
        "/costes/simulador/", {"accion": "guardar", "nombre": "Uno"}
    ).content.decode()
    assert EscenarioCosteHora.objects.count() == 1 and "Ya existe" in html
