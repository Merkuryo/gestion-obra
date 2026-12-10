from django.urls import path

from . import views, vistas_presupuesto

app_name = "clausulas"

urlpatterns = [
    path("clausulas/", views.Biblioteca.as_view(), name="biblioteca"),
    path("clausulas/nueva/", views.FichaClausula.as_view(), name="nueva"),
    path("clausulas/<int:pk>/", views.FichaClausula.as_view(), name="clausula"),
    path("clausulas/<int:pk>/activar/", views.Activar.as_view(), name="activar"),
    path("clausulas/categorias/", views.Categorias.as_view(), name="categorias"),
    path("clausulas/categorias/nueva/", views.FichaCategoria.as_view(), name="categoria_nueva"),
    path("clausulas/categorias/<int:pk>/", views.FichaCategoria.as_view(), name="categoria"),
    path("clausulas/<str:que>/<int:pk>/<str:paso>/", views.Mover.as_view(), name="mover"),
    path(
        "presupuestos/<int:pk>/clausulas/",
        vistas_presupuesto.Clausulas.as_view(),
        name="presupuesto",
    ),
    path(
        "presupuestos/<int:pk>/clausulas/<str:accion>/",
        vistas_presupuesto.Accion.as_view(),
        name="accion",
    ),
]
