from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("cuentas/", include("django.contrib.auth.urls")),
    path("", include("empresa.urls")),
    path("", include("estructura.urls")),
    path("", include("clausulas.urls")),
    path("", include("obras.urls")),
    path("", include("subcontratacion.urls")),
    path("", include("proformas.urls")),
    path("", include("compras.urls")),
    path("", include("tesoreria.urls")),
    path("", include("certificacion.urls")),
    path("", include("personal.urls")),
    path("", include("jornada.urls")),
    path("", include("cae.urls")),
    path("", include("catalogos.urls")),
    path("", include("terceros.urls")),
    path("", include("presupuestos.urls")),
    path("", include("conector.urls")),
    path("", include("core.urls")),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
