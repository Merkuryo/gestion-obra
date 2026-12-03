from django.urls import path

from . import views
from . import vistas_documentos as docs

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
    path("presupuestos/<int:pk>/pdf/", docs.SubirDocumento.as_view(), name="documento_subir"),
    path("presupuestos/<int:pk>/pdf/<int:doc>/", docs.Documento.as_view(), name="documento"),
    path("presupuestos/<int:pk>/pdf/<int:doc>/progreso/", docs.Progreso.as_view(),
         name="documento_progreso"),
    path("presupuestos/<int:pk>/pdf/<int:doc>/paginas/", docs.ElegirTramos.as_view(),
         name="documento_tramos"),
    path("presupuestos/<int:pk>/pdf/<int:doc>/miniaturas/", docs.Miniaturas.as_view(),
         name="documento_miniaturas"),
    path("presupuestos/<int:pk>/pdf/<int:doc>/pagina/<int:numero>.png", docs.Pagina.as_view(),
         name="documento_pagina"),
    path("presupuestos/<int:pk>/pdf/<int:doc>/revisar/", docs.Revisar.as_view(),
         name="documento_revisar"),
    path("presupuestos/<int:pk>/pdf/<int:doc>/importado.pdf", docs.PdfImportado.as_view(),
         name="documento_pdf"),
    path("presupuestos/<int:pk>/pdf/<int:doc>/<str:accion>/", docs.Accion.as_view(),
         name="documento_accion"),
    path("presupuestos/contactos/", views.SelectorContacto.as_view(), name="selector_contacto"),
    path("presupuestos/clientes/nuevo/", views.ClienteRapido.as_view(), name="cliente_rapido"),
    path("presupuestos/contactos/nuevo/", views.ContactoRapido.as_view(),
         name="contacto_rapido"),
]  # fmt: skip
