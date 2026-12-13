"""Valorada propia sobre las líneas de contrato: periodos, medición a origen, anterior y del
periodo, avisos de exceso (sin bloquear), borrador → revisada → aprobada (inmutable), un solo
periodo abierto por obra y sección, permisos y estados de la obra."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError

from core.tests.test_anchura import _comprobar_pantalla
from obras import estados, produccion, servicios
from obras.models import Obra, Periodo, Valorada

from .test_aceptar import _nueva, enviado  # noqa: F401

pytestmark = pytest.mark.django_db
D = Decimal
HOY = datetime.date(2026, 12, 10)


@pytest.fixture
def obra(enviado, gerente):  # noqa: F811
    return servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)


def _lineas(valorada):
    return {lv.linea.codigo: lv for lv in valorada.lineas.select_related("linea")}


def test_periodos_por_dia_de_corte():
    assert produccion.periodo_que_contiene(HOY, None) == (datetime.date(2026, 12, 1),
                                                          datetime.date(2026, 12, 31))  # fmt: skip
    assert produccion.periodo_que_contiene(HOY, 25) == (datetime.date(2026, 11, 26),
                                                        datetime.date(2026, 12, 25))  # fmt: skip
    assert produccion.periodo_que_contiene(datetime.date(2026, 12, 28), 25) == (
        datetime.date(2026, 12, 26), datetime.date(2027, 1, 25))  # fmt: skip
    # Corte el 31 en febrero: el último día del mes
    assert produccion.periodo_que_contiene(datetime.date(2027, 2, 10), 31) == (
        datetime.date(2027, 2, 1), datetime.date(2027, 2, 28))  # fmt: skip


def test_valorada_de_principio_a_fin(obra, gerente):
    v1 = produccion.abrir_valorada(obra, obra.lineas.first().seccion, gerente, hoy=HOY)
    obra.refresh_from_db()
    assert obra.estado == Obra.EN_PRODUCCION  # la primera valorada la pone en producción
    assert (v1.numero, v1.estado, str(v1.periodo)) == (1, Valorada.BORRADOR,
                                                       "01/12/2026 – 31/12/2026")  # fmt: skip
    lineas = _lineas(v1)
    produccion.medir(v1, {lineas["01.01"].pk: D("400"), lineas["01.02"].pk: D("50")}, gerente)
    totales = produccion.calcular(v1)
    fila = next(f for f in totales.filas if f.linea.linea.codigo == "01.01")
    precio = fila.precio
    assert (fila.anterior, fila.periodo, fila.origen) == (0, D("400"), D("400"))
    assert fila.importe_origen == (D("400") * precio).quantize(D("0.01"))
    assert fila.pct == D("40.00") and fila.diferencia == D("-600")
    with pytest.raises(ValidationError, match="Ya hay una valorada abierta"):
        produccion.abrir_valorada(obra, v1.seccion, gerente)
    produccion.revisar(v1, gerente)
    produccion.aprobar(v1, gerente)
    v1.refresh_from_db()
    assert v1.estado == Valorada.APROBADA and v1.importe_periodo == totales.periodo
    assert v1.periodo.estado == Periodo.CERRADO
    with pytest.raises(ValidationError, match="no se cambia"):
        produccion.medir(v1, {lineas["01.01"].pk: D("1")}, gerente)
    # Segunda: periodo siguiente; la anterior es la a origen de la aprobada; se corrige a la baja
    v2 = produccion.abrir_valorada(obra, v1.seccion, gerente)
    assert (v2.numero, str(v2.periodo)) == (2, "01/01/2027 – 31/01/2027")
    lineas2 = _lineas(v2)
    assert lineas2["01.01"].medicion_anterior == D("400")
    produccion.medir(v2, {lineas2["01.01"].pk: D("1150"), lineas2["01.02"].pk: D("40")},
                     gerente)  # fmt: skip
    t2 = produccion.calcular(v2)
    paredes = next(f for f in t2.filas if f.linea.linea.codigo == "01.01")
    techos = next(f for f in t2.filas if f.linea.linea.codigo == "01.02")
    assert paredes.periodo == D("750") and techos.periodo == D("-10")  # corrección
    assert paredes.aviso and "más de un 10 %" in paredes.aviso  # 1150 > 1000 × 1,10: avisa
    assert t2.anterior == totales.origen and t2.periodo == t2.origen - t2.anterior
    # Con movimientos, la aceptación ya no se deshace
    with pytest.raises(ValidationError, match="movimientos"):
        servicios.deshacer_aceptacion(obra.presupuesto_alta, gerente, "Motivo")


def test_un_solo_periodo_abierto_en_la_base_de_datos(obra, gerente):
    v1 = produccion.abrir_valorada(obra, obra.lineas.first().seccion, gerente)
    with pytest.raises(IntegrityError):
        Periodo.objects.create(obra=obra, seccion=v1.seccion, desde=HOY, hasta=HOY)


def test_permisos_de_la_valorada(obra, gerente, usuario_con_rol, django_user_model):
    seccion = obra.lineas.first().seccion
    jefe = usuario_con_rol("Jefe de obra")
    tecnico = usuario_con_rol("Oficina técnica")
    administracion = usuario_con_rol("Administración")
    with pytest.raises(PermissionDenied):  # no es su obra
        produccion.abrir_valorada(obra, seccion, jefe)
    with pytest.raises(PermissionDenied):
        produccion.abrir_valorada(obra, seccion, administracion)
    obra.asignados.add(jefe)
    valorada = produccion.abrir_valorada(obra, seccion, jefe)
    linea = valorada.lineas.first()
    produccion.medir(valorada, {linea.pk: D("10")}, jefe)
    with pytest.raises(PermissionDenied):  # el jefe de obra no revisa
        produccion.revisar(valorada, jefe)
    with pytest.raises(PermissionDenied):
        produccion.aprobar(valorada, tecnico)
    produccion.revisar(valorada, tecnico)
    with pytest.raises(PermissionDenied):  # revisada: el jefe de obra ya no mide
        produccion.medir(valorada, {linea.pk: D("11")}, jefe)
    with pytest.raises(ValidationError, match="corregir"):
        produccion.devolver(valorada, tecnico, "")
    produccion.devolver(valorada, tecnico, "Falta medir los techos")
    produccion.medir(valorada, {linea.pk: D("12")}, jefe)
    produccion.revisar(valorada, tecnico)
    with pytest.raises(PermissionDenied):
        produccion.aprobar(valorada, tecnico)
    produccion.aprobar(valorada, gerente)
    assert valorada.history.first().history_user == gerente
    assert "Devuelta a borrador: Falta medir" in " ".join(
        h.history_change_reason or "" for h in valorada.history.all())  # fmt: skip


def test_estados_de_la_obra(obra, gerente, usuario_con_rol):
    administracion = usuario_con_rol("Administración")
    with pytest.raises(ValidationError):  # en preparación no se paraliza
        estados.cambiar(obra, "paralizar", gerente, "Lluvia")
    seccion = obra.lineas.first().seccion
    v = produccion.abrir_valorada(obra, seccion, gerente)
    with pytest.raises(ValidationError, match="por qué"):
        estados.cambiar(obra, "paralizar", administracion, "")
    estados.cambiar(obra, "paralizar", administracion, "Falta de suministro")
    with pytest.raises(ValidationError):  # paralizada no se mide
        produccion.abrir_valorada(obra, seccion, gerente)
    estados.cambiar(obra, "reanudar", administracion)
    with pytest.raises(ValidationError, match="sin aprobar"):
        estados.cambiar(obra, "terminar", administracion)
    produccion.revisar(v, gerente)
    produccion.aprobar(v, gerente)
    avisos = estados.cambiar(obra, "terminar", administracion)
    assert avisos == ["2 líneas de contrato por debajo de lo contratado."]
    obra.refresh_from_db()
    assert obra.estado == Obra.TERMINADA
    with pytest.raises(PermissionDenied):  # los retrocesos, solo Gerencia
        estados.cambiar(obra, "retroceder", administracion, "Faltan remates")
    with pytest.raises(ValidationError):
        estados.cambiar(obra, "retroceder", gerente, "")
    estados.cambiar(obra, "retroceder", gerente, "Faltan remates")
    obra.refresh_from_db()
    assert obra.estado == Obra.EN_PRODUCCION
    assert "Faltan remates" in obra.history.first().history_change_reason
    # Liquidar llega con la certificación final
    assert not any(a["accion"] == "liquidar" for a in estados.acciones(obra, gerente))


def test_pantallas_de_la_valorada(obra, gerente, cliente_con_rol, django_user_model):
    cliente = cliente_con_rol("Oficina técnica")
    html = cliente.get(f"/obras/{obra.pk}/?pestana=valoradas").content.decode()
    assert "Valorada del periodo" in html and "Valoradas <span" in html
    _comprobar_pantalla(html, "Ficha de obra: valoradas")
    seccion = obra.lineas.first().seccion
    respuesta = cliente.post(f"/obras/{obra.pk}/valoradas/abrir/",
                             {"seccion": str(seccion.pk) if seccion else ""})  # fmt: skip
    valorada = Valorada.objects.get()
    assert respuesta.url == f"/valoradas/{valorada.pk}/"
    html = cliente.get(f"/valoradas/{valorada.pk}/").content.decode()
    _comprobar_pantalla(html, "Valorada")
    lineas = _lineas(valorada)
    nombre = f"origen_{lineas['01.01'].pk}"
    assert f'name="{nombre}"' in html and "Marcar como revisada" in html
    respuesta = cliente.post(f"/valoradas/{valorada.pk}/", {nombre: "1200,5"}, follow=True)
    html = respuesta.content.decode()
    assert "Mediciones guardadas" in html and "Supera lo contratado" in html  # aviso, no error
    lineas["01.01"].refresh_from_db()
    assert lineas["01.01"].medicion_origen == D("1200.500")
    respuesta = cliente.post(f"/valoradas/{valorada.pk}/", {nombre: "abc"})
    assert "no se entienden" in respuesta.content.decode()
    cliente.post(f"/valoradas/{valorada.pk}/estado/revisar/")
    cliente.force_login(gerente)
    html = cliente.get(f"/valoradas/{valorada.pk}/").content.decode()
    assert 'data-confirmar="Una valorada aprobada no se cambia' in html
    cliente.post(f"/valoradas/{valorada.pk}/estado/aprobar/")
    valorada.refresh_from_db()
    assert valorada.estado == Valorada.APROBADA
    html = cliente.get(f"/valoradas/{valorada.pk}/").content.decode()
    assert f'name="{nombre}"' not in html  # aprobada: sin campos
    pdf = cliente.get(f"/valoradas/{valorada.pk}/valorada.pdf?html=1").content.decode()
    assert "Valorada 1" in pdf and obra.codigo in pdf and "Importe del periodo" in pdf
    for pestana in ("presupuestos", "produccion"):
        html = cliente.get(f"/obras/{obra.pk}/?pestana={pestana}").content.decode()
        _comprobar_pantalla(html, f"Ficha de obra: {pestana}")
    assert "Ejecutado a origen" in html and "1.200,5" in html


def test_el_jefe_de_obra_no_ve_la_valorada_de_otra_obra(obra, gerente, cliente_con_rol):
    valorada = produccion.abrir_valorada(obra, obra.lineas.first().seccion, gerente)
    cliente = cliente_con_rol("Jefe de obra")
    assert cliente.get(f"/valoradas/{valorada.pk}/").status_code == 404
    assert cliente_con_rol("Encargado").get(f"/valoradas/{valorada.pk}/").status_code == 404


def test_medicion_negativa_en_el_periodo_avisa_y_no_bloquea(obra, gerente, client):
    seccion = obra.lineas.first().seccion
    v1 = produccion.abrir_valorada(obra, seccion, gerente, hoy=HOY)
    produccion.medir(v1, {_lineas(v1)["01.01"].pk: D("400")}, gerente)
    produccion.revisar(v1, gerente)
    produccion.aprobar(v1, gerente)
    v2 = produccion.abrir_valorada(obra, seccion, gerente)
    linea = _lineas(v2)["01.01"]
    with pytest.raises(ValidationError, match="no puede ser negativa"):
        produccion.medir(v2, {linea.pk: D("-1")}, gerente)  # a origen, nunca negativa
    avisos = produccion.medir(v2, {linea.pk: D("350")}, gerente)  # corrige 50 de más
    assert avisos == [f"{linea.linea}: {produccion.MEDICION_NEGATIVA}"]
    fila = next(f for f in produccion.calcular(v2).filas if f.linea == linea)
    assert fila.periodo == D("-50") and fila.importe_periodo < 0
    client.force_login(gerente)
    html = client.get(f"/valoradas/{v2.pk}/").content.decode()
    assert html.count("Medición negativa en el periodo: corrige un exceso anterior") == 2
    assert 'class="table-warning"' in html  # en la línea y en la cabecera
    produccion.revisar(v2, gerente)
    assert produccion.aprobar(v2, gerente).estado == Valorada.APROBADA  # nunca bloquea


def test_lista_con_el_importe_provisional_de_las_no_aprobadas(obra, gerente, client):
    from django.utils.formats import number_format

    valorada = produccion.abrir_valorada(obra, obra.lineas.first().seccion, gerente)
    lineas = _lineas(valorada)
    produccion.medir(valorada, {lineas["01.01"].pk: D("400")}, gerente)
    totales = produccion.calcular(valorada)
    assert totales.periodo > 0
    client.force_login(gerente)
    url = f"/obras/{obra.pk}/?pestana=valoradas"
    html = client.get(url).content.decode()
    importe = number_format(totales.periodo, 2, use_l10n=True, force_grouping=True)
    assert importe in html and "(borrador)" in html
    valorada.refresh_from_db()
    assert valorada.importe_periodo is None  # provisional: no se guarda
    produccion.revisar(valorada, gerente)
    assert "(sin aprobar)" in client.get(url).content.decode()
    produccion.aprobar(valorada, gerente)
    html = client.get(url).content.decode()
    assert importe in html and "(borrador)" not in html and "(sin aprobar)" not in html
