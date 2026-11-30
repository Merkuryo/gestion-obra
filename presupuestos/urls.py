from django.urls import path

from . import views

app_name = "presupuestos"

urlpatterns = [
    path("presupuestos/", views.ListaPresupuestos.as_view(), name="lista"),
    path("presupuestos/nuevo/", views.NuevoPresupuesto.as_view(), name="nuevo"),
    path("presupuestos/<int:pk>/", views.FichaPresupuesto.as_view(), name="presupuesto"),
    path("presupuestos/<int:pk>/eliminar/", views.EliminarPresupuesto.as_view(),
         name="eliminar"),
    path("presupuestos/<int:pk>/nodos/nuevo/", views.NodoNuevo.as_view(), name="nodo_nuevo"),
    path("presupuestos/<int:pk>/nodos/<str:clave>/", views.Nodo.as_view(), name="nodo"),
    path("presupuestos/<int:pk>/nodos/<str:clave>/<str:accion>/", views.AccionNodo.as_view(),
         name="nodo_accion"),
    path("presupuestos/contactos/", views.SelectorContacto.as_view(), name="selector_contacto"),
    path("presupuestos/clientes/nuevo/", views.ClienteRapido.as_view(), name="cliente_rapido"),
    path("presupuestos/contactos/nuevo/", views.ContactoRapido.as_view(),
         name="contacto_rapido"),
]  # fmt: skip
