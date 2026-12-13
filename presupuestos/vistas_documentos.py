"""Pantallas para importar el PDF, el Excel o el BC3 del cliente a un presupuesto
(presupuestos/documentos.py, documentos_excel.py y documentos_bc3.py): subir, elegir las
páginas con miniaturas (PDF) o la hoja y las columnas con vista previa (Excel), ver el
progreso de la lectura, revisar y corregir, importar y deshacer. Las miniaturas, el PDF de las
páginas importadas y el Excel o el BC3 se sirven desde aquí, con los permisos del
presupuesto."""

import re

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.envio import filas_de_peticion
from core.numeros import guardado_para_editar
from core.permisos import (
    ConPermiso,
    edita_presupuestos,
    puede_editar,
    puede_ver,
    ve_importes_en,
)
from core.textos import contar
from importadores import excel_cliente, pdf_cliente, pdf_fichero

from . import documentos, documentos_bc3, documentos_excel, versiones
from .formularios import SubirDocumentoForm
from .models import DocumentoCliente, MapeoImportacion, Presupuesto

MODULO = "presupuestos"
MIGAS = [("Presupuestos", "/presupuestos/")]
MINIATURAS = 12  # por tanda
TRAMOS_LIBRES = 2  # filas vacías para añadir tramos que no se han detectado
CAMPOS_FILA = ("incluir", "tipo", "codigo", "unidad", "resumen", "texto", "medicion", "precio",
               "existente")  # fmt: skip


VISTAS = {DocumentoCliente.LEYENDO: "leyendo", DocumentoCliente.ELEGIR: "elegir",
          DocumentoCliente.REVISAR: "revisar", DocumentoCliente.COMPARAR: "comparar",
          DocumentoCliente.ERROR: "error"}  # fmt: skip


def _migas(presupuesto, documento):
    ficha = reverse("presupuestos:presupuesto", args=[presupuesto.pk])
    return [*MIGAS, (str(presupuesto), ficha), (f"{documento.tipo_texto}: {documento.nombre}", "")]


def _ve_importes(request):
    return ve_importes_en(request, MODULO)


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
        version = presupuesto.version_actual
        form = SubirDocumentoForm(request.POST, request.FILES,
                                  actualiza=versiones.hay_importadas(version))  # fmt: skip
        if not form.is_valid():
            for errores in form.errors.values():
                messages.warning(request, " ".join(errores))
            return redirect("presupuestos:presupuesto", pk=pk)
        formato = form.cleaned_data["formato"]
        excel = formato == "excel"
        subir = {"excel": documentos_excel.subir, "bc3": documentos_bc3.subir}.get(
            formato, documentos.subir)  # fmt: skip
        try:
            modo = form.cleaned_data.get("modo") or DocumentoCliente.ANADIR
            documento = subir(version, form.cleaned_data["fichero"], request.user, modo=modo)
        except ValidationError as error:
            self.aviso(request, error)
            return redirect("presupuestos:presupuesto", pk=pk)
        if excel and documento.mapeo.get("origen") == "cliente":
            messages.success(request, f"Mapeo de {presupuesto.cliente} aplicado: revisa las "
                                      "partidas.")  # fmt: skip
        return redirect("presupuestos:documento", pk=pk, doc=documento.pk)


# ── La página del documento: un paso u otro según su estado ────────────────────


