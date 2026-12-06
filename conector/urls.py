from django.urls import path

from . import views

app_name = "conector"

urlpatterns = [
    path("perfil/", views.Perfil.as_view(), name="perfil"),
    path("perfil/tokens/<int:pk>/revocar/", views.RevocarToken.as_view(), name="revocar"),
    path("ajustes/conexiones/", views.Conexiones.as_view(), name="conexiones"),
]
