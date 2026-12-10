"""Pantallas de la valoración: parámetros del presupuesto, valorar una línea (con su
descompuesto y el cálculo al momento), copiar una partida del banco, revalorar y valorar las
líneas enlazadas. La lógica está en presupuestos/valoracion.py."""

from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from catalogos.formularios import CampoPartida
from core.permisos import ConPermiso, edita_presupuestos, puede, puede_ver_margenes

from . import servicios, valoracion
from .formularios import ParametrosForm, RecursosFormSet, ValoracionLineaForm
from .models import PARTE, Linea, Presupuesto

MIGAS = [("Presupuestos", "/presupuestos/")]


def _ve_importes(usuario):
    return puede(usuario, PARTE, "ver_importes")


def _exigir_importes(request):
    if not _ve_importes(request.user):
        raise PermissionDenied


def aviso_fecha_inicio(presupuesto, vigente) -> str | None:
    """Si la obra empieza más tarde, el coste hora a esa fecha (con las altas y bajas ya
    registradas) frente al vigente, con el umbral de Empresa."""
    from empresa.models import Empresa

    if not presupuesto.fecha_inicio_prevista or vigente is None:
        return None
    from estructura.servicios import coste_hora_a_fecha

    futuro = coste_hora_a_fecha(presupuesto.fecha_inicio_prevista).coste_hora
    if futuro is None:
        return None
    empresa = Empresa.actual()
    umbral = empresa.umbral_aviso_coste_hora if empresa else Decimal("15")
    diferencia = (futuro - vigente) / vigente * 100
    if abs(diferencia) > umbral:
        return (f"Al inicio previsto ({presupuesto.fecha_inicio_prevista:%d/%m/%Y}) el coste hora "
                f"será {valoracion._num(futuro)} €/h, un {valoracion._num(abs(diferencia))} % "
                f"{'más' if diferencia > 0 else 'menos'} que el vigente "
                f"({valoracion._num(vigente)} €/h).")  # fmt: skip
    return None