class Documento(Base):
    def get(self, request, pk, doc):
        documento = self.documento(pk, doc)
        return self.pintar(request, documento)

    def pintar(self, request, documento, *, errores=None, crudos=None, elementos=None,
               errores_columnas=None):  # fmt: skip
        contexto = {
            "presupuesto": self.presupuesto,
            "version": documento.version,
            "documento": documento,
            "interrumpido": documentos.interrumpido(documento),
            "ve_importes": _ve_importes(request),
            "vista": VISTAS.get(documento.estado, "fin"),
            "migas": _migas(self.presupuesto, documento),
        }
        if documento.estado == DocumentoCliente.ELEGIR and documento.es_excel:
            try:
                contexto.update(_contexto_columnas(request, documento, documento.mapeo,
                                                   errores_columnas))  # fmt: skip
            except ValidationError as error:
                contexto["vista"] = "error"
                contexto["error_excel"] = " ".join(error.messages)
        elif documento.estado == DocumentoCliente.ELEGIR:
            contexto.update(_contexto_elegir(documento))
        elif documento.estado == DocumentoCliente.REVISAR:
            contexto.update(_contexto_revisar(request, documento, elementos, errores or {},
                                              crudos or {}))  # fmt: skip
        elif documento.estado == DocumentoCliente.COMPARAR:
            contexto.update(_contexto_comparar(documento))
        elif documento.estado in (DocumentoCliente.IMPORTADO, DocumentoCliente.DESHECHO):
            contexto["se_puede_deshacer"] = documentos.se_puede_deshacer(documento)
            if documento.actualiza and documento.estado == DocumentoCliente.IMPORTADO:
                contexto["no_se_deshace"] = versiones.motivo_para_no_deshacer(documento)
            if documento.importacion:
                contexto["plazo"] = documentos.importaciones.plazo(documento.importacion)
        estado = 422 if errores_columnas else 200
        return render(request, "presupuestos/documento.html", contexto, status=estado)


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
        "ve_importes": _ve_importes(request),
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


# ── Excel: hoja y columnas ─────────────────────────────────────────────────────


def _contexto_columnas(request, documento, mapeo, errores=None):
    ve_importes = _ve_importes(request)
    previa = documentos_excel.vista_previa(documento, mapeo, ve_importes=ve_importes)
    columnas = mapeo.get("columnas") or {}

    def campos(lista):
        return [{"campo": c, "etiqueta": excel_cliente.ETIQUETAS[c], "columna": columnas.get(c)}
                for c in lista if ve_importes or c not in excel_cliente.IMPORTES]  # fmt: skip

    return {
        "mapeo": mapeo,
        "previa": previa,
        "hojas": documento.hojas,
        "campos_partida": campos(excel_cliente.DE_PARTIDA),
        "campos_detalle": campos(excel_cliente.DE_DETALLE),
        "errores_columnas": errores or [],
    }


def _mapeo_de_peticion(post, documento, ve_importes):
    """Hoja, fila de cabecera y columnas del formulario. Sin «ver importes», las columnas del
    precio y del importe se quedan como estaban (no se ven ni se cambian)."""
    anterior = documento.mapeo or {}
    hoja = post.get("hoja") or anterior.get("hoja", "")
    try:
        fila = int(post.get("fila", ""))
    except ValueError:
        fila = None
    columnas = {}
    for campo, _ in excel_cliente.CAMPOS:
        if campo in excel_cliente.IMPORTES and not ve_importes:
            if hoja == anterior.get("hoja") and campo in anterior.get("columnas", {}):
                columnas[campo] = anterior["columnas"][campo]
            continue
        valor = post.get(f"col_{campo}", "")
        if valor.isdigit() and int(valor) < excel_cliente.MAX_COLUMNAS:
            columnas[campo] = int(valor)
    mapeo = {"hoja": hoja, "fila": fila, "columnas": columnas}
    if anterior.get("aviso"):
        mapeo["aviso"] = anterior["aviso"]
    return mapeo


