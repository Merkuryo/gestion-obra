from django.urls import path

from . import views, vistas_analisis

app_name = "estructura"

urlpatterns = [
    path("costes/", views.CosteHora.as_view(), name="inicio"),
    path("costes/cierres/", views.ListaCierres.as_view(), name="cierres"),
    path("costes/cierres/<int:anio>/<int:mes>/", views.FichaCierre.as_view(), name="cierre"),
    path("costes/gastos/", views.ListaGastos.as_view(), name="gastos"),
    path("costes/gastos/nuevo/", views.FichaGasto.as_view(), name="gasto_nuevo"),
    path("costes/gastos/<int:pk>/", views.FichaGasto.as_view(), name="gasto"),
    path("costes/personal/", views.ListaPersonal.as_view(), name="personal"),
    path("costes/personal/nueva/", views.FichaPersonal.as_view(), name="persona_nueva"),
    path("costes/personal/<int:pk>/", views.FichaPersonal.as_view(), name="persona"),
    path("costes/personal/<int:pk>/nomina/", views.NuevaNomina.as_view(), name="nomina"),
    path("costes/calendario/", views.ListaCalendarios.as_view(), name="calendarios"),
    path("costes/calendario/nuevo/", views.FichaCalendario.as_view(), name="calendario_nuevo"),
    path("costes/calendario/<int:pk>/", views.FichaCalendario.as_view(), name="calendario"),
    path("costes/festivos/<int:anio>/", views.FestivosOficiales.as_view(), name="festivos"),
    path("costes/analisis/", vistas_analisis.Analisis.as_view(), name="analisis"),
    path("costes/simulador/", vistas_analisis.Simulador.as_view(), name="simulador"),
    path("costes/simulador/<int:pk>/", vistas_analisis.Simulador.as_view(), name="escenario"),
    path(
        "costes/simulador/<int:pk>/eliminar/",
        vistas_analisis.EliminarEscenario.as_view(),
        name="eliminar_escenario",
    ),
]
