"""Pantalla de las cláusulas de una versión del presupuesto."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.permisos import ConPermiso, edita_presupuestos, puede, ve_importes_en
from presupuestos.models import PARTE, Presupuesto

from . import presupuesto as servicios
from . import resolver
from .models import CategoriaClausula, Clausula, ClausulaPresupuesto
from .servicios import VARIABLES


def _version(presupuesto, numero=None):
    versiones = presupuesto.versiones.order_by("-numero")
    return next((v for v in versiones if str(v.numero) == str(numero)), versiones.first())


def _volver(presupuesto, version, ancla=""):
    url = reverse("clausulas:presupuesto", args=[presupuesto.pk])
    return redirect(f"{url}?version={version.numero}{ancla}")


class Clausulas(ConPermiso, View):
    """Las cláusulas de la versión por categoría: editar, quitar, subir y bajar, añadir de la
    biblioteca o propias y añadir las de por defecto que falten."""

    modulo = PARTE

    def dispatch(self, request, *args, **kwargs):
        # Además del presupuesto, ver las cláusulas (el Jefe de obra no las ve)
        if request.user.is_authenticated and not puede(request.user, "clausulas", "ver"):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        version = _version(presupuesto, request.GET.get("version"))
        edita = edita_presupuestos(request.user) and version.editable
        ya = set(version.clausulas.exclude(clausula=None).values_list("clausula_id", flat=True))
        biblioteca = (Clausula.objects.filter(activa=True, categoria__activa=True)
                      .exclude(pk__in=ya).select_related("categoria", "seccion"))  # fmt: skip
        faltan = servicios.por_defecto(presupuesto).exclude(pk__in=ya).count()
        bloques = servicios.de_la_version(version)
        tabla = resolver.valores(presupuesto)
        if not ve_importes_en(request, PARTE):
            tabla["precio_hora_administracion"] = resolver.Valor("(oculto)")
        sin_valor = []
        for _, cps in bloques:
            for cp in cps:
                cp.vista, faltan_aqui = resolver.resolver(cp.texto, tabla)
                sin_valor += [n for n in faltan_aqui if n not in sin_valor]
        contexto = {
            "presupuesto": presupuesto, "version": version, "edita": edita,
            "bloques": bloques, "biblioteca": biblioteca,
            "falta": resolver.mensaje_faltan(sin_valor, tabla) if sin_valor and version.editable
            else "",
            "categorias": CategoriaClausula.objects.filter(activa=True), "faltan": faltan,
            "variables": VARIABLES, "editando": request.GET.get("editar", ""),
            "migas": [("Presupuestos", reverse("presupuestos:lista")),
                      (str(presupuesto), reverse("presupuestos:presupuesto", args=[pk])),
                      ("Cláusulas", "")],
        }  # fmt: skip
        return render(request, "clausulas/presupuesto.html", contexto)


class Accion(ConPermiso, View):
    """POST: por-defecto · anadir · propia · guardar · quitar · subir · bajar."""

    modulo = PARTE
    http_method_names = ["post"]

    def post(self, request, pk, accion):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        if not edita_presupuestos(request.user):
            raise PermissionDenied
        version = _version(presupuesto, request.POST.get("version"))
        cp = None
        if accion in ("guardar", "quitar", "subir", "bajar"):
            cp = get_object_or_404(ClausulaPresupuesto, pk=request.POST.get("clausula") or 0,
                                   version=version)  # fmt: skip
        ancla = f"#cp-{cp.pk}" if cp else ""
        try:
            if accion == "por-defecto":
                n = servicios.proponer(version, request.user)
                messages.success(request, f"Añadidas {n} cláusulas por defecto." if n != 1
                                 else "Añadida 1 cláusula por defecto.")  # fmt: skip
            elif accion == "anadir":
                clausula = get_object_or_404(Clausula, pk=request.POST.get("de_biblioteca") or 0)
                cp = servicios.anadir(version, request.user, clausula=clausula)
                ancla = f"#cp-{cp.pk}"
            elif accion == "propia":
                categoria = CategoriaClausula.objects.filter(
                    pk=request.POST.get("categoria") or 0).first()  # fmt: skip
                cp = servicios.anadir(version, request.user, categoria=categoria,
                                      texto=request.POST.get("texto", ""))  # fmt: skip
                ancla = f"#cp-{cp.pk}"
            elif accion == "guardar":
                cp.texto = request.POST.get("texto", "")
                servicios.guardar(cp, request.user)
            elif accion == "quitar":
                servicios.quitar(cp, request.user)
                ancla = ""
            elif accion in ("subir", "bajar"):
                servicios.mover(cp, -1 if accion == "subir" else 1)
            else:
                raise Http404
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            if accion == "guardar":
                ancla = f"&editar={cp.pk}#cp-{cp.pk}"
        return _volver(presupuesto, version, ancla)
