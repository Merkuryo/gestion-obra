"""Descargas del presupuesto: PDF de la oferta, PDF interno de despiece y horas y Excel de
respuesta en el formato del cliente (presupuestos/salidas.py). Con `?version=n`, los de esa
versión; con `?html=1`, el documento en el navegador."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.views import View

from core.permisos import ConPermiso, puede

from . import salidas
from .models import PARTE, Presupuesto


def _version(request, pk):
    presupuesto = get_object_or_404(Presupuesto, pk=pk)
    versiones = presupuesto.versiones.order_by("-numero")
    pedida = request.GET.get("version", "")
    return next((v for v in versiones if str(v.numero) == pedida), versiones.first())


def _exigir_importes(request):
    if not puede(request.user, PARTE, "ver_importes"):
        raise PermissionDenied


def _documento(request, html_de, nombre):
    """El PDF o, si se pide (o no se puede generar), el HTML con un aviso."""
    if request.GET.get("html"):
        return HttpResponse(html_de("", navegador=True))
    try:
        contenido = salidas.a_pdf(html_de("", navegador=False))
    except salidas.PdfNoDisponible as error:
        return HttpResponse(html_de(str(error), navegador=True))
    respuesta = HttpResponse(contenido, content_type="application/pdf")
    respuesta["Content-Disposition"] = f'inline; filename="{nombre}"'
    return respuesta


class OfertaPdf(ConPermiso, View):
    modulo = PARTE

    def get(self, request, pk):
        _exigir_importes(request)
        version = _version(request, pk)
        if version.pdf and not request.GET.get("html"):  # lo enviado, tal cual se envió
            return FileResponse(version.pdf.open("rb"), content_type="application/pdf",
                                filename=f"Presupuesto {version}.pdf")  # fmt: skip

        def html(aviso, navegador):
            return salidas.html_oferta(version, request.user, navegador=navegador).replace(
                "<body>", f'<body>\n<div class="aviso">{aviso}</div>' if aviso else "<body>", 1
            )

        return _documento(request, html, f"Presupuesto {version}.pdf")


class DespiecePdf(ConPermiso, View):
    modulo = PARTE

    def get(self, request, pk):
        from core.numeros import numero_o_none

        version = _version(request, pk)
        operarios = numero_o_none(request.GET.get("operarios", ""))
        operarios = int(operarios) if operarios and operarios >= 1 else None

        def html(aviso, navegador):
            documento = salidas.html_despiece(version, request.user, operarios)
            return documento.replace(
                "<body>", f'<body>\n<div class="aviso">{aviso}</div>' if aviso else "<body>", 1
            )

        return _documento(request, html, f"Despiece y horas {version}.pdf")


class ExcelRespuesta(ConPermiso, View):
    modulo = PARTE

    def get(self, request, pk):
        _exigir_importes(request)
        version = _version(request, pk)
        respuesta = salidas.excel_respuesta(version)
        if not respuesta.rellenas:
            messages.warning(request, "No hay líneas valoradas: el Excel saldría sin precios.")
            return redirect("presupuestos:presupuesto", pk=pk)
        tipo = (
            "application/vnd.ms-excel.sheet.macroEnabled.12"
            if respuesta.nombre.lower().endswith(".xlsm")
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        salida = HttpResponse(respuesta.contenido, content_type=tipo)
        salida["Content-Disposition"] = f'attachment; filename="{respuesta.nombre}"'
        return salida
