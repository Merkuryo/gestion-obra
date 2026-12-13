"""Pantallas de la documentación CAE: panel con el semáforo, documentos de cada trabajador,
subcontrata o máquina, tipos de documento, máquinas, plantillas de exportación y el Excel de
carga. La lógica está en servicios.py y exportar.py."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from core.permisos import puede, solo_asignadas
from estructura.models import Personal
from obras.models import Obra
from terceros.models import Tercero

from . import exportar, servicios
from .formularios import DocumentoForm, MaquinaForm, PlantillaForm, TipoForm
from .models import PARTE_CAE, DocumentoCAE, Maquina, PlantillaExportacionCAE, TipoDocumentoCAE

TITULARES = {
    "personal": (Personal, TipoDocumentoCAE.TRABAJADOR, "personal"),
    "subcontratas": (Tercero, TipoDocumentoCAE.EMPRESA, "tercero"),
    "maquinas": (Maquina, TipoDocumentoCAE.MAQUINA, "maquina"),
}


def _ver(usuario):
    if not puede(usuario, PARTE_CAE, "ver"):
        raise PermissionDenied


def _ve_todo(usuario):
    _ver(usuario)
    if solo_asignadas(usuario, PARTE_CAE):
        raise PermissionDenied


class Panel(LoginRequiredMixin, View):
    def get(self, request):
        _ver(request.user)
        hoy = timezone.localdate()
        filas = servicios.panel(request.user, hoy)
        ve_todo = not solo_asignadas(request.user, PARTE_CAE)
        contexto = {
            "filas": filas, "hoy": hoy, "ve_todo": ve_todo, "edita": servicios.edita(request.user),
            "rojos": sum(f.semaforo.color == servicios.ROJO for f in filas),
            "ambar": sum(f.semaforo.color == servicios.AMBAR for f in filas),
            "plantillas": PlantillaExportacionCAE.objects.all() if ve_todo else [],
            "obras": Obra.objects.exclude(estado__in=("liquidada", "cerrada")).order_by("codigo")
            if ve_todo else [],
            "dias_aviso": servicios.dias_aviso(), "migas": [("Documentación CAE", "")],
        }  # fmt: skip
        return render(request, "cae/panel.html", contexto)


class Documentos(LoginRequiredMixin, View):
    """Los documentos de un trabajador, subcontrata o máquina, con el alta de uno nuevo."""

    def _titular(self, request, clase, pk):
        if clase not in TITULARES:
            raise Http404
        modelo = TITULARES[clase][0]
        titular = get_object_or_404(modelo, pk=pk)
        if clase == "subcontratas" and not titular.es_subcontrata:
            raise Http404
        if not servicios.ve_titular(request.user, titular):
            raise PermissionDenied
        return titular

    def pintar(self, request, clase, titular, form=None, estado=200):
        hoy = timezone.localdate()
        documentos = list(servicios.documentos_de(titular))
        crea = puede(request.user, PARTE_CAE, "crear")
        if form is None and crea:
            form = DocumentoForm(ambito=TITULARES[clase][1], usuario=request.user)
        contexto = {
            "titular": titular, "clase": clase, "form": form if crea else None,
            "documentos": [(d, servicios.estado_documento(d, hoy)) for d in documentos],
            "semaforo": servicios.semaforo(titular, hoy, con_obra=True, documentos=documentos),
            "edita": servicios.edita(request.user),
            "ve_todo": not solo_asignadas(request.user, PARTE_CAE),
            "migas": [("Documentación CAE", reverse("cae:panel")), (str(titular), "")],
        }  # fmt: skip
        return render(request, "cae/documentos.html", contexto, status=estado)

    def get(self, request, clase, pk):
        return self.pintar(request, clase, self._titular(request, clase, pk))

    def post(self, request, clase, pk):
        titular = self._titular(request, clase, pk)
        if not puede(request.user, PARTE_CAE, "crear"):
            raise PermissionDenied
        form = DocumentoForm(request.POST, request.FILES, ambito=TITULARES[clase][1],
                             usuario=request.user,
                             instance=DocumentoCAE(**{TITULARES[clase][2]: titular}))  # fmt: skip
        if form.is_valid():
            try:
                servicios.guardar_documento(form.instance, request.user)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"Documento guardado: {form.instance.tipo}.")
                return redirect("cae:documentos", clase=clase, pk=titular.pk)
        return self.pintar(request, clase, titular, form, estado=422)


def _documento_visible(request, pk):
    documento = get_object_or_404(DocumentoCAE.objects.select_related("tipo"), pk=pk)
    if not servicios.ve_titular(request.user, documento.titular):
        raise PermissionDenied
    return documento


def _clase_de(documento):
    if documento.personal_id:
        return "personal"
    return "subcontratas" if documento.tercero_id else "maquinas"


class Archivo(LoginRequiredMixin, View):
    def get(self, request, pk):
        documento = _documento_visible(request, pk)
        if not documento.archivo:
            raise Http404
        return FileResponse(documento.archivo.open("rb"), as_attachment=True,
                            filename=documento.archivo.name.rsplit("/", 1)[-1])  # fmt: skip


class BorrarDocumento(LoginRequiredMixin, View):
    def post(self, request, pk):
        documento = _documento_visible(request, pk)
        clase, titular = _clase_de(documento), documento.titular
        servicios.borrar_documento(documento, request.user)
        messages.success(request, "Documento borrado.")
        return redirect("cae:documentos", clase=clase, pk=titular.pk)


# ── Configuración: tipos, máquinas y plantillas ────────────────────────────────


class Configuracion(LoginRequiredMixin, View):
    def get(self, request):
        _ve_todo(request.user)
        contexto = {
            "tipos": TipoDocumentoCAE.objects.all(), "maquinas": Maquina.objects.all(),
            "plantillas": PlantillaExportacionCAE.objects.all(),
            "edita": servicios.edita(request.user), "datos": exportar.DATOS,
            "migas": [("Documentación CAE", reverse("cae:panel")), ("Configuración", "")],
        }  # fmt: skip
        return render(request, "cae/configuracion.html", contexto)


class Ficha(LoginRequiredMixin, View):
    """Alta y cambio de un tipo de documento, una máquina o una plantilla."""

    modelo = None
    formulario = None
    titulo = ""

    def _objeto(self, request, pk):
        _ve_todo(request.user)
        if not pk and not servicios.edita(request.user):
            raise PermissionDenied
        return get_object_or_404(self.modelo, pk=pk) if pk else self.modelo()

    def pintar(self, request, objeto, form, estado=200):
        contexto = {
            "form": form, "objeto": objeto, "titulo": str(objeto) if objeto.pk else self.titulo,
            "url_vuelta": reverse("cae:configuracion"),
            "datos": exportar.DATOS if self.modelo is PlantillaExportacionCAE else None,
            "migas": [("Documentación CAE", reverse("cae:panel")),
                      ("Configuración", reverse("cae:configuracion")),
                      (str(objeto) if objeto.pk else self.titulo, "")],
        }  # fmt: skip
        return render(request, "cae/ficha.html", contexto, status=estado)

    def get(self, request, pk=None):
        objeto = self._objeto(request, pk)
        form = self.formulario(instance=objeto, usuario=request.user,
                               solo_lectura=not servicios.edita(request.user))  # fmt: skip
        return self.pintar(request, objeto, form)

    def post(self, request, pk=None):
        objeto = self._objeto(request, pk)
        if not servicios.edita(request.user):
            raise PermissionDenied
        form = self.formulario(request.POST, instance=objeto, usuario=request.user)
        if form.is_valid():
            try:
                servicios.guardar(form.instance, request.user)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"Guardado: {form.instance}.")
                if isinstance(form.instance, Maquina):
                    return redirect("cae:documentos", clase="maquinas", pk=form.instance.pk)
                return redirect("cae:configuracion")
        return self.pintar(request, objeto, form, estado=422)


class FichaTipo(Ficha):
    modelo, formulario, titulo = TipoDocumentoCAE, TipoForm, "Tipo de documento nuevo"


class FichaMaquina(Ficha):
    modelo, formulario, titulo = Maquina, MaquinaForm, "Máquina nueva"


class FichaPlantilla(Ficha):
    modelo, formulario, titulo = PlantillaExportacionCAE, PlantillaForm, "Plantilla nueva"


class Exportar(LoginRequiredMixin, View):
    """El Excel de carga con la plantilla elegida: todo el personal de obra en alta o el
    asignado a una obra."""

    def get(self, request):
        _ve_todo(request.user)
        plantilla = get_object_or_404(PlantillaExportacionCAE, pk=request.GET.get("plantilla")
                                      or 0)  # fmt: skip
        obra = None
        personas = servicios.personas_visibles(request.user).exclude(tipo=Personal.ESTRUCTURA)
        if request.GET.get("obra"):
            obra = get_object_or_404(Obra, pk=request.GET["obra"])
            personas = personas.filter(asignaciones__obra=obra).distinct()
        contenido = exportar.excel(plantilla, personas, obra, timezone.localdate())
        nombre = f"cae-{obra.codigo if obra else 'personal'}-{timezone.localdate():%Y%m%d}.xlsx"
        respuesta = HttpResponse(contenido, content_type="application/vnd.openxmlformats-"
                                 "officedocument.spreadsheetml.sheet")  # fmt: skip
        respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
        return respuesta
