"""Mi jornada (el móvil del trabajador): fichar la entrada y la salida, sus fichajes del mes,
sus partes, su calendario con las vacaciones y su documentación CAE (solo lectura). Solo lo de
su persona; la lógica está en fichar.py."""

import datetime

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views import View

from . import fichar, servicios

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]  # fmt: skip


def _persona(request):
    if not fichar.ve_mi_jornada(request.user):
        raise PermissionDenied
    return fichar.persona_de(request.user)


def _mes(request):
    """(año, mes, anterior, siguiente) de ?mes=AAAA-MM (este mes por defecto)."""
    hoy = timezone.localdate()
    try:
        primero = datetime.date.fromisoformat((request.GET.get("mes") or "") + "-01")
    except ValueError:
        primero = hoy.replace(day=1)
    anterior = (primero - datetime.timedelta(days=1)).replace(day=1)
    siguiente = (primero + datetime.timedelta(days=32)).replace(day=1)
    return primero, {
        "titulo_mes": f"{MESES[primero.month - 1]} de {primero.year}",
        "anterior": f"{anterior:%Y-%m}",
        "siguiente": f"{siguiente:%Y-%m}",
    }


class Fichar(LoginRequiredMixin, View):
    def get(self, request):
        persona = _persona(request)
        return render(request, "jornada/mi_jornada.html", {
            "persona": persona, "dia": fichar.dia(persona), "activo": "fichar",
            "ahora": timezone.localtime(),
        })  # fmt: skip

    def post(self, request):
        _persona(request)
        try:
            if request.POST.get("accion") == "salida":
                fichaje = fichar.fichar_salida(request.user)
                messages.success(request, f"Salida fichada a las {fichaje.salida:%H:%M}.")
            else:
                fichaje, avisos = fichar.fichar_entrada(request.user)
                messages.success(request, f"Entrada fichada a las {fichaje.entrada:%H:%M}.")
                for aviso in avisos:
                    messages.warning(request, aviso)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        return redirect("jornada:mi_jornada")


class MisFichajes(LoginRequiredMixin, View):
    def get(self, request):
        persona = _persona(request)
        primero, navegar = _mes(request)
        registro = servicios.registro_mes([persona], primero.year, primero.month)[0]
        return render(request, "jornada/mis_fichajes.html", {
            **navegar, "persona": persona, "registro": registro, "activo": "fichajes",
        })  # fmt: skip


class MisPartes(LoginRequiredMixin, View):
    def get(self, request):
        persona = _persona(request)
        primero, navegar = _mes(request)
        horas, total = fichar.mis_partes(persona, primero.year, primero.month)
        return render(request, "jornada/mis_partes.html", {
            **navegar, "persona": persona, "horas": horas, "total": total, "activo": "partes",
        })  # fmt: skip


class MiCalendario(LoginRequiredMixin, View):
    def get(self, request):
        from personal import servicios as personal
        from personal.views import datos_mes

        persona = _persona(request)
        mes = datos_mes(persona, request.GET.get("mes"))
        return render(request, "jornada/mi_calendario.html", {
            **mes, "persona": persona, "ve_tipo": True, "activo": "calendario",
            "vacaciones": personal.vacaciones(persona, mes["primero"].year),
            "ausencias": persona.ausencias.filter(hasta__gte=timezone.localdate()),
        })  # fmt: skip


class MiDocumentacion(LoginRequiredMixin, View):
    """Su documentación CAE en solo lectura: documentos, semáforo y caducidades."""

    def get(self, request):
        from cae import servicios as cae

        persona = _persona(request)
        hoy = timezone.localdate()
        con_obra = fichar.dia(persona).obra is not None
        return render(request, "jornada/mi_documentacion.html", {
            "persona": persona, "activo": "documentacion",
            "semaforo": cae.semaforo(persona, hoy, con_obra=con_obra),
            "documentos": [(d, cae.estado_documento(d, hoy)) for d in cae.documentos_de(persona)],
        })  # fmt: skip
