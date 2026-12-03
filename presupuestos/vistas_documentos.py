"""Pantallas para importar el PDF del cliente a un presupuesto (presupuestos/documentos.py):
subir, elegir las páginas con miniaturas, ver el progreso de la lectura, revisar y corregir,
importar y deshacer. Las miniaturas y el PDF de las páginas importadas se sirven desde aquí,
con los permisos del presupuesto."""

import re

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.envio import filas_de_peticion
from core.numeros import guardado_para_editar
from core.permisos import ConPermiso, edita_presupuestos, puede
from core.textos import contar
from importadores import pdf_cliente, pdf_fichero

from . import documentos
from .formularios import SubirPdfForm
from .models import DocumentoCliente, Presupuesto

MODULO = "presupuestos"
MIGAS = [("Presupuestos", "/presupuestos/")]
MINIATURAS = 12  # por tanda
TRAMOS_LIBRES = 2  # filas vacías para añadir tramos que no se han detectado
CAMPOS_FILA = ("incluir", "tipo", "codigo", "unidad", "resumen", "texto", "medicion", "precio",
               "existente")  # fmt: skip


VISTAS = {DocumentoCliente.LEYENDO: "leyendo", DocumentoCliente.ELEGIR: "elegir",
          DocumentoCliente.REVISAR: "revisar", DocumentoCliente.ERROR: "error"}  # fmt: skip


def _migas(presupuesto, documento):
    ficha = reverse("presupuestos:presupuesto", args=[presupuesto.pk])
    return [*MIGAS, (str(presupuesto), ficha), (f"PDF del cliente: {documento.nombre}", "")]


def _ve_importes(usuario):
    return puede(usuario, MODULO, "ver_importes")


class Base(ConPermiso, View):
    """Un documento del presupuesto. Todo exige poder editar presupuestos, salvo descargar el
    PDF de las páginas importadas."""

    modulo = MODULO
    solo_ver = False

    def dispatch(self, request, *args, **kwargs):
        if (request.user.is_authenticated and not self.solo_ver
                and not edita_presupuestos(request.user)):  # fmt: skip
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def documento(self, pk, doc):
        documento = get_object_or_404(
            DocumentoCliente.objects.select_related("version__presupuesto"),
            pk=doc, version__presupuesto_id=pk,
        )  # fmt: skip
        self.presupuesto = documento.version.presupuesto
        return documento

    def ir(self, documento):
        return redirect("presupuestos:documento", pk=self.presupuesto.pk, doc=documento.pk)

    def aviso(self, request, error):
        messages.warning(request, " ".join(getattr(error, "messages", [str(error)])))


