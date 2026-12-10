from django.urls import path

from . import views, vistas_historial, vistas_roles, vistas_seccion

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("salud/", views.salud, name="salud"),
    path("ajustes/roles/", vistas_roles.ListaRoles.as_view(), name="roles"),
    path("ajustes/roles/nuevo/", vistas_roles.FichaRol.as_view(), name="rol_nuevo"),
    path("ajustes/roles/<int:pk>/", vistas_roles.FichaRol.as_view(), name="rol"),
    path(
        "ajustes/roles/<int:pk>/duplicar/",
        vistas_roles.DuplicarRol.as_view(),
        name="rol_duplicar",
    ),
    path("seccion/", vistas_seccion.ElegirSeccion.as_view(), name="elegir_seccion"),
    path(
        "historial/<str:app>/<str:modelo>/<int:pk>/",
        vistas_historial.MasHistorial.as_view(),
        name="historial_mas",
    ),
]
