from django.urls import path

from . import views

app_name = "personal"

urlpatterns = [
    path("personal/", views.Semana.as_view(), name="semana"),
    path("personal/<int:pk>/calendario/", views.CalendarioPersona.as_view(), name="calendario"),
    path("personal/<int:pk>/ausencias/", views.NuevaAusencia.as_view(), name="nueva_ausencia"),
    path("personal/ausencias/<int:pk>/borrar/", views.BorrarAusencia.as_view(),
         name="borrar_ausencia"),
    path("obras/<int:pk>/personal/asignar/", views.Asignar.as_view(), name="asignar"),
    path("asignaciones/<int:pk>/", views.CambiarAsignacion.as_view(), name="asignacion"),
    path("obras/<int:pk>/personal/<str:clase>/entrada/", views.AsignarOtro.as_view(),
         name="asignar_otro"),
    path("entradas/<str:clase>/<int:pk>/", views.CambiarOtra.as_view(), name="entrada"),
]  # fmt: skip
