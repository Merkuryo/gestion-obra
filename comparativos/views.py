"""Pantallas del comparativo de ofertas: lista de la obra, alta con las líneas de contrato,
ficha con la tabla comparativa, ofertas y adjudicación. La lógica está en servicios.py."""

import datetime

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.numeros import numero_o_none
from empresa.models import Seccion
from obras.models import Obra
from terceros.models import Tercero

from . import servicios
from .models import PROVEEDOR, SUBCONTRATA, TIPOS, Comparativo, Oferta


def _obra(request, pk):
    obra = get_object_or_404(Obra, pk=pk)
    if not any(servicios.ve(request.user, obra, t) for t, _ in TIPOS):
        raise Http404
    return obra


def _comparativo(request, pk) -> Comparativo:
    relacionados = ("obra__cliente", "seccion", "contrato", "pedido", "adjudicada__tercero")
    comparativo = get_object_or_404(Comparativo.objects.select_related(*relacionados), pk=pk)
    if not servicios.ve(request.user, comparativo.obra, comparativo.tipo):
        raise Http404
    return comparativo


def _avisar(request, error):
    messages.warning(request, " ".join(error.messages))


def _migas(obra, *mas):
    return [("Obras", "/obras/"), (str(obra), reverse("obras:obra", args=[obra.pk])),
            ("Comparativos", reverse("comparativos:lista", args=[obra.pk])), *mas]  # fmt: skip


class ListaObra(LoginRequiredMixin, View):
    def get(self, request, pk):
        obra = _obra(request, pk)
        return render(request, "comparativos/lista.html", {
            "obra": obra, "comparativos": servicios.de_obra(obra, request.user),
            "crea": [(t, n) for t, n in TIPOS if servicios.edita(request.user, obra, t)],
            "migas": _migas(obra)[:-1] + [("Comparativos", "")],
        })  # fmt: skip


class Nuevo(LoginRequiredMixin, View):
    """Elegir el tipo, la sección, qué se pide y las líneas de contrato."""

    def _tipo(self, request, obra):
        """El pedido; si no, el primero que el usuario puede editar (quien solo lleva compras
        entra directamente en uno de proveedores)."""
        tipo = request.GET.get("tipo") or request.POST.get("tipo")
        if tipo in dict(TIPOS):
            return tipo
        return next((t for t, _ in TIPOS if servicios.edita(request.user, obra, t)), SUBCONTRATA)

    def _pintar(self, request, obra, tipo, seccion, elegidas=(), descripcion=""):
        from obras.produccion import secciones_de

        if not servicios.edita(request.user, obra, tipo):
            raise PermissionDenied
        lineas = obra.lineas.filter(seccion=seccion).order_by("presupuesto__numero", "orden")
        return render(request, "comparativos/nuevo.html", {
            "obra": obra, "tipo": tipo, "tipos": TIPOS, "secciones": secciones_de(obra),
            "seccion": seccion, "lineas": lineas, "elegidas": set(elegidas),
            "descripcion": descripcion,
            "migas": _migas(obra, ("Nuevo", "")),
        })  # fmt: skip

    def _seccion(self, valor):
        return Seccion.objects.filter(pk=valor).first() if (valor or "").isdigit() else None

    def get(self, request, pk):
        obra = _obra(request, pk)
        from obras.produccion import secciones_de

        secciones = secciones_de(obra)
        seccion = self._seccion(request.GET.get("seccion"))
        if seccion is None and request.GET.get("seccion") is None and secciones:
            seccion = secciones[0]
        return self._pintar(request, obra, self._tipo(request, obra), seccion)

    def post(self, request, pk):
        obra = _obra(request, pk)
        tipo = self._tipo(request, obra)
        seccion = self._seccion(request.POST.get("seccion"))
        elegidas = [int(x) for x in request.POST.getlist("lineas") if x.isdigit()]
        descripcion = request.POST.get("descripcion", "")
        try:
            comparativo = servicios.crear(obra, tipo, seccion, descripcion, request.user,
                                          elegidas)  # fmt: skip
        except ValidationError as error:
            _avisar(request, error)
            return self._pintar(request, obra, tipo, seccion, elegidas, descripcion)
        messages.success(request, f"{comparativo} abierto: añade las ofertas.")
        return redirect("comparativos:comparativo", pk=comparativo.pk)


