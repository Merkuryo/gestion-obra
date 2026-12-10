"""Pruebas de aceptación que no tenían un test propio en su módulo. La lista
completa, con los tests que cubren cada una, está en ACEPTACION (conftest.py de la raíz); se
lanzan todas con `make aceptacion`."""

import datetime
from decimal import Decimal

import pytest

from clausulas.tests.test_oferta import biblioteca, en_biblioteca  # noqa: F401
from presupuestos import estados, salidas, valoracion
from presupuestos import servicios as presupuestos
from presupuestos.models import Linea
from presupuestos.tests.conftest import cliente, nuevo_presupuesto  # noqa: F401

pytestmark = pytest.mark.django_db
D = Decimal
PINTURA = [valoracion.DatosRecurso(tipo="material", descripcion="Material", consumo=D("0.25"),
                                   precio=D("3.00"), merma_pct=D("10"), unidad="ud")]  # fmt: skip


@pytest.fixture
def coste_hora(monkeypatch):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("23.6250"), "calculado"))


def _linea(p, actor, resumen, medicion, **datos):
    linea = presupuestos.nueva_linea(p.version_actual, actor, resumen=resumen, unidad="ud",
                                     medicion_cliente=D(medicion), codigo=datos.pop("codigo", ""))  # fmt: skip  # noqa: E501
    for campo, valor in {"precio_mo_ud": D("2.00"), **datos}.items():
        setattr(linea, campo, valor)
    return valoracion.guardar_valoracion(linea, actor, PINTURA)


def test_1_coste_hora_en_el_inicio(cliente_con_rol, empresa, monkeypatch):
    """El coste hora vigente se ve en el inicio de quien puede verlo."""
    from estructura import servicios as estructura

    class Coste:
        coste_hora, origen = D("24.3750"), "calculado"

    monkeypatch.setattr(estructura, "coste_hora_vigente", lambda: Coste)
    html = cliente_con_rol("Gerencia").get("/").content.decode()
    assert "Coste hora vigente: <strong" in html and "24,38 €/h" in html
    assert "Coste hora vigente" not in cliente_con_rol("Encargado").get("/").content.decode()


def test_5_instalaciones_con_desplazamiento_y_clases(nuevo_presupuesto, gerente, biblioteca,  # noqa: F811, E501
                                                     coste_hora):  # fmt: skip
    """Instalaciones con desplazamiento, una excluida, una opcional y una con discrepancia de
    medición → la oferta lleva la nota, las exclusiones y las cláusulas resueltas."""
    from empresa.models import Seccion

    ins = Seccion.objects.create(codigo="INS", nombre="Instalaciones")
    p = nuevo_presupuesto(seccion=ins, km_obra=D("31"), operarios_desplazados=2)
    normal = _linea(p, gerente, "Toma de corriente", "40", codigo="01")
    assert normal.calculo and D(str(normal.calculo.get("desplazamiento", "0"))) > 0
    _linea(p, gerente, "Cuadro general", "1", codigo="02", clase=Linea.EXCLUIDA,
           motivo="Lo suministra la propiedad")  # fmt: skip
    _linea(p, gerente, "Toma de datos", "10", codigo="03", clase=Linea.OPCIONAL)
    _linea(p, gerente, "Punto de luz", "25", codigo="04", medicion_revisada=D("28"))
    estados.enviar(p, gerente)
    p.refresh_from_db()
    html = salidas.html_oferta(p.version_actual, gerente, navegador=True)
    assert "Exclusiones" in html and "Cuadro general: Lo suministra la propiedad" in html
    assert "Opcionales (no incluidos en el total)" in html and "Toma de datos" in html
    assert "Notas de medición" in html and "según nuestra revisión son 28 ud" in html
    assert "transferencia a 60 días" in html and "{forma_pago}" not in html


