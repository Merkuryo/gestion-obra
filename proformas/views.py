"""Pantallas de proformas: emitidas a subcontratas (desde su valorada aprobada) y recibidas de
clientes (alta con su PDF, cruce con la valorada propia y cobros). La lógica está en
servicios.py."""

import datetime
from dataclasses import dataclass

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.numeros import numero_o_none
from core.permisos import ConPermiso, puede, solo_asignadas
from obras import produccion
from obras.models import LineaContrato, Obra
from subcontratacion.models import ValoradaSubcontrata
from tesoreria.servicios import cobro_previsto

from . import servicios
from .formularios import FILAS_DETALLE, CruceForm, RecibidaForm, lineas_detalle
from .models import LEYENDA_ISP, PARTE_EMITIDAS, PARTE_RECIBIDAS, ProformaEmitida, ProformaRecibida


def _migas(obra, *resto):
    return [
        ("Obras", "/obras/"),
        (str(obra), reverse("obras:obra", args=[obra.pk]) + "?pestana=proformas"),
        *resto,
    ]


def _avisar(request, error):
    messages.warning(request, " ".join(error.messages))


def _fecha(texto):
    try:
        return datetime.date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


# ── Emitidas ───────────────────────────────────────────────────────────────────


def _emitida(request, pk):
    consulta = ProformaEmitida.objects.select_related(
        "contrato__obra__cliente", "contrato__seccion", "contrato__subcontrata", "valorada"
    )
    proforma = get_object_or_404(consulta, pk=pk)
    if not puede(request.user, PARTE_EMITIDAS, "ver", proforma.contrato.obra):
        raise Http404
    return proforma


class NuevaEmitida(ConPermiso, View):
    modulo = PARTE_EMITIDAS
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk):
        valorada = get_object_or_404(ValoradaSubcontrata, pk=pk)
        try:
            proforma = servicios.preparar_emitida(valorada, request.user)
        except ValidationError as error:
            _avisar(request, error)
            return redirect("subcontratacion:valorada", pk=pk)
        messages.success(request, "Proforma preparada en borrador: revísala y emítela.")
        return redirect("proformas:emitida", pk=proforma.pk)


class FichaEmitida(ConPermiso, View):
    modulo = PARTE_EMITIDAS

    def get(self, request, pk):
        proforma = _emitida(request, pk)
        obra = proforma.contrato.obra
        return render(request, "proformas/emitida.html", {
            "proforma": proforma, "contrato": proforma.contrato, "obra": obra,
            "leyenda_isp": LEYENDA_ISP,
            "ve_importes": puede(request.user, PARTE_EMITIDAS, "ver_importes", obra),
            "edita": servicios.edita_emitidas(request.user, obra),
            "emite": servicios.emite(request.user, obra),
            "migas": _migas(obra, (str(proforma), "")),
        })  # fmt: skip


class AccionEmitida(ConPermiso, View):
    modulo = PARTE_EMITIDAS
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk, accion):
        proforma = _emitida(request, pk)
        datos = request.POST
        try:
            if accion == "emitir":
                proforma = servicios.emitir(proforma, request.user)
                messages.success(request, f"Proforma emitida: {proforma.numero}.")
            elif accion == "facturada":
                servicios.marcar_facturada_emitida(proforma, request.user, datos.get("factura"))
                messages.success(request, "Marcada como facturada por la subcontrata.")
            elif accion == "pagada":
                servicios.marcar_pagada(proforma, request.user, _fecha(datos.get("fecha")))
                messages.success(request, "Marcada como pagada.")
            elif accion == "anular":
                servicios.anular_emitida(proforma, request.user, datos.get("motivo", ""))
                messages.success(request, "Proforma anulada: su número no se reutiliza.")
            else:
                raise Http404
        except ValidationError as error:
            _avisar(request, error)
        return redirect("proformas:emitida", pk=pk)


class EmitidaPdf(ConPermiso, View):
    modulo = PARTE_EMITIDAS

    def get(self, request, pk):
        from presupuestos.vistas_salidas import _documento

        from . import salidas

        proforma = _emitida(request, pk)
        if not puede(request.user, PARTE_EMITIDAS, "ver_importes", proforma.contrato.obra):
            raise PermissionDenied

        def html(aviso, navegador):
            return salidas.html_emitida(proforma, navegador=navegador).replace(
                "<body>", f'<body>\n<div class="aviso">{aviso}</div>' if aviso else "<body>", 1
            )

        nombre = proforma.numero or f"Proforma en borrador {proforma.pk}"
        return _documento(request, html, f"{nombre}.pdf")


# ── Recibidas ──────────────────────────────────────────────────────────────────


def _recibida(request, pk):
    consulta = ProformaRecibida.objects.select_related("obra__cliente", "seccion",
                                                       "valorada__periodo")  # fmt: skip
    proforma = get_object_or_404(consulta, pk=pk)
    if not puede(request.user, PARTE_RECIBIDAS, "ver", proforma.obra):
        raise Http404
    return proforma


