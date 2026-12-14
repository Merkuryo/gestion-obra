from django.urls import path

from . import views, views_mi

app_name = "jornada"

urlpatterns = [
    path("obras/<int:pk>/partes/", views.IrAParte.as_view(), name="ir_a_parte"),
    path("obras/<int:pk>/partes/<str:fecha>/", views.Parte.as_view(), name="parte"),
    path("jornada/", views.Registro.as_view(), name="registro"),
    path("jornada/registro.csv", views.RegistroCsv.as_view(), name="registro_csv"),
    path("jornada/registro.pdf", views.RegistroPdf.as_view(), name="registro_pdf"),
    path("mi-jornada/", views_mi.Fichar.as_view(), name="mi_jornada"),
    path("mi-jornada/fichajes/", views_mi.MisFichajes.as_view(), name="mis_fichajes"),
    path("mi-jornada/partes/", views_mi.MisPartes.as_view(), name="mis_partes"),
    path("mi-jornada/calendario/", views_mi.MiCalendario.as_view(), name="mi_calendario"),
    path(
        "mi-jornada/documentacion/", views_mi.MiDocumentacion.as_view(), name="mi_documentacion"
    ),  # fmt: skip
]
