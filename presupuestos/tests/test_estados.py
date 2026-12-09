"""Estados del presupuesto: enviar (congela), versión nueva, aceptar (Gerencia), rechazar con
motivo, caducar, obra en firme con la propuesta de no adjudicados y duplicar."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from presupuestos import estados, servicios, valoracion
from presupuestos.models import Linea, Presupuesto, Version

pytestmark = pytest.mark.django_db
D = Decimal
PINTURA = [valoracion.DatosRecurso(tipo="material", descripcion="Pintura plástica",
                                   consumo=D("0.25"), precio=D("3.00"), merma_pct=D("10"),
                                   unidad="l")]  # fmt: skip


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("23.6250"), "calculado"))


@pytest.fixture
def presupuesto(nuevo_presupuesto, nuevo_contacto, cliente, empresa, gerente):
    contacto = nuevo_contacto("Eva Prueba", tercero=cliente, email="eva@ejemplo.test",
                              telefono="600000000")  # fmt: skip
    p = nuevo_presupuesto(km_obra=D("31"), operarios_desplazados=2, pct_beneficio=D("10"),
                          contacto=contacto)  # fmt: skip
    linea = servicios.nueva_linea(p.version_actual, gerente, resumen="Paredes", unidad="m2",
                                  medicion_cliente=D("1000"))  # fmt: skip
    linea.precio_mo_ud = D("2.00")
    valoracion.guardar_valoracion(linea, gerente, PINTURA)
    return p


def test_enviar_congela_la_version_y_copia_el_contacto(presupuesto, gerente):
    estados.enviar(presupuesto, gerente)
    presupuesto.refresh_from_db()
    version = presupuesto.version_actual
    assert presupuesto.estado == Presupuesto.ENVIADO and version.estado == Version.ENVIADA
    assert not version.editable and version.fecha_envio
    assert version.snapshot_totales["importe"] == "3360.00"
    assert version.snapshot_totales["coste_hora"] == ["23.6250"]
    assert (presupuesto.atencion_de, presupuesto.email) == ("Eva Prueba", "eva@ejemplo.test")
    assert presupuesto.history.first().history_change_reason.startswith("Enviado")
    with pytest.raises(ValidationError):  # lo enviado no se cambia
        servicios.nueva_linea(version, gerente, resumen="Otra")
    with pytest.raises(ValidationError):
        estados.enviar(presupuesto, gerente)


def test_no_se_envia_sin_incluidas_ni_con_lineas_sin_valorar(nuevo_presupuesto, presupuesto,
                                                           gerente, cliente):  # fmt: skip
    vacio = nuevo_presupuesto()
    with pytest.raises(ValidationError, match="al menos una partida incluida"):
        estados.enviar(vacio, gerente)
    servicios.nueva_linea(presupuesto.version_actual, gerente, resumen="Sin precio",
                          unidad="m2", medicion_cliente=D("5"))  # fmt: skip
    with pytest.raises(ValidationError, match="1 línea incluida sin valorar"):
        estados.enviar(presupuesto, gerente)


def test_version_nueva_copia_todo_y_la_enviada_no_cambia(presupuesto, gerente):
    estados.enviar(presupuesto, gerente)
    nueva = estados.nueva_version(presupuesto, gerente)
    presupuesto.refresh_from_db()
    assert presupuesto.estado == Presupuesto.BORRADOR and nueva.numero == 2 and nueva.editable
    copia = Linea.objects.get(version=nueva)
    assert copia.precio_ud == D("3.36") and copia.descompuesto.count() == 1
    assert copia.linea_anterior.version.estado == Version.ENVIADA
    copia.precio_fijado = D("4")
    valoracion.guardar_valoracion(copia, gerente)
    assert copia.linea_anterior.precio_ud == D("3.36")


def test_aceptar_solo_gerencia_y_deshacer(presupuesto, gerente, usuario_con_rol):
    estados.enviar(presupuesto, gerente)
    with pytest.raises(PermissionDenied):
        estados.aceptar(presupuesto, usuario_con_rol("Oficina técnica"))
    estados.aceptar(presupuesto, gerente)
    presupuesto.refresh_from_db()
    assert presupuesto.estado == Presupuesto.ACEPTADO
    assert presupuesto.version_actual.estado == Version.ACEPTADA
    with pytest.raises(ValidationError):
        estados.deshacer_aceptacion(presupuesto, gerente, "")
    estados.deshacer_aceptacion(presupuesto, gerente, "El cliente se ha equivocado")
    presupuesto.refresh_from_db()
    assert presupuesto.estado == Presupuesto.ENVIADO


def test_rechazar_con_motivo(presupuesto, gerente):
    with pytest.raises(ValidationError):  # un borrador no se rechaza
        estados.rechazar(presupuesto, gerente, Presupuesto.PRECIO)
    estados.enviar(presupuesto, gerente)
    with pytest.raises(ValidationError, match="motivo"):
        estados.rechazar(presupuesto, gerente, "")
    estados.rechazar(presupuesto, gerente, Presupuesto.PRECIO, "Más caro",
                     "Constructora Demo Sur SL", D("3000"))  # fmt: skip
    presupuesto.refresh_from_db()
    assert presupuesto.estado == Presupuesto.RECHAZADO
    assert presupuesto.adjudicado_a == "Constructora Demo Sur SL"
    assert presupuesto.history.first().history_change_reason == "Rechazado: Precio"


def test_caduca_al_pasar_la_validez(presupuesto, gerente):
    estados.enviar(presupuesto, gerente)
    version = presupuesto.version_actual
    version.fecha_envio = timezone.now() - datetime.timedelta(days=presupuesto.validez_dias + 1)
    version.save()
    assert estados.caducar_vencidos() == 1
    presupuesto.refresh_from_db()
    assert presupuesto.estado == Presupuesto.CADUCADO
    nueva = estados.nueva_version(presupuesto, gerente)  # reactivable como versión nueva
    assert nueva.numero == 2


def test_duplicar_y_obra_en_firme_con_no_adjudicados(presupuesto, gerente, nuevo_tercero):
    otro_cliente = nuevo_tercero("Constructora Demo Norte SL")
    copia = estados.duplicar_presupuesto(presupuesto, otro_cliente, None, gerente)
    presupuesto.refresh_from_db()
    assert copia.numero != presupuesto.numero and copia.cliente == otro_cliente
    assert copia.licitacion == presupuesto.licitacion and copia.licitacion is not None
    assert copia.duplicado_de == presupuesto and copia.estado == Presupuesto.BORRADOR
    linea = Linea.objects.get(version=copia.version_actual)
    assert linea.precio_ud == D("3.36") and linea.linea_anterior_id is None
    linea.precio_fijado = D("5")
    valoracion.guardar_valoracion(linea, gerente)
    assert Linea.objects.get(version=presupuesto.version_actual).precio_ud == D("3.36")
    # El original se adjudica: propone marcar la copia (enviada) como no adjudicada
    estados.enviar(copia, gerente)
    otros = estados.pasar_a_firme(presupuesto, gerente)
    assert otros == [copia]
    assert estados.marcar_no_adjudicados(presupuesto, otros, gerente) == 1
    copia.refresh_from_db()
    assert copia.estado == Presupuesto.RECHAZADO
    assert copia.motivo_rechazo == Presupuesto.NO_ADJUDICADA


def test_duplicar_con_contacto_de_otra_empresa(presupuesto, gerente, nuevo_tercero):
    otro_cliente = nuevo_tercero("Constructora Demo Norte SL")
    with pytest.raises(ValidationError, match="no es de ese cliente"):
        estados.duplicar_presupuesto(presupuesto, otro_cliente, presupuesto.contacto, gerente)


def test_parametros_cambiados_despues_de_valorar_no_dejan_enviar(presupuesto, gerente, client):
    """El caso de la demo: se valoró y luego cambiaron los kilómetros y el desvío."""
    version = presupuesto.version_actual
    assert valoracion.aviso_parametros(version) is None
    antes = Linea.objects.get(version=version).precio_ud
    presupuesto.km_obra, presupuesto.pct_desvio = D("60"), D("3.00")
    servicios.guardar_cabecera(presupuesto, gerente)
    assert valoracion.aviso_parametros(version) == (
        "La valoración no está al día: 1 línea valorada con parámetros antiguos.")  # fmt: skip
    client.force_login(gerente)
    html = client.get(f"/presupuestos/{presupuesto.pk}/").content.decode()
    assert "parámetros antiguos" in html and "Revalorar</button>" in html
    with pytest.raises(ValidationError, match="1 línea valorada con parámetros antiguos"):
        estados.enviar(presupuesto, gerente)
    assert valoracion.revalorar(version, gerente) == 1
    assert Linea.objects.get(version=version).precio_ud > antes
    assert valoracion.aviso_parametros(version) is None
    estados.enviar(presupuesto, gerente)


def test_margenes_del_capitulo_cambiados_despues_de_valorar(nuevo_presupuesto, gerente):
    p = nuevo_presupuesto(pct_beneficio=D("10"))
    capitulo = servicios.nuevo_capitulo(p.version_actual, gerente, titulo="Pintura")
    linea = servicios.nueva_linea(
        p.version_actual,
        gerente,
        dentro_de=capitulo,
        resumen="Paredes",
        unidad="m2",
        medicion_cliente=D("100"),
    )
    linea.precio_mo_ud = D("2.00")
    valoracion.guardar_valoracion(linea, gerente, PINTURA)
    capitulo.pct_beneficio = D("25")
    capitulo.save()
    assert len(valoracion.lineas_desactualizadas(p.version_actual)) == 1
    # la línea con su propio beneficio no depende del capítulo
    linea.refresh_from_db()
    linea.pct_beneficio = D("12")
    valoracion.guardar_valoracion(linea, gerente)
    assert valoracion.lineas_desactualizadas(p.version_actual) == []
