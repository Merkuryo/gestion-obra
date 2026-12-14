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

from . import exportar, importar, servicios
from .formularios import (
    ColumnasEstadosForm,
    DocumentoForm,
    MaquinaForm,
    PlantillaForm,
    SubirEstadosForm,
    TipoForm,
    TrabajadorForm,
)
from .models import (
    PARTE_CAE,
    DocumentoCAE,
    MapeoImportacionCAE,
    Maquina,
    PlantillaExportacionCAE,
    TipoDocumentoCAE,
    TrabajadorSubcontrata,
)

TITULARES = {
    "personal": (Personal, TipoDocumentoCAE.TRABAJADOR, "personal"),
    "subcontratas": (Tercero, TipoDocumentoCAE.EMPRESA, "tercero"),
    "maquinas": (Maquina, TipoDocumentoCAE.MAQUINA, "maquina"),
    "trabajadores": (TrabajadorSubcontrata, TipoDocumentoCAE.TRABAJADOR, "trabajador_subcontrata"),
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

    def pintar(self, request, clase, titular, form=None, estado=200, form_trabajador=None):
        hoy = timezone.localdate()
        documentos = list(servicios.documentos_de(titular))
        crea = puede(request.user, PARTE_CAE, "crear")
        ve_todo = not solo_asignadas(request.user, PARTE_CAE)
        if form is None and crea:
            form = DocumentoForm(ambito=TITULARES[clase][1], usuario=request.user)
        migas = [("Documentación CAE", reverse("cae:panel")), (str(titular), "")]
        extra = {}
        if clase == "subcontratas":
            extra["trabajadores"] = [(t, servicios.semaforo(t, hoy))
                                     for t in titular.trabajadores_cae.all()]  # fmt: skip
            if crea and ve_todo:
                extra["form_trabajador"] = form_trabajador or TrabajadorForm(
                    usuario=request.user, prefix="trabajador")  # fmt: skip
        if clase == "trabajadores":
            empresa = titular.subcontrata
            if ve_todo:
                migas.insert(
                    1, (str(empresa), reverse("cae:documentos", args=["subcontratas", empresa.pk]))
                )
            extra["empresa"] = empresa
            extra["semaforo_empresa"] = servicios.semaforo(empresa, hoy)
        contexto = {**extra,
            "titular": titular, "clase": clase, "form": form if crea else None,
            "documentos": [(d, servicios.estado_documento(d, hoy)) for d in documentos],
            "semaforo": servicios.semaforo(titular, hoy, con_obra=True, documentos=documentos),
            "edita": servicios.edita(request.user), "crea": crea, "ve_todo": ve_todo,
            "migas": migas,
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
    if documento.trabajador_subcontrata_id:
        return "trabajadores"
    return "subcontratas" if documento.tercero_id else "maquinas"


# ── Trabajadores de las subcontratas ───────────────────────────────────────────


class NuevoTrabajador(LoginRequiredMixin, View):
    """Alta de un trabajador desde la documentación de su subcontrata."""

    http_method_names = ["post"]

    def post(self, request, pk):
        _ve_todo(request.user)
        empresa = get_object_or_404(Tercero, pk=pk, es_subcontrata=True)
        form = TrabajadorForm(request.POST, usuario=request.user, prefix="trabajador",
                              instance=TrabajadorSubcontrata(subcontrata=empresa))  # fmt: skip
        if form.is_valid():
            try:
                servicios.guardar_trabajador(form.instance, request.user)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"Trabajador añadido: {form.instance}. Añade ahora su "
                                          "documentación.")  # fmt: skip
                return redirect("cae:documentos", clase="trabajadores", pk=form.instance.pk)
        return Documentos().pintar(request, "subcontratas", empresa, estado=422,
                                   form_trabajador=form)  # fmt: skip


class FichaTrabajador(LoginRequiredMixin, View):
    """Datos de un trabajador de subcontrata (nombre, NIF, categoría, de baja)."""

    def _trabajador(self, request, pk):
        _ve_todo(request.user)
        return get_object_or_404(TrabajadorSubcontrata.objects.select_related("subcontrata"),
                                 pk=pk)  # fmt: skip

    def pintar(self, request, trabajador, form, estado=200):
        vuelta = reverse("cae:documentos", args=["trabajadores", trabajador.pk])
        return render(request, "cae/ficha.html", {
            "form": form, "objeto": trabajador, "titulo": str(trabajador), "url_vuelta": vuelta,
            "migas": [("Documentación CAE", reverse("cae:panel")),
                      (str(trabajador.subcontrata),
                       reverse("cae:documentos", args=["subcontratas", trabajador.subcontrata_id])),
                      (str(trabajador), vuelta), ("Datos", "")],
        }, status=estado)  # fmt: skip

    def get(self, request, pk):
        trabajador = self._trabajador(request, pk)
        crea = puede(request.user, PARTE_CAE, "crear")
        form = TrabajadorForm(instance=trabajador, usuario=request.user, solo_lectura=not crea)
        return self.pintar(request, trabajador, form)

    def post(self, request, pk):
        trabajador = self._trabajador(request, pk)
        form = TrabajadorForm(request.POST, instance=trabajador, usuario=request.user)
        if form.is_valid():
            try:
                servicios.guardar_trabajador(form.instance, request.user)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"Guardado: {trabajador}.")
                return redirect("cae:documentos", clase="trabajadores", pk=trabajador.pk)
        return self.pintar(request, trabajador, form, estado=422)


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
        quien = request.GET.get("quien", "todos")
        personas = servicios.personas_visibles(request.user).exclude(tipo=Personal.ESTRUCTURA)
        trabajadores = servicios.trabajadores_visibles(request.user).filter(activo=True)
        if request.GET.get("obra"):
            obra = get_object_or_404(Obra, pk=request.GET["obra"])
            personas = personas.filter(asignaciones__obra=obra).distinct()
            trabajadores = trabajadores.filter(asignaciones__obra=obra).distinct()
        if quien == "subcontratas":
            personas = personas.none()
        if quien == "propio":
            trabajadores = trabajadores.none()
        contenido = exportar.excel(plantilla, personas, obra, timezone.localdate(),
                                   trabajadores=trabajadores)  # fmt: skip
        nombre = f"cae-{obra.codigo if obra else 'personal'}-{timezone.localdate():%Y%m%d}.xlsx"
        respuesta = HttpResponse(contenido, content_type="application/vnd.openxmlformats-"
                                 "officedocument.spreadsheetml.sheet")  # fmt: skip
        respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
        return respuesta


