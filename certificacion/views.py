"""Pantallas de la certificación final: la pestaña «Liquidación» de la obra (precios
contradictorios, certificación por sección y retenciones con su devolución), la ficha de la
certificación y su PDF. La lógica está en certificacion/servicios.py."""

import datetime

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.numeros import numero_o_none
from core.permisos import puede
from empresa.models import Seccion
from obras.models import Obra

from . import servicios
from .formularios import AceptacionForm, CierreForm, ContradictorioForm
from .models import PARTE, CertificacionFinal, DevolucionRetencion, PrecioContradictorio


def _pestana(obra):
    return reverse("obras:obra", args=[obra.pk]) + "?pestana=liquidacion"


def _obra(request, pk) -> Obra:
    obra = get_object_or_404(Obra, pk=pk)
    if not puede(request.user, PARTE, "ver", obra):
        raise Http404
    return obra


def _avisar(request, error):
    messages.warning(request, " ".join(error.messages))


def datos_pestana(request, obra, form=None) -> dict:
    """Para la pestaña «Liquidación» de la ficha de obra."""
    from obras.produccion import secciones_de
    from tesoreria import servicios as tesoreria

    usuario = request.user
    secciones = secciones_de(obra)
    edita = servicios.edita(usuario, obra)
    ve_importes = puede(usuario, PARTE, "ver_importes", obra)
    datos = {
        "contradictorios": list(servicios.contradictorios_de(obra)),
        "certificaciones": servicios.por_seccion(obra),
        "edita_cf": edita, "aprueba_cf": servicios.aprueba(usuario, obra),
        "ve_importes_cf": ve_importes,
        "admite_contradictorios": obra.estado in servicios.ESTADOS_CON_CONTRADICTORIOS,
        "form_contradictorio": form or (ContradictorioForm(secciones=secciones, usuario=usuario)
                                        if edita else None),
        "puede_preparar": edita and obra.estado == Obra.TERMINADA,
        "hoy": datetime.date.today(),
    }  # fmt: skip
    from evaluaciones import servicios as evaluaciones

    datos["por_evaluar"] = [(o, evaluaciones.tercero_de(o)) for o in evaluaciones.pendientes(obra)
                            if evaluaciones.puede_evaluar(usuario, o)]  # fmt: skip
    ve_retenciones = puede(usuario, "proformas_recibidas", "ver_importes", obra) and puede(
        usuario, "proformas_emitidas", "ver_importes", obra)  # fmt: skip
    if ve_retenciones:
        retenciones = tesoreria.retenciones(obra, con_devueltas=True)
        for r in retenciones:
            r.clave = (f"cobro-{r.seccion.pk if r.seccion else 0}" if r.tipo == "cobro"
                       else f"pago-{r.contrato.pk}")  # fmt: skip
            r.devuelve = r.importe > 0 and servicios.puede_devolver(usuario, r.tipo, obra)
        datos["retenciones_obra"] = retenciones
        datos["devoluciones"] = list(servicios.devoluciones_de(obra))
    return datos


class NuevoContradictorio(LoginRequiredMixin, View):
    def post(self, request, pk):
        from obras.produccion import secciones_de

        obra = _obra(request, pk)
        form = ContradictorioForm(request.POST, secciones=secciones_de(obra), usuario=request.user)
        if form.is_valid():
            d = form.cleaned_data
            try:
                pc = servicios.proponer(obra, servicios.DatosContradictorio(
                    seccion=d["seccion"], codigo=d["codigo"], unidad=d["unidad"],
                    descripcion=d["descripcion"], precio=d["precio"],
                    medicion_estimada=d["medicion_estimada"] or 0,
                    justificacion=d["justificacion"]), request.user)  # fmt: skip
                messages.success(request, f"Precio contradictorio {pc.numero} propuesto: falta "
                                 "que lo apruebe Gerencia.")  # fmt: skip
                return redirect(_pestana(obra))
            except ValidationError as error:
                form.add_error(None, error.messages)
        from obras.views import FichaObra

        messages.warning(request, "Revisa el precio contradictorio.")
        return FichaObra().pintar(request, obra, "liquidacion", form_contradictorio=form)


class EstadoContradictorio(LoginRequiredMixin, View):
    def post(self, request, pk, accion):
        pc = get_object_or_404(PrecioContradictorio.objects.select_related("obra"), pk=pk)
        _obra(request, pc.obra_id)
        motivo = request.POST.get("motivo", "")
        try:
            if accion == "aprobar":
                servicios.aprobar_contradictorio(pc, request.user)
                texto = "aprobado: falta que lo acepte el cliente"
            elif accion == "aceptar":
                form = AceptacionForm(request.POST)
                if not form.is_valid():
                    raise ValidationError("Indica la fecha y la referencia de la aceptación.")
                servicios.aceptar_cliente(
                    pc, form.cleaned_data["fecha"], form.cleaned_data["referencia"], request.user
                )
                texto = "aceptado por el cliente: ya es una línea de contrato"
            elif accion == "rechazar":
                servicios.rechazar_contradictorio(pc, request.user, motivo)
                texto = "rechazado"
            elif accion == "anular":
                servicios.anular_contradictorio(pc, request.user, motivo)
                texto = "anulado"
            else:
                raise Http404
            messages.success(request, f"Precio contradictorio {pc.numero} {texto}.")
        except ValidationError as error:
            _avisar(request, error)
        return redirect(_pestana(pc.obra))


