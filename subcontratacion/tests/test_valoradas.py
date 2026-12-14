"""Valorada de subcontrata: como la propia (medición a origen, periodo con el día de corte de
la obra, borrador → revisada → aprobada inmutable) pero contra lo asignado en el contrato, y
el aviso si la subcontrata certifica más de lo que tú certificas al cliente."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from obras import produccion
from subcontratacion import servicios, valoradas
from subcontratacion.models import ValoradaSubcontrata

from .conftest import HOY

pytestmark = pytest.mark.django_db
D = Decimal


def _por_codigo(valorada):
    return {lv.linea.linea.codigo: lv for lv in valorada.lineas.select_related("linea__linea")}


def test_valorada_de_subcontrata_de_principio_a_fin(contrato, gerente):
    with pytest.raises(ValidationError, match="contrato aprobado"):
        borrador = servicios.crear_contrato(
            contrato.obra,
            contrato.seccion,
            type(contrato.subcontrata).objects.create(
                razon_social="Otra Prueba SL", es_subcontrata=True
            ),
            gerente,
        )
        valoradas.abrir_valorada(borrador, gerente)
    v1 = valoradas.abrir_valorada(contrato, gerente, hoy=HOY)
    assert (v1.numero, v1.periodo) == (1, "01/12/2026 – 31/12/2026")
    assert valoradas.numero_documento(v1) == f"VS-001-{contrato.obra.codigo}-" + (
        f"{contrato.seccion.codigo}-" if contrato.seccion else "") + (
        f"{contrato.subcontrata.codigo_subcontrata}-01")  # fmt: skip
    lineas = _por_codigo(v1)
    valoradas.medir(v1, {lineas["01.01"].pk: D("300"), lineas["01.02"].pk: D("40")}, gerente)
    totales = valoradas.calcular(v1)
    assert totales.periodo == D("300") * 2 + D("40") * D("2.5")  # 700,00
    with pytest.raises(ValidationError, match="Ya hay una valorada abierta"):
        valoradas.abrir_valorada(contrato, gerente)
    valoradas.revisar(v1, gerente)
    valoradas.aprobar(v1, gerente)
    v1.refresh_from_db()
    assert v1.estado == ValoradaSubcontrata.APROBADA and v1.importe_periodo == D("700.00")
    with pytest.raises(ValidationError, match="no se cambia"):
        valoradas.medir(v1, {lineas["01.01"].pk: D("1")}, gerente)
    v2 = valoradas.abrir_valorada(contrato, gerente)
    assert (v2.numero, v2.periodo) == (2, "01/01/2027 – 31/01/2027")
    l2 = _por_codigo(v2)
    assert l2["01.01"].medicion_anterior == D("300")
    valoradas.medir(v2, {l2["01.01"].pk: D("1200")}, gerente)
    fila = next(f for f in valoradas.calcular(v2).filas if f.linea.linea.linea.codigo == "01.01")
    assert fila.periodo == D("900") and "Supera lo asignado" in fila.aviso


def test_aviso_si_la_subcontrata_certifica_mas_que_tu(contrato, gerente):
    obra, seccion = contrato.obra, contrato.seccion
    propia = produccion.abrir_valorada(obra, seccion, gerente, hoy=HOY)
    medidas = {lv.linea.codigo: lv for lv in propia.lineas.select_related("linea")}
    produccion.medir(propia, {medidas["01.01"].pk: D("250"), medidas["01.02"].pk: D("50")},
                     gerente)  # fmt: skip
    sub = valoradas.abrir_valorada(contrato, gerente, hoy=HOY)
    lineas = _por_codigo(sub)
    avisos = valoradas.medir(sub, {lineas["01.01"].pk: D("300"), lineas["01.02"].pk: D("40")},
                             gerente)  # fmt: skip
    totales = valoradas.calcular(sub)
    assert totales.propia == propia and totales.lineas_de_mas == 1
    assert "certifica más de lo que tú certificas" in totales.aviso_general
    paredes = next(f for f in totales.filas if f.linea.linea.linea.codigo == "01.01")
    assert paredes.propia == D("250") and paredes.mas_que_la_propia
    assert any("01.01" in a and "certifica más" in a for a in avisos)
    # Igualando la medición propia, el aviso desaparece (no bloquea en ningún caso)
    produccion.medir(propia, {medidas["01.01"].pk: D("300")}, gerente)
    assert valoradas.calcular(sub).lineas_de_mas == 0


def test_sin_valorada_propia_lo_dice(contrato, gerente):
    sub = valoradas.abrir_valorada(contrato, gerente, hoy=HOY)
    assert valoradas.calcular(sub).propia is None
    assert "Aún no hay valorada propia" in valoradas.avisos(sub)[-1]


def test_permisos_de_la_valorada_de_subcontrata(contrato, gerente, usuario_con_rol):
    jefe = usuario_con_rol("Jefe de obra")
    tecnico = usuario_con_rol("Oficina técnica")
    with pytest.raises(PermissionDenied):  # no es su obra
        valoradas.abrir_valorada(contrato, jefe)
    with pytest.raises(PermissionDenied):
        valoradas.abrir_valorada(contrato, usuario_con_rol("Administración"))
    contrato.obra.asignados.add(jefe)
    valorada = valoradas.abrir_valorada(contrato, jefe)
    linea = valorada.lineas.first()
    valoradas.medir(valorada, {linea.pk: D("10")}, jefe)
    with pytest.raises(PermissionDenied):
        valoradas.revisar(valorada, jefe)
    valoradas.revisar(valorada, tecnico)
    with pytest.raises(PermissionDenied):  # revisada: el jefe de obra ya no mide
        valoradas.medir(valorada, {linea.pk: D("11")}, jefe)
    valoradas.devolver(valorada, tecnico, "Revisar techos")
    valoradas.revisar(valorada, tecnico)
    with pytest.raises(PermissionDenied):
        valoradas.aprobar(valorada, tecnico)
    valoradas.aprobar(valorada, gerente)
    motivos = [h.history_change_reason for h in valorada.history.all()]
    assert "Aprobada" in motivos and "Devuelta a borrador: Revisar techos" in motivos
    # Con valoradas, el contrato ya no se anula
    with pytest.raises(ValidationError, match="tiene valoradas"):
        servicios.anular_contrato(contrato, gerente, "Motivo")