# ── Importar el Excel de estados de la plataforma ──────────────────────────────

SESION = "cae_importacion"


def _importa(usuario):
    if not servicios.edita(usuario) or solo_asignadas(usuario, PARTE_CAE):
        raise PermissionDenied


def _migas(paso):
    return [("Documentación CAE", reverse("cae:panel")),
            ("Importar estados", reverse("cae:importar")), (paso, "")]  # fmt: skip


def _estado(request):
    estado = request.session.get(SESION)
    if not estado:
        messages.warning(request, "Sube primero el Excel de la plataforma.")
    return estado


def _mapeo(cabeceras):
    return MapeoImportacionCAE.objects.filter(
        cabeceras=importar.clave_cabeceras(cabeceras)).first()  # fmt: skip


class DeshacerImportacion(LoginRequiredMixin, View):
    """Deshace la última importación de estados, con motivo."""

    def post(self, request):
        _importa(request.user)
        ultima = importar.ultima_importacion()
        if ultima is None:
            raise Http404
        try:
            importar.deshacer(ultima, request.user, request.POST.get("motivo", ""))
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        else:
            messages.success(request, f"Importación deshecha: {ultima.creados} documentos "
                                      f"borrados y {ultima.actualizados} devueltos a como "
                                      "estaban.")  # fmt: skip
        return redirect("cae:importar")


class ImportarSubir(LoginRequiredMixin, View):
    def pintar(self, request, form, estado=200):
        ultima = importar.ultima_importacion()
        return render(request, "cae/importar.html", {
            "form": form, "mapeos": MapeoImportacionCAE.objects.all(), "ultima": ultima,
            "tocados": importar.tocados_despues(ultima) if ultima and not ultima.deshecha_en
            else [],
            "migas": [("Documentación CAE", reverse("cae:panel")), ("Importar estados", "")],
        }, status=estado)  # fmt: skip

    def get(self, request):
        _importa(request.user)
        return self.pintar(request, SubirEstadosForm(usuario=request.user))

    def post(self, request):
        _importa(request.user)
        form = SubirEstadosForm(request.POST, request.FILES, usuario=request.user)
        if form.is_valid():
            fichero = form.cleaned_data["fichero"]
            try:
                if fichero.size > importar.MAX_BYTES:
                    raise ValidationError("El fichero pasa de 10 MB.")
                cabeceras, filas = importar.leer(fichero.read(), fichero.name)
            except ValidationError as error:
                form.add_error("fichero", error)
            else:
                request.session[SESION] = {"fichero": fichero.name, "cabeceras": cabeceras,
                                           "filas": filas}  # fmt: skip
                return redirect("cae:importar_columnas")
        return self.pintar(request, form, estado=422)


