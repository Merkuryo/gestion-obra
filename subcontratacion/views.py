"""Pantallas de subcontratación: alta del contrato desde la ficha de la obra, ficha del
contrato (condiciones, líneas asignadas y su resultado) y valoradas de subcontrata. La lógica
está en servicios.py y valoradas.py."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.numeros import numero_o_none
from core.permisos import ConPermiso, puede, puede_ver_margenes
from evaluaciones.servicios import puede_evaluar
from obras import produccion
from obras.models import Obra

from . import servicios, valoradas
from .formularios import ContratoForm, DatosLibroForm, NuevoContratoForm
from .models import PARTE_CONTRATOS, PARTE_VALORADAS_SUB, ContratoSubcontrata, ValoradaSubcontrata


def _migas_obra(obra):
    return [
        ("Obras", "/obras/"),
        (str(obra), reverse("obras:obra", args=[obra.pk]) + "?pestana=subcontratas"),
    ]


def _contrato(request, pk):
    consulta = ContratoSubcontrata.objects.select_related("obra__cliente", "seccion",
                                                          "subcontrata")  # fmt: skip
    contrato = get_object_or_404(consulta, pk=pk)
    if not puede(request.user, PARTE_CONTRATOS, "ver", contrato.obra):
        raise Http404
    return contrato


class NuevoContrato(ConPermiso, View):
    modulo = PARTE_CONTRATOS
    http_method_names = ["post"]
    metodos_escritura = ()  # el permiso por obra lo mira el servicio

    def post(self, request, pk):
        from empresa.models import Seccion

        obra = get_object_or_404(Obra, pk=pk)
        form = NuevoContratoForm(request.POST, secciones=produccion.secciones_de(obra))
        vuelta = reverse("obras:obra", args=[pk]) + "?pestana=subcontratas"
        if not form.is_valid():
            messages.warning(request, "Elige la sección y la subcontrata.")
            return redirect(vuelta)
        clave = form.cleaned_data["seccion"]
        seccion = Seccion.objects.get(pk=clave) if clave else None
        try:
            contrato = servicios.crear_contrato(obra, seccion, form.cleaned_data["subcontrata"],
                                                request.user)  # fmt: skip
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            return redirect(vuelta)
        messages.success(request, f"{contrato} en borrador: asigna las líneas y sus precios.")
        return redirect("subcontratacion:contrato", pk=contrato.pk)


class FichaContrato(ConPermiso, View):
    modulo = PARTE_CONTRATOS
    metodos_escritura = ()

    def _pintar(self, request, contrato, form=None, errores=None, valores=None, libro=None):
        obra, usuario = contrato.obra, request.user
        edita = contrato.editable and servicios.edita(usuario, obra)
        edita_libro = (contrato.estado != ContratoSubcontrata.ANULADO
                       and servicios.edita(usuario, obra))  # fmt: skip
        if form is None:
            form = ContratoForm(instance=contrato, usuario=usuario, solo_lectura=not edita)
        if libro is None and edita_libro:
            libro = DatosLibroForm(instance=contrato, usuario=usuario)
        lista = list(contrato.valoradas.order_by("-numero"))
        ve_importes = puede(usuario, PARTE_CONTRATOS, "ver_importes", obra)
        if puede(usuario, PARTE_VALORADAS_SUB, "ver_importes", obra):
            valoradas.importes_en_lista(lista)
        return render(request, "subcontratacion/contrato.html", {
            "contrato": contrato, "obra": obra, "form": form, "edita": edita,
            "libro": libro, "edita_libro": edita_libro,
            "disponibles": servicios.lineas_disponibles(contrato) if edita else None,
            "resultado": servicios.resultado(contrato),
            "errores": errores or {}, "valores": valores or {},
            "ve_importes": ve_importes,
            "ve_margenes": ve_importes and puede_ver_margenes(usuario, PARTE_CONTRATOS, obra),
            "aprueba": servicios.aprueba(usuario, obra),
            "ve_valoradas": puede(usuario, PARTE_VALORADAS_SUB, "ver", obra),
            "ve_importes_valoradas": puede(usuario, PARTE_VALORADAS_SUB, "ver_importes", obra),
            "mide": valoradas.mide(usuario, obra), "valoradas": lista,
            "avisos": servicios.avisos_asignacion(contrato),
            "migas": [*_migas_obra(obra), (str(contrato), "")],
        })  # fmt: skip

    def get(self, request, pk):
        return self._pintar(request, _contrato(request, pk))

    def post(self, request, pk):
        contrato = _contrato(request, pk)
        if not servicios.edita(request.user, contrato.obra):
            raise PermissionDenied
        if request.POST.get("guardar") == "lineas":
            return self._lineas(request, contrato)
        if request.POST.get("guardar") == "libro":
            return self._libro(request, contrato)
        form = ContratoForm(request.POST, instance=contrato, usuario=request.user)
        if not form.is_valid():
            return self._pintar(request, contrato, form=form)
        try:
            servicios.guardar_condiciones(form.instance, request.user)
        except ValidationError as error:
            form.add_error(None, error.messages)
            return self._pintar(request, _contrato(request, pk), form=form)
        messages.success(request, "Condiciones guardadas.")
        return redirect("subcontratacion:contrato", pk=pk)

    def _libro(self, request, contrato):
        libro = DatosLibroForm(request.POST, instance=contrato, usuario=request.user)
        if not libro.is_valid():
            return self._pintar(request, _contrato(request, contrato.pk), libro=libro)
        try:
            servicios.guardar_datos_libro(libro.instance, request.user)
        except ValidationError as error:
            libro.add_error(None, error.messages)
            return self._pintar(request, _contrato(request, contrato.pk), libro=libro)
        messages.success(request, "Datos del Libro de Subcontratación guardados.")
        return redirect("subcontratacion:contrato", pk=contrato.pk)

    def _lineas(self, request, contrato):
        asignadas, errores, valores = {}, {}, {}
        for linea in contrato.obra.lineas.filter(seccion=contrato.seccion):
            clave = str(linea.pk)
            if not request.POST.get(f"asignar_{clave}"):
                continue
            texto_medicion = request.POST.get(f"medicion_{clave}", "").strip()
            texto_precio = request.POST.get(f"precio_{clave}", "").strip()
            valores[linea.pk] = (texto_medicion, texto_precio)
            medicion = numero_o_none(texto_medicion) if texto_medicion else None
            precio = numero_o_none(texto_precio) if texto_precio else None
            if medicion is None or precio is None:
                errores[linea.pk] = "Escribe la medición y el precio (coma para los decimales)."
            else:
                asignadas[linea.pk] = (medicion, precio)
        if errores:
            messages.warning(request, "Hay líneas sin medición o sin precio: no se ha guardado.")
            return self._pintar(request, contrato, errores=errores, valores=valores)
        try:
            avisos = servicios.guardar_lineas(contrato, asignadas, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            return self._pintar(request, contrato, valores=valores)
        messages.success(request, f"Líneas asignadas: {len(asignadas)}.")
        for aviso in avisos:
            messages.info(request, aviso)
        return redirect("subcontratacion:contrato", pk=contrato.pk)


class EstadoContrato(ConPermiso, View):
    modulo = PARTE_CONTRATOS
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk, accion):
        contrato = _contrato(request, pk)
        try:
            if accion == "aprobar":
                servicios.aprobar_contrato(contrato, request.user)
                messages.success(request, "Contrato aprobado: ya se pueden hacer sus valoradas.")
            elif accion == "reabrir":
                servicios.reabrir_contrato(contrato, request.user, request.POST.get("motivo", ""))
                messages.success(request, "Contrato reabierto en borrador: cámbialo y vuelve a "
                                 "aprobarlo.")  # fmt: skip
            elif accion == "cerrar":
                servicios.cerrar_contrato(contrato, request.user)
                messages.success(request, "Contrato cerrado. Evalúa ahora a la subcontrata.")
                if puede_evaluar(request.user, contrato):
                    return redirect("evaluaciones:contrato", pk=pk)
            elif accion == "reabrir_cierre":
                servicios.reabrir_cierre(contrato, request.user, request.POST.get("motivo", ""))
                messages.success(request, "Cierre deshecho: el contrato vuelve a aprobado.")
            elif accion == "anular":
                servicios.anular_contrato(contrato, request.user, request.POST.get("motivo", ""))
                messages.success(request, "Contrato anulado.")
            else:
                raise Http404
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        return redirect("subcontratacion:contrato", pk=pk)


# ── Valoradas de subcontrata ───────────────────────────────────────────────────


def _valorada(request, pk):
    consulta = ValoradaSubcontrata.objects.select_related(
        "contrato__obra__cliente", "contrato__seccion", "contrato__subcontrata")  # fmt: skip
    valorada = get_object_or_404(consulta, pk=pk)
    if not puede(request.user, PARTE_VALORADAS_SUB, "ver", valorada.contrato.obra):
        raise Http404
    return valorada


class AbrirValorada(ConPermiso, View):
    modulo = PARTE_VALORADAS_SUB
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk):
        contrato = get_object_or_404(ContratoSubcontrata, pk=pk)
        try:
            valorada = valoradas.abrir_valorada(contrato, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            return redirect("subcontratacion:contrato", pk=pk)
        messages.success(request, f"Valorada {valorada.numero} abierta en borrador "
                         f"({valorada.periodo}).")  # fmt: skip
        return redirect("subcontratacion:valorada", pk=valorada.pk)


class FichaValorada(ConPermiso, View):
    modulo = PARTE_VALORADAS_SUB
    metodos_escritura = ()

    def _pintar(self, request, valorada, errores=None):
        contrato, usuario = valorada.contrato, request.user
        obra = contrato.obra
        totales = valoradas.calcular(valorada)
        editable = valorada.editable and (
            valoradas.revisa(usuario, obra) or valorada.estado == valorada.BORRADOR
            and valoradas.mide(usuario, obra))  # fmt: skip
        avisos = [f"{f.linea.linea.linea}: {f.aviso}" for f in totales.filas if f.aviso]
        return render(request, "subcontratacion/valorada.html", {
            "valorada": valorada, "contrato": contrato, "obra": obra, "totales": totales,
            "numero": valoradas.numero_documento(valorada), "editable": editable,
            "errores": errores or {}, "avisos": avisos,
            "ve_importes": puede(usuario, PARTE_VALORADAS_SUB, "ver_importes", obra),
            "revisa": valoradas.revisa(usuario, obra), "aprueba": valoradas.aprueba(usuario, obra),
            "ve_valorada_propia": puede(usuario, "valoradas", "ver", obra),
            "proformas": list(valorada.proformas.all())
            if puede(usuario, "proformas_emitidas", "ver", obra) else [],
            "puede_preparar": valorada.estado == valorada.APROBADA
            and puede(usuario, "proformas_emitidas", "editar", obra)
            and not valorada.proformas.exclude(estado="anulada").exists(),
            "migas": [*_migas_obra(obra), (str(contrato), reverse(
                "subcontratacion:contrato", args=[contrato.pk])),
                (f"Valorada {valorada.numero}", "")],
        })  # fmt: skip

    def get(self, request, pk):
        return self._pintar(request, _valorada(request, pk))

    def post(self, request, pk):
        valorada = _valorada(request, pk)
        mediciones, errores = {}, {}
        for lv in valorada.lineas.all():
            texto = request.POST.get(f"origen_{lv.pk}", "").strip()
            if texto == "":
                continue
            valor = numero_o_none(texto)
            if valor is None:
                errores[lv.pk] = "Escribe un número (coma para los decimales)."
            else:
                mediciones[lv.pk] = valor
        if errores:
            messages.warning(request, "Hay mediciones que no se entienden: no se ha guardado.")
            return self._pintar(request, valorada, errores)
        try:
            avisos = valoradas.medir(valorada, mediciones, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            return self._pintar(request, valorada)
        messages.success(request, "Mediciones guardadas.")
        for aviso in avisos:
            messages.info(request, aviso)
        return redirect("subcontratacion:valorada", pk=pk)


class EstadoValorada(ConPermiso, View):
    modulo = PARTE_VALORADAS_SUB
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk, accion):
        valorada = _valorada(request, pk)
        textos = {"revisar": "Valorada revisada.", "aprobar": "Valorada aprobada: ya se puede "
                  "emitir su proforma.", "devolver": "Valorada devuelta a borrador."}  # fmt: skip
        if accion not in textos:
            raise Http404
        try:
            if accion == "devolver":
                valoradas.devolver(valorada, request.user, request.POST.get("motivo", ""))
            else:
                getattr(valoradas, accion)(valorada, request.user)
            messages.success(request, textos[accion])
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        return redirect("subcontratacion:valorada", pk=pk)


class ValoradaPdf(ConPermiso, View):
    modulo = PARTE_VALORADAS_SUB

    def get(self, request, pk):
        from presupuestos.vistas_salidas import _documento

        from . import salidas

        valorada = _valorada(request, pk)
        if not puede(request.user, PARTE_VALORADAS_SUB, "ver_importes", valorada.contrato.obra):
            raise PermissionDenied

        def html(aviso, navegador):
            return salidas.html_valorada(valorada, navegador=navegador).replace(
                "<body>", f'<body>\n<div class="aviso">{aviso}</div>' if aviso else "<body>", 1
            )

        return _documento(request, html, f"{valoradas.numero_documento(valorada)}.pdf")


# ── Libro de Subcontratación ───────────────────────────────────────────────────

NIVELES = [
    (0, "0 · contratista principal"),
    (1, "1 · subcontrata del contratista"),
    (2, "2 · subcontrata de segundo nivel"),
    (3, "3 · subcontrata de tercer nivel"),
]


def _obra_libro(request, pk):
    obra = get_object_or_404(Obra.objects.select_related("cliente"), pk=pk)
    if not puede(request.user, PARTE_CONTRATOS, "ver", obra):
        raise Http404
    return obra


class Libro(ConPermiso, View):
    modulo = PARTE_CONTRATOS
    metodos_escritura = ()

    def get(self, request, pk):
        from . import libro

        obra = _obra_libro(request, pk)
        return render(request, "subcontratacion/libro.html", {
            "obra": obra, "filas": libro.filas(obra), "avisos": libro.avisos_obra(obra),
            "maximo": servicios.nivel_maximo(), "niveles": NIVELES,
            "edita": servicios.edita(request.user, obra),
            "migas": [*_migas_obra(obra), ("Libro de Subcontratación", "")],
        })  # fmt: skip

    def post(self, request, pk):
        obra = _obra_libro(request, pk)
        try:
            servicios.guardar_nivel_propio(obra, request.POST.get("nivel_propio", ""),
                                           request.user)  # fmt: skip
            messages.success(request, "Nivel guardado.")
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        return redirect("subcontratacion:libro", pk=pk)


class LibroPdf(ConPermiso, View):
    modulo = PARTE_CONTRATOS

    def get(self, request, pk):
        from presupuestos.vistas_salidas import _documento

        from . import salidas

        obra = _obra_libro(request, pk)

        def html(aviso, navegador):
            return salidas.html_libro(obra, navegador=navegador).replace(
                "<body>", f'<body>\n<div class="aviso">{aviso}</div>' if aviso else "<body>", 1
            )

        return _documento(request, html, f"Libro de Subcontratación {obra.codigo}.pdf")
