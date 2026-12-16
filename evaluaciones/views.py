"""Evaluar el contrato de una subcontrata o el pedido de un proveedor (servicios.py)."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from compras.models import PedidoCompra
from subcontratacion.models import ContratoSubcontrata

from . import servicios
from .models import CRITERIOS


class Evaluar(LoginRequiredMixin, View):
    modelo = None
    destino = ""

    def _objeto(self, request, pk):
        objeto = get_object_or_404(self.modelo.objects.select_related("obra"), pk=pk)
        if not servicios.puede_evaluar(request.user, objeto):
            raise PermissionDenied
        return objeto

    def _pintar(self, request, objeto, notas=None, comentario=""):
        evaluacion = servicios.evaluacion_de(objeto)
        if notas is None and evaluacion is not None:
            notas = {c: getattr(evaluacion, c) for c, _ in CRITERIOS}
            comentario = evaluacion.nota
        volver = reverse(self.destino, args=[objeto.pk])
        return render(request, "evaluaciones/evaluar.html", {
            "objeto": objeto, "tercero": servicios.tercero_de(objeto), "obra": objeto.obra,
            "criterios": [(c, n, (notas or {}).get(c)) for c, n in CRITERIOS],
            "comentario": comentario, "evaluacion": evaluacion, "volver": volver,
            "evaluable": servicios.evaluable(objeto), "puntos": range(1, 6),
            "migas": [("Obras", "/obras/"), (str(objeto.obra), reverse("obras:obra", args=[
                objeto.obra.pk])), (str(objeto), volver), ("Evaluar", "")],
        })  # fmt: skip

    def get(self, request, pk):
        return self._pintar(request, self._objeto(request, pk))

    def post(self, request, pk):
        objeto = self._objeto(request, pk)
        notas = {}
        for clave, _ in CRITERIOS:
            valor = request.POST.get(clave, "")
            notas[clave] = int(valor) if valor.isdigit() else None
        comentario = request.POST.get("nota", "")
        try:
            servicios.evaluar(objeto, notas, request.user, comentario)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            return self._pintar(request, objeto, notas, comentario)
        messages.success(request, f"{servicios.tercero_de(objeto)} evaluada.")
        return redirect(self.destino, pk=objeto.pk)


class EvaluarContrato(Evaluar):
    modelo = ContratoSubcontrata
    destino = "subcontratacion:contrato"


class EvaluarPedido(Evaluar):
    modelo = PedidoCompra
    destino = "compras:pedido"
