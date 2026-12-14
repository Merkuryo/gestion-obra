from django.urls import path

from . import views

app_name = "certificacion"

urlpatterns = [
    path("obras/<int:pk>/contradictorios/nuevo/", views.NuevoContradictorio.as_view(),
         name="nuevo_contradictorio"),
    path("contradictorios/<int:pk>/<str:accion>/", views.EstadoContradictorio.as_view(),
         name="estado_contradictorio"),
    path("obras/<int:pk>/certificacion/preparar/", views.PrepararCertificacion.as_view(),
         name="preparar"),
    path("obras/<int:pk>/retenciones/devolver/", views.Devolucion.as_view(), name="devolver"),
    path("certificaciones/<int:pk>/", views.FichaCertificacion.as_view(), name="certificacion"),
    path("certificaciones/<int:pk>/certificacion.pdf", views.CertificacionPdf.as_view(),
         name="pdf"),
    path("certificaciones/<int:pk>/estado/<str:accion>/", views.EstadoCertificacion.as_view(),
         name="estado"),
]  # fmt: skip
