from django.urls import path

from . import views

app_name = "comparativos"

urlpatterns = [
    path("obras/<int:pk>/comparativos/", views.ListaObra.as_view(), name="lista"),
    path("obras/<int:pk>/comparativos/nuevo/", views.Nuevo.as_view(), name="nuevo"),
    path("comparativos/<int:pk>/", views.Ficha.as_view(), name="comparativo"),
    path("comparativos/<int:pk>/linea/", views.NuevaLinea.as_view(), name="linea"),
    path("comparativos/<int:pk>/oferta/", views.GuardarOferta.as_view(), name="oferta"),
    path("comparativos/<int:pk>/adjudicar/<int:oferta>/", views.Adjudicar.as_view(),
         name="adjudicar"),
    path("comparativos/<int:pk>/anular/", views.Anular.as_view(), name="anular"),
]  # fmt: skip