class NuevaRecibida(ConPermiso, View):
    modulo = PARTE_RECIBIDAS
    metodos_escritura = ()

    def _obra(self, request, pk):
        obra = get_object_or_404(Obra.objects.select_related("cliente"), pk=pk)
        if not puede(request.user, PARTE_RECIBIDAS, "crear", obra):
            raise PermissionDenied
        return obra

    def _pintar(self, request, obra, form, errores=()):
        por_partida = obra.cliente.detalle_proforma == obra.cliente.POR_PARTIDA
        return render(request, "proformas/recibida_nueva.html", {
            "obra": obra, "form": form, "por_partida": por_partida, "errores": errores,
            "filas": range(FILAS_DETALLE), "datos": request.POST,
            "lineas": LineaContrato.objects.filter(obra=obra).order_by("seccion__codigo",
                                                                        "orden"),
            "migas": _migas(obra, ("Proforma recibida del cliente", "")),
        })  # fmt: skip

    def get(self, request, pk):
        from empresa.models import Seccion

        obra = self._obra(request, pk)
        secciones = produccion.secciones_de(obra)
        clave = request.GET.get("seccion", "")
        seccion = (Seccion.objects.filter(pk=clave).first() if clave.isdigit()
                   else (secciones[0] if secciones else None))  # fmt: skip
        inicial = {"seccion": seccion, **servicios.propuesta_recibida(obra, seccion)}
        form = RecibidaForm(initial=inicial, obra=obra, secciones=secciones,
                            usuario=request.user)  # fmt: skip
        return self._pintar(request, obra, form)

    def post(self, request, pk):
        obra = self._obra(request, pk)
        form = RecibidaForm(request.POST, request.FILES, obra=obra,
                            secciones=produccion.secciones_de(obra), usuario=request.user,
                            instance=ProformaRecibida(obra=obra))  # fmt: skip
        filas, errores = lineas_detalle(request.POST, obra)
        if not form.is_valid() or errores:
            return self._pintar(request, obra, form, errores)
        try:
            proforma = servicios.registrar_recibida(form.instance, request.user, filas)
        except ValidationError as error:
            form.add_error(None, error.messages)
            return self._pintar(request, obra, form)
        messages.success(request, f"Proforma del cliente registrada: {proforma.numero}.")
        return redirect("proformas:recibida", pk=proforma.pk)


class FichaRecibida(ConPermiso, View):
    modulo = PARTE_RECIBIDAS

    def get(self, request, pk, cruce=None):
        proforma = _recibida(request, pk)
        obra = proforma.obra
        if cruce is None:
            inicial = {"valorada": proforma.valorada, "estado": proforma.estado_cruce or
                       ProformaRecibida.CONFORME, "motivo": proforma.motivo_cruce,
                       "notas": proforma.notas_cruce}  # fmt: skip
            cruce = CruceForm(initial=inicial, proforma=proforma)
        return render(request, "proformas/recibida.html", {
            "proforma": proforma, "obra": obra, "cruce": cruce,
            "desviacion": servicios.desviacion(proforma) if proforma.valorada_id else None,
            "cobrado": servicios.cobrado(proforma),
            "pendiente": proforma.total - servicios.cobrado(proforma),
            "cobros": proforma.cobros.all(), "lineas": proforma.lineas.select_related("linea"),
            "leyenda_isp": LEYENDA_ISP,
            "vence": (None if proforma.estado == ProformaRecibida.COBRADA
                      else cobro_previsto(proforma)),
            "ve_importes": puede(request.user, PARTE_RECIBIDAS, "ver_importes", obra),
            "edita": servicios.edita_recibidas(request.user, obra),
            "ve_valoradas": puede(request.user, "valoradas", "ver", obra),
            "migas": _migas(obra, (str(proforma), "")),
        })  # fmt: skip


class AccionRecibida(ConPermiso, View):
    modulo = PARTE_RECIBIDAS
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk, accion):
        proforma = _recibida(request, pk)
        datos = request.POST
        try:
            if accion == "cruzar":
                form = CruceForm(datos, proforma=proforma)
                if not form.is_valid():
                    return FichaRecibida().get(request, pk, cruce=form)
                limpio = form.cleaned_data
                servicios.cruzar(proforma, limpio["valorada"], limpio["estado"], request.user,
                                 limpio["motivo"], limpio["notas"])  # fmt: skip
                messages.success(request, "Cruce guardado.")
            elif accion == "facturar":
                servicios.marcar_facturada_recibida(proforma, request.user, datos.get("factura"),
                                                    _fecha(datos.get("fecha")))  # fmt: skip
                messages.success(request, "Marcada como facturada.")
            elif accion == "cobro":
                importe = numero_o_none(datos.get("importe", ""))
                if importe is None:
                    raise ValidationError("Escribe el importe cobrado (coma para los decimales).")
                servicios.registrar_cobro(
                    proforma,
                    importe,
                    request.user,
                    _fecha(datos.get("fecha")),
                    datos.get("nota", ""),
                )
                messages.success(request, "Cobro apuntado.")
            else:
                raise Http404
        except ValidationError as error:
            _avisar(request, error)
        return redirect("proformas:recibida", pk=pk)


