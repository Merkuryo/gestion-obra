"""Precios contradictorios (propuesto → aprobado → aceptado por el cliente, con su línea de
contrato medible), certificación final por sección (liquidación a origen, desviación cerrada,
retenciones con fecha), obra liquidada → en garantía → cerrada al devolver las retenciones."""

import datetime
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError

from certificacion import servicios
from certificacion.models import CertificacionFinal, PrecioContradictorio
from obras import estados, produccion
from obras.models import Obra
from proformas import servicios as proformas
from proformas.models import ProformaRecibida
from tesoreria import servicios as tesoreria

pytestmark = pytest.mark.django_db
D = Decimal
HOY = datetime.date(2026, 12, 10)


def _usuario(django_user_model, rol, nombre, obra=None):
    usuario = django_user_model.objects.create_user(nombre, password="x")
    usuario.groups.add(Group.objects.get(name=rol))
    if obra is not None:
        obra.asignados.add(usuario)
    return usuario


def _datos(obra, **otros):
    datos = dict(seccion=obra.lineas.first().seccion, codigo="", unidad="m2",
                 descripcion="Picado de enlucido suelto", precio=D("6.5"),
                 medicion_estimada=D("80"), justificacion="No estaba en proyecto")  # fmt: skip
    datos.update(otros)
    return servicios.DatosContradictorio(**datos)


def _lineas(valorada):
    return {lv.linea.codigo: lv for lv in valorada.lineas.select_related("linea")}


def test_contradictorio_de_propuesto_a_aceptado_y_medible(obra, gerente, django_user_model):
    tecnico = _usuario(django_user_model, "Oficina técnica", "ot_pc")
    jefe = _usuario(django_user_model, "Jefe de obra", "jo_pc", obra)
    with pytest.raises(PermissionDenied):
        servicios.proponer(obra, _datos(obra), jefe)  # el jefe de obra solo ve
    pc = servicios.proponer(obra, _datos(obra, unidad="m²"), tecnico)
    assert (pc.estado, pc.numero, pc.unidad) == (PrecioContradictorio.PROPUESTO,
                                                 "PC-001-0010001-01",
                                                 "m²")  # fmt: skip
    assert pc.importe_estimado == D("520.00")
    with pytest.raises(PermissionDenied):
        servicios.aprobar_contradictorio(pc, tecnico)  # aprueba Gerencia
    with pytest.raises(ValidationError, match="Primero lo aprueba Gerencia"):
        servicios.aceptar_cliente(pc, HOY, "Correo del cliente", tecnico)
    # Hay una valorada abierta en la sección: la línea nueva entra en ella al aceptar
    valorada = produccion.abrir_valorada(obra, pc.seccion, gerente, hoy=HOY)
    servicios.aprobar_contradictorio(pc, gerente)
    with pytest.raises(ValidationError, match="referencia|Indica con qué"):
        servicios.aceptar_cliente(pc, HOY, "", tecnico)
    pc = servicios.aceptar_cliente(pc, HOY, "Orden de cambio n.º 3", tecnico)
    assert pc.estado == PrecioContradictorio.ACEPTADO and pc.fecha_aceptacion == HOY
    linea = pc.linea
    assert linea.presupuesto is None and linea.capitulo == "Precios contradictorios"
    assert (linea.codigo, linea.medicion_contratada, linea.precio, linea.importe) == (
        pc.numero, D("80.000"), D("6.5000"), D("520.00"))  # fmt: skip
    lineas = _lineas(valorada)
    assert pc.numero in lineas
    produccion.medir(valorada, {lineas[pc.numero].pk: D("95")}, gerente)
    fila = next(f for f in produccion.calcular(valorada).filas
                if f.linea.linea_id == linea.pk)  # fmt: skip
    assert fila.importe_origen == D("617.50")
    with pytest.raises(ValidationError, match="no se anula"):
        servicios.anular_contradictorio(pc, gerente, "Error")
    # Con movimientos la aceptación del presupuesto ya no se deshace
    assert obra.tiene_movimientos()


