"""Pantallas del análisis del coste hora y del simulador «¿qué pasa si…?» (parte «analisis»:
Gerencia edita, Administración ve). Lo calcula estructura/analisis.py; aquí solo se pinta."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from core.permisos import ConPermiso, puede, puede_editar, puede_ver_margenes

from . import analisis
from .formularios import EscenarioForm, PrecioReferenciaForm, SimuladorForm
from .models import (
    PARTE_ANALISIS,
    EscenarioCosteHora,
    GastoEstructura,
    Personal,
    PrecioHoraReferencia,
)
from .views import MIGA, _errores


class Analisis(ConPermiso, View):
    """De qué está hecho el coste hora, cuánto pesa la estructura, su evolución y la
    comparación con el precio hora de referencia."""

    modulo = PARTE_ANALISIS

    def get(self, request, form=None):
        hoy = timezone.localdate()
        edita = puede_editar(request.user, PARTE_ANALISIS)
        referencia = analisis.precio_referencia(hoy)
        if form is None and edita:
            form = PrecioReferenciaForm(usuario=request.user, initial={"vigente_desde": hoy})
        return render(request, "estructura/analisis.html", {
            "a": analisis.analisis(hoy), "hoy": hoy, "referencia": referencia, "form": form,
            "edita": edita, "evolucion": analisis.evolucion(12, hoy),
            "referencias": PrecioHoraReferencia.objects.select_related("creado_por")[:10],
            "migas": [MIGA, ("Análisis del coste hora", "")],
        })  # fmt: skip

    def post(self, request):
        """Un precio hora de referencia nuevo (se guarda; vale desde su fecha)."""
        form = PrecioReferenciaForm(request.POST, usuario=request.user)
        if form.is_valid():
            try:
                analisis.guardar_referencia(form.instance, request.user)
            except ValidationError as error:
                _errores(form, error)
            else:
                messages.success(request, "Precio hora de referencia guardado.")
                return redirect("estructura:analisis")
        return self.get(request, form=form)


def _opciones():
    hoy = timezone.localdate()
    personas = [p for p in Personal.objects.order_by("nombre") if p.fecha_alta <= hoy
                and (p.fecha_baja is None or hoy < p.fecha_baja)]  # fmt: skip
    gastos = GastoEstructura.objects.order_by("concepto")
    return {"personas": personas, "gastos": gastos}


class Simulador(ConPermiso, View):
    """«¿Qué pasa si…?»: el coste hora con los cambios que se prueben, frente al vigente, y una
    partida tipo del banco recalculada. No cambia nada; Gerencia puede guardar los cambios
    como escenario con nombre."""

    modulo = PARTE_ANALISIS
    metodos_escritura = ()  # simular no guarda nada; cada acción comprueba su permiso

    @staticmethod
    def solo_lee(request) -> bool:
        """Simular no guarda nada: vale también en la demostración de solo lectura."""
        return request.POST.get("accion") != "guardar"

    def _pintar(self, request, form, escenario=None, form_escenario=None):
        edita = puede_editar(request.user, PARTE_ANALISIS)
        resultado = None
        if form.is_bound and form.is_valid():
            try:
                cambios = analisis.cambios_de(form.cambios())
            except ValidationError as error:
                _errores(form, error)
            else:
                resultado = analisis.simular(cambios, form.cleaned_data.get("partida"))
        if form_escenario is None and edita:
            form_escenario = EscenarioForm(instance=escenario, usuario=request.user)
        partida = form["partida"].value() if form.is_bound else form.initial.get("partida")
        from catalogos.models import Partida

        elegida = Partida.objects.select_related("banco").filter(
            pk=partida).first() if str(partida or "").isdigit() else None  # fmt: skip
        return render(request, "estructura/simulador.html", {
            "form": form, "r": resultado, "edita": edita, "escenario": escenario,
            "form_escenario": form_escenario, "partida_elegida": elegida,
            "escenarios": EscenarioCosteHora.objects.select_related("partida"),
            "ve_margenes": puede_ver_margenes(request.user, PARTE_ANALISIS),
            "migas": [MIGA, ("Simulador", reverse("estructura:simulador")),
                      *([(escenario.nombre, "")] if escenario else [])],
        })  # fmt: skip

    def _formulario(self, request, datos=None, inicial=None):
        edita = puede_editar(request.user, PARTE_ANALISIS)
        return SimuladorForm(datos, initial=inicial, usuario=request.user,
                             solo_lectura=not edita, **_opciones())  # fmt: skip

    def get(self, request, pk=None):
        escenario = get_object_or_404(EscenarioCosteHora, pk=pk) if pk else None
        if escenario is not None:
            datos = SimuladorForm.inicial(escenario.cambios)
            datos["partida"] = escenario.partida_id
            datos = {k: v for k, v in datos.items() if v not in (None, "")}
            # también como valores iniciales: sin permiso para editar, los campos van
            # desactivados y toman el inicial
            form = self._formulario(request, _como_peticion(datos), inicial=_valores(datos))
        else:
            form = self._formulario(request)
        return self._pintar(request, form, escenario)

    def post(self, request, pk=None):
        """«Simular» (solo quien edita el análisis: no guarda nada) o «Guardar escenario» (nuevo
        o el abierto)."""
        escenario = get_object_or_404(EscenarioCosteHora, pk=pk) if pk else None
        form = self._formulario(request, request.POST)
        if request.POST.get("accion") != "guardar":
            if not puede_editar(request.user, PARTE_ANALISIS):
                raise PermissionDenied
            inicial = {k: request.POST.get(k, "") for k in ("nombre", "notas")}
            return self._pintar(request, form, escenario,
                                EscenarioForm(instance=escenario, initial=inicial,
                                              usuario=request.user))  # fmt: skip
        if not puede(request.user, PARTE_ANALISIS, "crear" if escenario is None else "editar"):
            raise PermissionDenied
        form_escenario = EscenarioForm(request.POST, instance=escenario, usuario=request.user)
        if form.is_valid() and form_escenario.is_valid():
            guardado = form_escenario.instance
            guardado.partida = form.cleaned_data.get("partida")
            try:
                analisis.guardar_escenario(guardado, analisis.cambios_de(form.cambios()),
                                           request.user)  # fmt: skip
            except ValidationError as error:
                _errores(form_escenario, error)
            else:
                messages.success(request, f"Escenario «{guardado}» guardado. No cambia los "
                                          "costes reales.")  # fmt: skip
                return redirect("estructura:escenario", pk=guardado.pk)
        return self._pintar(request, form, escenario, form_escenario)


def _valores(datos):
    from decimal import Decimal, InvalidOperation

    valores = {}
    for clave, valor in datos.items():
        try:
            valores[clave] = valor if isinstance(valor, (list, int)) else Decimal(str(valor))
        except InvalidOperation:
            valores[clave] = valor
    return valores


def _como_peticion(datos):
    """Los datos de un escenario como si llegaran en la petición (listas en QueryDict)."""
    from django.http import QueryDict

    peticion = QueryDict(mutable=True)
    for clave, valor in datos.items():
        if isinstance(valor, list):
            peticion.setlist(clave, [str(v) for v in valor])
        else:
            peticion[clave] = str(valor).replace(".", ",") if clave != "partida" else str(valor)
    return peticion


class EliminarEscenario(ConPermiso, View):
    modulo = PARTE_ANALISIS
    http_method_names = ["post"]

    def post(self, request, pk):
        escenario = get_object_or_404(EscenarioCosteHora, pk=pk)
        analisis.eliminar_escenario(escenario, request.user)
        messages.success(request, f"Escenario «{escenario.nombre}» eliminado.")
        return redirect("estructura:simulador")
