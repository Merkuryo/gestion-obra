from django.urls import path

from . import views

app_name = "subcontratacion"

urlpatterns = [
    path("obras/<int:pk>/subcontratas/nuevo/", views.NuevoContrato.as_view(), name="nuevo"),
    path("obras/<int:pk>/libro-subcontratacion/", views.Libro.as_view(), name="libro"),
    path("obras/<int:pk>/libro-subcontratacion/libro.pdf", views.LibroPdf.as_view(),
         name="libro_pdf"),
    path("subcontratas/<int:pk>/", views.FichaContrato.as_view(), name="contrato"),
    path("subcontratas/<int:pk>/estado/<str:accion>/", views.EstadoContrato.as_view(),
         name="estado"),
    path("subcontratas/<int:pk>/valoradas/abrir/", views.AbrirValorada.as_view(),
         name="abrir_valorada"),
    path("valoradas-subcontrata/<int:pk>/", views.FichaValorada.as_view(), name="valorada"),
    path("valoradas-subcontrata/<int:pk>/estado/<str:accion>/", views.EstadoValorada.as_view(),
         name="estado_valorada"),
    path("valoradas-subcontrata/<int:pk>/valorada.pdf", views.ValoradaPdf.as_view(),
         name="valorada_pdf"),
]  # fmt: skip
