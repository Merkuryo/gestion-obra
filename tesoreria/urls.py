from django.urls import path

from . import views

app_name = "tesoreria"

urlpatterns = [
    path("tesoreria/", views.Tesoreria.as_view(), name="inicio"),
    path("tesoreria/levantar/<int:pk>/", views.LevantarBloqueo.as_view(), name="levantar"),
]
