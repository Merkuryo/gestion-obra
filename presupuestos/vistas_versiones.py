"""Versiones del presupuesto: la nota de cada una y la comparación entre dos
(presupuestos/versiones.py). Las ve quien ve presupuestos; los precios y los importes, solo con
«ver importes»; la nota la pone quien edita presupuestos."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.permisos import ConPermiso, edita_presupuestos, puede

from . import servicios, versiones
from .models import Presupuesto
from .vistas_documentos import enlace_documento

MODULO = "presupuestos"
MIGAS = [("Presupuestos", "/presupuestos/")]


class NotaVersion(ConPermiso, View):
    modulo = MODULO
    http_method_names = ["post"]

    def post(self, request, pk, numero):
        if not edita_presupuestos(request.user):
            raise PermissionDenied
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        version = get_object_or_404(presupuesto.versiones, numero=numero)
        servicios.guardar_nota(version, request.POST.get("nota", ""), request.user)
        messages.success(request, f"Nota de la versión {version} guardada.")
        url = reverse("presupuestos:presupuesto", args=[pk])
        if version != presupuesto.version_actual:
            url += f"?version={version.numero}"
        return redirect(url)


def _numero(texto):
    return int(texto) if (texto or "").isdigit() else None


class CompararVersiones(ConPermiso, View):
    """Dos versiones lado a lado: medición, importe (si hay precio), total y diferencia por
    capítulo. Por defecto, la última con la anterior."""

    modulo = MODULO

    def get(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        todas = list(presupuesto.versiones.select_related("documento_origen__version")
                     .order_by("numero"))  # fmt: skip
        if len(todas) < 2:
            messages.info(request, "El presupuesto solo tiene una versión.")
            return redirect("presupuestos:presupuesto", pk=pk)
        por_numero = {v.numero: v for v in todas}
        b = por_numero.get(_numero(request.GET.get("b"))) or todas[-1]
        a = por_numero.get(_numero(request.GET.get("a")))
        if a is None or a == b:
            a = b.anterior if b.anterior_id and b.anterior in todas else todas[0]
        if a == b:
            a = todas[1] if b == todas[0] else todas[0]
        if a.numero > b.numero:
            a, b = b, a
        comparacion = versiones.comparar_versiones(a, b)
        ficha = reverse("presupuestos:presupuesto", args=[pk])
        return render(request, "presupuestos/comparar_versiones.html", {
            "presupuesto": presupuesto,
            "todas": todas,
            "comparacion": comparacion,
            "cabeceras": [{"version": v, "documento": v.documento_origen,
                           "enlace": enlace_documento(v.documento_origen)} for v in (a, b)],
            "tipos": [(t, texto, comparacion.recuento.por_tipo.get(t, 0))
                      for t, texto in versiones.TIPOS],
            "ve_importes": puede(request.user, MODULO, "ver_importes"),
            "migas": [*MIGAS, (str(presupuesto), ficha), ("Comparar versiones", "")],
        })  # fmt: skip
