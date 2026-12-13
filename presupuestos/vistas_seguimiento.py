"""Pantallas del seguimiento comercial: el registro de contactos de un presupuesto y los
filtros guardados de la lista. La lógica está en presupuestos/seguimiento.py."""

from urllib.parse import parse_qsl, urlencode

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.permisos import ConPermiso, edita_presupuestos

from . import seguimiento
from .filtros import Filtros
from .formularios import ContactoSeguimientoForm
from .models import PARTE, FiltroGuardado, Presupuesto

MIGAS = [("Presupuestos", "/presupuestos/")]


class Seguimiento(ConPermiso, View):
    modulo = PARTE

    def _pintar(self, request, presupuesto, form):
        return render(request, "presupuestos/seguimiento.html", {
            "presupuesto": presupuesto,
            "form": form,
            "contactos": seguimiento.contactos(presupuesto),
            "registra": edita_presupuestos(request.user)
            and presupuesto.estado in (Presupuesto.ENVIADO, Presupuesto.CADUCADO),
            "migas": [*MIGAS, (str(presupuesto), reverse("presupuestos:presupuesto",
                                                          args=[presupuesto.pk])),
                      ("Seguimiento", "")],
        })  # fmt: skip

    def get(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto.objects.select_related("cliente"), pk=pk)
        form = ContactoSeguimientoForm(
            presupuesto=presupuesto, usuario=request.user,
            initial={"fecha": seguimiento.hoy(), "contacto": presupuesto.contacto_id,
                     "proxima_fecha": seguimiento.proponer_fecha(presupuesto)},
        )  # fmt: skip
        return self._pintar(request, presupuesto, form)

    def post(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto.objects.select_related("cliente"), pk=pk)
        form = ContactoSeguimientoForm(request.POST, presupuesto=presupuesto,
                                       usuario=request.user)  # fmt: skip
        if form.is_valid():
            datos = form.cleaned_data
            try:
                seguimiento.registrar_contacto(
                    presupuesto, request.user, medio=datos["medio"], fecha=datos["fecha"],
                    contacto=datos["contacto"], resultado=datos["resultado"],
                    nota=datos["nota"], proxima_fecha=datos["proxima_fecha"],
                )  # fmt: skip
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, "Contacto registrado.")
                return redirect("presupuestos:seguimiento", pk=pk)
        return self._pintar(request, presupuesto, form)


def parametros_limpios(query) -> str:
    """Solo los parámetros de filtro que la lista entiende (sin orden ni página)."""
    validos = {f for f in Filtros.__dataclass_fields__}
    pares = [(k, v) for k, v in parse_qsl(query) if k in validos and v.strip()]
    return urlencode(pares)


class GuardarFiltro(ConPermiso, View):
    """Guarda los filtros de la lista como favorito del usuario (cada uno, los suyos)."""

    modulo = PARTE
    http_method_names = ["post"]
    metodos_escritura = ()  # guardar un favorito propio no cambia nada de la empresa

    def post(self, request):
        nombre = request.POST.get("nombre", "").strip()[:80]
        parametros = parametros_limpios(request.POST.get("parametros", ""))
        if not nombre or not parametros:
            messages.warning(request, "Pon un nombre y algún filtro para guardarlo.")
        else:
            FiltroGuardado.objects.update_or_create(
                usuario=request.user, nombre=nombre,
                defaults={"parametros": parametros, "creado_por": request.user,
                          "modificado_por": request.user},
            )  # fmt: skip
            messages.success(request, f"Filtro «{nombre}» guardado.")
        return redirect(reverse("presupuestos:lista") + (f"?{parametros}" if parametros else ""))


class BorrarFiltro(ConPermiso, View):
    modulo = PARTE
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, filtro):
        favorito = get_object_or_404(FiltroGuardado, pk=filtro, usuario=request.user)
        favorito.delete()
        messages.success(request, f"Filtro «{favorito.nombre}» borrado.")
        return redirect("presupuestos:lista")
