"""Compras y tesorería de la demostración: artículos con tarifas de dos proveedores
(comparativo) y dos pedidos de la obra aceptada al almacén, con sus albaranes y facturas: la
primera conforme y a punto de vencer, la segunda con una diferencia de precio sin aceptar. Lo
pedido es el material de los tabiques y trasdosados que hace la plantilla propia (consumo del
descompuesto × lo producido en cada mes, con su merma). La obra en curso tiene su primer pedido
recibido, sin facturar todavía. La
subcontrata de techos factura su proforma pero tiene un certificado caducado: su pago queda
bloqueado por documentación. Todo con los servicios de la aplicación y datos inventados."""

from datetime import timedelta
from decimal import Decimal

from compras import servicios as compras
from compras.models import MAQUINARIA, Articulo, LineaPedido, TarifaProveedor

PROVEEDOR, OTRO_PROVEEDOR = "almacen", "suministros"
# (código, descripción, unidad, precio del almacén, precio del otro proveedor)
ARTICULOS = [
    ("PY-15", "Placa de yeso laminado 15 mm", "m2", "3.85", "4.05"),
    ("MT-48", "Montante de acero galvanizado 48 mm", "ml", "1.35", "1.30"),
    ("CN-48", "Canal de acero galvanizado 48 mm", "ml", "1.20", None),
    ("LM-45", "Lana mineral 45 mm", "m2", "2.95", "3.10"),
    ("PJ-01", "Pasta y cinta de juntas", "kg", "0.90", None),
]
# Pedidos: (días desde el pedido, líneas [(código o descripción, cantidad, precio o None)],
#           días del albarán, días de la factura, precio facturado de la placa)
PEDIDOS = [
    (34, [("PY-15", "300", None), ("MT-48", "420", None), ("CN-48", "160", None),
          ("LM-45", "200", None), ("PJ-01", "105", None)], 31, 28, None),
    (9, [("PY-15", "195", None), ("MT-48", "210", None), ("CN-48", "80", None),
         ("LM-45", "96", None), ("PJ-01", "64", None),
         ("Alquiler de andamio tubular (semana)", "1", "180")], 7, 4, "4.05"),
]  # fmt: skip
# El material de la obra en curso (recibido, sin facturar todavía): (días, líneas, días albarán)
PEDIDO_EN_CURSO = (45, [("PY-15", "380"), ("MT-48", "450"), ("CN-48", "160"), ("LM-45", "130"),
                        ("PJ-01", "90")], 42)  # fmt: skip
PLAZO_PAGO_PROVEEDOR = 30  # la primera factura vence dentro de pocos días