class Ficha(LoginRequiredMixin, View):
    def get(self, request, pk):
        comparativo = _comparativo(request, pk)
        obra, tipo = comparativo.obra, comparativo.tipo
        papel = {"es_subcontrata": True} if tipo == SUBCONTRATA else {"es_proveedor": True}
        editable = comparativo.abierto and servicios.edita(request.user, obra, tipo)
        comparacion = servicios.comparar(comparativo)
        filas = []
        for i, linea in enumerate(comparacion.lineas):
            filas.append({"linea": linea, "estimado": comparacion.estimado_lineas[i],
                          "celdas": [(f, f.celdas[i]) for f in comparacion.ofertas]})  # fmt: skip
        articulos = None
        if editable and tipo == PROVEEDOR and not comparativo.ofertas.exists():
            from compras.models import Articulo

            articulos = Articulo.objects.filter(activo=True).order_by("descripcion")
        return render(request, "comparativos/comparativo.html", {
            "comparativo": comparativo, "obra": obra, "comparacion": comparacion,
            "filas": filas, "editable": editable,
            "ve_importes": servicios.ve_importes(request.user, obra, tipo),
            "terceros": Tercero.objects.filter(activo=True, **papel).order_by("razon_social"),
            "articulos": articulos, "hoy": datetime.date.today(),
            "migas": _migas(obra, (str(comparativo), "")),
        })  # fmt: skip

    def post(self, request, pk):
        """Cantidades y costes estimados de las líneas."""
        comparativo = _comparativo(request, pk)
        valores = {}
        for linea in comparativo.lineas.all():
            cantidad = numero_o_none(request.POST.get(f"cantidad_{linea.pk}", ""))
            texto = request.POST.get(f"coste_{linea.pk}", "").strip()
            valores[linea.pk] = (cantidad, numero_o_none(texto) if texto else None)
        try:
            servicios.guardar_lineas(comparativo, valores, request.user)
            messages.success(request, "Líneas guardadas.")
        except ValidationError as error:
            _avisar(request, error)
        return redirect("comparativos:comparativo", pk=pk)


class NuevaLinea(LoginRequiredMixin, View):
    def post(self, request, pk):
        from compras.models import Articulo

        comparativo = _comparativo(request, pk)
        clave = request.POST.get("articulo", "")
        articulo = Articulo.objects.filter(pk=clave).first() if clave.isdigit() else None
        texto = request.POST.get("coste", "").strip()
        try:
            servicios.anadir_linea(
                comparativo, request.user, descripcion=request.POST.get("descripcion", ""),
                unidad=request.POST.get("unidad", ""),
                cantidad=numero_o_none(request.POST.get("cantidad", "")), articulo=articulo,
                coste_estimado=numero_o_none(texto) if texto else None)  # fmt: skip
            messages.success(request, "Línea añadida.")
        except ValidationError as error:
            _avisar(request, error)
        return redirect("comparativos:comparativo", pk=pk)


class GuardarOferta(LoginRequiredMixin, View):
    def post(self, request, pk):
        comparativo = _comparativo(request, pk)
        clave = request.POST.get("tercero", "")
        tercero = Tercero.objects.filter(pk=clave).first() if clave.isdigit() else None
        precios, malos = {}, []
        for linea in comparativo.lineas.all():
            texto = request.POST.get(f"precio_{linea.pk}", "").strip()
            valor = numero_o_none(texto) if texto else None
            if texto and valor is None:
                malos.append(str(linea))
            precios[linea.pk] = valor
        try:
            if tercero is None:
                raise ValidationError("Elige de quién es la oferta.")
            if malos:
                raise ValidationError(f"Precios que no se entienden: {', '.join(malos)}.")
            try:
                fecha = datetime.date.fromisoformat(request.POST.get("fecha", ""))
            except ValueError:
                fecha = None
            servicios.guardar_oferta(comparativo, tercero, precios, request.user, fecha,
                                     request.POST.get("notas", ""))  # fmt: skip
            messages.success(request, f"Oferta de {tercero} guardada.")
        except ValidationError as error:
            _avisar(request, error)
        return redirect("comparativos:comparativo", pk=pk)


class Adjudicar(LoginRequiredMixin, View):
    def post(self, request, pk, oferta):
        comparativo = _comparativo(request, pk)
        oferta = get_object_or_404(Oferta, pk=oferta, comparativo=comparativo)
        try:
            comparativo = servicios.adjudicar(comparativo, oferta, request.user,
                                              request.POST.get("motivo", ""))  # fmt: skip
        except ValidationError as error:
            _avisar(request, error)
            return redirect("comparativos:comparativo", pk=pk)
        if comparativo.contrato_id:
            messages.success(request, f"Adjudicado a {oferta.tercero}: contrato en borrador "
                             "(lo aprueba Gerencia).")  # fmt: skip
            return redirect("subcontratacion:contrato", pk=comparativo.contrato_id)
        messages.success(request, f"Adjudicado a {oferta.tercero}: pedido en borrador.")
        return redirect("compras:pedido", pk=comparativo.pedido_id)


class Anular(LoginRequiredMixin, View):
    def post(self, request, pk):
        comparativo = _comparativo(request, pk)
        try:
            servicios.anular(comparativo, request.user, request.POST.get("motivo", ""))
            messages.success(request, f"{comparativo} anulado.")
        except ValidationError as error:
            _avisar(request, error)
        return redirect("comparativos:comparativo", pk=pk)