class Columnas(Base):
    """El paso de la hoja y las columnas del Excel. «hoja» y «fila» vuelven a proponer las
    columnas; «previa» pinta la vista previa (con HTMX, solo ese trozo); «leer» lee las
    partidas, guarda el mapeo en el cliente y pasa a la revisión."""

    http_method_names = ["post"]

    def post(self, request, pk, doc):
        documento = self.documento(pk, doc)
        if documento.estado != DocumentoCliente.ELEGIR or not documento.es_excel:
            return self.ir(documento)
        ve_importes = _ve_importes(request)
        accion = request.POST.get("accion", "previa")
        mapeo = _mapeo_de_peticion(request.POST, documento, ve_importes)
        nombres = [h["nombre"] for h in documento.hojas]
        if mapeo["hoja"] not in nombres:
            mapeo["hoja"] = documento.mapeo.get("hoja") or nombres[0]
        try:
            if accion == "hoja":
                mapeo = {**documentos_excel.propuesta(documento, mapeo["hoja"]),
                         **({"aviso": mapeo["aviso"]} if "aviso" in mapeo else {})}  # fmt: skip
            elif accion == "fila" and mapeo["fila"]:
                mapeo = {**mapeo, **documentos_excel.propuesta(documento, mapeo["hoja"],
                                                               mapeo["fila"])}  # fmt: skip
            elif accion == "leer":
                return self.leer(request, documento, mapeo)
        except ValidationError as error:
            return self.pintar(request, documento, mapeo, error.messages)
        DocumentoCliente.objects.filter(pk=documento.pk).update(mapeo=mapeo)
        documento.mapeo = mapeo
        if request.headers.get("HX-Request") and accion == "previa":
            return render(request, "presupuestos/_documento_columnas_previa.html", {
                "presupuesto": self.presupuesto, "documento": documento,
                "ve_importes": ve_importes,
                **_contexto_columnas(request, documento, mapeo),
            })  # fmt: skip
        return self.pintar(request, documento, mapeo)

    def leer(self, request, documento, mapeo):
        try:
            guardado = documentos_excel.confirmar_columnas(documento, mapeo, request.user)
        except ValidationError as error:
            DocumentoCliente.objects.filter(pk=documento.pk).update(mapeo=mapeo)
            return self.pintar(request, documento, mapeo, error.messages)
        messages.success(request, f"Columnas guardadas para {guardado.tercero}: la próxima vez "
                                  "que envíe un Excel se aplican solas.")  # fmt: skip
        return self.ir(documento)

    def pintar(self, request, documento, mapeo, errores=None):
        vista = Documento()
        vista.presupuesto = self.presupuesto
        documento.mapeo = mapeo
        return vista.pintar(request, documento, errores_columnas=errores)


class BorrarMapeo(ConPermiso, View):
    """Borra el mapeo de columnas guardado de un cliente (desde su ficha)."""

    modulo = MODULO
    http_method_names = ["post"]

    def post(self, request, mapeo):
        if not edita_presupuestos(request.user):
            raise PermissionDenied
        guardado = get_object_or_404(MapeoImportacion.objects.select_related("tercero"),
                                     pk=mapeo)  # fmt: skip
        tercero = guardado.tercero
        documentos_excel.borrar_mapeo(guardado, request.user)
        messages.success(request, f"Mapeo de columnas de {tercero} borrado: el próximo Excel "
                                  "se propondrá por los nombres de la cabecera.")  # fmt: skip
        return redirect("terceros:tercero", pk=tercero.pk)


def mapeo_de(tercero, usuario):
    """Para la ficha del tercero: su mapeo de columnas guardado y quién lo puede borrar (None si
    no ve presupuestos o no tiene)."""
    if not puede_ver(usuario, MODULO):
        return None
    guardado = MapeoImportacion.objects.filter(tercero=tercero).first()
    if guardado is None:
        return None
    orden = [c for c, _ in excel_cliente.CAMPOS]
    guardadas = sorted(guardado.columnas.items(),
                       key=lambda x: orden.index(x[0]) if x[0] in orden else 99)  # fmt: skip
    columnas = [(excel_cliente.ETIQUETAS.get(c, c), excel_cliente.cabecera_para_ver(d),
                 d.get("letra", "")) for c, d in guardadas]  # fmt: skip
    return {"mapeo": guardado, "columnas": columnas, "borra": edita_presupuestos(usuario)}


# ── Paso 3: revisar ────────────────────────────────────────────────────────────


