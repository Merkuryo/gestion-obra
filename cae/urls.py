from django.urls import path

from . import views

app_name = "cae"

urlpatterns = [
    path("cae/", views.Panel.as_view(), name="panel"),
    path("cae/documentos/<int:pk>/archivo/", views.Archivo.as_view(), name="archivo"),
    path("cae/documentos/<int:pk>/borrar/", views.BorrarDocumento.as_view(), name="borrar"),
    path("cae/configuracion/", views.Configuracion.as_view(), name="configuracion"),
    path("cae/tipos/nuevo/", views.FichaTipo.as_view(), name="tipo_nuevo"),
    path("cae/tipos/<int:pk>/", views.FichaTipo.as_view(), name="tipo"),
    path("cae/maquinas/nueva/", views.FichaMaquina.as_view(), name="maquina_nueva"),
    path("cae/maquinas/<int:pk>/editar/", views.FichaMaquina.as_view(), name="maquina"),
    path("cae/plantillas/nueva/", views.FichaPlantilla.as_view(), name="plantilla_nueva"),
    path("cae/plantillas/<int:pk>/", views.FichaPlantilla.as_view(), name="plantilla"),
    path("cae/exportar/", views.Exportar.as_view(), name="exportar"),
    path("cae/importar/", views.ImportarSubir.as_view(), name="importar"),
    path(
        "cae/importar/deshacer/", views.DeshacerImportacion.as_view(), name="deshacer_importacion"
    ),  # fmt: skip
    path("cae/importar/columnas/", views.ImportarColumnas.as_view(), name="importar_columnas"),
    path(
        "cae/importar/vista-previa/",
        views.ImportarVistaPrevia.as_view(),
        name="importar_vista_previa",
    ),
    path(
        "cae/importar/columnas/<int:pk>/olvidar/", views.BorrarMapeo.as_view(), name="olvidar_mapeo"
    ),
    path(
        "cae/subcontratas/<int:pk>/trabajadores/nuevo/",
        views.NuevoTrabajador.as_view(),
        name="trabajador_nuevo",
    ),
    path("cae/trabajadores/<int:pk>/datos/", views.FichaTrabajador.as_view(), name="trabajador"),
    path("cae/<str:clase>/<int:pk>/", views.Documentos.as_view(), name="documentos"),
]
