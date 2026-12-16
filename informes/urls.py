from django.urls import path

from . import views

app_name = "informes"

urlpatterns = [
    path("informes/", views.Cuadro.as_view(), name="cuadro"),
    path("informes/<slug:clave>/", views.VerInforme.as_view(), name="informe"),
]
