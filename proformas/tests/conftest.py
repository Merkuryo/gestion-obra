import datetime
from decimal import Decimal

import pytest

from obras import servicios as servicios_obras
from obras.tests.conftest import coste_hora  # noqa: F401
from obras.tests.test_aceptar import _nueva, enviado  # noqa: F401
from presupuestos.tests.conftest import cliente, nuevo_presupuesto  # noqa: F401

HOY = datetime.date(2026, 12, 10)
D = Decimal


@pytest.fixture
def obra(enviado, gerente):  # noqa: F811
    return servicios_obras.aceptar_presupuesto(enviado, _nueva(enviado), gerente)


def documentacion_en_regla(tercero, actor):
    """Los documentos de empresa que pide la CAE, vigentes (sin ellos no se le paga)."""
    from cae import servicios as cae
    from cae.models import DocumentoCAE, TipoDocumentoCAE

    for tipo in TipoDocumentoCAE.objects.filter(activo=True, aplica_a=TipoDocumentoCAE.EMPRESA):
        caduca = datetime.date(2099, 12, 31) if tipo.caduca else None
        documento = DocumentoCAE(tipo=tipo, tercero=tercero, fecha_caducidad=caduca,
                                 fecha_expedicion=datetime.date(2026, 1, 1))  # fmt: skip
        cae.guardar_documento(documento, actor)


@pytest.fixture
def subcontrata(nuevo_tercero, gerente):
    tercero = nuevo_tercero("Yesos Prueba SL", es_cliente=False, es_subcontrata=True)
    documentacion_en_regla(tercero, gerente)
    return tercero


@pytest.fixture
def contrato(obra, subcontrata, gerente):
    """Contrato aprobado con las dos líneas: paredes (toda) y techos (la mitad)."""
    from subcontratacion import servicios

    contrato = servicios.crear_contrato(obra, obra.lineas.first().seccion, subcontrata, gerente)
    lineas = {linea.codigo: linea for linea in obra.lineas.all()}
    servicios.guardar_lineas(contrato, {lineas["01.01"].pk: (D("1000"), D("2.0000")),
                                        lineas["01.02"].pk: (D("100"), D("2.5000"))},
                             gerente)  # fmt: skip
    return servicios.aprobar_contrato(contrato, gerente)


@pytest.fixture
def valorada_sub(contrato, gerente):
    """Valorada de subcontrata aprobada: 300 m² de paredes a 2 € y 40 de techos a 2,5 €."""
    from subcontratacion import valoradas

    valorada = valoradas.abrir_valorada(contrato, gerente, hoy=HOY)
    lineas = {lv.linea.linea.codigo: lv for lv in valorada.lineas.select_related("linea__linea")}
    valoradas.medir(valorada, {lineas["01.01"].pk: D("300"), lineas["01.02"].pk: D("40")},
                    gerente)  # fmt: skip
    valoradas.revisar(valorada, gerente)
    return valoradas.aprobar(valorada, gerente)


@pytest.fixture
def valorada_propia(obra, gerente):
    """Valorada propia aprobada del mismo periodo: 300 m² de paredes y 40 de techos."""
    from obras import produccion

    valorada = produccion.abrir_valorada(obra, obra.lineas.first().seccion, gerente, hoy=HOY)
    lineas = {lv.linea.codigo: lv for lv in valorada.lineas.select_related("linea")}
    produccion.medir(valorada, {lineas["01.01"].pk: D("300"), lineas["01.02"].pk: D("40")},
                     gerente)  # fmt: skip
    produccion.revisar(valorada, gerente)
    return produccion.aprobar(valorada, gerente)