def cargar(carga, hace):
    actor, jefe = carga.actor, carga.por_usuario["jefe"]
    administracion, encargado = carga.por_usuario["administracion"], carga.por_usuario["encargado"]
    proveedor = carga.tercero[PROVEEDOR]
    proveedor.prov_plazo_pago_dias = PLAZO_PAGO_PROVEEDOR
    proveedor.save(update_fields=["prov_plazo_pago_dias"])
    inicio = carga.hoy.replace(month=1, day=1)
    articulos = {}
    with hace(40):
        for codigo, descripcion, unidad, precio, otro in ARTICULOS:
            articulo = compras.guardar_articulo(
                Articulo(codigo=codigo, descripcion=descripcion, unidad=unidad), actor
            )
            articulos[codigo] = articulo
            for clave, valor in ((PROVEEDOR, precio), (OTRO_PROVEEDOR, otro)):
                if valor:
                    compras.guardar_tarifa(TarifaProveedor(
                        articulo=articulo, proveedor=carga.tercero[clave], precio=Decimal(valor),
                        desde=inicio), actor)  # fmt: skip
    for dias, lineas, dias_albaran, dias_factura, precio_placa in PEDIDOS:
        with hace(dias, hora=10):
            pedido = compras.crear_pedido(carga.obra, proveedor, jefe,
                                          fecha=carga.hoy - timedelta(days=dias))  # fmt: skip
            for clave, cantidad, precio in lineas:
                articulo = articulos.get(clave)
                linea = LineaPedido(articulo=articulo, cantidad=Decimal(cantidad),
                                    precio=Decimal(precio) if precio else None)  # fmt: skip
                if articulo is None:
                    linea.descripcion, linea.unidad, linea.tipo_coste = clave, "ud", MAQUINARIA
                else:
                    linea.tipo_coste = articulo.tipo_coste
                compras.guardar_linea(pedido, linea, jefe)
            pedido = compras.enviar(pedido, jefe)
        with hace(dias_albaran, hora=8):
            albaran, _ = compras.registrar_albaran(
                pedido, f"ALB-{pedido.numero[-4:]}", carga.hoy - timedelta(days=dias_albaran),
                {linea.pk: linea.cantidad for linea in pedido.lineas.all()}, encargado)  # fmt: skip
        with hace(dias_factura, hora=12):
            factura = compras.registrar_factura(
                proveedor, f"FV-{pedido.numero[-4:]}", carga.hoy - timedelta(days=dias_factura),
                [albaran], administracion)  # fmt: skip
            if precio_placa:
                placa = articulos["PY-15"].pk
                valores = {}
                for lf in factura.lineas.select_related("linea_albaran__linea_pedido"):
                    es_placa = lf.linea_albaran.linea_pedido.articulo_id == placa
                    valores[lf.pk] = (lf.cantidad,
                                      Decimal(precio_placa) if es_placa else lf.precio)  # fmt: skip
                compras.guardar_lineas_factura(factura, valores, administracion)

    obra = getattr(carga, "obra_en_curso", None)
    if obra is not None:
        dias, lineas, dias_albaran = PEDIDO_EN_CURSO
        with hace(dias, hora=11):
            pedido = compras.crear_pedido(obra, proveedor, jefe,
                                          fecha=carga.hoy - timedelta(days=dias))  # fmt: skip
            for clave, cantidad in lineas:
                compras.guardar_linea(pedido, LineaPedido(
                    articulo=articulos[clave], cantidad=Decimal(cantidad),
                    tipo_coste=articulos[clave].tipo_coste), jefe)  # fmt: skip
            pedido = compras.enviar(pedido, jefe)
        with hace(dias_albaran, hora=8):
            compras.registrar_albaran(
                pedido, f"ALB-{pedido.numero[-4:]}", carga.hoy - timedelta(days=dias_albaran),
                {linea.pk: linea.cantidad for linea in pedido.lineas.all()}, jefe)  # fmt: skip


CADUCADO_SUBCONTRATA = "Certificado de estar al corriente con Hacienda"  # caducó hace 3 días
FACTURA_SUBCONTRATA = "FS-DEMO-01"


def bloqueo_subcontrata(carga, hace):
    """La proforma emitida a la subcontrata, facturada por ella; su certificado de Hacienda
    caducó hace unos días: el pago sale bloqueado en Tesorería."""
    from cae import servicios as cae
    from cae.models import DocumentoCAE
    from proformas import servicios as proformas
    from proformas.models import ProformaEmitida

    administracion = carga.por_usuario["administracion"]
    emitidas = ProformaEmitida.objects.filter(contrato__obra=carga.obra,
                                              estado=ProformaEmitida.EMITIDA)  # fmt: skip
    proforma = emitidas.order_by("orden")[0]  # la del mes pasado
    with hace(2, hora=9):
        proformas.marcar_facturada_emitida(proforma, administracion, FACTURA_SUBCONTRATA)
    documento = DocumentoCAE.objects.get(tercero=carga.tercero["techos"],
                                         tipo__nombre=CADUCADO_SUBCONTRATA)  # fmt: skip
    documento.fecha_caducidad = carga.hoy - timedelta(days=3)
    documento.fecha_expedicion = min(documento.fecha_expedicion, documento.fecha_caducidad)
    cae.guardar_documento(documento, administracion)
