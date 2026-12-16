from django.urls import path

from . import views

app_name = "evaluaciones"

urlpatterns = [
    path("subcontratas/<int:pk>/evaluar/", views.EvaluarContrato.as_view(), name="contrato"),
    path("compras/pedidos/<int:pk>/evaluar/", views.EvaluarPedido.as_view(), name="pedido"),
]
