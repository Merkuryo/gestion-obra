from django.urls import path

from . import views

app_name = "jornada"

urlpatterns = [
    path("obras/<int:pk>/partes/", views.IrAParte.as_view(), name="ir_a_parte"),
    path("obras/<int:pk>/partes/<str:fecha>/", views.Parte.as_view(), name="parte"),
    path("jornada/", views.Registro.as_view(), name="registro"),
    path("jornada/registro.csv", views.RegistroCsv.as_view(), name="registro_csv"),
    path("jornada/registro.pdf", views.RegistroPdf.as_view(), name="registro_pdf"),
]