class Parametros(ConPermiso, View):
    """Parámetros de la valoración. Al guardar, si la versión está abierta, se revalora."""

    modulo = PARTE

    def _pintar(self, request, presupuesto, form):
        _exigir_importes(request)
        coste_hora, origen = valoracion.coste_hora_vigente()
        version = presupuesto.version_actual
        contexto = {
            "presupuesto": presupuesto, "form": form, "coste_hora": coste_hora,
            "coste_origen": origen,
            "aviso_coste": valoracion.aviso_coste_hora(version, coste_hora),
            "aviso_parametros": valoracion.aviso_parametros(version),
            "aviso_inicio": aviso_fecha_inicio(presupuesto, coste_hora),
            "hora": valoracion.precio_hora_administracion(presupuesto, coste_hora),
            "ve_margenes": puede_ver_margenes(request.user, PARTE),
            "url_descartar": reverse("presupuestos:parametros", args=[presupuesto.pk]),
            "edita": edita_presupuestos(request.user) and version.editable,
            "migas": [*MIGAS, (str(presupuesto), reverse("presupuestos:presupuesto",
                                                         args=[presupuesto.pk])),
                      ("Parámetros de la valoración", "")],
        }  # fmt: skip
        return render(request, "presupuestos/parametros.html", contexto)

    def get(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        edita = edita_presupuestos(request.user) and presupuesto.version_actual.editable
        form = ParametrosForm(instance=presupuesto, usuario=request.user, solo_lectura=not edita)
        return self._pintar(request, presupuesto, form)

    def post(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        version = presupuesto.version_actual
        if not version.editable:
            raise PermissionDenied
        form = ParametrosForm(request.POST, instance=presupuesto, usuario=request.user)
        if form.is_valid():
            try:
                servicios.guardar_cabecera(form.save(commit=False), request.user)
                n = valoracion.revalorar(version, request.user)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"Parámetros guardados; {n} líneas revaloradas.")
                return redirect("presupuestos:parametros", pk=pk)
        return self._pintar(request, presupuesto, form)


class Revalorar(ConPermiso, View):
    modulo = PARTE
    http_method_names = ["post"]

    def post(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        try:
            n = valoracion.revalorar(presupuesto.version_actual, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        else:
            messages.success(request, f"{n} líneas revaloradas con el coste hora vigente.")
        return redirect(request.POST.get("volver") or reverse("presupuestos:presupuesto",
                                                              args=[pk]))  # fmt: skip


class ValorarEnlazadas(ConPermiso, View):
    modulo = PARTE
    http_method_names = ["post"]

    def post(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        try:
            n, avisos = valoracion.valorar_enlazadas(presupuesto.version_actual, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        else:
            messages.success(request, f"{n} líneas valoradas desde su partida del banco.")
            for aviso in avisos:
                messages.warning(request, aviso)
        return redirect("presupuestos:presupuesto", pk=pk)


# ── Valorar una línea ──────────────────────────────────────────────────────────


def _linea(pk, lpk):
    linea = get_object_or_404(Linea.objects.select_related("version__presupuesto",
                                                           "partida_banco"), pk=lpk)  # fmt: skip
    if linea.version.presupuesto_id != pk:
        raise PermissionDenied
    return linea


def _recursos_del_formset(formset):
    """Las filas con contenido y sin marcar para quitar → DatosRecurso."""
    datos = []
    for form in formset.forms:
        limpio = getattr(form, "cleaned_data", None) or {}
        if not limpio or limpio.get("DELETE") or not limpio.get("descripcion"):
            continue
        recurso = limpio.get("recurso")
        datos.append(valoracion.DatosRecurso(
            tipo=limpio.get("tipo") or "material", descripcion=limpio["descripcion"],
            consumo=limpio.get("consumo") or Decimal("0"), codigo=limpio.get("codigo") or "",
            unidad=limpio.get("unidad") or "", merma_pct=limpio.get("merma_pct") or Decimal("0"),
            precio=limpio.get("precio"), dto_pct=limpio.get("dto_pct") or Decimal("0"),
            precio_origen=limpio.get("precio_origen") or "",
            precio_fecha=limpio.get("precio_fecha"), recurso_id=recurso.pk if recurso else None,
        ))  # fmt: skip
    return datos


class ValorarLinea(ConPermiso, View):
    modulo = PARTE

    def _formularios(self, request, linea, editable):
        datos = (request.POST,) if request.method == "POST" else ()
        form = ValoracionLineaForm(*datos, instance=linea, usuario=request.user,
                                   solo_lectura=not editable)  # fmt: skip
        formset = RecursosFormSet(*datos, instance=linea, prefix="recursos")
        if not editable:
            for f in formset.forms:
                for campo in f.fields.values():
                    campo.disabled = True
        return form, formset

    def _contexto(self, request, linea, form, formset, calculo=None):
        version = linea.version
        presupuesto = version.presupuesto
        contexto = valoracion.Contexto.de(version)
        if calculo is None and linea.calculo:
            calculo = valoracion.calcular(linea, contexto)
        return {
            "linea": linea, "presupuesto": presupuesto, "version": version, "form": form,
            "formset": formset, "calculo": calculo, "coste_hora": contexto.coste_hora,
            "medicion": valoracion.medicion(linea),
            "parametros": contexto.parametros(linea),
            "ve_margenes": puede_ver_margenes(request.user, PARTE),
            "edita": edita_presupuestos(request.user) and version.editable,
            "migas": [*MIGAS, (str(presupuesto), reverse("presupuestos:presupuesto",
                                                         args=[presupuesto.pk])),
                      (f"Valorar {linea.codigo or linea.resumen}"[:60], "")],
        }  # fmt: skip

    def get(self, request, pk, lpk):
        _exigir_importes(request)
        linea = _linea(pk, lpk)
        editable = edita_presupuestos(request.user) and linea.version.editable
        form, formset = self._formularios(request, linea, editable)
        return render(request, "presupuestos/valorar.html",
                      self._contexto(request, linea, form, formset))  # fmt: skip

    def post(self, request, pk, lpk):
        _exigir_importes(request)
        linea = _linea(pk, lpk)
        if not linea.version.editable:
            raise PermissionDenied
        form, formset = self._formularios(request, linea, True)
        if form.is_valid() and formset.is_valid():
            try:
                valoracion.guardar_valoracion(form.save(commit=False), request.user,
                                              _recursos_del_formset(formset))  # fmt: skip
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"Línea {linea.codigo or linea.resumen} valorada.")
                if request.POST.get("seguir"):
                    return redirect("presupuestos:valorar", pk=pk, lpk=lpk)
                return redirect(f"{reverse('presupuestos:presupuesto', args=[pk])}#l{lpk}")
        return render(request, "presupuestos/valorar.html",
                      self._contexto(request, linea, form, formset))  # fmt: skip


class PreviaValoracion(ConPermiso, View):
    """El cálculo con lo que hay escrito, sin guardar (HTMX al cambiar un campo)."""

    modulo = PARTE
    metodos_escritura = ()  # no guarda nada: basta con ver

    def post(self, request, pk, lpk):
        _exigir_importes(request)
        linea = _linea(pk, lpk)
        form = ValoracionLineaForm(request.POST, instance=linea, usuario=request.user)
        formset = RecursosFormSet(request.POST, instance=linea, prefix="recursos")
        calculo, error = None, ""
        if form.is_valid() and formset.is_valid():
            borrador = form.save(commit=False)
            recursos = [valoracion.RecursoLinea(tipo=d.tipo, consumo=d.consumo, precio=d.precio,
                                                merma_pct=d.merma_pct, dto_pct=d.dto_pct)
                        for d in _recursos_del_formset(formset)]  # fmt: skip
            calculo = valoracion.calcular(borrador, valoracion.Contexto.de(linea.version),
                                          recursos)  # fmt: skip
        else:
            error = "Revisa los campos marcados para ver el cálculo."
        contexto = {"calculo": calculo, "error": error, "linea": linea,
                    "medicion": valoracion.medicion(linea),
                    "ve_margenes": puede_ver_margenes(request.user, PARTE)}  # fmt: skip
        return render(request, "presupuestos/_calculo.html", contexto)


class CopiarDelBanco(ConPermiso, View):
    """Copia a la línea la partida del banco elegida (y la valora)."""

    modulo = PARTE
    http_method_names = ["post"]

    def post(self, request, pk, lpk):
        _exigir_importes(request)
        linea = _linea(pk, lpk)
        try:
            partida = CampoPartida(required=False).clean(request.POST.get("partida"))
            if partida is None:
                raise ValidationError("Elige una partida del banco.")
            aviso = valoracion.copiar_del_banco(linea, partida, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        else:
            messages.success(request, f"Copiada la partida {partida.codigo} del banco.")
            if aviso:
                messages.warning(request, aviso)
        return redirect("presupuestos:valorar", pk=pk, lpk=lpk)


class Resultados(ConPermiso, View):
    """Horas, plazo, despiece y costes de una versión. Horas y cantidades: quien ve el
    presupuesto; costes y precio: con «ver importes»; margen: con «ver márgenes»."""

    modulo = PARTE

    def get(self, request, pk):
        from core.numeros import numero_o_none

        from . import resultados

        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        versiones = presupuesto.versiones.order_by("-numero")
        pedida = request.GET.get("version", "")
        version = next((v for v in versiones if str(v.numero) == pedida), versiones.first())
        res = resultados.calcular(version)
        operarios = numero_o_none(request.GET.get("operarios", ""))
        operarios = int(operarios) if operarios and operarios >= 1 else None
        contexto = {
            "presupuesto": presupuesto, "version": version, "versiones": versiones, "res": res,
            "plazo": res.plazo(operarios), "ve_importes": _ve_importes(request.user),
            "ve_margenes": puede_ver_margenes(request.user, PARTE),
            "migas": [*MIGAS, (str(presupuesto), reverse("presupuestos:presupuesto",
                                                         args=[presupuesto.pk])),
                      ("Resultados", "")],
        }  # fmt: skip
        return render(request, "presupuestos/resultados.html", contexto)