class SubirDocumento(Base):
    http_method_names = ["post"]

    def post(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        form = SubirPdfForm(request.POST, request.FILES)
        if not form.is_valid():
            for errores in form.errors.values():
                messages.warning(request, " ".join(errores))
            return redirect("presupuestos:presupuesto", pk=pk)
        try:
            documento = documentos.subir(presupuesto.version_actual, form.cleaned_data["fichero"],
                                         request.user)  # fmt: skip
        except ValidationError as error:
            self.aviso(request, error)
            return redirect("presupuestos:presupuesto", pk=pk)
        return redirect("presupuestos:documento", pk=pk, doc=documento.pk)


# ── La página del documento: un paso u otro según su estado ────────────────────


class Documento(Base):
    def get(self, request, pk, doc):
        documento = self.documento(pk, doc)
        return self.pintar(request, documento)

    def pintar(self, request, documento, *, errores=None, crudos=None, elementos=None):
        contexto = {
            "presupuesto": self.presupuesto,
            "version": documento.version,
            "documento": documento,
            "interrumpido": documentos.interrumpido(documento),
            "ve_importes": _ve_importes(request.user),
            "vista": VISTAS.get(documento.estado, "fin"),
            "migas": _migas(self.presupuesto, documento),
        }
        if documento.estado == DocumentoCliente.ELEGIR:
            contexto.update(_contexto_elegir(documento))
        elif documento.estado == DocumentoCliente.REVISAR:
            contexto.update(_contexto_revisar(request, documento, elementos, errores or {},
                                              crudos or {}))  # fmt: skip
        elif documento.estado in (DocumentoCliente.IMPORTADO, DocumentoCliente.DESHECHO):
            contexto["se_puede_deshacer"] = documentos.se_puede_deshacer(documento)
            if documento.importacion:
                contexto["plazo"] = documentos.importaciones.plazo(documento.importacion)
        return render(request, "presupuestos/documento.html", contexto)


class Progreso(Base):
    """Fragmento con la barra de progreso; cuando termina de leer, la página se recarga."""

    def get(self, request, pk, doc):
        documento = self.documento(pk, doc)
        if documento.estado != DocumentoCliente.LEYENDO or documento.progreso >= 100:
            respuesta = HttpResponse(status=204)
            respuesta["HX-Refresh"] = "true"
            return respuesta
        return render(request, "presupuestos/_documento_progreso.html", {
            "presupuesto": self.presupuesto, "documento": documento,
            "interrumpido": documentos.interrumpido(documento),
        })  # fmt: skip


# ── Paso 1: páginas ────────────────────────────────────────────────────────────


def _contexto_elegir(documento, tramos=None):
    tramos = list(tramos if tramos is not None else documento.tramos)
    tramos += [{"titulo": "", "clase": pdf_cliente.PRESUPUESTO, "paginas": "", "incluir": False}
               for _ in range(TRAMOS_LIBRES)]  # fmt: skip
    desde = documento.secciones[0]["desde"] if documento.secciones else 1
    return {
        "tramos": tramos,
        "clases": pdf_cliente.CLASES,
        "escaneado": documentos.escaneado(documento),
        "desde": desde,
    }


def _tramos_de_peticion(post, documento):
    try:
        total = min(int(post.get("num_tramos", 0)), len(documento.tramos) + TRAMOS_LIBRES)
    except ValueError:
        total = 0
    clases = dict(pdf_cliente.CLASES)
    tramos = []
    for i in range(total):
        clase = post.get(f"clase_{i}", "")
        paginas = post.get(f"paginas_{i}", "").strip()[:200]
        if clase not in clases:
            continue
        titulo = documento.tramos[i]["titulo"] if i < len(documento.tramos) else ""
        if not titulo and not paginas:
            continue  # fila libre sin usar
        tramos.append({"titulo": titulo, "clase": clase, "paginas": paginas,
                       "incluir": f"incluir_{i}" in post})  # fmt: skip
    return tramos


class ElegirTramos(Base):
    http_method_names = ["post"]

    def post(self, request, pk, doc):
        documento = self.documento(pk, doc)
        if documento.estado not in (DocumentoCliente.ELEGIR, DocumentoCliente.ERROR):
            return self.ir(documento)
        tramos = _tramos_de_peticion(request.POST, documento)
        try:
            documentos.elegir_tramos(documento, tramos, request.user)
        except ValidationError as error:
            return _con_errores(request, documento, tramos, error, self.presupuesto)
        return self.ir(documento)


def _con_errores(request, documento, tramos, error, presupuesto):
    """El paso de las páginas otra vez, con lo elegido y los motivos (sin guardar nada)."""
    contexto = {
        "presupuesto": presupuesto,
        "version": documento.version,
        "documento": documento,
        "errores_tramos": error.messages,
        "vista": "elegir",
        "ve_importes": _ve_importes(request.user),
        "migas": _migas(presupuesto, documento),
        **_contexto_elegir(documento, tramos),
    }
    return render(request, "presupuestos/documento.html", contexto, status=422)


class Miniaturas(Base):
    """Una tanda de miniaturas desde la página `desde`."""

    def get(self, request, pk, doc):
        documento = self.documento(pk, doc)
        if not documento.original or not documento.paginas:
            raise Http404
        try:
            desde = int(request.GET.get("desde", 1))
        except ValueError:
            desde = 1
        desde = max(1, min(desde, documento.paginas))
        hasta = min(documento.paginas, desde + MINIATURAS - 1)
        en_seccion = {}
        for s in documento.secciones:
            for n in range(s["desde"], s["hasta"] + 1):
                en_seccion[n] = s["titulo"]
        sin_texto = set(documento.sin_texto)
        paginas = [{"numero": n, "primera": documento.primeras_lineas[n - 1]
                    if n <= len(documento.primeras_lineas) else "",
                    "seccion": en_seccion.get(n, ""), "sin_texto": n in sin_texto}
                   for n in range(desde, hasta + 1)]  # fmt: skip
        return render(request, "presupuestos/_documento_miniaturas.html", {
            "presupuesto": self.presupuesto, "documento": documento, "paginas": paginas,
            "anterior": max(1, desde - MINIATURAS) if desde > 1 else None,
            "siguiente": hasta + 1 if hasta < documento.paginas else None,
        })  # fmt: skip


class Pagina(Base):
    """PNG de una página (miniatura o, con ?grande=1, para leerla)."""

    def get(self, request, pk, doc, numero):
        documento = self.documento(pk, doc)
        if not documento.original:
            raise Http404
        ancho = 900 if request.GET.get("grande") else 160
        try:
            png = pdf_fichero.miniatura(documento.original.path, numero, ancho)
        except (IndexError, pdf_fichero.PdfIlegible) as error:
            raise Http404 from error
        respuesta = HttpResponse(png, content_type="image/png")
        respuesta["Cache-Control"] = "private, max-age=3600"
        return respuesta


# ── Paso 3: revisar ────────────────────────────────────────────────────────────


def _contexto_revisar(request, documento, elementos, errores, crudos):
    elementos = documento.lectura["elementos"] if elementos is None else elementos
    revision = documentos.revision(documento, elementos)
    solo_avisos = request.GET.get("avisos") == "1" or request.POST.get("solo_avisos") == "1"
    filas = []
    for i, e in enumerate(elementos):
        avisos = revision.avisos.get(i, [])
        if solo_avisos and not avisos and i not in errores:
            continue
        crudo = crudos.get(i, {})
        filas.append({
            "indice": i,
            "e": e,
            "nivel": pdf_cliente.nivel(e) if e["tipo"] == "capitulo" else 0,
            "avisos": avisos,
            "errores": errores.get(i, []),
            "mal": set(crudo),
            "medicion": crudo.get("medicion", guardado_para_editar(e.get("medicion"))),
            "precio": crudo.get("precio", guardado_para_editar(e.get("precio"))),
            "existe": i in revision.existentes,
        })  # fmt: skip
    incluidas = [e for e in elementos if e.get("incluir")]
    lectura = documento.lectura
    return {
        "filas": filas,
        "solo_avisos": solo_avisos,
        "revision": revision,
        "num_capitulos": sum(e["tipo"] == "capitulo" for e in incluidas),
        "num_partidas": sum(e["tipo"] == "partida" for e in incluidas),
        "num_saltadas": len([i for i in revision.existentes
                             if elementos[i].get("incluir")
                             and elementos[i].get("existente", "saltar") == "saltar"]),
        "total_resumen": lectura.get("total_resumen", ""),
        "avisos_generales": lectura.get("avisos", []),
        "con_precios": lectura.get("con_precios"),
        "hay_errores": bool(errores),
    }  # fmt: skip


def _cambios_de_peticion(post):
    """{"e<índice>": {campo: texto}}: del campo JSON del script de envío por filas o, sin él,
    campo a campo (`e<índice>_<campo>` de las filas mostradas)."""
    cambios = filas_de_peticion(post, "filas", max_valor=documentos.CAMPOS_TEXTO["texto"])
    if cambios is not None:
        return cambios
    mostradas = [x for x in post.get("mostradas", "").split(",") if x.isdigit()]
    cambios = {}
    for i in mostradas:
        campos = {c: post[f"e{i}_{c}"] for c in CAMPOS_FILA if f"e{i}_{c}" in post}
        campos["incluir"] = "on" if f"e{i}_incluir" in post else ""
        cambios[f"e{i}"] = campos
    return cambios


class Revisar(Base):
    http_method_names = ["post"]

    def post(self, request, pk, doc):
        documento = self.documento(pk, doc)
        if documento.estado != DocumentoCliente.REVISAR:
            return self.ir(documento)
        try:
            cambios = _cambios_de_peticion(request.POST)
        except ValidationError as error:
            self.aviso(request, error)
            return self.ir(documento)
        elementos, errores, crudos = documentos.aplicar_cambios(
            documento, cambios, ve_importes=_ve_importes(request.user))  # fmt: skip
        vista = Documento()
        vista.presupuesto = self.presupuesto
        if errores:
            messages.warning(request, "Hay cifras que no se entienden: corrígelas (en rojo).")
            respuesta = vista.pintar(request, documento, errores=errores, crudos=crudos,
                                     elementos=elementos)  # fmt: skip
            respuesta.status_code = 422
            return respuesta
        if request.POST.get("accion") != "importar":
            messages.success(request, "Cambios guardados. Todavía no se ha importado nada.")
            sufijo = "?avisos=1" if request.POST.get("solo_avisos") == "1" else ""
            return redirect(reverse("presupuestos:documento", args=[pk, doc]) + sufijo)
        try:
            importacion = documentos.importar(documento, request.user)
        except ValidationError as error:
            self.aviso(request, error)
            return self.ir(documento)
        dias = documentos.importaciones.DIAS_PARA_DESHACER
        messages.success(request, f"Importado: {importacion.resumen}. Se puede deshacer durante "
                                  f"{dias} días.")  # fmt: skip
        return redirect("presupuestos:presupuesto", pk=pk)


# ── Acciones ───────────────────────────────────────────────────────────────────


class Accion(Base):
    http_method_names = ["post"]
    ACCIONES = {
        "volver": (documentos.volver_a_elegir, "Elige otra vez las páginas."),
        "releer": (documentos.volver_a_leer, "Leyendo otra vez."),
        "cancelar": (documentos.cancelar, "Importación cancelada: no se ha guardado nada."),
    }

    def post(self, request, pk, doc, accion):
        documento = self.documento(pk, doc)
        if accion == "deshacer":
            return self.deshacer(request, documento)
        if accion not in self.ACCIONES:
            raise Http404
        funcion, texto = self.ACCIONES[accion]
        try:
            funcion(documento, request.user)
        except ValidationError as error:
            self.aviso(request, error)
            return self.ir(documento)
        messages.info(request, texto)
        if accion == "cancelar":
            return redirect("presupuestos:presupuesto", pk=pk)
        return self.ir(documento)

    def deshacer(self, request, documento):
        if request.POST.get("confirmo") != "1":
            messages.warning(request, "Marca la casilla para confirmar que quieres deshacerla.")
            return self.ir(documento)
        try:
            resultado = documentos.deshacer(documento, request.user)
        except ValidationError as error:
            self.aviso(request, error)
            return self.ir(documento)
        messages.success(request, f"Importación deshecha: {resultado.texto()}.")
        return redirect("presupuestos:presupuesto", pk=self.presupuesto.pk)


class PdfImportado(Base):
    """El PDF con las páginas importadas: lo puede ver quien ve el presupuesto."""

    solo_ver = True

    def get(self, request, pk, doc):
        documento = self.documento(pk, doc)
        if not documento.rango:
            raise Http404
        nombre = re.sub(r"\.pdf$", "", documento.nombre, flags=re.IGNORECASE)
        titulo = f"{nombre} (páginas {documento.paginas_rango}).pdf"
        return FileResponse(documento.rango.open("rb"), content_type="application/pdf",
                            filename=titulo)  # fmt: skip


def documentos_de(version, usuario):
    """Para la ficha del presupuesto: los documentos de la versión y el formulario de subida."""
    lista = list(version.documentos.exclude(estado=DocumentoCliente.CANCELADO)
                 .select_related("importacion"))  # fmt: skip
    return {
        "documentos": lista,
        "form_pdf": SubirPdfForm() if edita_presupuestos(usuario) and version.editable else None,
        "texto_documentos": contar(len(lista), "documento", "documentos"),
    }
