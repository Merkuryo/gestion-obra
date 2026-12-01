import pytest

from presupuestos import servicios
from presupuestos.models import Presupuesto


@pytest.fixture
def cliente(nuevo_tercero):
    return nuevo_tercero("Obras del Norte SL", es_cliente=True)


@pytest.fixture
def nuevo_presupuesto(gerente, cliente):
    def crear(**datos):
        datos.setdefault("cliente", cliente)
        datos.setdefault("tipo", Presupuesto.ESTUDIO)
        datos.setdefault("obra_prevista_nombre", "Reforma de oficinas")
        return servicios.crear_presupuesto(Presupuesto(**datos), gerente)

    return crear


@pytest.fixture
def version(nuevo_presupuesto, empresa):
    return nuevo_presupuesto().version_actual