def test_7_precio_por_debajo_del_coste_directo():
    """Un precio fijado por debajo del coste directo da un aviso rojo."""
    from presupuestos.calculos import ROJO, Parametros, Partida, Recurso, calcular_partida

    parametros = Parametros(coste_hora=D("23.625"), jornada=D("8"), km=D("0"),
                            importe_km=D("0.50"), operarios_desplazados=0, pct_desvio=D("2"),
                            pct_beneficio=D("10"))  # fmt: skip
    partida = Partida(medicion=D("100"), precio_mo_ud=D("2.00"), precio_fijado=D("1.50"),
                      recursos=[Recurso(consumo=D("0.25"), precio=D("3.00"))])  # fmt: skip
    calculo = calcular_partida(partida, parametros)
    assert (ROJO, "Precio por debajo del coste directo: pérdida segura.") in [
        (a.nivel, a.texto) for a in calculo.avisos]  # fmt: skip


@pytest.mark.skip(reason="Pendiente: el análisis del coste hora y el simulador (estructura de "
                  "costes) aún no están hechos.")  # fmt: skip
def test_9_simulador():
    """Simulador: +2 operarios → baja el coste hora y se recalcula una partida tipo."""


def test_10_jefe_de_obra_ve_margenes_de_sus_obras(nuevo_presupuesto, gerente, usuario_con_rol,  # noqa: F811, E501
                                                  coste_hora):  # fmt: skip
    """Jefe de obra: márgenes de los presupuestos de sus obras asignadas, no los de otras."""
    from core.permisos import puede_ver_margenes
    from obras import servicios as obras

    p = nuevo_presupuesto()
    _linea(p, gerente, "Paredes", "10")
    estados.enviar(p, gerente)
    obra = obras.aceptar_presupuesto(p, obras.DatosAlta(nombre="Obra Demo"), gerente)
    jefe = usuario_con_rol("Jefe de obra")
    assert not puede_ver_margenes(jefe, "presupuestos", obra=obra)
    obra.asignados.add(jefe)
    assert puede_ver_margenes(jefe, "presupuestos", obra=obra)


def test_13_aviso_por_el_inicio_previsto(nuevo_presupuesto, empresa, monkeypatch):  # noqa: F811
    """Un presupuesto con inicio previsto posterior avisa si el coste hora a esa fecha (con las
    altas ya registradas) se aparta del vigente más que el umbral."""
    from estructura import servicios as estructura
    from presupuestos.vistas_valoracion import aviso_fecha_inicio

    class A:
        coste_hora = D("20.0000")

    monkeypatch.setattr(estructura, "coste_hora_a_fecha", lambda fecha: A)
    p = nuevo_presupuesto(fecha_inicio_prevista=datetime.date.today()
                          + datetime.timedelta(days=30))  # fmt: skip
    aviso = aviso_fecha_inicio(p, D("24.0000"))
    assert aviso and "20,00 €/h" in aviso and "menos que el vigente (24,00 €/h)" in aviso
    assert aviso_fecha_inicio(p, D("21.0000")) is None  # dentro del umbral (15 %)


@pytest.mark.parametrize("caso", ["julio", "agosto", "repartidas"])
def test_17_cerrar_un_mes_sin_cambios(caso):
    """Cerrar un mes sin cambios de personal ni de gastos → coste hora real igual al previsto
    (desviación 0 %), con las vacaciones colectivas en julio, en agosto o repartidas por el año;
    el mes del cierre colectivo, con horas efectivas por debajo del 100 %."""
    from estructura import calculos
    from estructura.tests.test_coste_hora import (
        CASOS_VACACIONES,
        _con_vacaciones,
        _gastos,
        _plantilla,
    )

    calendario = _con_vacaciones(CASOS_VACACIONES[caso])
    for mes in range(1, 13):
        cierre = calculos.cierre(2026, mes, calendario, _plantilla(), _gastos())
        assert cierre.desviacion_pct == 0 and cierre.coste_hora_real == cierre.coste_hora_previsto
        if calendario[2026].dias_trabajo_mes(mes) == 0:
            assert cierre.pct_horas_efectivas < 100
