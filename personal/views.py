"""Pantallas del personal en obra: semana (quién está en qué obra cada día), calendario de cada
persona con su contador de vacaciones, ausencias (desde la ficha de la persona) y asignaciones
(desde la pestaña Personal de la obra). La lógica está en servicios.py."""

import calendar
import datetime

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from core.numeros import numero_o_none
from core.permisos import puede, solo_asignadas
from estructura.models import Personal
from obras.models import Obra

from . import servicios
from .calendario import Calendarios
from .formularios import (
    AsignacionForm,
    AusenciaForm,
    CambioAsignacionForm,
    EntradaMaquinaForm,
    EntradaTrabajadorForm,
)
from .models import (
    PARTE_ASIGNACIONES,
    PARTE_PERSONAL,
    AsignacionMaquina,
    AsignacionObra,
    AsignacionTrabajadorSubcontrata,
    Ausencia,
)

# Entrada en obra de trabajadores de subcontratas y de máquinas: clase → (modelo, formulario,
# opciones, nombre del formulario en la pestaña)
OTRAS = {
    "trabajadores": (AsignacionTrabajadorSubcontrata, EntradaTrabajadorForm,
                     servicios.trabajadores_asignables, "form_trabajador"),
    "maquinas": (AsignacionMaquina, EntradaMaquinaForm, servicios.maquinas_asignables,
                 "form_maquina"),
}  # fmt: skip

DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]  # fmt: skip


def _fecha(texto, defecto):
    try:
        return datetime.date.fromisoformat(texto)
    except (TypeError, ValueError):
        return defecto


def _semana(request):
    lunes = servicios.lunes_de(_fecha(request.GET.get("semana"), timezone.localdate()))
    return {"lunes": lunes, "dias_semana": [lunes + datetime.timedelta(days=n) for n in range(7)],
            "anterior": lunes - datetime.timedelta(days=7),
            "siguiente": lunes + datetime.timedelta(days=7)}  # fmt: skip


def _errores(error) -> str:
    return " ".join(error.messages)


# ── Semana del personal ────────────────────────────────────────────────────────


class Semana(LoginRequiredMixin, View):
    """Toda la plantilla de obra por días o, con «solo las asignadas», sus obras."""

    def get(self, request):
        usuario = request.user
        if not puede(usuario, PARTE_ASIGNACIONES, "ver"):
            raise PermissionDenied
        contexto = _semana(request)
        contexto["ve_tipo"] = puede(usuario, PARTE_PERSONAL, "ver")
        if solo_asignadas(usuario, PARTE_ASIGNACIONES):
            obras = Obra.objects.filter(asignados=usuario).exclude(
                estado__in=servicios.ESTADOS_SIN_ASIGNAR).order_by("codigo")  # fmt: skip
            contexto["obras"] = [(o, servicios.semana_de_obra(o, contexto["lunes"]))
                                 for o in obras]  # fmt: skip
        else:
            contexto["filas"] = servicios.semana_del_personal(contexto["lunes"])
        contexto["migas"] = [("Personal en obra", "")]
        return render(request, "personal/semana.html", contexto)


# ── Calendario de una persona ──────────────────────────────────────────────────


def ve_persona(usuario) -> bool:
    """El calendario de una persona: quien lleva el personal o ve todas las asignaciones."""
    return puede(usuario, PARTE_PERSONAL, "ver") or (
        puede(usuario, PARTE_ASIGNACIONES, "ver")
        and not solo_asignadas(usuario, PARTE_ASIGNACIONES))  # fmt: skip


