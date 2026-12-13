from django.urls import path

from . import views

app_name = "obras"

urlpatterns = [
    path("obras/", views.ListaObras.as_view(), name="lista"),
    path("obras/<int:pk>/", views.FichaObra.as_view(), name="obra"),
    path("obras/<int:pk>/ubicacion/", views.UbicacionObra.as_view(), name="ubicacion"),
    path("obras/<int:pk>/estado/<str:accion>/", views.EstadoObra.as_view(), name="estado"),
    path("obras/<int:pk>/valoradas/abrir/", views.AbrirValorada.as_view(), name="abrir_valorada"),
    path("valoradas/<int:pk>/", views.FichaValorada.as_view(), name="valorada"),
    path(
        "valoradas/<int:pk>/estado/<str:accion>/",
        views.EstadoValorada.as_view(),
        name="estado_valorada",
    ),
    path("valoradas/<int:pk>/valorada.pdf", views.ValoradaPdf.as_view(), name="valorada_pdf"),
    path("presupuestos/<int:pk>/aceptar/", views.Aceptar.as_view(), name="aceptar"),
]
