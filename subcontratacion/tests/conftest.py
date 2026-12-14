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


@pytest.fixture
def subcontrata(nuevo_tercero):
    return nuevo_tercero("Yesos Prueba SL", es_cliente=False, es_subcontrata=True)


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