def datos_mes(persona, texto_mes) -> dict:
    """El mes de una persona por semanas (lunes a domingo) para `personal/_mes.html`."""
    hoy = timezone.localdate()
    primero = _fecha((texto_mes or "") + "-01", hoy.replace(day=1))
    ultimo = primero.replace(day=calendar.monthrange(primero.year, primero.month)[1])
    dias = Calendarios(primero, ultimo).de(persona)
    semanas, semana = [], [None] * primero.weekday()
    for dia in dias:
        semana.append(dia)
        if len(semana) == 7:
            semanas.append(semana)
            semana = []
    if semana:
        semanas.append(semana + [None] * (7 - len(semana)))
    anterior = (primero - datetime.timedelta(days=1)).replace(day=1)
    return {
        "semanas": semanas, "dias_semana": DIAS, "primero": primero,
        "titulo_mes": f"{MESES[primero.month - 1]} de {primero.year}",
        "anterior": f"{anterior:%Y-%m}",
        "siguiente": f"{ultimo + datetime.timedelta(days=1):%Y-%m}",
        "trabaja": sum(1 for d in dias if d.trabaja), "hoy": hoy,
    }  # fmt: skip


class CalendarioPersona(LoginRequiredMixin, View):
    def get(self, request, pk):
        if not ve_persona(request.user):
            raise PermissionDenied
        persona = get_object_or_404(Personal, pk=pk)
        mes = datos_mes(persona, request.GET.get("mes"))
        ve_tipo = puede(request.user, PARTE_PERSONAL, "ver")
        return render(request, "personal/calendario.html", {
            **mes, "persona": persona, "ve_tipo": ve_tipo,
            "vacaciones": servicios.vacaciones(persona, mes["primero"].year) if ve_tipo else None,
            "migas": [("Personal en obra", reverse("personal:semana")), (str(persona), "")],
        })  # fmt: skip


# ── Ausencias (desde la ficha de la persona) ───────────────────────────────────


def datos_ficha_persona(request, persona) -> dict:
    """Lo que añade la ficha de la persona: contador de vacaciones del año, ausencias, alta de
    una ausencia y asignaciones a obra."""
    usuario = request.user
    if persona is None or not puede(usuario, PARTE_PERSONAL, "ver"):
        return {}
    anio = timezone.localdate().year
    edita = servicios.edita_ausencias(usuario)
    return {
        "vacaciones": servicios.vacaciones(persona, anio),
        "ausencias": persona.ausencias.all(),
        "form_ausencia": AusenciaForm(usuario=usuario, prefix="ausencia") if edita else None,
        "asignaciones": persona.asignaciones.select_related("obra"),
    }


