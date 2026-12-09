"""Pantallas de los estados del presupuesto (presupuestos/estados.py): enviar, versión nueva,
aceptar y deshacer, rechazar, obra en firme con la propuesta de no adjudicados, duplicar y la
ficha del grupo de licitación."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.permisos import ConPermiso, acepta_presupuestos, puede

from . import estados
from .formularios import DuplicarForm, RechazoForm
from .models import PARTE, Licitacion, Presupuesto, Version

MIGAS = [("Presupuestos", "/presupuestos/")]


def _ficha(pk):
    return redirect("presupuestos:presupuesto", pk=pk)


def _migas(presupuesto, texto):
    return [*MIGAS, (str(presupuesto), reverse("presupuestos:presupuesto", args=[presupuesto.pk])),
            (texto, "")]  # fmt: skip


def _avisar(request, error):
    messages.warning(request, " ".join(error.messages))


class Transicion(ConPermiso, View):
    """POST sin formulario: enviar, versión nueva, aceptar, deshacer la aceptación."""

    modulo = PARTE
    http_method_names = ["post"]
    acciones = {
        "enviar": (estados.enviar, "Presupuesto enviado: la versión queda congelada."),
        "nueva-version": (estados.nueva_version, "Versión nueva abierta, copia de la enviada."),
        "aceptar": (estados.aceptar, "Presupuesto aceptado."),
    }

    def post(self, request, pk, accion):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        try:
            if accion == "deshacer-aceptacion":
                estados.deshacer_aceptacion(presupuesto, request.user,
                                            request.POST.get("motivo", ""))  # fmt: skip
                messages.success(request, "Aceptación deshecha: vuelve a estar enviado.")
            elif accion in self.acciones:
                servicio, texto = self.acciones[accion]
                servicio(presupuesto, request.user)
                messages.success(request, texto)
                if accion == "enviar":
                    self._guardar_pdf(request, presupuesto)
            else:
                raise PermissionDenied
        except ValidationError as error:
            _avisar(request, error)
        return _ficha(pk)

    def _guardar_pdf(self, request, presupuesto):
        from .salidas import guardar_pdf_enviado

        if not guardar_pdf_enviado(presupuesto.versiones.order_by("-numero").first()):
            messages.info(request, "No se ha guardado el PDF de lo enviado: este servidor aún "
                          "no genera PDF (falta WeasyPrint).")  # fmt: skip


class Rechazar(ConPermiso, View):
    modulo = PARTE

    def _pintar(self, request, presupuesto, form):
        return render(request, "presupuestos/rechazar.html", {
            "presupuesto": presupuesto, "form": form,
            "migas": _migas(presupuesto, "Rechazar")})  # fmt: skip

    def _form(self, request, datos=None):
        return RechazoForm(datos, ve_importes=puede(request.user, PARTE, "ver_importes"))

    def get(self, request, pk):
        return self._pintar(request, get_object_or_404(Presupuesto, pk=pk), self._form(request))

    def post(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        form = self._form(request, request.POST)
        if form.is_valid():
            d = form.cleaned_data
            try:
                estados.rechazar(presupuesto, request.user, d["motivo"], d["nota"],
                                 d["adjudicado_a"], d.get("precio_adjudicacion"))  # fmt: skip
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, "Presupuesto rechazado.")
                return _ficha(pk)
        return self._pintar(request, presupuesto, form)


class ObraEnFirme(ConPermiso, View):
    """POST: pasa a obra en firme. Si hay otros del grupo enviados o caducados, propone
    marcarlos como no adjudicados (GET de esta misma pantalla, con casillas)."""

    modulo = PARTE

    def get(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        otros = estados.otros_del_grupo(presupuesto)
        return render(request, "presupuestos/no_adjudicados.html", {
            "presupuesto": presupuesto, "otros": otros,
            "migas": _migas(presupuesto, "Obra en firme")})  # fmt: skip

    def post(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        if request.POST.get("accion") == "no_adjudicados":
            elegidos = set(request.POST.getlist("otros"))
            otros = [p for p in estados.otros_del_grupo(presupuesto) if str(p.pk) in elegidos]
            try:
                n = estados.marcar_no_adjudicados(presupuesto, otros, request.user)
            except ValidationError as error:
                _avisar(request, error)
            else:
                messages.success(request, f"{n} presupuesto{'s' if n != 1 else ''} del grupo "
                                 f"marcado{'s' if n != 1 else ''} como no adjudicado"
                                 f"{'s' if n != 1 else ''}.")  # fmt: skip
            return _ficha(pk)
        try:
            otros = estados.pasar_a_firme(presupuesto, request.user)
        except ValidationError as error:
            _avisar(request, error)
            return _ficha(pk)
        messages.success(request, "Ahora es una obra en firme.")
        if otros:
            return redirect("presupuestos:firme", pk=pk)
        return _ficha(pk)


class Duplicar(ConPermiso, View):
    modulo = PARTE

    def _form(self, request, presupuesto, *datos):
        url = reverse("presupuestos:duplicar_contactos", args=[presupuesto.pk])
        return DuplicarForm(*datos, url_contactos=url)

    def _pintar(self, request, presupuesto, form):
        return render(request, "presupuestos/duplicar.html", {
            "presupuesto": presupuesto, "form": form,
            "migas": _migas(presupuesto, "Duplicar")})  # fmt: skip

    def get(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        if not puede(request.user, PARTE, "editar"):
            raise PermissionDenied
        return self._pintar(request, presupuesto, self._form(request, presupuesto))

    def post(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        form = self._form(request, presupuesto, request.POST)
        if request.POST.get("accion") == "contactos":  # sin JavaScript: solo actualiza la lista
            return self._pintar(request, presupuesto, form)
        if form.is_valid():
            try:
                copia = estados.duplicar_presupuesto(presupuesto, form.cleaned_data["cliente"],
                                                     form.cleaned_data["contacto"],
                                                     request.user)  # fmt: skip
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"Copia {copia} creada para {copia.cliente}, en el "
                                 f"grupo de licitación «{copia.licitacion}».")  # fmt: skip
                return _ficha(copia.pk)
        return self._pintar(request, presupuesto, form)


class DuplicarContactos(ConPermiso, View):
    """El campo de contacto con las personas del cliente elegido (HTMX)."""

    modulo = PARTE

    def get(self, request, pk):
        form = DuplicarForm({"cliente": request.GET.get("cliente", "")})
        return render(request, "presupuestos/_duplicar_contacto.html", {"campo": form["contacto"]})


class FichaLicitacion(ConPermiso, View):
    """El grupo de licitación: a quién se ha ofertado, con qué importe y en qué estado."""

    modulo = PARTE

    def get(self, request, pk):
        grupo = get_object_or_404(Licitacion, pk=pk)
        versiones = Version.objects.order_by("-numero")
        presupuestos = (grupo.presupuestos.select_related("cliente", "contacto")
                        .prefetch_related(Prefetch("versiones", queryset=versiones))
                        .order_by("fecha", "numero"))  # fmt: skip
        ve_importes = puede(request.user, PARTE, "ver_importes")
        filas = []
        for p in presupuestos:
            ultima = p.versiones.all()[0] if p.versiones.all() else None
            importe = None
            if ve_importes and ultima is not None:
                importe = (ultima.snapshot_totales or {}).get("importe")
                if importe is None:
                    from .valoracion import resumen

                    importe = resumen(ultima)["total"]
            filas.append({"presupuesto": p, "version": ultima, "importe": importe})
        return render(request, "presupuestos/licitacion.html", {
            "grupo": grupo, "filas": filas, "ve_importes": ve_importes,
            "migas": [*MIGAS, (f"Grupo de licitación «{grupo}»", "")]})  # fmt: skip


def acciones_de_estado(usuario, presupuesto) -> list[dict]:
    """Los botones de la ficha según el estado y los permisos."""
    edita = puede(usuario, PARTE, "editar")
    acciones = []
    estado = presupuesto.estado
    if edita and estado == Presupuesto.BORRADOR:
        acciones.append(
            {
                "accion": "enviar",
                "texto": "Enviar",
                "icono": "bi-send",
                "clase": "btn-primary",
                "confirmar": "La versión quedará congelada. ¿Enviar el presupuesto?",
            }
        )
    if edita and estado in (Presupuesto.ENVIADO, Presupuesto.CADUCADO):
        acciones.append({"accion": "nueva-version", "texto": "Versión nueva",
                         "icono": "bi-files", "clase": "btn-outline-primary"})  # fmt: skip
    if acepta_presupuestos(usuario) and estado == Presupuesto.ENVIADO:
        acciones.append({"accion": "aceptar", "texto": "Aceptar", "icono": "bi-check2-circle",
                         "clase": "btn-success",
                         "confirmar": "¿Marcar el presupuesto como aceptado?"})  # fmt: skip
    return acciones