def importa_bancos(usuario) -> bool:
    """¿Puede guardar el BC3 como banco externo? (lo mismo que importar un BC3 al banco)."""
    return puede_editar(usuario, "banco")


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
        "cuadre_total": revision.cuadre_total(lectura.get("total_resumen", "")),
        "avisos_generales": lectura.get("avisos", []),
        "con_precios": lectura.get("con_precios"),
        "hay_errores": bool(errores),
        "ofrece_banco": documento.es_bc3 and importa_bancos(request.user),
        "descompuestos": lectura.get("descompuestos", 0),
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
            documento, cambios, ve_importes=_ve_importes(request))  # fmt: skip
        vista = Documento()
        vista.presupuesto = self.presupuesto
        if errores:
            messages.warning(request, "Hay cifras que no se entienden: corrígelas (en rojo).")
            respuesta = vista.pintar(request, documento, errores=errores, crudos=crudos,
                                     elementos=elementos)  # fmt: skip
            respuesta.status_code = 422
            return respuesta
        if request.POST.get("accion") == "comparar":
            try:
                versiones.preparar(documento, request.user)
            except ValidationError as error:
                self.aviso(request, error)
            return self.ir(documento)
        if request.POST.get("accion") != "importar":
            messages.success(request, "Cambios guardados. Todavía no se ha importado nada.")
            sufijo = "?avisos=1" if request.POST.get("solo_avisos") == "1" else ""
            return redirect(reverse("presupuestos:documento", args=[pk, doc]) + sufijo)
        banco = request.POST.get("banco_externo") == "on" and importa_bancos(request.user)
        try:
            importacion = documentos.importar(documento, request.user, banco_externo=banco)
        except ValidationError as error:
            self.aviso(request, error)
            return self.ir(documento)
        dias = documentos.importaciones.DIAS_PARA_DESHACER
        messages.success(request, f"Importado: {importacion.resumen}. Se puede deshacer durante "
                                  f"{dias} días.")  # fmt: skip
        if importacion.banco is not None:
            texto = (
                f"Sus partidas se han guardado en el banco externo "
                f"«{importacion.banco.banco.nombre}» (no se deshace con la importación)."
            )
            messages.success(request, texto)
        return redirect("presupuestos:presupuesto", pk=pk)


# ── Actualizar mediciones: comparar con la versión ─────────────────────────────


def _contexto_comparar(documento):
    filas = [_fila_comparar(f) for f in documento.comparacion.get("filas", [])]
    recuento = versiones.recuento(filas)
    version = documento.version
    grupos = {}  # por capítulo, en el orden en que aparecen
    for f in filas:
        grupos.setdefault(f["donde"], []).append(f)
    return {
        "filas_comparacion": filas,
        "grupos_comparacion": list(grupos.items()),
        "tipos_comparacion": [(t, texto, recuento.por_tipo.get(t, 0)) for t, texto
                              in versiones.TIPOS],
        "recuento": recuento,
        "numero_nueva": f"{version.presupuesto.numero} R{version.numero + 1}",
    }  # fmt: skip


def _marcas_de_peticion(post):
    """{clave: {"aplicar": "on" | ""}} del campo JSON del script de envío por filas o, sin él,
    casilla a casilla de las filas mostradas."""
    cambios = filas_de_peticion(post, "filas")
    if cambios is not None:
        return cambios
    mostradas = [x for x in post.get("mostradas", "").split(",") if x]
    return {c: {"aplicar": "on" if f"{c}_aplicar" in post else ""} for c in mostradas}


def _fila_comparar(fila):
    """Lo que se enseña de una fila de la comparación: el código, el resumen y la unidad de
    ahora (o de antes, si el cliente la ha eliminada) y, si han cambiado, los de antes."""
    antes, ahora = fila["antes"] or {}, fila["ahora"] or {}
    vista = ahora or antes
    texto = versiones.TEXTO in fila["tipos"] and antes and ahora
    return {
        **fila,
        "etiquetas": [(t, versiones.NOMBRES[t]) for t in fila["tipos"]],
        "codigo": vista.get("codigo", ""), "resumen": vista.get("resumen", ""),
        "unidad": vista.get("unidad", ""),
        "resumen_antes": antes.get("resumen", "") if texto and antes.get("resumen")
        != ahora.get("resumen") else "",
        "unidad_antes": antes.get("unidad", "") if antes and ahora
        and antes.get("unidad") != ahora.get("unidad") else "",
        "medicion_antes": antes.get("medicion", ""), "medicion_ahora": ahora.get("medicion", ""),
        "es_capitulo": fila.get("es_capitulo", False),
    }  # fmt: skip