class PrepararCertificacion(LoginRequiredMixin, View):
    def post(self, request, pk):
        obra = _obra(request, pk)
        clave = request.POST.get("seccion", "")
        seccion = Seccion.objects.filter(pk=clave).first() if clave.isdigit() else None
        try:
            cf = servicios.preparar(obra, seccion, request.user)
        except ValidationError as error:
            _avisar(request, error)
            return redirect(_pestana(obra))
        messages.success(request, f"{cf} preparada en borrador.")
        return redirect("certificacion:certificacion", pk=cf.pk)


def _certificacion(request, pk) -> CertificacionFinal:
    cf = get_object_or_404(CertificacionFinal.objects.select_related(
        "obra__cliente", "seccion", "valorada__periodo", "ultima_proforma"), pk=pk)  # fmt: skip
    if not puede(request.user, PARTE, "ver", cf.obra):
        raise Http404
    return cf


class FichaCertificacion(LoginRequiredMixin, View):
    def _pintar(self, request, cf, form=None):
        obra = cf.obra
        edita = servicios.edita(request.user, obra) and cf.editable
        return render(request, "certificacion/certificacion.html", {
            "cf": cf, "obra": obra, "liq": servicios.liquidacion_de(cf),
            "form": form or (CierreForm(instance=cf, usuario=request.user) if edita else None),
            "edita": edita, "aprueba": servicios.aprueba(request.user, obra),
            "anula": cf.estado != cf.ANULADA and (
                servicios.aprueba(request.user, obra) if cf.estado == cf.APROBADA
                else edita or servicios.aprueba(request.user, obra)),
            "ve_importes": puede(request.user, PARTE, "ver_importes", obra),
            "migas": [("Obras", "/obras/"), (str(obra), _pestana(obra)), (str(cf), "")],
        })  # fmt: skip

    def get(self, request, pk):
        return self._pintar(request, _certificacion(request, pk))

    def post(self, request, pk):
        cf = _certificacion(request, pk)
        form = CierreForm(request.POST, instance=cf, usuario=request.user)
        if not form.is_valid():
            return self._pintar(request, cf, form)
        d = form.cleaned_data
        try:
            servicios.guardar_cierre(cf, d["cierre_desviacion"], d["motivo_desviacion"],
                                     d["notas"], request.user)  # fmt: skip
        except ValidationError as error:
            _avisar(request, error)
            return redirect("certificacion:certificacion", pk=pk)
        messages.success(request, "Cierre de la desviación guardado.")
        return redirect("certificacion:certificacion", pk=pk)


class EstadoCertificacion(LoginRequiredMixin, View):
    def post(self, request, pk, accion):
        cf = _certificacion(request, pk)
        try:
            if accion == "aprobar":
                servicios.aprobar(cf, request.user)
                cf.obra.refresh_from_db()
                messages.success(request, f"{cf} aprobada. La obra está "
                                 f"{cf.obra.get_estado_display().lower()}.")  # fmt: skip
            elif accion == "anular":
                servicios.anular(cf, request.user, request.POST.get("motivo", ""))
                messages.success(request, f"{cf} anulada.")
            else:
                raise Http404
        except ValidationError as error:
            _avisar(request, error)
        return redirect("certificacion:certificacion", pk=pk)


class CertificacionPdf(LoginRequiredMixin, View):
    def get(self, request, pk):
        from presupuestos.vistas_salidas import _documento

        from . import salidas

        cf = _certificacion(request, pk)
        if not puede(request.user, PARTE, "ver_importes", cf.obra):
            raise PermissionDenied

        def html(aviso, navegador):
            return salidas.html_certificacion(cf, navegador=navegador).replace(
                "<body>", f'<body>\n<div class="aviso">{aviso}</div>' if aviso else "<body>", 1
            )

        return _documento(request, html, f"{cf.numero}.pdf")


class Devolucion(LoginRequiredMixin, View):
    """Registra la devolución de una retención: clave «cobro-<sección>» o «pago-<contrato>»."""

    def post(self, request, pk):
        from subcontratacion.models import ContratoSubcontrata

        obra = _obra(request, pk)
        tipo, _, resto = request.POST.get("clave", "").partition("-")
        seccion = contrato = None
        if tipo == DevolucionRetencion.COBRO and resto.isdigit():
            seccion = Seccion.objects.filter(pk=resto).first()
        elif tipo == DevolucionRetencion.PAGO and resto.isdigit():
            contrato = ContratoSubcontrata.objects.filter(pk=resto, obra=obra).first()
        try:
            fecha = datetime.date.fromisoformat(request.POST.get("fecha", ""))
        except ValueError:
            fecha = None
        try:
            servicios.registrar_devolucion(tipo, obra, request.user, fecha,
                                           numero_o_none(request.POST.get("importe", "")),
                                           seccion=seccion, contrato=contrato,
                                           nota=request.POST.get("nota", ""))  # fmt: skip
            obra.refresh_from_db()
            texto = " La obra queda cerrada." if obra.estado == Obra.CERRADA else ""
            messages.success(request, f"Devolución registrada.{texto}")
        except ValidationError as error:
            _avisar(request, error)
        return redirect(_pestana(obra))
