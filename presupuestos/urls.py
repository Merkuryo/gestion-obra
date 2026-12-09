from django.urls import path

from . import views
from . import vistas_documentos as docs
from . import vistas_valoracion as valoracion
from . import vistas_versiones as versiones

app_name = "presupuestos"

DOC = "presupuestos/<int:pk>/documentos/"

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
    path("presupuestos/<int:pk>/versiones/comparar/", versiones.CompararVersiones.as_view(),
         name="comparar_versiones"),
    path("presupuestos/<int:pk>/versiones/<int:numero>/nota/", versiones.NotaVersion.as_view(),
         name="version_nota"),
    path("presupuestos/<int:pk>/parametros/", valoracion.Parametros.as_view(),
         name="parametros"),
    path("presupuestos/<int:pk>/resultados/", valoracion.Resultados.as_view(),
         name="resultados"),
    path("presupuestos/<int:pk>/revalorar/", valoracion.Revalorar.as_view(), name="revalorar"),
    path("presupuestos/<int:pk>/valorar-enlazadas/", valoracion.ValorarEnlazadas.as_view(),
         name="valorar_enlazadas"),
    path("presupuestos/<int:pk>/lineas/<int:lpk>/valorar/", valoracion.ValorarLinea.as_view(),
         name="valorar"),
    path("presupuestos/<int:pk>/lineas/<int:lpk>/previa/", valoracion.PreviaValoracion.as_view(),
         name="previa_valoracion"),
    path("presupuestos/<int:pk>/lineas/<int:lpk>/copiar-banco/",
         valoracion.CopiarDelBanco.as_view(), name="copiar_banco"),
    path(DOC, docs.SubirDocumento.as_view(), name="documento_subir"),
    path(DOC + "<int:doc>/", docs.Documento.as_view(), name="documento"),
    path(DOC + "<int:doc>/progreso/", docs.Progreso.as_view(),
         name="documento_progreso"),
    path(DOC + "<int:doc>/paginas/", docs.ElegirTramos.as_view(),
         name="documento_tramos"),
    path(DOC + "<int:doc>/miniaturas/", docs.Miniaturas.as_view(),
         name="documento_miniaturas"),
    path(DOC + "<int:doc>/pagina/<int:numero>.png", docs.Pagina.as_view(),
         name="documento_pagina"),
    path(DOC + "<int:doc>/revisar/", docs.Revisar.as_view(),
         name="documento_revisar"),
    path(DOC + "<int:doc>/importado.pdf", docs.PdfImportado.as_view(),
         name="documento_pdf"),
    path(DOC + "<int:doc>/columnas/", docs.Columnas.as_view(),
         name="documento_columnas"),
    path(DOC + "<int:doc>/comparar/", docs.Comparar.as_view(),
         name="documento_comparar"),
    path(DOC + "<int:doc>/original/", docs.Original.as_view(),
         name="documento_original"),
    path(DOC + "<int:doc>/<str:accion>/", docs.Accion.as_view(),
         name="documento_accion"),
    path("presupuestos/mapeos/<int:mapeo>/borrar/", docs.BorrarMapeo.as_view(),
         name="mapeo_borrar"),
    path("presupuestos/contactos/", views.SelectorContacto.as_view(), name="selector_contacto"),
    path("presupuestos/clientes/nuevo/", views.ClienteRapido.as_view(), name="cliente_rapido"),
    path("presupuestos/contactos/nuevo/", views.ContactoRapido.as_view(),
         name="contacto_rapido"),
]  # fmt: skip