class Comparar(Base):
    """La comparación con la versión: desmarcar cambios y crear la versión nueva, o volver a
    la revisión."""

    http_method_names = ["post"]

    def post(self, request, pk, doc):
        documento = self.documento(pk, doc)
        if documento.estado != DocumentoCliente.COMPARAR:
            return self.ir(documento)
        if request.POST.get("accion") == "volver":
            versiones.volver_a_revisar(documento, request.user)
            messages.info(request, "De vuelta en la revisión: no se ha creado ninguna versión.")
            return self.ir(documento)
        try:
            versiones.marcar(documento, _marcas_de_peticion(request.POST))
            importacion = versiones.aplicar(documento, request.user)
        except ValidationError as error:
            self.aviso(request, error)
            return self.ir(documento)
        dias = documentos.importaciones.DIAS_PARA_DESHACER
        messages.success(request, f"{importacion.resumen}. La versión anterior queda cerrada; "
                                  f"se puede deshacer durante {dias} días.")  # fmt: skip
        return redirect("presupuestos:presupuesto", pk=pk)


# ── Acciones ───────────────────────────────────────────────────────────────────


class Accion(Base):
    http_method_names = ["post"]
    ACCIONES = {
        "volver": (documentos.volver_a_elegir, "Elige otra vez las páginas o las columnas."),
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


class Original(Base):
    """El Excel o el BC3 del cliente importado: lo puede descargar quien ve el presupuesto."""

    solo_ver = True

    def get(self, request, pk, doc):
        documento = self.documento(pk, doc)
        if not documento.guarda_original or documento.en_curso or not documento.original:
            raise Http404
        return FileResponse(documento.original.open("rb"), as_attachment=True,
                            filename=documento.nombre)  # fmt: skip


def documentos_del_presupuesto(presupuesto) -> list:
    """Los documentos del cliente de todas las versiones (sin los cancelados), de una vez."""
    return list(DocumentoCliente.objects.filter(version__presupuesto=presupuesto)
                .exclude(estado=DocumentoCliente.CANCELADO)
                .select_related("importacion", "version"))  # fmt: skip


def documentos_de_cada_version(versiones, documentos) -> dict:
    """{pk de la versión: [{"documento", "enlace"}]}: el documento del cliente que la originó
    o, si no la originó ninguno (la primera), los importados en ella."""
    por_pk = {d.pk: d for d in documentos}
    salida = {}
    for v in versiones:
        origen = por_pk.get(v.documento_origen_id)
        lista = [origen] if origen else [d for d in documentos if d.version_id == v.pk
                                          and d.estado == DocumentoCliente.IMPORTADO]  # fmt: skip
        salida[v.pk] = [{"documento": d, "enlace": enlace_documento(d)} for d in lista]
    return salida


def documentos_de(version, usuario, *, con_lineas_del_cliente=None, documentos=None):
    """Para la ficha del presupuesto: los documentos de la versión y el formulario de subida
    (con la elección de actualizar si la versión tiene líneas del cliente). Quien ya tiene las
    líneas o los documentos a mano los pasa y se ahorra las consultas."""
    if documentos is None:
        documentos = documentos_del_presupuesto(version.presupuesto)
    lista = [d for d in documentos if d.version_id == version.pk]
    form = None
    if edita_presupuestos(usuario) and version.editable:
        actualiza = con_lineas_del_cliente
        if actualiza is None:
            actualiza = versiones.hay_importadas(version)
        form = SubirDocumentoForm(actualiza=actualiza)
    return {
        "documentos": lista,
        "form_documento": form,
        "texto_documentos": contar(len(lista), "documento", "documentos"),
    }


def enlace_documento(documento):
    """URL para descargar el documento del cliente (el PDF de las páginas o el fichero), o
    None si ya no está."""
    if documento is None:
        return None
    args = [documento.version.presupuesto_id, documento.pk]
    if documento.rango:
        return reverse("presupuestos:documento_pdf", args=args)
    if documento.guarda_original and documento.original and not documento.en_curso:
        return reverse("presupuestos:documento_original", args=args)
    return None
