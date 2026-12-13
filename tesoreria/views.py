"""Pantalla de tesorería: vencimientos de cobros y pagos, bloqueos, retenciones pendientes y la
previsión por semanas o meses. La lógica está en servicios.py."""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from core.permisos import ConPermiso, puede
from proformas.models import ProformaEmitida

from . import servicios
from .models import PARTE_TESORERIA

VISTAS = {"todos": "Todos", "semana": "Esta semana", "vencidos": "Vencidos",
          "bloqueados": "Bloqueados"}  # fmt: skip


class Tesoreria(ConPermiso, View):
    modulo = PARTE_TESORERIA

    def get(self, request):
        hoy = timezone.localdate()
        por = "mes" if request.GET.get("por") == "mes" else "semana"
        vista = request.GET.get("ver", "todos")
        vista = vista if vista in VISTAS else "todos"
        todos = servicios.vencimientos(request.user, hoy)
        fin_semana = hoy + timezone.timedelta(days=6 - hoy.weekday())
        lista = {
            "todos": todos,
            "semana": [v for v in todos if v.fecha <= fin_semana],
            "vencidos": [v for v in todos if v.fecha < hoy],
            "bloqueados": [v for v in todos if v.bloqueo],
        }[vista]
        ve_retenciones = puede(request.user, "proformas_recibidas", "ver_importes") and puede(
            request.user, "proformas_emitidas", "ver_importes"
        )
        return render(request, "tesoreria/tesoreria.html", {
            "vencimientos": lista, "vista": vista, "vistas": VISTAS, "por": por, "hoy": hoy,
            "periodos": servicios.prevision(todos, hoy, por, 8 if por == "semana" else 6),
            "retenciones": servicios.retenciones() if ve_retenciones else None,
            "levanta": servicios.puede_levantar(request.user),
            "migas": [("Tesorería", "")],
        })  # fmt: skip


class LevantarBloqueo(ConPermiso, View):
    modulo = PARTE_TESORERIA
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk):
        proforma = get_object_or_404(ProformaEmitida, pk=pk)
        try:
            servicios.levantar_bloqueo(proforma, request.user, request.POST.get("motivo", ""))
            messages.success(request, f"Bloqueo levantado: ya se puede pagar {proforma}.")
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        return redirect(request.POST.get("volver") or "tesoreria:inicio")
