"""Pantallas de partes y registro de jornada, horas objetivo por partida y mano de obra en el
resultado de la obra."""

import datetime
from decimal import Decimal

import pytest

from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from jornada import servicios
from jornada.models import Fichaje, HorasParte, ParteTrabajo
from personal import servicios as personal
from proformas.tests.conftest import (  # noqa: F401
    cliente,
    coste_hora,
    enviado,
    nuevo_presupuesto,
    obra,
    valorada_propia,
)

pytestmark = pytest.mark.django_db
D = Decimal
f = datetime.date


def test_horas_objetivo_por_partida_y_resultado(valorada_propia, obra, gerente, client,  # noqa: F811
                                                nueva_persona):  # fmt: skip
    """Paredes a 0,2 h/m²: 1.000 m² contratados → 200 h; 300 producidos → 60 h; los partes
    llevan 70 h → 10 h más de las previstas. Las horas sin partida van aparte."""
    from presupuestos.models import Linea

    paredes = obra.lineas.get(codigo="01.01")
    Linea.objects.filter(pk=paredes.partida_origen_id).update(horas_ud=D("0.2"))
    ana = nueva_persona("Ana Ejemplo", fecha_alta=f(2026, 1, 1))
    hoy = datetime.date.today()
    for dia in range(1, 11):  # 10 días de 7 h en las paredes
        servicios.guardar_parte(obra, f(2026, 12, dia), [servicios.FilaParte(ana, D("7"),
                                                                             paredes)],
                                gerente, hoy=hoy)  # fmt: skip
    servicios.guardar_parte(obra, f(2026, 12, 11), [servicios.FilaParte(ana, D("5"))], gerente,
                            hoy=hoy)  # fmt: skip
    filas = {(h.linea.codigo if h.linea else None): h for h in servicios.horas_objetivo(obra)}
    assert (filas["01.01"].objetivo, filas["01.01"].objetivo_producido,
            filas["01.01"].reales, filas["01.01"].diferencia) == (
        D("200.00"), D("60.00"), D("70.00"), D("10.00"))  # fmt: skip
    assert filas[None].reales == D("5.00")
    client.force_login(gerente)
    html = client.get(f"/obras/{obra.pk}/?pestana=resultado", **EN).content.decode()
    _sin_ingles(html, "pestaña resultado con partes")
    assert "75 h de los partes" in html and "Horas por partida" in html
    html = client.get(f"/obras/{obra.pk}/?pestana=partes", **EN).content.decode()
    _sin_ingles(html, "pestaña partes")
    _comprobar_pantalla(html, "pestaña partes")
    assert "Parte de hoy" in html and "+10 h" in html


def test_parte_desde_el_movil(calendario, nueva_persona, nueva_obra, gerente, client,
                              usuario_con_rol):  # fmt: skip
    obra = nueva_obra("Reforma Ejemplo")  # noqa: F811
    ana, luis = nueva_persona("Ana Ejemplo"), nueva_persona("Luis Prueba")
    ayer = f(2026, 12, 9)  # un día pasado del año del calendario
    personal.asignar(ana, obra, ayer - datetime.timedelta(days=10), None, gerente)
    encargado = usuario_con_rol("Encargado")
    obra.asignados.add(encargado)
    client.force_login(encargado)
    url = f"/obras/{obra.pk}/partes/{ayer.isoformat()}/"
    html = client.get(url, **EN).content.decode()
    _sin_ingles(html, "parte de trabajo")
    assert "Ana Ejemplo" in html and "Añadir a otras personas" in html and "Poner 8 h" in html
    datos = {"filas": "4", "persona_0": str(ana.pk), "horas_0": "7,5", "entrada_0": "08:00",
             "salida_0": "16:00", "linea_0": "", "nota_0": "", "persona_1": str(luis.pk),
             "horas_1": "4", "persona_2": "", "horas_2": "", "nota": "Sin incidencias"}  # fmt: skip
    respuesta = client.post(url, datos, follow=True)
    texto = respuesta.content.decode()
    assert "guardado" in texto and "Luis Prueba no está asignado" in texto
    parte = ParteTrabajo.objects.get(obra=obra)
    assert sorted(parte.horas.values_list("horas", flat=True)) == [D("4.00"), D("7.50")]
    assert Fichaje.objects.get(personal=ana).salida == datetime.time(16)
    malo = client.post(url, {**datos, "horas_0": "siete"})
    assert malo.status_code == 422 and "no son horas" in malo.content.decode()
    # Encargado: ve la pestaña Partes, pero no el resultado ni los importes
    html = client.get(f"/obras/{obra.pk}/?pestana=partes").content.decode()
    assert "9/12/2026" in html and "Parte de hoy" in html and "Horas por partida" in html
    assert HorasParte.objects.count() == 2


