"""Pantallas de compras: pedidos (alta, líneas, envío, albaranes y cuadre), facturas de
proveedor (alta contra albaranes, corrección, diferencias y pago), artículos con tarifas, y la
pestaña Compras de la obra."""

from decimal import Decimal

import pytest

from compras import servicios
from compras.models import Articulo, FacturaProveedor, PedidoCompra
from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles

from .conftest import HOY, cantidades

pytestmark = pytest.mark.django_db
D = Decimal


def _pagina(client, url, nombre):
    respuesta = client.get(url, **EN)
    assert respuesta.status_code == 200, (url, respuesta.status_code)
    html = respuesta.content.decode()
    _sin_ingles(html, nombre)
    _comprobar_pantalla(html, nombre)
    return html


def test_pedido_de_principio_a_fin_por_pantalla(obra, proveedor, placa, tarifa, gerente, client):
    client.force_login(gerente)
    html = client.get(f"/compras/pedidos/nuevo/?obra={obra.pk}", **EN).content.decode()
    _sin_ingles(html, "pedido nuevo")
    respuesta = client.post("/compras/pedidos/nuevo/", {"obra": obra.pk, "proveedor": proveedor.pk,
                                                         "fecha": HOY.isoformat()})  # fmt: skip
    pedido = PedidoCompra.objects.get()
    assert respuesta.url == f"/compras/pedidos/{pedido.pk}/"
    client.post(f"/compras/pedidos/{pedido.pk}/linea/", {"articulo": placa.pk, "cantidad": "100"})
    client.post(f"/compras/pedidos/{pedido.pk}/linea/", {
        "descripcion": "Alquiler de andamio", "unidad": "ud", "cantidad": "1", "precio": "300",
        "tipo_coste": "maquinaria"})  # fmt: skip
    html = _pagina(client, f"/compras/pedidos/{pedido.pk}/", "pedido en borrador")
    assert "Placa de yeso 13 mm" in html and "750,00" in html and "Enviar" in html
    client.post(f"/compras/pedidos/{pedido.pk}/enviar/")
    pedido.refresh_from_db()
    assert pedido.numero == "PC-2026-0001"
    datos = {"numero": "A-1", "fecha": HOY.isoformat()}
    datos.update({f"recibido-{pk}": str(c).replace(".", ",")
                  for pk, c in cantidades(pedido, "60", "1").items()})  # fmt: skip
    client.post(f"/compras/pedidos/{pedido.pk}/albaran/", datos)
    pedido.refresh_from_db()
    assert pedido.estado == PedidoCompra.PARCIAL
    html = _pagina(client, f"/compras/pedidos/{pedido.pk}/", "pedido recibido en parte")
    assert "Recibido en parte" in html and "A-1" in html
    html = _pagina(client, "/compras/", "pedidos")
    assert "PC-2026-0001" in html
    html = _pagina(client, f"/obras/{obra.pk}/?pestana=compras", "pestaña compras")
    assert "PC-2026-0001" in html and "material 270,00 €" in html


def test_factura_por_pantalla_con_diferencia_aceptada(pedido, proveedor, gerente, client):
    albaran, _ = servicios.registrar_albaran(pedido, "A-1", HOY, cantidades(pedido, "60", "1"),
                                             gerente)  # fmt: skip
    client.force_login(gerente)
    url = f"/compras/facturas/nueva/?proveedor={proveedor.pk}"
    html = client.get(url, **EN).content.decode()
    _sin_ingles(html, "factura nueva")
    assert "Albarán A-1" in html
    respuesta = client.post("/compras/facturas/nueva/", {
        "proveedor": proveedor.pk, "albaranes": [albaran.pk], "numero": "F-77",
        "fecha": HOY.isoformat(), "pct_iva": "21"})  # fmt: skip
    factura = FacturaProveedor.objects.get()
    assert respuesta.url == f"/compras/facturas/{factura.pk}/"
    valores = {}
    for lf in factura.lineas.select_related("linea_albaran__linea_pedido"):
        es_placa = lf.linea_albaran.linea_pedido.articulo_id is not None
        valores[f"cantidad-{lf.pk}"] = "60" if es_placa else "1"
        valores[f"precio-{lf.pk}"] = "4,8" if es_placa else "300"
    client.post(f"/compras/facturas/{factura.pk}/lineas/", {**valores, "pct_iva": "21"})
    factura.refresh_from_db()
    assert factura.estado == FacturaProveedor.DIFERENCIAS and factura.base == D("588.00")
    html = _pagina(client, f"/compras/facturas/{factura.pk}/", "factura con diferencias")
    assert "Diferencias sin aceptar" in html and "Aceptar las diferencias" in html
    client.post(f"/compras/facturas/{factura.pk}/aceptar/", {"motivo": "Subida pactada"})
    client.post(f"/compras/facturas/{factura.pk}/pagada/", {"fecha": HOY.isoformat()})
    factura.refresh_from_db()
    assert factura.estado == FacturaProveedor.PAGADA
    html = _pagina(client, "/compras/facturas/", "facturas")
    assert "F-77" in html and "Pagada" in html
    html = _pagina(client, f"/compras/pedidos/{pedido.pk}/", "pedido con cuadre")
    assert "precio facturado 4.8000 y pedido 4.5000" in html


def test_articulos_y_tarifas_por_pantalla(proveedor, gerente, client):
    client.force_login(gerente)
    respuesta = client.post("/compras/articulos/nuevo/", {
        "codigo": "CEM", "descripcion": "Cemento en saco", "unidad": "kg", "unidad_compra": "saco",
        "factor_compra": "25", "tipo_coste": "material", "activo": "on"})  # fmt: skip
    articulo = Articulo.objects.get()
    assert respuesta.url == f"/compras/articulos/{articulo.pk}/"
    client.post(f"/compras/articulos/{articulo.pk}/tarifa/", {
        "proveedor": proveedor.pk, "precio": "0,18", "desde": "2026-01-01"})  # fmt: skip
    html = _pagina(client, f"/compras/articulos/{articulo.pk}/", "artículo")
    assert "Comparativo de hoy" in html and "0,18" in html
    html = _pagina(client, "/compras/articulos/", "artículos")
    assert "Cemento en saco" in html and "Materiales Ejemplo SL" in html


def test_encargado_ve_el_pedido_de_su_obra_sin_precios(pedido, obra, usuario_con_rol, client):
    encargado = usuario_con_rol("Encargado")
    client.force_login(encargado)
    assert client.get(f"/compras/pedidos/{pedido.pk}/").status_code in (403, 404)
    obra.asignados.add(encargado)
    html = _pagina(client, f"/compras/pedidos/{pedido.pk}/", "pedido para el encargado")
    assert "Registrar un albarán" in html and "4,5" not in html and "Enviar" not in html
    assert client.get("/compras/facturas/").status_code == 403
    html = client.get("/compras/").content.decode()
    assert pedido.numero in html and "Pedido nuevo" not in html
