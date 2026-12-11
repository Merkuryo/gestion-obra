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


def test_9_simulador(empresa, gerente, monkeypatch):
    """Simulador: +2 operarios → baja el coste hora y se recalcula una partida tipo, sin tocar
    los costes reales."""
    from django.utils import timezone

    from catalogos import servicios as catalogos
    from catalogos.models import LineaDescompuesto, Partida, Recurso
    from estructura import analisis
    from estructura import servicios as estructura
    from estructura.models import CalendarioLaboral, GastoEstructura, Personal, RegistroCosteHora

    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: datetime.date(2026, 3, 10))
    alta = datetime.date(2026, 1, 1)
    estructura.guardar_calendario(CalendarioLaboral(anio=2026, dias_vacaciones=21), "", gerente)
    for n in range(3):
        estructura.guardar_personal(Personal(nombre=f"Operario Demo {n}", fecha_alta=alta),
                                    gerente, coste_mensual=D("2500"))  # fmt: skip
    estructura.guardar_personal(Personal(nombre="Administrativa Demo", fecha_alta=alta,
                                         tipo=Personal.ESTRUCTURA),
                                gerente, coste_mensual=D("2800"))  # fmt: skip
    estructura.guardar_gasto(GastoEstructura(categoria="local", concepto="Alquiler nave",
                                             importe=D("1200"), vigente_desde=alta), gerente)  # fmt: skip  # noqa: E501
    banco = catalogos.banco_propio()
    mo = Recurso.objects.create(banco=banco, codigo="MO-1", resumen="Oficial", unidad="h",
                                tipo=Recurso.MANO_OBRA, usa_coste_hora=True)  # fmt: skip
    partida = Partida.objects.create(banco=banco, codigo="P-1", resumen="Pintura", unidad="m²")
    LineaDescompuesto.objects.create(partida=partida, recurso=mo, rendimiento=D("0.1"))
    registros = RegistroCosteHora.objects.count()

    r = analisis.simular(analisis.cambios_de({"operarios_nuevos": 2}), partida)
    # (3 × 2.500 + 2.800 + 1.200) / 480 h = 23,9583 → (5 × 2.500 + 4.000) / 800 h = 20,625
    assert r.simulacion.vigente.coste_hora == D("23.9583")
    assert r.simulacion.simulado.coste_hora == D("20.6250")
    assert r.partida_vigente.mano_obra == D("2.40") and r.partida_simulada.mano_obra == D("2.06")
    assert r.partida_simulada.precio_calculado < r.partida_vigente.precio_calculado
    assert Personal.objects.count() == 4 and RegistroCosteHora.objects.count() == registros


# Lo que solo sale con «ver márgenes» (resultados, cálculo de la línea, parámetros)
MARCAS_MARGEN = ("sobre el coste", "Margen real", "% de beneficio")


def _paginas(presupuesto, obra=None):
    """Todas las páginas GET de un presupuesto (y de su obra): las rutas de las apps que van
    bajo presupuestos/<pk>/, con su primera línea para las de una línea."""
    import re

    from clausulas import urls as clausulas
    from obras import urls as obras
    from presupuestos import urls as presupuestos_urls

    linea = Linea.objects.filter(version__presupuesto=presupuesto).first()
    valores = {"pk": presupuesto.pk, "lpk": linea.pk if linea else 0}
    urls = []
    for modulo in (presupuestos_urls, clausulas, obras):
        for patron in modulo.urlpatterns:
            ruta = str(patron.pattern)
            if not ruta.startswith("presupuestos/<int:pk>/"):
                continue
            nombres = re.findall(r"<(?:int:)?(\w+)>", ruta)
            if set(nombres) - set(valores):
                continue
            urls.append("/" + re.sub(r"<(?:int:)?(\w+)>", lambda m: str(valores[m[1]]), ruta))
    if obra is not None:
        urls += [f"/obras/{obra.pk}/?pestana={p}" for p in ("presupuestos", "produccion",
                                                            "valoradas")]  # fmt: skip
    return urls


def _ve_algo(http, url, marcas):
    respuesta = http.get(url)
    if respuesta.status_code != 200 or "html" not in respuesta.get("Content-Type", ""):
        return []
    html = respuesta.content.decode()
    return [m for m in marcas if m in html]


def test_10_jefe_de_obra_ve_margenes_solo_de_sus_obras(nuevo_presupuesto, gerente,  # noqa: F811
                                                       usuario_con_rol, coste_hora):  # fmt: skip
    """El jefe de obra ve márgenes solo de sus obras (y de los presupuestos de esas obras);
    en ninguna página de otra obra ni de otro presupuesto. El encargado no ve ningún importe."""
    from django.test import Client

    from obras import servicios as obras

    def con_obra(nombre):
        p = nuevo_presupuesto()
        _linea(p, gerente, "Paredes", "10")
        estados.enviar(p, gerente)
        return p, obras.aceptar_presupuesto(p, obras.DatosAlta(nombre=nombre), gerente)

    suyo, su_obra = con_obra("Obra Demo Suya")
    otro, otra_obra = con_obra("Obra Demo Otra")
    sin_obra = nuevo_presupuesto()
    _linea(sin_obra, gerente, "Techos", "5")
    jefe, encargado = usuario_con_rol("Jefe de obra"), usuario_con_rol("Encargado")
    su_obra.asignados.add(jefe, encargado)
    http = Client()
    http.force_login(jefe)

    # en su obra, sí
    assert _ve_algo(http, f"/presupuestos/{suyo.pk}/resultados/", MARCAS_MARGEN)
    linea = suyo.version_actual.lineas.first()
    assert _ve_algo(http, f"/presupuestos/{suyo.pk}/lineas/{linea.pk}/valorar/",
                    MARCAS_MARGEN)  # fmt: skip
    # en ninguna página de otra obra ni de otro presupuesto
    for p, obra in ((otro, otra_obra), (sin_obra, None)):
        paginas = _paginas(p, obra)
        assert len(paginas) > 10
        for url in paginas:
            assert not _ve_algo(http, url, MARCAS_MARGEN), url
    for url in ("/presupuestos/", "/obras/", "/"):
        html = http.get(url).content.decode()
        assert not [m for m in MARCAS_MARGEN if m in html], url
        assert str(otro) not in html and str(sin_obra) not in html, url

    # el encargado no ve ningún importe, ni en su obra ni en el presupuesto de su obra
    http.force_login(encargado)
    for url in _paginas(suyo, su_obra) + ["/obras/", "/"]:
        assert not _ve_algo(http, url, (*MARCAS_MARGEN, "€")), url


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
