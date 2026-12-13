"""PDF de la valorada, con el mismo estilo que la oferta (WeasyPrint; si no está, el HTML)."""

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone

from empresa.models import Empresa
from presupuestos.salidas import _media

from . import produccion


def html_valorada(valorada, *, navegador=False) -> str:
    return render_to_string("obras/pdf/valorada.html", {
        "valorada": valorada, "obra": valorada.obra, "empresa": Empresa.actual(),
        "totales": produccion.calcular(valorada), "fecha": timezone.localdate(),
        "media_url": settings.MEDIA_URL.rstrip("/") if navegador else _media(),
    })  # fmt: skip
