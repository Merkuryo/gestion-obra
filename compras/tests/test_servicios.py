"""Compras: tarifas, pedidos, albaranes contra pedido, facturas contra albaranes, cuadre a tres
bandas y coste de compras en el resultado de la obra."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from compras import servicios
from compras.models import Articulo, FacturaProveedor, LineaPedido, PedidoCompra, TarifaProveedor

from .conftest import HOY, cantidades

pytestmark = pytest.mark.django_db
D = Decimal


def test_tarifa_nueva_cierra_la_anterior_y_comparativo(placa, proveedor, tarifa, gerente,
                                                       nuevo_tercero):  # fmt: skip
    nueva = TarifaProveedor(articulo=placa, proveedor=proveedor, precio=D("4.8"),
                            desde=datetime.date(2026, 7, 1))  # fmt: skip
    nueva = servicios.guardar_tarifa(nueva, gerente)
    tarifa.refresh_from_db()
    assert tarifa.hasta == datetime.date(2026, 6, 30) and nueva.hasta is None
    assert servicios.precio_tarifa(placa, proveedor, datetime.date(2026, 3, 1)) == D("4.5")
    assert servicios.precio_tarifa(placa, proveedor, HOY) == D("4.8")
    otro = nuevo_tercero("Almacenes Prueba SL", es_cliente=False, es_proveedor=True)
    servicios.guardar_tarifa(TarifaProveedor(articulo=placa, proveedor=otro, precio=D("4.6"),
                                             desde=datetime.date(2026, 1, 1)), gerente)  # fmt: skip
    assert [t.proveedor for t in servicios.comparar_tarifas(placa, HOY)] == [otro, proveedor]
    with pytest.raises(ValidationError, match="solapa"):
        solapada = TarifaProveedor(articulo=placa, proveedor=otro, precio=D("1"),
                                   desde=datetime.date(2025, 6, 1),
                                   hasta=datetime.date(2026, 2, 1))  # fmt: skip
        servicios.guardar_tarifa(solapada, gerente)


def test_articulo_con_unidad_de_compra(gerente):
    with pytest.raises(ValidationError, match="cuántas unidades"):
        servicios.guardar_articulo(Articulo(descripcion="Tornillos", unidad="ud",
                                            unidad_compra="caja"), gerente)  # fmt: skip
    articulo = servicios.guardar_articulo(Articulo(descripcion="Tornillos", unidad="ud",
                                                   unidad_compra="caja",
                                                   factor_compra=D("500")), gerente)  # fmt: skip
    assert articulo.factor_compra == D("500")


def test_pedido_toma_la_tarifa_y_las_condiciones_al_enviar(pedido):
    assert pedido.numero == "PC-2026-0001" and pedido.estado == PedidoCompra.ENVIADO
    assert pedido.plazo_pago_dias == 30 and pedido.dias_pago_fijos == "10,25"
    placa = pedido.lineas.get(articulo__isnull=False)
    assert placa.precio == D("4.5") and placa.unidad == "m²" and placa.importe == D("450.00")


def test_pedido_enviado_no_cambia_y_anular_con_motivo(pedido, gerente):
    with pytest.raises(ValidationError, match="borrador"):
        mas = LineaPedido(descripcion="Más", unidad="ud", cantidad=D("1"), precio=D("1"))
        servicios.guardar_linea(pedido, mas, gerente)
    with pytest.raises(ValidationError, match="por qué"):
        servicios.anular(pedido, gerente, "")
    pedido = servicios.anular(pedido, gerente, "El cliente cambia el material")
    assert pedido.estado == PedidoCompra.ANULADO


def test_obra_cerrada_no_compra(obra, proveedor, gerente):
    obra.estado = "cerrada"
    obra.save(update_fields=["estado"])
    with pytest.raises(ValidationError, match="no se compra"):
        servicios.crear_pedido(obra, proveedor, gerente)


def test_albaranes_reciben_en_parte_y_avisan_de_lo_que_sobra(pedido, gerente):
    _, avisos = servicios.registrar_albaran(pedido, "A-1", HOY, cantidades(pedido, "60", "1"),
                                            gerente)  # fmt: skip
    pedido.refresh_from_db()
    assert pedido.estado == PedidoCompra.PARCIAL and avisos == []
    albaran, avisos = servicios.registrar_albaran(pedido, "A-2", HOY, cantidades(pedido, "45"),
                                                  gerente)  # fmt: skip
    pedido.refresh_from_db()
    assert pedido.estado == PedidoCompra.RECIBIDO
    assert avisos and "105" in avisos[0]
    fila = next(f for f in servicios.cuadre(pedido) if f.linea.articulo_id)
    assert fila.recibida == D("105") and "recibido más de lo pedido" in fila.diferencias[0]
    servicios.borrar_albaran(albaran, gerente)
    pedido.refresh_from_db()
    assert pedido.estado == PedidoCompra.PARCIAL


def test_factura_sin_diferencias_queda_conforme_y_vence_segun_el_pedido(pedido, proveedor,
                                                                         gerente):  # fmt: skip
    albaran, _ = servicios.registrar_albaran(pedido, "A-1", HOY, cantidades(pedido, "60", "1"),
                                             gerente)  # fmt: skip
    factura = servicios.registrar_factura(proveedor, "F-77", datetime.date(2026, 12, 15),
                                          [albaran], gerente)  # fmt: skip
    # 60 × 4,50 + 300 = 570 + 21 % de IVA
    assert factura.base == D("570.00") and factura.iva == D("119.70")
    assert factura.total == D("689.70") and factura.estado == FacturaProveedor.CONFORME
    # 15/12 + 30 días = 14/01, siguiente día de pago fijo: 25/01
    assert factura.vencimiento == datetime.date(2027, 1, 25)
    with pytest.raises(ValidationError, match="ya están facturados"):
        servicios.registrar_factura(proveedor, "F-78", HOY, [albaran], gerente)


def test_cuadre_a_tres_bandas_con_diferencia_de_precio_y_cantidad(pedido, proveedor, gerente,
                                                                  usuario_con_rol):  # fmt: skip
    albaran, _ = servicios.registrar_albaran(pedido, "A-1", HOY, cantidades(pedido, "60", "1"),
                                             gerente)  # fmt: skip
    factura = servicios.registrar_factura(proveedor, "F-77", HOY, [albaran], gerente)
    placa = factura.lineas.get(linea_albaran__linea_pedido__articulo__isnull=False)
    andamio = factura.lineas.exclude(pk=placa.pk).get()
    factura = servicios.guardar_lineas_factura(
        factura, {placa.pk: (D("62"), D("4.8")), andamio.pk: (D("1"), D("300"))}, gerente
    )
    assert factura.estado == FacturaProveedor.DIFERENCIAS
    assert any("facturado 62.000 y recibido 60.000" in d for d in factura.diferencias)
    assert any("precio facturado 4.8000 y pedido 4.5000" in d for d in factura.diferencias)
    fila = next(f for f in servicios.cuadre(pedido) if f.linea.articulo_id)
    assert (fila.pedida, fila.recibida, fila.facturada) == (D("100"), D("60"), D("62"))
    assert fila.precio_facturado == D("4.8") and len(fila.diferencias) == 2
    with pytest.raises(ValidationError, match="conforme"):
        servicios.marcar_pagada(factura, gerente)
    administracion = usuario_con_rol("Administración")
    with pytest.raises(PermissionDenied):
        servicios.aceptar_diferencias(factura, administracion, "Pactado por teléfono")
    with pytest.raises(ValidationError, match="por qué"):
        servicios.aceptar_diferencias(factura, gerente, "")
    factura = servicios.aceptar_diferencias(factura, gerente, "Subida de precio pactada")
    assert factura.estado == FacturaProveedor.CONFORME and factura.conforme_por == gerente
    factura = servicios.marcar_pagada(factura, administracion, HOY)
    assert factura.estado == FacturaProveedor.PAGADA


def test_coste_de_compras_en_el_resultado_de_la_obra(pedido, proveedor, gerente, obra):
    from obras.resultado import resultado

    albaran, _ = servicios.registrar_albaran(pedido, "A-1", HOY, cantidades(pedido, "60", "1"),
                                             gerente)  # fmt: skip
    servicios.registrar_albaran(pedido, "A-2", HOY, cantidades(pedido, "40"), gerente)
    factura = servicios.registrar_factura(proveedor, "F-77", HOY, [albaran], gerente)
    placa = factura.lineas.get(linea_albaran__linea_pedido__articulo__isnull=False)
    servicios.guardar_lineas_factura(factura, {placa.pk: (D("60"), D("4.8"))}, gerente)
    # Material: 60 facturados a 4,80 (288) + 40 sin facturar al precio del pedido (180)
    assert servicios.coste_compras(obra) == {"material": D("468.00"), "maquinaria": D("300.00"),
                                             "otros": D("0")}  # fmt: skip
    datos = resultado(obra, HOY)
    assert datos.materiales == D("468.00") and datos.maquinaria_comprada == D("300.00")
    assert datos.margen == datos.venta - datos.subcontratas - (
        datos.mano_obra or 0
    ) - datos.maquinaria - D("468.00")


def test_encargado_recibe_albaranes_de_sus_obras_pero_no_pide(pedido, proveedor, obra,
                                                              usuario_con_rol):  # fmt: skip
    encargado = usuario_con_rol("Encargado")
    with pytest.raises(PermissionDenied):
        servicios.registrar_albaran(pedido, "A-1", HOY, cantidades(pedido, "10"), encargado)
    obra.asignados.add(encargado)
    servicios.registrar_albaran(pedido, "A-1", HOY, cantidades(pedido, "10"), encargado)
    with pytest.raises(PermissionDenied):
        servicios.crear_pedido(obra, proveedor, encargado)
    jefe = usuario_con_rol("Jefe de obra")
    obra.asignados.add(jefe)
    assert servicios.crear_pedido(obra, proveedor, jefe).estado == PedidoCompra.BORRADOR