def test_rechazar_y_anular_contradictorios(obra, gerente, django_user_model):
    tecnico = _usuario(django_user_model, "Oficina técnica", "ot_pc2")
    uno = servicios.proponer(obra, _datos(obra), tecnico)
    with pytest.raises(PermissionDenied):
        servicios.rechazar_contradictorio(uno, tecnico, "Caro")  # propuesto: lo rechaza Gerencia
    with pytest.raises(ValidationError, match="por qué"):
        servicios.rechazar_contradictorio(uno, gerente, "")
    servicios.rechazar_contradictorio(uno, gerente, "Precio por encima de mercado")
    otro = servicios.proponer(obra, _datos(obra, descripcion="Andamio extra"), tecnico)
    servicios.aprobar_contradictorio(otro, gerente)
    servicios.rechazar_contradictorio(otro, tecnico, "El cliente no lo acepta")
    tercero = servicios.proponer(obra, _datos(obra, descripcion="Limpieza final"), tecnico)
    servicios.anular_contradictorio(tercero, tecnico, "Duplicado")
    estados_finales = list(servicios.contradictorios_de(obra).values_list("estado", flat=True))
    assert estados_finales == ["rechazado", "rechazado", "anulado"]
    with pytest.raises(ValidationError, match="precio tiene que ser mayor"):
        servicios.proponer(obra, _datos(obra, precio=D("0")), tecnico)


def _administracion(django_user_model):
    from django.contrib.auth.models import Group

    usuario, _ = django_user_model.objects.get_or_create(username="adm_proformas")
    usuario.groups.add(Group.objects.get(name="Administración"))
    return usuario


def _terminar_con_todo(obra, gerente, contrato, valorada_propia, valorada_sub):
    """Valorada propia aprobada (300 + 40), proforma del cliente con retención 5 %, cruzada en
    discusión; proforma emitida a la subcontrata (retención del contrato); obra terminada."""
    recibida = ProformaRecibida(obra=obra, seccion=valorada_propia.seccion, numero_cliente="C-1",
                                fecha=HOY, desde=valorada_propia.periodo.desde,
                                hasta=valorada_propia.periodo.hasta, base=D("1000"),
                                pct_retencion=D("5"), regimen_iva="isp")  # fmt: skip
    admin = _administracion(type(gerente))
    proformas.registrar_recibida(recibida, admin)
    proformas.cruzar(recibida, valorada_propia, ProformaRecibida.DISCUSION, admin,
                     motivo="Medición discutida")  # fmt: skip
    emitida = proformas.preparar_emitida(valorada_sub, gerente)
    proformas.emitir(emitida, gerente, hoy=HOY)
    estados.cambiar(obra, "terminar", gerente)
    return recibida


def test_certificacion_final_liquida_y_la_obra_pasa_a_garantia(
        obra, gerente, contrato, valorada_propia, valorada_sub, django_user_model):  # fmt: skip
    recibida = _terminar_con_todo(obra, gerente, contrato, valorada_propia, valorada_sub)
    seccion = valorada_propia.seccion
    admin = _usuario(django_user_model, "Administración", "adm_cf")
    jefe = _usuario(django_user_model, "Jefe de obra", "jo_cf", obra)
    with pytest.raises(PermissionDenied):
        servicios.preparar(obra, seccion, jefe)
    cf = servicios.preparar(obra, seccion, admin)
    assert cf.numero == "CF-001-0010001" and cf.estado == cf.BORRADOR
    with pytest.raises(ValidationError, match="ya tiene"):
        servicios.preparar(obra, seccion, admin)
    liq = servicios.liquidar(obra, seccion, HOY)
    paredes = next(f for f in liq.filas if f.linea.codigo == "01.01")
    assert (paredes.contratada, paredes.origen, paredes.diferencia) == (
        D("1000.000"), D("300.000"), D("-700.000"))  # fmt: skip
    assert liq.de_mas == 0 and liq.de_menos == liq.ejecutado - liq.contratado
    assert liq.ejecutado == valorada_propia.importe_origen
    assert liq.reconocido == D("1000") and liq.desviacion == liq.ejecutado - D("1000")
    assert liq.retencion_cliente == D("50.00")
    assert liq.devolucion_cliente == datetime.date(2027, 12, 10)  # 12 meses
    sub = liq.subcontratas[0]
    assert sub.importe == valorada_sub.proformas.get().retencion
    assert sub.devolucion == datetime.date(2027, 12, 10)
    with pytest.raises(PermissionDenied):
        servicios.aprobar(cf, admin)
    with pytest.raises(ValidationError, match="reconoce el cliente o la asume"):
        servicios.aprobar(cf, gerente, hoy=HOY)
    servicios.guardar_cierre(cf, CertificacionFinal.ASUMIDA, "", "", admin)
    with pytest.raises(ValidationError, match="motivo"):
        servicios.aprobar(cf, gerente, hoy=HOY)
    servicios.guardar_cierre(cf, CertificacionFinal.ASUMIDA, "Medición no reconocida", "", admin)
    cf = servicios.aprobar(cf, gerente, hoy=HOY)
    obra.refresh_from_db()
    assert cf.estado == cf.APROBADA and cf.fecha == HOY and cf.desviacion == liq.desviacion
    assert cf.retencion_cliente == D("50.00") and len(cf.detalle["filas"]) == 2
    assert obra.estado == Obra.EN_GARANTIA and obra.fecha_fin_real == HOY
    razones = list(obra.history.values_list("history_change_reason", flat=True)[:2])
    assert razones[1].startswith("Liquidada") and razones[0].startswith("En garantía")
    with pytest.raises(ValidationError, match="no se cambia"):
        servicios.guardar_cierre(cf, "", "", "", admin)
    with pytest.raises(ValidationError, match="ya cerró la desviación"):
        proformas.cruzar(
            recibida, valorada_propia, ProformaRecibida.CONFORME, _administracion(django_user_model)
        )
    # Tesorería: devolución desde la certificación final, ya no provisional
    retenciones = {r.tipo: r for r in tesoreria.retenciones(obra)}
    assert retenciones["cobro"].devolucion == datetime.date(2027, 12, 10)
    assert not retenciones["cobro"].provisional and retenciones["cobro"].importe == D("50.00")
    # Lo congelado no cambia aunque cambien las condiciones después
    congelada = servicios.liquidacion_de(cf)
    assert congelada.ejecutado == cf.ejecutado and congelada.filas[0].linea.codigo == "01.01"


