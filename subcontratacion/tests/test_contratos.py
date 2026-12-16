"""Contrato de subcontrata: alta en borrador con las condiciones por defecto (retención del
5 % a 12 meses, ISP salvo obra sin ISP), líneas asignadas (todas o algunas, toda la medición
o parte) a su precio, aprobar y anular, permisos y resultado de cada línea frente a la venta."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from subcontratacion import servicios
from subcontratacion.models import ContratoSubcontrata

from .conftest import HOY

pytestmark = pytest.mark.django_db
D = Decimal


def _lineas(obra):
    return {linea.codigo: linea for linea in obra.lineas.all()}


def test_condiciones_por_defecto_y_heredadas(obra, subcontrata, gerente, empresa):
    seccion = obra.lineas.first().seccion
    contrato = servicios.crear_contrato(obra, seccion, subcontrata, gerente)
    assert (contrato.estado, contrato.pct_retencion, contrato.meses_devolucion,
            contrato.regimen_iva) == ("borrador", D("5.00"), 12, "isp")  # fmt: skip
    # Las condiciones «como cliente» del tercero no cuentan para sus contratos
    subcontrata.pct_retencion_garantia = D("7")
    subcontrata.save()
    assert servicios.condiciones_por_defecto(obra, subcontrata)["pct_retencion"] == D("5.00")
    # La subcontrata con su retención propia «como subcontrata» y la obra sin ISP
    subcontrata.sub_pct_retencion_garantia = D("3")
    subcontrata.save()
    obra.sin_isp = True
    datos = servicios.condiciones_por_defecto(obra, subcontrata)
    assert (datos["pct_retencion"], datos["regimen_iva"]) == (D("3"), "general")
    # Empresa con otra retención para las subcontratas
    empresa.pct_retencion_subcontratas = D("10")
    empresa.save()
    subcontrata.sub_pct_retencion_garantia = None
    assert servicios.condiciones_por_defecto(obra, subcontrata)["pct_retencion"] == D("10")
    with pytest.raises(ValidationError, match="ya tiene contrato"):
        servicios.crear_contrato(obra, seccion, subcontrata, gerente)


def test_solo_terceros_con_papel_de_subcontrata(obra, cliente, gerente):
    with pytest.raises(ValidationError, match="papel de subcontrata"):
        servicios.crear_contrato(obra, obra.lineas.first().seccion, cliente, gerente)


def test_asignar_lineas_todas_o_algunas_y_parte_de_la_medicion(obra, subcontrata, gerente):
    contrato = servicios.crear_contrato(obra, obra.lineas.first().seccion, subcontrata, gerente)
    lineas = _lineas(obra)
    avisos = servicios.guardar_lineas(contrato, {lineas["01.01"].pk: (D("400"), D("1.5"))},
                                      gerente)  # fmt: skip
    assert avisos == [] and contrato.lineas.get().medicion == D("400")
    # Cambiar: se añade la otra y se quita la primera (con historial)
    servicios.guardar_lineas(contrato, {lineas["01.02"].pk: (D("200"), D("3"))}, gerente)
    assert [ls.linea.codigo for ls in contrato.lineas.all()] == ["01.02"]
    with pytest.raises(ValidationError, match="mayor que 0"):
        servicios.guardar_lineas(contrato, {lineas["01.02"].pk: (D("0"), D("3"))}, gerente)
    # Más que lo contratado entre todas las subcontratas: aviso, no bloquea
    avisos = servicios.guardar_lineas(contrato, {lineas["01.02"].pk: (D("250"), D("3"))},
                                      gerente)  # fmt: skip
    assert len(avisos) == 1 and "contratado 200" in avisos[0]


def test_aprobar_y_anular(obra, subcontrata, gerente, usuario_con_rol):
    tecnico = usuario_con_rol("Oficina técnica")
    contrato = servicios.crear_contrato(obra, obra.lineas.first().seccion, subcontrata, tecnico)
    with pytest.raises(ValidationError, match="al menos una línea"):
        servicios.aprobar_contrato(contrato, gerente)
    linea = obra.lineas.first()
    servicios.guardar_lineas(contrato, {linea.pk: (D("10"), D("0"))}, tecnico)
    with pytest.raises(PermissionDenied):  # la oficina técnica prepara; aprueba Gerencia
        servicios.aprobar_contrato(contrato, tecnico)
    with pytest.raises(ValidationError, match="Falta el precio"):
        servicios.aprobar_contrato(contrato, gerente)
    servicios.guardar_lineas(contrato, {linea.pk: (D("10"), D("2"))}, tecnico)
    servicios.aprobar_contrato(contrato, gerente)
    contrato.refresh_from_db()
    assert contrato.estado == ContratoSubcontrata.APROBADO and contrato.aprobado_por == gerente
    with pytest.raises(ValidationError, match="aprobado no se cambia"):
        servicios.guardar_lineas(contrato, {linea.pk: (D("11"), D("2"))}, tecnico)
    with pytest.raises(ValidationError, match="por qué"):
        servicios.anular_contrato(contrato, gerente, "")
    servicios.anular_contrato(contrato, gerente, "Se hace con medios propios")
    contrato.refresh_from_db()
    assert contrato.estado == ContratoSubcontrata.ANULADO
    reasons = [h.history_change_reason for h in contrato.history.all()]
    assert "Aprobado" in reasons and "Anulado: Se hace con medios propios" in reasons
    # Anulado, la subcontrata puede tener otro contrato en la misma obra y sección
    servicios.crear_contrato(obra, linea.seccion, contrato.subcontrata, tecnico)


def test_permisos_por_rol(obra, subcontrata, usuario_con_rol):
    seccion = obra.lineas.first().seccion
    for rol in ("Administración", "Jefe de obra", "Encargado"):
        with pytest.raises(PermissionDenied):
            servicios.crear_contrato(obra, seccion, subcontrata, usuario_con_rol(rol))


def test_resultado_de_cada_linea_frente_a_la_venta(contrato, obra):
    lineas = _lineas(obra)
    resultado = servicios.resultado(contrato)
    paredes = next(f for f in resultado.filas if f.linea.linea.codigo == "01.01")
    venta = lineas["01.01"].precio
    assert paredes.importe_venta == (D("1000") * venta).quantize(D("0.01"))
    assert paredes.importe_subcontrata == D("2000.00")
    assert paredes.margen == paredes.importe_venta - D("2000.00")
    assert paredes.pct_margen == (paredes.margen / paredes.importe_venta * 100).quantize(
        D("0.01"))  # fmt: skip
    coste = lineas["01.01"].partida_origen.coste_total_ud
    assert paredes.coste_propio == coste
    assert paredes.ahorro == (D("1000") * coste).quantize(D("0.01")) - D("2000.00")
    techos = next(f for f in resultado.filas if f.linea.linea.codigo == "01.02")
    assert techos.medicion == D("100") and techos.importe_subcontrata == D("250.00")
    assert resultado.subcontrata == D("2250.00")
    assert resultado.margen == resultado.venta - D("2250.00")


def test_reabrir_un_contrato_aprobado(contrato, gerente, usuario_con_rol):
    """Gerencia lo reabre con motivo; queda en el historial y vuelve a aprobarse."""
    from subcontratacion import valoradas

    tecnico = usuario_con_rol("Oficina técnica")
    with pytest.raises(PermissionDenied):
        servicios.reabrir_contrato(contrato, tecnico, "Falta una línea")
    with pytest.raises(ValidationError, match="por qué"):
        servicios.reabrir_contrato(contrato, gerente, " ")
    valorada = valoradas.abrir_valorada(contrato, gerente, hoy=HOY)
    with pytest.raises(ValidationError, match="valorada sin aprobar"):
        servicios.reabrir_contrato(contrato, gerente, "Falta una línea")
    lineas = {lv.linea.linea.codigo: lv for lv in valorada.lineas.select_related("linea__linea")}
    valoradas.medir(valorada, {lineas["01.01"].pk: D("10")}, gerente)
    valoradas.revisar(valorada, gerente)
    valoradas.aprobar(valorada, gerente)
    servicios.reabrir_contrato(contrato, gerente, "Falta una línea")
    contrato.refresh_from_db()
    assert (contrato.estado, contrato.aprobado_por) == (ContratoSubcontrata.BORRADOR, None)
    assert contrato.history.first().history_change_reason == "Reabierto: Falta una línea"
    with pytest.raises(ValidationError, match="Solo se reabre"):
        servicios.reabrir_contrato(contrato, gerente, "Otra vez")
    # Se cambia el precio de la línea medida, pero no se quita
    ids = {lc.linea.codigo: lc.linea.pk for lc in contrato.lineas.select_related("linea")}
    with pytest.raises(ValidationError, match="ya tiene mediciones"):
        servicios.guardar_lineas(contrato, {ids["01.02"]: (D("100"), D("2.5"))}, gerente)
    servicios.guardar_lineas(contrato, {ids["01.01"]: (D("1000"), D("2.1")),
                                        ids["01.02"]: (D("100"), D("2.5"))}, gerente)  # fmt: skip
    servicios.aprobar_contrato(contrato, gerente)
    contrato.refresh_from_db()
    assert contrato.estado == ContratoSubcontrata.APROBADO


def test_cerrar_cuando_termina_y_deshacer_el_cierre(contrato, gerente, usuario_con_rol):
    """Gerencia lo cierra con la última valorada aprobada: ya no se valora, se pide evaluar y
    sigue en el Libro; el cierre se deshace con motivo."""
    from evaluaciones import servicios as evaluaciones
    from subcontratacion import libro, valoradas

    with pytest.raises(ValidationError, match="no tiene valoradas"):
        servicios.cerrar_contrato(contrato, gerente)
    valorada = valoradas.abrir_valorada(contrato, gerente, hoy=HOY)
    with pytest.raises(ValidationError, match="valorada sin aprobar"):
        servicios.cerrar_contrato(contrato, gerente)
    lineas = {lv.linea.linea.codigo: lv for lv in valorada.lineas.select_related("linea__linea")}
    valoradas.medir(valorada, {lineas["01.01"].pk: D("10")}, gerente)
    valoradas.revisar(valorada, gerente)
    valoradas.aprobar(valorada, gerente)
    with pytest.raises(PermissionDenied):
        servicios.cerrar_contrato(contrato, usuario_con_rol("Oficina técnica"))
    assert not evaluaciones.evaluable(contrato)
    servicios.cerrar_contrato(contrato, gerente)
    contrato.refresh_from_db()
    assert contrato.estado == ContratoSubcontrata.CERRADO and contrato.cerrado_por == gerente
    assert evaluaciones.evaluable(contrato)
    assert evaluaciones.pendientes(contrato.obra) == [contrato]
    assert contrato in [f.contrato for f in libro.filas(contrato.obra)]
    with pytest.raises(ValidationError, match="contrato aprobado"):
        valoradas.abrir_valorada(contrato, gerente)
    with pytest.raises(ValidationError, match="Solo se reabre un contrato aprobado"):
        servicios.reabrir_contrato(contrato, gerente, "Ampliación")
    with pytest.raises(ValidationError, match="por qué"):
        servicios.reabrir_cierre(contrato, gerente, "")
    servicios.reabrir_cierre(contrato, gerente, "Vuelve a repasar")
    contrato.refresh_from_db()
    assert (contrato.estado, contrato.cerrado_en) == (ContratoSubcontrata.APROBADO, None)
    assert contrato.history.first().history_change_reason == "Cierre deshecho: Vuelve a repasar"
