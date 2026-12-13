"""Pantallas de partes de trabajo (pestaña Partes de la obra y el parte de un día, pensado para
el móvil) y del registro de jornada (mes por persona, con CSV y PDF). La lógica está en
servicios.py."""

import calendar
import datetime

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from core.numeros import numero_o_none
from core.permisos import puede, solo_asignadas
from estructura.models import Personal
from obras.models import Obra

from . import servicios
from .models import PARTE_JORNADA, PARTE_PARTES, Fichaje

FILAS_EXTRA = 3
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]  # fmt: skip


def _errores(error) -> str:
    return " ".join(error.messages)


def _hora(texto):
    try:
        return datetime.time.fromisoformat((texto or "").strip()) if (texto or "").strip() else None
    except ValueError:
        return False


# ── Partes de la obra ──────────────────────────────────────────────────────────


def datos_pestana_partes(request, obra) -> dict:
    usuario = request.user
    return {
        "partes": servicios.partes_de(obra)[:60],
        "rellena": servicios.rellena(usuario, obra),
        "hoy": timezone.localdate(),
        "horas_objetivo": servicios.horas_objetivo(obra),
    }


def _obra(request, pk):
    obra = get_object_or_404(Obra, pk=pk)
    if not puede(request.user, PARTE_PARTES, "ver", obra):
        raise Http404
    return obra


class IrAParte(LoginRequiredMixin, View):
    """El parte del día elegido (o el de hoy)."""

    def get(self, request, pk):
        obra = _obra(request, pk)
        try:
            dia = datetime.date.fromisoformat(request.GET.get("dia", ""))
        except ValueError:
            dia = timezone.localdate()
        return redirect("jornada:parte", pk=obra.pk, fecha=dia.isoformat())


class Parte(LoginRequiredMixin, View):
    """El parte de un día de una obra: una fila por persona (las asignadas ese día y las que
    ya tienen horas) y unas filas más para añadir a otras."""

    def _fecha(self, texto):
        try:
            return datetime.date.fromisoformat(texto)
        except ValueError as error:
            raise Http404 from error

    def _pintar(self, request, obra, fecha, filas, nota, errores=(), status=200):
        from personal.servicios import personas_asignables

        parte = obra.partes.filter(fecha=fecha).first()
        dia = datetime.timedelta(days=1)
        return render(request, "jornada/parte.html", {
            "obra": obra, "fecha": fecha, "filas": filas, "nota": nota, "parte": parte,
            "extra": range(len(filas), len(filas) + FILAS_EXTRA),
            "personas": personas_asignables(), "lineas": obra.lineas.order_by("orden"),
            "edita": servicios.rellena(request.user, obra) and fecha <= timezone.localdate(),
            "registra": servicios.registra(request.user, obra), "errores": errores,
            "anterior": fecha - dia, "siguiente": fecha + dia, "hoy": timezone.localdate(),
            "jornada": _jornada(fecha), "mes_cerrado": servicios.mes_cerrado(fecha),
            "motivo": request.POST.get("motivo", ""),
            "migas": [("Obras", "/obras/"), (str(obra), reverse("obras:obra", args=[obra.pk])
                                             + "?pestana=partes"),
                      (f"Parte del {fecha:%d/%m/%Y}", "")],
        }, status=status)  # fmt: skip

    def get(self, request, pk, fecha):
        obra, fecha = _obra(request, pk), self._fecha(fecha)
        parte = obra.partes.filter(fecha=fecha).first()
        return self._pintar(request, obra, fecha, servicios.filas_propuestas(obra, fecha),
                            parte.nota if parte else "")  # fmt: skip

    def post(self, request, pk, fecha):
        obra, fecha = _obra(request, pk), self._fecha(fecha)
        if not servicios.rellena(request.user, obra):
            raise PermissionDenied
        filas, errores = self._leer(request, obra)
        nota = request.POST.get("nota", "")
        if not errores:
            try:
                parte, avisos = servicios.guardar_parte(
                    obra, fecha, filas, request.user, nota,
                    motivo=request.POST.get("motivo", ""))  # fmt: skip
            except ValidationError as error:
                errores = error.messages
            except PermissionDenied as error:
                errores = [str(error) or "No tienes permiso."]
            else:
                messages.success(request, f"{parte} guardado.")
                for aviso in avisos:
                    messages.warning(request, aviso)
                return redirect("jornada:parte", pk=obra.pk, fecha=fecha.isoformat())
        return self._pintar(request, obra, fecha, filas, nota, errores, status=422)

    def _leer(self, request, obra):
        """Las filas del formulario. Una fila sin persona o sin nada escrito se ignora."""
        personas = {str(p.pk): p for p in Personal.objects.all()}
        lineas = {str(linea.pk): linea for linea in obra.lineas.all()}
        filas, errores = [], []
        total = int(request.POST.get("filas") or 0)
        for i in range(min(total, 200)):
            persona = personas.get(request.POST.get(f"persona_{i}", ""))
            texto_horas = request.POST.get(f"horas_{i}", "").strip()
            entrada = _hora(request.POST.get(f"entrada_{i}"))
            salida = _hora(request.POST.get(f"salida_{i}"))
            if persona is None:
                if texto_horas:
                    errores.append(f"Fila {i + 1}: elige la persona.")
                continue
            horas = numero_o_none(texto_horas) if texto_horas else None
            if texto_horas and horas is None:
                errores.append(f"{persona}: «{texto_horas}» no son horas (coma para decimales).")
            if entrada is False or salida is False:
                errores.append(f"{persona}: la entrada y la salida, con hh:mm.")
                entrada = salida = None
            if salida and not entrada:
                errores.append(f"{persona}: falta la entrada.")
            filas.append(servicios.FilaParte(
                persona, horas, lineas.get(request.POST.get(f"linea_{i}", "")),
                request.POST.get(f"nota_{i}", "").strip(), entrada, salida))  # fmt: skip
        return filas, errores


