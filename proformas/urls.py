from django.urls import path

from . import views

app_name = "proformas"

urlpatterns = [
    path("proformas/", views.Lista.as_view(), name="lista"),
    path("valoradas-subcontrata/<int:pk>/proforma/", views.NuevaEmitida.as_view(),
         name="nueva_emitida"),
    path("proformas/emitidas/<int:pk>/", views.FichaEmitida.as_view(), name="emitida"),
    path("proformas/emitidas/<int:pk>/<str:accion>/", views.AccionEmitida.as_view(),
         name="accion_emitida"),
    path("proformas/emitidas/<int:pk>/proforma.pdf", views.EmitidaPdf.as_view(),
         name="emitida_pdf"),
    path("obras/<int:pk>/proformas/recibida/", views.NuevaRecibida.as_view(),
         name="nueva_recibida"),
    path("proformas/recibidas/<int:pk>/", views.FichaRecibida.as_view(), name="recibida"),
    path("proformas/recibidas/<int:pk>/documento.pdf", views.DocumentoRecibida.as_view(),
         name="documento_recibida"),
    path("proformas/recibidas/<int:pk>/<str:accion>/", views.AccionRecibida.as_view(),
         name="accion_recibida"),
]  # fmt: skip
