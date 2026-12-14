"""PDF de la certificación final, con el mismo estilo que la valorada (WeasyPrint)."""

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone

from empresa.models import Empresa
from presupuestos.salidas import _media

from . import servicios


def html_certificacion(cf, *, navegador=False) -> str:
    return render_to_string("certificacion/pdf/certificacion.html", {
        "cf": cf, "obra": cf.obra, "empresa": Empresa.actual(),
        "liq": servicios.liquidacion_de(cf), "fecha": timezone.localdate(),
        "media_url": settings.MEDIA_URL.rstrip("/") if navegador else _media(),
    })  # fmt: skip