class ImportarColumnas(LoginRequiredMixin, View):
    def _form(self, request, estado, datos=None, columnas=None, tipos_elegidos=None):
        tipos = TipoDocumentoCAE.objects.filter(activo=True)
        cabeceras, filas = estado["cabeceras"], estado["filas"]
        nombres = importar.nombres_documento(cabeceras, filas, columnas or {})
        inicial = {"nombre": estado.get("nombre", "")}
        for i, c in enumerate(cabeceras):
            inicial[f"c{i}"] = (columnas or {}).get(c, "")
        tipos_elegidos = tipos_elegidos or {}
        propuesta = importar.proponer_tipos(nombres, tipos)
        for i, n in enumerate(nombres):
            inicial[f"t{i}"] = tipos_elegidos.get(n) or propuesta.get(n, "")
        return ColumnasEstadosForm(
            datos, initial=inicial, usuario=request.user, cabeceras=cabeceras,
            opciones=importar.opciones_columna(tipos), nombres=nombres, tipos=tipos)  # fmt: skip

    def pintar(self, request, estado, form, recordado=None, codigo=200):
        return render(request, "cae/importar_columnas.html", {
            "form": form, "estado": estado, "recordado": recordado,
            "columnas": [(campo, [f[i] for f in estado["filas"][:3] if f[i]])
                         for i, campo in enumerate(form.campos_columnas())],
            "total": len(estado["filas"]),
            "migas": _migas("Columnas"),
        }, status=codigo)  # fmt: skip

    def get(self, request):
        _importa(request.user)
        estado = _estado(request)
        if not estado:
            return redirect("cae:importar")
        mapeo = _mapeo(estado["cabeceras"])
        if mapeo is not None:
            columnas = {c: mapeo.columnas.get(importar.normalizar(c), "")
                        for c in estado["cabeceras"]}  # fmt: skip
            estado.setdefault("nombre", mapeo.nombre)
            tipos = mapeo.tipos
        else:
            tipos_activos = TipoDocumentoCAE.objects.filter(activo=True)
            columnas = estado.get("columnas") or importar.proponer_columnas(
                estado["cabeceras"], tipos_activos)  # fmt: skip
            tipos = estado.get("tipos") or {}
        form = self._form(request, estado, columnas=columnas, tipos_elegidos=tipos)
        return self.pintar(request, estado, form, recordado=mapeo)

    def post(self, request):
        _importa(request.user)
        estado = _estado(request)
        if not estado:
            return redirect("cae:importar")
        # Primero se leen las columnas para saber qué nombres de documento hay que corresponder
        provisional = self._form(request, estado, request.POST)
        provisional.is_valid()
        columnas = provisional.columnas() if hasattr(provisional, "cleaned_data") else {}
        form = self._form(request, estado, request.POST, columnas=columnas)
        if not form.is_valid():
            return self.pintar(request, estado, form, codigo=422)
        try:
            importar.comprobar_columnas(form.columnas())
        except ValidationError as error:
            form.add_error(None, error)
            return self.pintar(request, estado, form, codigo=422)
        tipos = form.tipos()
        if form.nombres and request.POST.get("tipos_vistos") != "1":
            messages.info(request, "Di a qué documento nuestro corresponde cada nombre de la "
                                   "plataforma y sigue.")  # fmt: skip
            return self.pintar(request, estado, form)
        estado.update(columnas=form.columnas(), tipos=tipos,
                      nombre=form.cleaned_data.get("nombre", ""))  # fmt: skip
        request.session[SESION] = estado
        return redirect("cae:importar_vista_previa")


class ImportarVistaPrevia(LoginRequiredMixin, View):
    def _plan(self, request):
        _importa(request.user)
        estado = _estado(request)
        if not estado or "columnas" not in estado:
            return estado, None
        return estado, importar.plan(estado["cabeceras"], estado["filas"], estado["columnas"],
                                     estado.get("tipos", {}))  # fmt: skip

    def get(self, request):
        estado, plan = self._plan(request)
        if plan is None:
            return redirect("cae:importar_columnas" if estado else "cae:importar")
        grupos = [(accion, texto, plan.de(accion)) for accion, texto in importar.ACCIONES.items()
                  if plan.de(accion)]  # fmt: skip
        return render(request, "cae/importar_vista_previa.html", {
            "estado": estado, "plan": plan, "grupos": grupos, "cuentas": plan.cuentas,
            "migas": _migas("Vista previa"),
        })  # fmt: skip

    def post(self, request):
        estado, plan = self._plan(request)
        if plan is None:
            return redirect("cae:importar_columnas" if estado else "cae:importar")
        cuentas = importar.aplicar(plan, request.POST.getlist("elegir"), request.user,
                                   fichero=estado.get("fichero", ""))  # fmt: skip
        clave = importar.clave_cabeceras(estado["cabeceras"])
        mapeo = MapeoImportacionCAE.objects.filter(cabeceras=clave).first() or \
            MapeoImportacionCAE(cabeceras=clave)  # fmt: skip
        mapeo.columnas = {importar.normalizar(c): d for c, d in estado["columnas"].items()}
        mapeo.tipos = estado.get("tipos", {})
        mapeo.nombre = estado.get("nombre") or mapeo.nombre or estado["fichero"][:120]
        servicios.guardar(mapeo, request.user)
        del request.session[SESION]
        messages.success(request, f"Importado: {cuentas[importar.CREAR]} documentos nuevos y "
                                  f"{cuentas[importar.ACTUALIZAR]} actualizados. Las columnas "
                                  "quedan recordadas para el próximo Excel.")  # fmt: skip
        return redirect("cae:panel")


class BorrarMapeo(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        _importa(request.user)
        mapeo = get_object_or_404(MapeoImportacionCAE, pk=pk)
        mapeo._history_user = request.user
        mapeo.delete()
        messages.success(request, "Columnas olvidadas.")
        return redirect("cae:importar")
