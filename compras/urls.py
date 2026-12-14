from django.urls import path

from . import views

app_name = "compras"

urlpatterns = [
    path("compras/", views.Pedidos.as_view(), name="pedidos"),
    path("compras/pedidos/nuevo/", views.NuevoPedido.as_view(), name="nuevo_pedido"),
    path("compras/pedidos/<int:pk>/", views.FichaPedido.as_view(), name="pedido"),
    path("compras/pedidos/<int:pk>/<str:accion>/", views.AccionPedido.as_view(),
         name="accion_pedido"),
    path("compras/albaranes/<int:pk>/borrar/", views.BorrarAlbaran.as_view(),
         name="borrar_albaran"),
    path("compras/albaranes/<int:pk>/archivo/", views.ArchivoAlbaran.as_view(),
         name="archivo_albaran"),
    path("compras/facturas/", views.Facturas.as_view(), name="facturas"),
    path("compras/facturas/nueva/", views.NuevaFactura.as_view(), name="nueva_factura"),
    path("compras/facturas/<int:pk>/", views.FichaFactura.as_view(), name="factura"),
    path("compras/facturas/<int:pk>/archivo/", views.ArchivoFactura.as_view(),
         name="archivo_factura"),
    path("compras/facturas/<int:pk>/<str:accion>/", views.AccionFactura.as_view(),
         name="accion_factura"),
    path("compras/articulos/", views.Articulos.as_view(), name="articulos"),
    path("compras/articulos/nuevo/", views.FichaArticulo.as_view(), name="nuevo_articulo"),
    path("compras/articulos/<int:pk>/", views.FichaArticulo.as_view(), name="articulo"),
    path("compras/articulos/<int:pk>/tarifa/", views.NuevaTarifa.as_view(), name="tarifa"),
]  # fmt: skip
