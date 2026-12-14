"""PDF de la proforma emitida a una subcontrata (WeasyPrint; si no está, el HTML). Una vez
emitida, salen los datos guardados al emitir (empresa y subcontrata), no los de hoy."""

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone

from empresa.models import Empresa
from presupuestos.salidas import _media

from . import servicios
from .models import LEYENDA_ISP


def html_emitida(proforma, *, navegador=False) -> str:
    contrato = proforma.contrato
    empresa = Empresa.actual()
    emisor = proforma.datos_empresa or servicios._datos_empresa()
    destinatario = proforma.datos_subcontrata or servicios._datos_tercero(contrato.subcontrata)
    return render_to_string("proformas/pdf/emitida.html", {
        "proforma": proforma, "contrato": contrato, "obra": contrato.obra,
        "valorada": proforma.valorada, "empresa": empresa, "emisor": emisor,
        "destinatario": destinatario, "leyenda_isp": LEYENDA_ISP,
        "fecha": proforma.fecha or timezone.localdate(),
        "media_url": settings.MEDIA_URL.rstrip("/") if navegador else _media(),
    })  # fmt: skip
