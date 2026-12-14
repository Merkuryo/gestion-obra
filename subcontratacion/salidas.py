"""PDF de la valorada de subcontrata (WeasyPrint; si no está, el HTML). Lleva sus precios,
nunca los de venta al cliente."""

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone

from empresa.models import Empresa
from presupuestos.salidas import _media

from . import valoradas


def html_valorada(valorada, *, navegador=False) -> str:
    contrato = valorada.contrato
    return render_to_string("subcontratacion/pdf/valorada.html", {
        "valorada": valorada, "contrato": contrato, "obra": contrato.obra,
        "subcontrata": contrato.subcontrata, "empresa": Empresa.actual(),
        "numero": valoradas.numero_documento(valorada),
        "totales": valoradas.calcular(valorada), "fecha": timezone.localdate(),
        "media_url": settings.MEDIA_URL.rstrip("/") if navegador else _media(),
    })  # fmt: skip


def html_libro(obra, *, navegador=False) -> str:
    from . import libro

    return render_to_string("subcontratacion/pdf/libro.html", {
        "obra": obra, "filas": libro.filas(obra), "avisos": libro.avisos_obra(obra),
        "empresa": Empresa.actual(), "fecha": timezone.localdate(),
        "media_url": settings.MEDIA_URL.rstrip("/") if navegador else _media(),
    })  # fmt: skip
