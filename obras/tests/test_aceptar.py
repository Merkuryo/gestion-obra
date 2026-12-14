"""Aceptar un presupuesto → alta de obra con su código analítico y las líneas de contrato, en
una transacción; deshacer sin movimientos; permisos (Gerencia confirma, Administración prepara)."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from obras import servicios
from obras.models import AltaPreparada, LineaContrato, Obra
from presupuestos import estados, valoracion
from presupuestos import servicios as servicios_presupuesto
from presupuestos.models import Linea, Presupuesto, Version
from terceros.models import ContadorCodigo

pytestmark = pytest.mark.django_db
D = Decimal
PINTURA = [valoracion.DatosRecurso(tipo="material", descripcion="Pintura plástica",
                                   consumo=D("0.25"), precio=D("3.00"), merma_pct=D("10"),
                                   unidad="l")]  # fmt: skip


def _linea(version, actor, resumen, medicion, clase=Linea.INCLUIDA, **datos):
    linea = servicios_presupuesto.nueva_linea(version, actor, resumen=resumen, unidad="m2",
                                              medicion_cliente=D(medicion), **datos)  # fmt: skip
    linea.precio_mo_ud = D("2.00")
    linea.clase = clase
    valoracion.guardar_valoracion(linea, actor, PINTURA)
    return linea


@pytest.fixture
def enviado(nuevo_presupuesto, nuevo_contacto, cliente, empresa, gerente):
    contacto = nuevo_contacto("Eva Prueba", tercero=cliente, telefono="+34 600 000 001")
    p = nuevo_presupuesto(contacto=contacto, obra_prevista_poblacion="Villa Ejemplo",
                          km_obra=D("12"))  # fmt: skip
    _linea(p.version_actual, gerente, "Paredes", "1000", codigo="01.01")
    _linea(p.version_actual, gerente, "Techos", "200", codigo="01.02")
    _linea(p.version_actual, gerente, "Opcional", "50", clase=Linea.OPCIONAL)
    estados.enviar(p, gerente)
    p.refresh_from_db()
    return p


def _nueva(p, **datos):
    datos.setdefault("nombre", p.obra_prevista_nombre)
    return servicios.DatosAlta(**datos)


def test_aceptar_da_de_alta_la_obra_con_codigo_y_lineas(enviado, gerente):
    propuesta = servicios.propuesta(enviado)
    assert (propuesta.codigo_cliente, propuesta.cliente_nuevo) == ("001", True)
    assert propuesta.codigo_obra == "0010001"
    assert not ContadorCodigo.objects.filter(serie="cliente").exists()  # proponer no gasta
    obra = servicios.aceptar_presupuesto(enviado, _nueva(enviado, poblacion="Villa Ejemplo"),
                                         gerente)  # fmt: skip
    enviado.refresh_from_db()
    assert enviado.estado == Presupuesto.ACEPTADO and enviado.obra == obra
    assert enviado.version_actual.estado == Version.ACEPTADA
    assert enviado.cliente.codigo_cliente == "001"
    assert obra.nivel_propio == 1  # por defecto, subcontrata de una constructora
    assert (obra.codigo, obra.estado, obra.poblacion) == ("0010001", Obra.EN_PREPARACION,
                                                          "Villa Ejemplo")  # fmt: skip
    assert obra.km_base == D("12") and obra.presupuesto_alta == enviado
    assert list(obra.contactos.all()) == [enviado.contacto]
    lineas = list(obra.lineas.order_by("orden"))
    assert [(x.codigo, x.medicion_contratada) for x in lineas] == [
        ("01.01", D("1000.000")),
        ("01.02", D("200.000")),
    ]  # la opcional no entra
    linea = Linea.objects.get(version=enviado.version_actual, codigo="01.01")
    assert (lineas[0].precio, lineas[0].importe) == (linea.precio_ud, linea.importe)
    assert lineas[0].partida_origen == linea and lineas[0].descripcion == "Paredes"
    total = estados.totales(enviado.version_actual)["importe"]
    assert sum(x.importe for x in lineas) == D(total)
    # Historial: quién y por qué
    assert obra.history.first().history_user == gerente
    assert "Alta al aceptar" in obra.history.first().history_change_reason
    assert enviado.history.first().history_change_reason.endswith("obra 0010001")
    assert lineas[0].history.first().history_user == gerente


def test_un_solo_asiento_de_alta_con_contactos_secciones_y_asignados(enviado, gerente):
    """El historial de la obra recién aceptada tiene un único asiento: el alta, con el contacto
    y la persona asignada ya puestos (no uno más por cada relación)."""
    from empresa.models import Seccion

    seccion = Seccion.objects.create(codigo="PYL", nombre="Pladur")
    Presupuesto.objects.filter(pk=enviado.pk).update(seccion=seccion)
    enviado.refresh_from_db()
    obra = servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    historial = list(obra.history.all())
    assert len(historial) == 1
    alta = historial[0]
    assert alta.history_type == "+" and alta.history_user == gerente
    assert alta.history_change_reason == f"Alta al aceptar el presupuesto {enviado}"
    assert [c.contacto_id for c in alta.contactos.all()] == [enviado.contacto_id]
    assert [s.seccion_id for s in alta.secciones.all()] == [seccion.pk]
    assert [a.usuario_id for a in alta.asignados.all()] == [enviado.responsable_id]


def test_segunda_obra_del_cliente_y_obra_existente(enviado, gerente, nuevo_presupuesto):
    obra = servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    otro = nuevo_presupuesto(obra_prevista_nombre="Ampliación")
    _linea(otro.version_actual, gerente, "Fachada", "30")
    estados.enviar(otro, gerente)
    propuesta = servicios.propuesta(otro)
    assert (propuesta.cliente_nuevo, propuesta.codigo_obra) == (False, "0010002")
    assert propuesta.obras_existentes == [obra]
    misma = servicios.aceptar_presupuesto(otro, servicios.DatosAlta(obra_existente=obra), gerente)
    assert misma == obra and obra.lineas.count() == 3
    assert Presupuesto.objects.filter(obra=obra).count() == 2
    # Deshacer el segundo quita solo sus líneas; la obra sigue
    servicios.deshacer_aceptacion(otro, gerente, "Error al elegir la obra")
    assert Obra.objects.filter(pk=obra.pk).exists() and obra.lineas.count() == 2


def test_codigos_elegidos_a_mano(enviado, gerente, nuevo_tercero):
    nuevo_tercero("Otro Cliente Ejemplo SL", codigo_cliente="")  # sin código
    with pytest.raises(ValidationError, match="cifras"):
        servicios.aceptar_presupuesto(enviado, _nueva(enviado, codigo_cliente="12a"), gerente)
    obra = servicios.aceptar_presupuesto(
        enviado, _nueva(enviado, codigo_cliente="123", sufijo_obra="45"), gerente)  # fmt: skip
    assert obra.codigo == "1230045"  # prueba de aceptación: obra 1230045
    # El contador salta al elegido: el siguiente cliente es el 124
    assert ContadorCodigo.objects.get(serie="cliente").ultimo == 123
    assert ContadorCodigo.objects.get(serie="obra123").ultimo == 45


def test_deshacer_borra_obra_y_lineas_y_no_libera_codigos(enviado, gerente):
    obra = servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    with pytest.raises(ValidationError, match="por qué"):
        servicios.deshacer_aceptacion(enviado, gerente, " ")
    servicios.deshacer_aceptacion(enviado, gerente, "El cliente se ha equivocado")
    enviado.refresh_from_db()
    assert enviado.estado == Presupuesto.ENVIADO and enviado.obra is None
    assert enviado.version_actual.estado == Version.ENVIADA
    assert not Obra.objects.filter(pk=obra.pk).exists()
    assert not LineaContrato.objects.exists()
    assert enviado.cliente.codigo_cliente == "001"  # el código del cliente se queda
    assert "El cliente se ha equivocado" in enviado.history.first().history_change_reason
    baja = Obra.history.filter(id=obra.pk).first()
    assert baja.history_type == "-" and baja.history_user == gerente
    # Volver a aceptar: el código de obra usado no se reutiliza
    otra = servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    assert otra.codigo == "0010002"


def test_no_se_deshace_con_movimientos(enviado, gerente, monkeypatch):
    servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    monkeypatch.setattr(Obra, "tiene_movimientos", lambda self: True)
    with pytest.raises(ValidationError, match="movimientos"):
        servicios.deshacer_aceptacion(enviado, gerente, "Motivo")
    enviado.refresh_from_db()
    assert enviado.estado == Presupuesto.ACEPTADO


def test_todo_o_nada(enviado, gerente, monkeypatch):
    def falla(*args, **kwargs):
        raise RuntimeError("fallo a mitad")

    monkeypatch.setattr(servicios, "_lineas_contrato", falla)
    with pytest.raises(RuntimeError):
        servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    enviado.refresh_from_db()
    assert enviado.estado == Presupuesto.ENVIADO and not Obra.objects.exists()
    assert not enviado.cliente.codigo_cliente
    assert not ContadorCodigo.objects.filter(serie="cliente").exists()


@pytest.mark.parametrize("rol", ["Administración", "Oficina técnica", "Jefe de obra",
                                 "Encargado"])  # fmt: skip
def test_solo_gerencia_acepta_y_deshace(enviado, gerente, usuario_con_rol, rol):
    usuario = usuario_con_rol(rol)
    with pytest.raises(PermissionDenied):
        servicios.aceptar_presupuesto(enviado, _nueva(enviado), usuario)
    servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    with pytest.raises(PermissionDenied):
        servicios.deshacer_aceptacion(enviado, usuario, "Motivo")


def test_administracion_prepara_y_gerencia_confirma(enviado, gerente, usuario_con_rol):
    with pytest.raises(PermissionDenied):
        servicios.preparar_alta(enviado, _nueva(enviado), usuario_con_rol("Oficina técnica"))
    administracion = usuario_con_rol("Administración")
    servicios.preparar_alta(enviado, _nueva(enviado, nombre="Oficinas Demo", sufijo_obra="7",
                                            nivel_propio=0), administracion)  # fmt: skip
    enviado.refresh_from_db()
    assert enviado.estado == Presupuesto.ENVIADO and not Obra.objects.exists()
    preparado = servicios.datos_preparados(enviado)
    assert (preparado.nombre, preparado.sufijo_obra) == ("Oficinas Demo", "7")
    assert preparado.nivel_propio == 0  # el cliente es la propiedad
    obra = servicios.aceptar_presupuesto(enviado, preparado, gerente)
    assert obra.codigo == "0010007" and obra.nombre == "Oficinas Demo"
    assert obra.nivel_propio == 0
    assert not AltaPreparada.objects.exists()


def test_la_obra_existente_tiene_que_ser_del_cliente(enviado, gerente, nuevo_presupuesto,
                                                     nuevo_tercero):  # fmt: skip
    ajeno = nuevo_tercero("Ajeno Ejemplo SL")
    otro = nuevo_presupuesto(cliente=ajeno)
    _linea(otro.version_actual, gerente, "Algo", "1")
    estados.enviar(otro, gerente)
    obra_ajena = servicios.aceptar_presupuesto(otro, _nueva(otro), gerente)
    with pytest.raises(ValidationError, match="mismo cliente"):
        servicios.aceptar_presupuesto(enviado, servicios.DatosAlta(obra_existente=obra_ajena),
                                      gerente)  # fmt: skip


def test_las_condiciones_de_la_obra_prevista_pasan_a_la_obra(enviado, gerente):
    from condiciones.servicios import resolver_condicion

    enviado.plazo_pago_dias = 45
    enviado.save()
    obra = servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    assert resolver_condicion(obra, "plazo_pago_dias") == (45, "obra")


def test_aceptacion_8_enviar_r2_aceptar(nuevo_presupuesto, empresa, gerente):
    """Prueba de aceptación 8: enviar, crear R2, aceptar → obra con líneas de contrato y el
    cliente recibe código si no tenía."""
    p = nuevo_presupuesto()
    _linea(p.version_actual, gerente, "Paredes", "100", codigo="01")
    estados.enviar(p, gerente)
    r2 = estados.nueva_version(p, gerente)
    linea = Linea.objects.get(version=r2)
    linea.medicion_cliente = D("120")
    servicios_presupuesto.guardar_linea(linea, gerente)
    p.refresh_from_db()
    estados.enviar(p, gerente)
    assert not p.cliente.codigo_cliente
    estados.aceptar(p, gerente)
    p.refresh_from_db()
    assert p.estado == Presupuesto.ACEPTADO and p.cliente.codigo_cliente == "001"
    assert p.obra.codigo == "0010001" and p.obra.estado == Obra.EN_PREPARACION
    contrato = p.obra.lineas.get()
    assert contrato.medicion_contratada == D("120.000")  # de R2, la aceptada
    assert contrato.partida_origen.version == r2
    assert p.versiones.get(numero=1).estado != Version.ACEPTADA
