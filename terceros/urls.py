from django.urls import path

from . import views

app_name = "terceros"

urlpatterns = [
    path("terceros/", views.ListaTerceros.as_view(), name="terceros"),
    path("terceros/nuevo/", views.FichaTercero.as_view(), name="tercero_nuevo"),
    path("terceros/<int:pk>/", views.FichaTercero.as_view(), name="tercero"),
    path("terceros/<int:pk>/archivar/", views.AccionTercero.as_view(accion="archivar"),
         name="tercero_archivar"),
    path("terceros/<int:pk>/eliminar/", views.AccionTercero.as_view(accion="eliminar"),
         name="tercero_eliminar"),
    path("terceros/contactos/", views.ListaContactos.as_view(), name="contactos"),
    path("terceros/contactos/nuevo/", views.FichaContacto.as_view(), name="contacto_nuevo"),
    path("terceros/contactos/<int:pk>/", views.FichaContacto.as_view(), name="contacto"),
    path("terceros/contactos/<int:pk>/archivar/", views.AccionContacto.as_view(accion="archivar"),
         name="contacto_archivar"),
    path("terceros/contactos/<int:pk>/eliminar/", views.AccionContacto.as_view(accion="eliminar"),
         name="contacto_eliminar"),
    path("terceros/contactos/importar/", views.ImportarContactos.as_view(),
         name="importar_contactos"),
    path("terceros/contactos/importaciones/", views.ListaImportaciones.as_view(),
         name="importaciones"),
    path("terceros/contactos/importaciones/<int:pk>/", views.FichaImportacion.as_view(),
         name="importacion"),
]  # fmt: skip