def _jornada(fecha):
    from estructura.models import CalendarioLaboral

    calendario = CalendarioLaboral.objects.filter(anio=fecha.year).first()
    return calendario.jornada_horas if calendario else None


# ── Registro de jornada ────────────────────────────────────────────────────────


def _mes(request):
    hoy = timezone.localdate()
    try:
        primero = datetime.date.fromisoformat((request.GET.get("mes") or "") + "-01")
    except ValueError:
        primero = hoy.replace(day=1)
    return primero.year, primero.month


def _registros(request):
    usuario = request.user
    if not puede(usuario, PARTE_JORNADA, "ver"):
        raise PermissionDenied
    anio, mes = _mes(request)
    personas = servicios.personas_del_registro(usuario, anio, mes)
    elegida = request.GET.get("persona", "")
    if elegida:
        personas = personas.filter(pk=elegida)
    obras = None
    if solo_asignadas(usuario, PARTE_JORNADA):
        obras = Obra.objects.filter(asignados=usuario)
    return anio, mes, elegida, servicios.registro_mes(personas, anio, mes, obras)


class Registro(LoginRequiredMixin, View):
    def get(self, request):
        from .formularios import FichajeForm

        anio, mes, elegida, registros = _registros(request)
        usuario = request.user
        primero = datetime.date(anio, mes, 1)
        anterior = primero - datetime.timedelta(days=1)
        siguiente = primero + datetime.timedelta(days=calendar.monthrange(anio, mes)[1])
        form = None
        if servicios.registra(usuario) or solo_asignadas(usuario, PARTE_JORNADA, "crear"):
            form = FichajeForm(usuario=usuario, personas=servicios.personas_del_registro(
                usuario, anio, mes), initial={"fecha": timezone.localdate()})  # fmt: skip
        consulta = f"mes={anio}-{mes:02d}" + (f"&persona={elegida}" if elegida else "")
        return render(request, "jornada/registro.html", {
            "registros": registros, "titulo_mes": f"{MESES[mes - 1]} de {anio}",
            "mes": f"{anio}-{mes:02d}", "anterior": f"{anterior:%Y-%m}",
            "siguiente": f"{siguiente:%Y-%m}", "elegida": elegida, "consulta": consulta,
            "personas": servicios.personas_del_registro(usuario, anio, mes), "form": form,
            "borra": puede(usuario, PARTE_JORNADA, "editar"),
            "migas": [("Personal en obra", reverse("personal:semana")),
                      ("Registro de jornada", "")],
        })  # fmt: skip

    def post(self, request):
        from .formularios import FichajeForm

        anio, mes = _mes(request)
        vuelta = reverse("jornada:registro") + f"?mes={anio}-{mes:02d}"
        if request.POST.get("borrar"):
            fichaje = get_object_or_404(Fichaje, pk=request.POST["borrar"])
            servicios.borrar_fichaje(fichaje, request.user)
            messages.success(request, f"Tramo {fichaje} quitado.")
            return redirect(vuelta)
        personas = servicios.personas_del_registro(request.user, anio, mes)
        form = FichajeForm(request.POST, usuario=request.user, personas=personas)
        if not form.is_valid():
            messages.warning(request, "Revisa el tramo: " + " ".join(
                " ".join(e) for e in form.errors.values()))  # fmt: skip
            return redirect(vuelta)
        try:
            fichaje = servicios.guardar_fichaje(form.instance, request.user)
        except ValidationError as error:
            messages.warning(request, _errores(error))
        except PermissionDenied:
            messages.warning(request, "No puedes registrar la jornada en esa obra.")
        else:
            messages.success(request, f"Tramo {fichaje} guardado.")
        return redirect(vuelta)


class RegistroCsv(LoginRequiredMixin, View):
    def get(self, request):
        anio, mes, _elegida, registros = _registros(request)
        respuesta = HttpResponse(servicios.csv_registro(registros, anio, mes),
                                 content_type="text/csv; charset=utf-8")  # fmt: skip
        respuesta["Content-Disposition"] = (
            f'attachment; filename="registro-jornada-{anio}-{mes:02d}.csv"')  # fmt: skip
        return respuesta


class RegistroPdf(LoginRequiredMixin, View):
    def get(self, request):
        from django.conf import settings
        from django.template.loader import render_to_string

        from empresa.models import Empresa
        from presupuestos.salidas import _media
        from presupuestos.vistas_salidas import _documento

        anio, mes, _elegida, registros = _registros(request)

        def html(aviso, navegador):
            texto = render_to_string("jornada/pdf/registro.html", {
                "registros": registros, "titulo_mes": f"{MESES[mes - 1]} de {anio}",
                "empresa": Empresa.actual(), "fecha": timezone.localdate(),
                "media_url": settings.MEDIA_URL.rstrip("/") if navegador else _media(),
            })  # fmt: skip
            return texto.replace("<body>", f'<body>\n<div class="aviso">{aviso}</div>'
                                 if aviso else "<body>", 1)  # fmt: skip

        return _documento(request, html, f"registro-jornada-{anio}-{mes:02d}.pdf")
