from django.urls import path

from . import views, vistas_propuestas

app_name = "conector"

urlpatterns = [
    path("perfil/", views.Perfil.as_view(), name="perfil"),
    path("perfil/tokens/<int:pk>/revocar/", views.RevocarToken.as_view(), name="revocar"),
    path("ajustes/conexiones/", views.Conexiones.as_view(), name="conexiones"),
    path(
        "presupuestos/<int:pk>/propuestas/",
        vistas_propuestas.PropuestasPresupuesto.as_view(),
        name="propuestas_presupuesto",
    ),
    path("banco/propuestas/", vistas_propuestas.PropuestasBanco.as_view(), name="propuestas_banco"),
    path("propuestas/<int:pk>/", vistas_propuestas.FichaPropuesta.as_view(), name="propuesta"),
]