class NuevaAusencia(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        persona = get_object_or_404(Personal, pk=pk)
        if not servicios.edita_ausencias(request.user):
            raise PermissionDenied
        form = AusenciaForm(request.POST, usuario=request.user, prefix="ausencia",
                            instance=Ausencia(personal=persona))  # fmt: skip
        vuelta = reverse("estructura:persona", args=[pk]) + "#ausencias"
        if not form.is_valid():
            messages.warning(request, "Revisa la ausencia: " + " ".join(
                f"{form.fields[c].label if c in form.fields else ''} {' '.join(e)}".strip()
                for c, e in form.errors.items()))  # fmt: skip
            return redirect(vuelta)
        try:
            avisos = servicios.guardar_ausencia(form.instance, request.user)
        except ValidationError as error:
            messages.warning(request, _errores(error))
            return redirect(vuelta)
        messages.success(request, f"{form.instance} guardada.")
        for aviso in avisos:
            messages.warning(request, aviso)
        return redirect(vuelta)


class BorrarAusencia(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        ausencia = get_object_or_404(Ausencia.objects.select_related("personal"), pk=pk)
        servicios.borrar_ausencia(ausencia, request.user)
        messages.success(request, f"{ausencia} quitada.")
        return redirect(reverse("estructura:persona", args=[ausencia.personal_id]) + "#ausencias")


# ── Asignaciones (desde la pestaña Personal de la obra) ────────────────────────


def datos_pestana_obra(request, obra, form=None, **formularios) -> dict:
    """La pestaña Personal de la obra: semana, asignaciones y alta de una asignación; y la
    entrada de trabajadores de subcontratas y de máquinas."""
    usuario = request.user
    datos = _semana(request)
    asigna = puede(usuario, PARTE_ASIGNACIONES, "crear", obra)
    datos.update({
        "filas": servicios.semana_de_obra(obra, datos["lunes"]),
        "asignaciones": servicios.asignaciones_de(obra),
        "ve_tipo": puede(usuario, PARTE_PERSONAL, "ver"),
        "ve_personas": ve_persona(usuario),
        "cambia": puede(usuario, PARTE_ASIGNACIONES, "editar", obra),
        "aprueba_sin_cae": puede(usuario, PARTE_ASIGNACIONES, "aprobar", obra),
        "ve_coste_maquinas": puede(usuario, "obras", "ver_importes", obra),
    })  # fmt: skip
    datos["entradas_trabajadores"] = list(obra.asignaciones_subcontrata.select_related(
        "trabajador__subcontrata", "sin_cae_confirmada_por"))  # fmt: skip
    datos["entradas_maquinas"] = list(obra.asignaciones_maquina.select_related(
        "maquina", "sin_cae_confirmada_por"))  # fmt: skip
    if puede(usuario, "cae", "ver", obra):
        from cae.servicios import semaforo

        datos["asignaciones"] = list(datos["asignaciones"])
        for asignacion in datos["asignaciones"]:
            asignacion.semaforo_cae = semaforo(asignacion.personal, con_obra=True)
        datos["ve_cae"] = True
        for entrada in datos["entradas_trabajadores"] + datos["entradas_maquinas"]:
            entrada.semaforo_cae = semaforo(entrada.titular)
            if isinstance(entrada, AsignacionTrabajadorSubcontrata):
                entrada.semaforo_empresa = semaforo(entrada.trabajador.subcontrata)
    if asigna:
        hoy = timezone.localdate()
        datos["form_asignacion"] = form or AsignacionForm(
            usuario=usuario, personas=servicios.personas_asignables(), prefix="asignar",
            initial={"desde": hoy})  # fmt: skip
        for clase, (_, formulario, opciones, nombre) in OTRAS.items():
            datos[nombre] = formularios.get(nombre) or formulario(
                usuario=usuario, opciones=opciones(), prefix=clase, initial={"desde": hoy}
            )
    return datos


def _obra_visible(request, pk):
    obra = get_object_or_404(Obra, pk=pk)
    if not puede(request.user, PARTE_ASIGNACIONES, "ver", obra):
        raise Http404
    return obra


def _vuelta(obra):
    return reverse("obras:obra", args=[obra.pk]) + "?pestana=personal"


class Asignar(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        from obras.views import FichaObra

        obra = _obra_visible(request, pk)
        if not puede(request.user, PARTE_ASIGNACIONES, "crear", obra):
            raise PermissionDenied
        form = AsignacionForm(request.POST, usuario=request.user, prefix="asignar",
                              personas=servicios.personas_asignables())  # fmt: skip
        if form.is_valid():
            datos = form.cleaned_data
            try:
                asignacion = servicios.asignar(datos["personal"], obra, datos["desde"],
                                               datos["hasta"], request.user, datos["nota"],
                                               datos["motivo_sin_cae"])  # fmt: skip
            except servicios.FaltaDocumentacion as error:
                form.falta_documentacion = error.faltan
                form.add_error(None, _errores(error))
            except ValidationError as error:
                form.add_error(None, _errores(error))
            except PermissionDenied as error:
                form.add_error(None, str(error) or "No puedes asignar sin la documentación.")
            else:
                messages.success(request, f"{asignacion} guardada.")
                return redirect(_vuelta(obra))
        return FichaObra().pintar(request, obra, "personal", form_asignacion=form)


class CambiarAsignacion(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        asignacion = get_object_or_404(AsignacionObra.objects.select_related("obra", "personal"),
                                       pk=pk)  # fmt: skip
        obra = _obra_visible(request, asignacion.obra_id)
        if request.POST.get("accion") == "quitar":
            try:
                servicios.quitar_asignacion(asignacion, request.user)
            except ValidationError as error:
                messages.warning(request, _errores(error))
            else:
                messages.success(request, f"{asignacion} quitada.")
            return redirect(_vuelta(obra))
        form = CambioAsignacionForm(request.POST, usuario=request.user,
                                    prefix=f"a{asignacion.pk}")  # fmt: skip
        if not form.is_valid():
            messages.warning(request, "Revisa las fechas (dd/mm/aaaa).")
            return redirect(_vuelta(obra))
        datos = form.cleaned_data
        try:
            servicios.cambiar_asignacion(asignacion, datos["desde"], datos["hasta"],
                                         datos["nota"], request.user)  # fmt: skip
        except ValidationError as error:
            messages.warning(request, _errores(error))
        else:
            messages.success(request, f"{asignacion} cambiada.")
        return redirect(_vuelta(obra))


# ── Trabajadores de subcontratas y máquinas (desde la pestaña Personal) ────────


class AsignarOtro(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk, clase):
        from obras.views import FichaObra

        if clase not in OTRAS:
            raise Http404
        _, formulario, opciones, nombre = OTRAS[clase]
        obra = _obra_visible(request, pk)
        if not puede(request.user, PARTE_ASIGNACIONES, "crear", obra):
            raise PermissionDenied
        form = formulario(request.POST, usuario=request.user, prefix=clase, opciones=opciones())
        if form.is_valid():
            datos = form.cleaned_data
            try:
                asignacion, avisos = servicios.asignar_otro(
                    datos[form.campo], obra, datos["desde"], datos["hasta"], request.user,
                    datos["nota"], datos["motivo_sin_cae"])  # fmt: skip
            except servicios.FaltaDocumentacion as error:
                form.falta_documentacion = error.faltan
                form.add_error(None, _errores(error))
            except ValidationError as error:
                form.add_error(None, _errores(error))
            except PermissionDenied as error:
                form.add_error(None, str(error) or "No puedes asignar sin la documentación.")
            else:
                messages.success(request, f"{asignacion} guardada.")
                for aviso in avisos:
                    messages.warning(request, aviso)
                return redirect(_vuelta(obra))
        return FichaObra().pintar(request, obra, "personal", **{nombre: form})


class CambiarOtra(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, clase, pk):
        if clase not in OTRAS:
            raise Http404
        modelo = OTRAS[clase][0]
        asignacion = get_object_or_404(modelo.objects.select_related("obra"), pk=pk)
        obra = _obra_visible(request, asignacion.obra_id)
        if request.POST.get("accion") == "quitar":
            servicios.quitar_otra(asignacion, request.user)
            messages.success(request, f"{asignacion} quitada.")
            return redirect(_vuelta(obra))
        form = CambioAsignacionForm(request.POST, usuario=request.user,
                                    prefix=f"{clase[0]}{asignacion.pk}")  # fmt: skip
        if not form.is_valid():
            messages.warning(request, "Revisa las fechas (dd/mm/aaaa).")
            return redirect(_vuelta(obra))
        datos = form.cleaned_data
        prefijo = f"{clase[0]}{asignacion.pk}-"
        try:
            servicios.cambiar_otra(asignacion, datos["desde"], datos["hasta"], datos["nota"],
                                   request.user)  # fmt: skip
            if clase == "maquinas" and f"{prefijo}coste" in request.POST:
                servicios.guardar_coste_maquina(
                    asignacion, numero_o_none(request.POST.get(f"{prefijo}coste")),
                    request.POST.get(f"{prefijo}coste_por", "dia"),
                    numero_o_none(request.POST.get(f"{prefijo}horas_uso")),
                    request.user)  # fmt: skip
        except ValidationError as error:
            messages.warning(request, _errores(error))
        else:
            messages.success(request, f"{asignacion} cambiada.")
        return redirect(_vuelta(obra))