def test_registro_de_jornada_csv_y_pdf(calendario, nueva_persona, nueva_obra, gerente, client):
    obra = nueva_obra("Reforma Ejemplo")  # noqa: F811
    ana = nueva_persona("Ana Ejemplo", nif="12345678Z")
    client.force_login(gerente)
    mes = f(2026, 12, 1)
    respuesta = client.post(f"/jornada/?mes={mes:%Y-%m}", {
        "personal": str(ana.pk), "fecha": mes.isoformat(), "entrada": "08:00",
        "salida": "13:00", "obra": str(obra.pk), "nota": ""}, follow=True)  # fmt: skip
    assert "guardado" in respuesta.content.decode()
    html = client.get(f"/jornada/?mes={mes:%Y-%m}", **EN).content.decode()
    _sin_ingles(html, "registro de jornada")
    _comprobar_pantalla(html, "registro de jornada")
    assert "Ana Ejemplo" in html and "5 h en el mes" in html and "12345678Z" in html
    csv = client.get(f"/jornada/registro.csv?mes={mes:%Y-%m}").content.decode()
    assert f"Ana;Ejemplo;;12345678Z;{mes:%d/%m/%Y};08:00;13:00;5;{obra.codigo};" in csv
    html = client.get(f"/jornada/registro.pdf?mes={mes:%Y-%m}&html=1").content.decode()
    assert "Registro de jornada" in html and "Total del mes" in html
    tramo = Fichaje.objects.get()
    client.post(f"/jornada/?mes={mes:%Y-%m}", {"borrar": str(tramo.pk)})
    assert not Fichaje.objects.exists()


def test_partida_subcontratada_sin_horas_propias(valorada_propia, obra, gerente,  # noqa: F811
                                                 nuevo_tercero):  # fmt: skip
    """Una línea asignada entera a una subcontrata con contrato aprobado no tiene horas propias
    previstas: sale como subcontratada, sin objetivo ni diferencia; asignada en parte, el
    objetivo se prorratea."""
    from subcontratacion.models import ContratoSubcontrata, LineaSubcontrato

    paredes = obra.lineas.get(codigo="01.01")
    subcontrata = nuevo_tercero("Techos Prueba SL", es_cliente=False, es_subcontrata=True)
    contrato = ContratoSubcontrata.objects.create(
        obra=obra, seccion=paredes.seccion, subcontrata=subcontrata, pct_retencion=0,
        regimen_iva="isp", creado_por=gerente)  # fmt: skip
    medicion = paredes.medicion_contratada
    LineaSubcontrato.objects.create(contrato=contrato, linea=paredes, creado_por=gerente,
                                    medicion=medicion, precio=D("1"))  # fmt: skip
    fila = next(h for h in servicios.horas_objetivo(obra) if h.linea == paredes)
    assert not fila.subcontratada  # en borrador aún no cuenta
    contrato.estado = ContratoSubcontrata.APROBADO
    contrato.save(update_fields=["estado"])
    fila = next(h for h in servicios.horas_objetivo(obra) if h.linea == paredes)
    assert fila.subcontratada and fila.objetivo is None and fila.diferencia is None
    # Asignada en un 40 %: el objetivo propio es el 60 % de las horas del presupuesto
    LineaSubcontrato.objects.filter(contrato=contrato).update(medicion=medicion * D("0.4"))
    fila = next(h for h in servicios.horas_objetivo(obra) if h.linea == paredes)
    horas_ud = paredes.partida_origen.horas_ud
    assert not fila.subcontratada and fila.pct_subcontratado == D("40.00")
    assert fila.objetivo == (horas_ud * medicion * D("0.6")).quantize(D("0.01"))
