"""Cuadro de mando e informes con filtros, en pantalla, Excel y PDF. Los números ya vienen
quitados según los permisos (servicios.py)."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views import View

from core.permisos import obras_visibles
from empresa.models import Empresa, Seccion

from . import servicios, tablas

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _entrar(request):
    if not servicios.entra(request.user):
        raise Http404


class Cuadro(LoginRequiredMixin, View):
    def get(self, request):
        _entrar(request)
        return render(request, "informes/cuadro.html", {
            "cuadro": servicios.cuadro(request.user), "informes": servicios.informes_de(
                request.user), "migas": [("Informes", "")],
        })  # fmt: skip


def _opciones(request, informe):
    from obras.models import Obra
    from presupuestos.models import Presupuesto
    from terceros.models import Tercero

    opciones = {}
    if "obra" in informe.filtros:
        opciones["obras"] = obras_visibles(request.user, Obra.objects.all()).order_by("codigo")
    if "cliente" in informe.filtros:
        con = "obras" if informe.clave == "obras" else "presupuestos"
        opciones["clientes"] = (Tercero.objects.filter(es_cliente=True, **{f"{con}__isnull": False})
                                .distinct().order_by("razon_social"))  # fmt: skip
    if "tercero" in informe.filtros:
        papel = {"es_subcontrata": True} if informe.clave == "subcontratas" else {
            "es_proveedor": True}  # fmt: skip
        opciones["terceros"] = Tercero.objects.filter(**papel).order_by("razon_social")
    if "seccion" in informe.filtros:
        opciones["secciones"] = Seccion.objects.filter(activa=True).order_by("codigo")
    if "estado" in informe.filtros:
        opciones["estados"] = Obra.ESTADOS if informe.clave != "presupuestos" else [
            e for e in Presupuesto.ESTADOS if e[0] != Presupuesto.BORRADOR]  # fmt: skip
    return opciones


class VerInforme(LoginRequiredMixin, View):
    def get(self, request, clave):
        _entrar(request)
        informe = servicios.POR_CLAVE.get(clave)
        if informe is None or informe not in servicios.informes_de(request.user):
            raise Http404
        filtros = servicios.leer_filtros(request.GET, request.user)
        tabla = informe.funcion(request.user, filtros)
        formato = request.GET.get("formato", "")
        empresa = Empresa.actual()
        nombre = f"{informe.titulo} {timezone.localdate():%Y-%m-%d}"
        if formato == "xlsx":
            respuesta = HttpResponse(tablas.a_excel(tabla, str(empresa or "")), content_type=XLSX)
            respuesta["Content-Disposition"] = f'attachment; filename="{nombre}.xlsx"'
            return respuesta
        if formato == "pdf":
            from presupuestos.vistas_salidas import _documento

            def html(aviso, navegador):
                return render_to_string("informes/pdf/informe.html", {
                    "tabla": tabla, "empresa": empresa, "fecha": timezone.localdate(),
                    "aviso": aviso})  # fmt: skip

            return _documento(request, html, f"{nombre}.pdf")
        consulta = request.GET.copy()
        consulta.pop("formato", None)
        return render(request, "informes/informe.html", {
            "informe": informe, "tabla": tabla, "filtros": filtros, "datos": request.GET,
            "consulta": consulta.urlencode(), "informes": servicios.informes_de(request.user),
            "migas": [("Informes", "/informes/"), (informe.titulo, "")],
            **_opciones(request, informe),
        })  # fmt: skip
