from django.urls import path

from . import views, vistas_historial, vistas_roles, vistas_seccion, vistas_usuarios

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("salud/", views.salud, name="salud"),
    path("ajustes/usuarios/", vistas_usuarios.ListaUsuarios.as_view(), name="usuarios"),
    path("ajustes/usuarios/nuevo/", vistas_usuarios.AltaUsuario.as_view(), name="usuario_nuevo"),
    path("ajustes/usuarios/<int:pk>/", vistas_usuarios.FichaUsuario.as_view(), name="usuario"),
    path(
        "ajustes/usuarios/<int:pk>/<str:accion>/",
        vistas_usuarios.AccionUsuario.as_view(),
        name="usuario_accion",
    ),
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