class DocumentoRecibida(ConPermiso, View):
    modulo = PARTE_RECIBIDAS

    def get(self, request, pk):
        proforma = _recibida(request, pk)
        if not proforma.documento:
            raise Http404
        return FileResponse(proforma.documento.open("rb"), content_type="application/pdf",
                            filename=f"{proforma.numero}.pdf")  # fmt: skip


# ── Lista general ──────────────────────────────────────────────────────────────


@dataclass
class FilaProforma:
    tipo: str  # recibida o emitida
    proforma: object
    obra: Obra
    tercero: object
    fecha: datetime.date | None
    url: str
    ve_importes: bool


def _visibles(usuario, parte, consulta, campo_obra):
    if not puede(usuario, parte, "ver"):
        return consulta.none()
    if solo_asignadas(usuario, parte):
        consulta = consulta.filter(**{f"{campo_obra}__asignados": usuario})
    return consulta


class Lista(LoginRequiredMixin, View):
    """Las proformas recibidas del cliente y las emitidas a subcontratas de todas las obras que
    se ven (los mismos permisos que en la obra), con filtros por tipo, obra, estado y tercero."""

    def get(self, request):
        usuario, datos = request.user, request.GET
        recibidas = _visibles(usuario, PARTE_RECIBIDAS, ProformaRecibida.objects.select_related(
            "obra__cliente", "seccion"), "obra")  # fmt: skip
        emitidas = ProformaEmitida.objects.select_related(
            "contrato__obra", "contrato__subcontrata", "contrato__seccion")  # fmt: skip
        emitidas = _visibles(usuario, PARTE_EMITIDAS, emitidas, "contrato__obra")
        ve_recibidas = puede(usuario, PARTE_RECIBIDAS, "ver")
        ve_emitidas = puede(usuario, PARTE_EMITIDAS, "ver")
        if not (ve_recibidas or ve_emitidas):
            raise PermissionDenied
        ids_obras = set(recibidas.values_list("obra_id", flat=True)) | set(
            emitidas.values_list("contrato__obra_id", flat=True))  # fmt: skip
        ids_terceros = set(recibidas.values_list("obra__cliente_id", flat=True)) | set(
            emitidas.values_list("contrato__subcontrata_id", flat=True))  # fmt: skip
        tipo = datos.get("tipo", "")
        tipo = tipo if tipo in ("recibidas", "emitidas") else ""
        obra = datos.get("obra", "")
        obra = int(obra) if obra.isdigit() and int(obra) in ids_obras else None
        tercero = datos.get("tercero", "")
        tercero = int(tercero) if tercero.isdigit() and int(tercero) in ids_terceros else None
        estados = dict(ProformaRecibida.ESTADOS) | dict(ProformaEmitida.ESTADOS)
        estado = datos.get("estado", "")
        estado = estado if estado in estados else ""
        if obra:
            recibidas = recibidas.filter(obra_id=obra)
            emitidas = emitidas.filter(contrato__obra_id=obra)
        if tercero:
            recibidas = recibidas.filter(obra__cliente_id=tercero)
            emitidas = emitidas.filter(contrato__subcontrata_id=tercero)
        if estado:
            recibidas = recibidas.filter(estado=estado)
            emitidas = emitidas.filter(estado=estado)
        filas = []
        if tipo != "emitidas":
            filas += [FilaProforma("recibida", p, p.obra, p.obra.cliente, p.fecha,
                                   reverse("proformas:recibida", args=[p.pk]),
                                   puede(usuario, PARTE_RECIBIDAS, "ver_importes", p.obra))
                      for p in recibidas[:300]]  # fmt: skip
        if tipo != "recibidas":
            filas += [FilaProforma("emitida", p, p.contrato.obra, p.contrato.subcontrata, p.fecha,
                                   reverse("proformas:emitida", args=[p.pk]),
                                   puede(usuario, PARTE_EMITIDAS, "ver_importes", p.contrato.obra))
                      for p in emitidas[:300]]  # fmt: skip
        filas.sort(key=lambda f: (f.fecha or datetime.date.max, f.proforma.pk), reverse=True)
        from terceros.models import Tercero

        return render(request, "proformas/lista.html", {
            "filas": filas, "tipo": tipo, "obra": obra, "tercero": tercero, "estado": estado,
            "estados": sorted(estados.items(), key=lambda e: e[1]),
            "obras": Obra.objects.filter(pk__in=ids_obras).order_by("codigo"),
            "terceros": Tercero.objects.filter(pk__in=ids_terceros).order_by("razon_social"),
            "ve_recibidas": ve_recibidas, "ve_emitidas": ve_emitidas,
            "filtrado": bool(tipo or obra or tercero or estado),
            "migas": [("Proformas", "")],
        })  # fmt: skip