def test_devolver_las_retenciones_cierra_la_obra(
        obra, gerente, contrato, valorada_propia, valorada_sub, django_user_model):  # fmt: skip
    _terminar_con_todo(obra, gerente, contrato, valorada_propia, valorada_sub)
    seccion = valorada_propia.seccion
    cf = servicios.preparar(obra, seccion, gerente)
    servicios.guardar_cierre(cf, CertificacionFinal.RECONOCIDA, "Se cobra en la liquidación",
                             "", gerente)  # fmt: skip
    servicios.aprobar(cf, gerente, hoy=HOY)
    tecnico = _usuario(django_user_model, "Oficina técnica", "ot_dev")
    with pytest.raises(PermissionDenied):
        servicios.registrar_devolucion("cobro", obra, tecnico, HOY, D("50"), seccion=seccion)
    admin = _administracion(django_user_model)
    with pytest.raises(ValidationError, match="Solo quedan 50,00"):
        servicios.registrar_devolucion("cobro", obra, admin, HOY, D("60"), seccion=seccion)
    servicios.registrar_devolucion("cobro", obra, admin, HOY, D("50"), seccion=seccion)
    obra.refresh_from_db()
    assert obra.estado == Obra.EN_GARANTIA  # falta la de la subcontrata
    falta = servicios.pendiente("pago", obra, contrato=contrato)
    assert falta > 0
    servicios.registrar_devolucion("pago", obra, admin, HOY, falta, contrato=contrato)
    obra.refresh_from_db()
    assert obra.estado == Obra.CERRADA
    assert obra.history.first().history_change_reason == "Cerrada: retenciones devueltas"
    assert tesoreria.retenciones(obra) == []
    assert len(tesoreria.retenciones(obra, con_devueltas=True)) == 2
    with pytest.raises(ValidationError, match="retenciones devueltas"):
        servicios.anular(cf, gerente, "Error")


def test_anular_la_certificacion_aprobada_devuelve_la_obra_a_terminada(
        obra, gerente, contrato, valorada_propia, valorada_sub, django_user_model):  # fmt: skip
    _terminar_con_todo(obra, gerente, contrato, valorada_propia, valorada_sub)
    seccion = valorada_propia.seccion
    cf = servicios.preparar(obra, seccion, gerente)
    servicios.guardar_cierre(cf, CertificacionFinal.ASUMIDA, "Menor", "", gerente)
    servicios.aprobar(cf, gerente, hoy=HOY)
    admin = _usuario(django_user_model, "Administración", "adm_an")
    with pytest.raises(PermissionDenied):
        servicios.anular(cf, admin, "Error")
    servicios.anular(cf, gerente, "Faltaba una medición")
    obra.refresh_from_db()
    cf.refresh_from_db()
    assert obra.estado == Obra.TERMINADA and cf.estado == cf.ANULADA
    nueva = servicios.preparar(obra, seccion, gerente)
    assert nueva.numero == "CF-001-0010001-02"  # el número no se reutiliza


def test_sin_obra_terminada_no_hay_certificacion(obra, gerente):
    with pytest.raises(ValidationError, match="obra terminada"):
        servicios.preparar(obra, obra.lineas.first().seccion, gerente)
