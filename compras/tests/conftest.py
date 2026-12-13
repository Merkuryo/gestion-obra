import datetime
from decimal import Decimal

import pytest

from obras.tests.conftest import coste_hora  # noqa: F401
from obras.tests.test_aceptar import enviado  # noqa: F401
from presupuestos.tests.conftest import cliente, nuevo_presupuesto  # noqa: F401
from proformas.tests.conftest import obra  # noqa: F401

HOY = datetime.date(2026, 12, 10)
D = Decimal


@pytest.fixture
def proveedor(nuevo_tercero):
    return nuevo_tercero("Materiales Ejemplo SL", es_cliente=False, es_proveedor=True,
                         prov_plazo_pago_dias=30, prov_dias_pago_fijos="10,25")  # fmt: skip


@pytest.fixture
def placa(gerente):
    from compras import servicios
    from compras.models import Articulo

    return servicios.guardar_articulo(Articulo(codigo="PY13", descripcion="Placa de yeso 13 mm",
                                               unidad="m2"), gerente)  # fmt: skip


@pytest.fixture
def tarifa(placa, proveedor, gerente):
    from compras import servicios
    from compras.models import TarifaProveedor

    tarifa = TarifaProveedor(articulo=placa, proveedor=proveedor, precio=D("4.5"),
                             desde=datetime.date(2026, 1, 1))  # fmt: skip
    return servicios.guardar_tarifa(tarifa, gerente)


@pytest.fixture
def pedido(obra, proveedor, placa, tarifa, gerente):  # noqa: F811
    """Enviado: 100 m² de placa (precio de la tarifa, 4,50) y un andamio alquilado (300 €)."""
    from compras import servicios
    from compras.models import MAQUINARIA, LineaPedido

    pedido = servicios.crear_pedido(obra, proveedor, gerente, fecha=HOY)
    servicios.guardar_linea(pedido, LineaPedido(articulo=placa, cantidad=D("100")), gerente)
    servicios.guardar_linea(pedido, LineaPedido(descripcion="Alquiler de andamio", unidad="ud",
                                                cantidad=D("1"), precio=D("300"),
                                                tipo_coste=MAQUINARIA), gerente)  # fmt: skip
    return servicios.enviar(pedido, gerente)


def cantidades(pedido, placas=None, andamio=None):
    lineas = {linea.descripcion: linea.pk for linea in pedido.lineas.all()}
    datos = {}
    if placas is not None:
        datos[lineas["Placa de yeso 13 mm"]] = D(placas)
    if andamio is not None:
        datos[lineas["Alquiler de andamio"]] = D(andamio)
    return datos
