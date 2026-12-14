"""Pantallas de obras: el asistente para aceptar un presupuesto (alta de la obra), la lista y la
ficha de la obra. La lógica está en obras/servicios.py."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.listas import Columna, preparar_lista
from core.permisos import (
    ConPermiso,
    acepta_presupuestos,
    campos_ocultos,
    obras_visibles,
    prepara_aceptacion,
    puede,
    puede_ver_margenes,
)
from empresa.provincias import OPCIONES as OPCIONES_PROVINCIAS
from presupuestos.models import Presupuesto

from . import servicios
from .formularios import CodigosForm, DestinoForm
from .models import PARTE, PARTE_ACEPTACION, LineaContrato, Obra

MIGAS = [("Obras", "/obras/")]
COLORES = {Obra.EN_PREPARACION: "secondary", Obra.EN_PRODUCCION: "primary",
           Obra.PARALIZADA: "warning", Obra.TERMINADA: "success", Obra.LIQUIDADA: "success",
           Obra.EN_GARANTIA: "info", Obra.CERRADA: "dark"}  # fmt: skip


def _avisar(form, error):
    form.add_error(None, error.messages)


class Aceptar(ConPermiso, View):
    """Asistente en dos pasos: 1) obra nueva (y sus datos) o existente; 2) los códigos
    propuestos. Gerencia confirma (alta en una transacción); Administración lo deja preparado."""

    modulo = PARTE_ACEPTACION

    def _presupuesto(self, request, pk):
        presupuesto = get_object_or_404(Presupuesto.objects.select_related("cliente"), pk=pk)
        if not prepara_aceptacion(request.user):
            raise PermissionDenied
        if presupuesto.estado != Presupuesto.ENVIADO:
            messages.warning(request, "Solo se acepta un presupuesto enviado.")
            return presupuesto, redirect("presupuestos:presupuesto", pk=pk)
        return presupuesto, None

    def _pintar(self, request, presupuesto, propuesta, paso, destino, codigos=None, datos=None):
        return render(request, "obras/aceptar.html", {
            "presupuesto": presupuesto, "propuesta": propuesta, "paso": paso,
            "destino": destino, "codigos": codigos, "datos": datos,
            "acepta": acepta_presupuestos(request.user),
            "preparada": servicios.datos_preparados(presupuesto) is not None,
            "ve_importes": "importe" not in campos_ocultos(request.user, LineaContrato),
            "resumen": servicios.resumen_contrato(presupuesto),
            "migas": [("Presupuestos", "/presupuestos/"),
                      (str(presupuesto), reverse("presupuestos:presupuesto",
                                                 args=[presupuesto.pk])),
                      ("Aceptar", "")],
        })  # fmt: skip

    def get(self, request, pk):
        presupuesto, salida = self._presupuesto(request, pk)
        if salida:
            return salida
        propuesta = servicios.propuesta(presupuesto)
        inicial = {"destino": DestinoForm.NUEVA, "nombre": propuesta.nombre,
                   "direccion": propuesta.direccion, "poblacion": propuesta.poblacion}  # fmt: skip
        preparado = servicios.datos_preparados(presupuesto)
        if preparado is not None:
            inicial = {"destino": DestinoForm.EXISTENTE if preparado.obra_existente
                       else DestinoForm.NUEVA, "obra_existente": preparado.obra_existente,
                       "nombre": preparado.nombre, "direccion": preparado.direccion,
                       "poblacion": preparado.poblacion,
                       "provincia": preparado.provincia}  # fmt: skip
        destino = DestinoForm(initial=inicial, obras=propuesta.obras_existentes)
        return self._pintar(request, presupuesto, propuesta, 1, destino)

    def post(self, request, pk):
        presupuesto, salida = self._presupuesto(request, pk)
        if salida:
            return salida
        propuesta = servicios.propuesta(presupuesto)
        destino = DestinoForm(request.POST, obras=propuesta.obras_existentes)
        if not destino.is_valid():
            return self._pintar(request, presupuesto, propuesta, 1, destino)
        existente = destino.cleaned_data["destino"] == DestinoForm.EXISTENTE
        preparado = servicios.datos_preparados(presupuesto)
        inicial = {"codigo_cliente": propuesta.codigo_cliente,
                   "sufijo_obra": propuesta.sufijo_obra, "nivel_propio": 1}  # fmt: skip
        if preparado is not None:
            inicial = {"codigo_cliente": preparado.codigo_cliente or propuesta.codigo_cliente,
                       "sufijo_obra": preparado.sufijo_obra or propuesta.sufijo_obra,
                       "nivel_propio": preparado.nivel_propio}  # fmt: skip
        datos_codigos = request.POST if request.POST.get("paso") == "2" else None
        codigos = CodigosForm(datos_codigos, initial=inicial,
                              cliente_nuevo=propuesta.cliente_nuevo)  # fmt: skip
        if datos_codigos is None:
            return self._pintar(request, presupuesto, propuesta, 2, destino, codigos)
        if not codigos.is_valid():
            return self._pintar(request, presupuesto, propuesta, 2, destino, codigos)
        limpio = destino.cleaned_data
        datos = servicios.DatosAlta(
            obra_existente=limpio["obra_existente"] if existente else None,
            nombre=limpio["nombre"], direccion=limpio["direccion"],
            poblacion=limpio["poblacion"], provincia=limpio["provincia"],
            codigo_cliente=codigos.cleaned_data.get("codigo_cliente", ""),
            sufijo_obra=codigos.cleaned_data.get("sufijo_obra", ""),
            nivel_propio=codigos.cleaned_data.get("nivel_propio", 1),
        )  # fmt: skip
        try:
            if request.POST.get("accion") == "confirmar":
                obra = servicios.aceptar_presupuesto(presupuesto, datos, request.user)
                messages.success(request, f"Presupuesto aceptado: obra {obra.codigo} dada de "
                                 f"alta con {obra.lineas.filter(presupuesto=presupuesto).count()}"
                                 " líneas de contrato.")  # fmt: skip
                return redirect("obras:obra", pk=obra.pk)
            servicios.preparar_alta(presupuesto, datos, request.user)
        except ValidationError as error:
            _avisar(codigos, error)
            return self._pintar(request, presupuesto, propuesta, 2, destino, codigos)
        messages.success(request, "Alta de obra preparada: falta que Gerencia la confirme.")
        return redirect("presupuestos:presupuesto", pk=pk)


COLUMNAS = [
    Columna("codigo", "Código"),
    Columna("nombre", "Obra"),
    Columna("cliente__razon_social", "Cliente", valor=lambda o: str(o.cliente)),
    Columna("poblacion", "Población"),
    Columna("estado", "Estado", tipo="badge",
            valor=lambda o: (o.get_estado_display(), COLORES[o.estado])),
    Columna("importe_contratado", "Contratado (€)", numerica=True, total=True,
            valor=lambda o: o.importe_contratado),
]  # fmt: skip


class ListaObras(ConPermiso, View):
    modulo = PARTE

    def get(self, request):
        estado = request.GET.get("estado", "")
        obras = obras_visibles(request.user, Obra.objects.select_related("cliente"))
        if estado in dict(Obra.ESTADOS):
            obras = obras.filter(estado=estado)
        obras = obras.annotate(importe_contratado=Sum("lineas__importe"))
        columnas = COLUMNAS
        if "importe" in campos_ocultos(request.user, LineaContrato):
            columnas = COLUMNAS[:-1]
        lista = preparar_lista(
            request, obras, columnas,
            buscar_en=("codigo", "nombre", "poblacion", "cliente__razon_social",
                       "cliente__nombre_comercial"),
            url_fila=lambda o: reverse("obras:obra", args=[o.pk]),
        )  # fmt: skip
        return render(request, "obras/lista.html", {
            "lista": lista, "estado": estado, "estados": Obra.ESTADOS,
            "migas": [("Obras", "")]})  # fmt: skip


class FichaObra(ConPermiso, View):
    """Cabecera con código y estado, y pestañas Presupuestos · Producción · Valoradas con sus
    contadores."""

    modulo = PARTE
    PESTANAS = (
        "presupuestos",
        "produccion",
        "valoradas",
        "personal",
        "partes",
        "subcontratas",
        "proformas",
        "compras",
        "resultado",
        "liquidacion",
    )

    def get(self, request, pk):
        obra = get_object_or_404(
            Obra.objects.select_related("cliente", "presupuesto_alta")
            .prefetch_related("contactos", "secciones", "asignados"), pk=pk)  # fmt: skip
        if not puede(request.user, PARTE, "ver", obra):
            raise Http404
        return self.pintar(request, obra, request.GET.get("pestana", ""))

    def pintar(self, request, obra, pestana, **extra):
        """La ficha con su pestaña; `extra` va a la pestaña (p. ej. un formulario con errores)."""
        from . import estados, produccion
        from .models import Valorada

        if (
            pestana not in self.PESTANAS
            or (pestana == "personal" and not puede(request.user, "asignaciones", "ver", obra))
            or (pestana == "partes" and not puede(request.user, "partes", "ver", obra))
            or (pestana == "compras" and not puede(request.user, "compras", "ver", obra))
            or (
                pestana == "liquidacion" and not puede(request.user, "certificacion", "ver", obra)
            )  # fmt: skip
        ):
            pestana = "presupuestos"
        ve_importes = puede(request.user, PARTE, "ver_importes", obra)
        presupuestos = Presupuesto.objects.filter(obra=obra).annotate(
            num_lineas=Count("lineas_contrato")).order_by("numero")  # fmt: skip
        valoradas = list(Valorada.objects.filter(obra=obra).select_related("periodo", "seccion")
                         .order_by("seccion__codigo", "-numero"))  # fmt: skip
        if ve_importes and pestana == "valoradas":
            produccion.importes_en_lista(valoradas)
        contexto = {
            "obra": obra, "pestana": pestana, "presupuestos": presupuestos,
            "valoradas": valoradas, "ve_importes": ve_importes,
            "ve_presupuestos": puede(request.user, "presupuestos", "ver", obra),
            "num_lineas": obra.lineas.count(),
            "pendientes": sum(1 for v in valoradas if v.estado != Valorada.APROBADA),
            "acciones": estados.acciones(obra, request.user),
            "edita_obra": puede(request.user, PARTE, "editar", obra),
            "provincias": OPCIONES_PROVINCIAS,
            "mide": produccion.mide(request.user, obra),
            "ve_valoradas": puede(request.user, "valoradas", "ver", obra),
            "migas": [*MIGAS, (str(obra), "")],
        }  # fmt: skip
        contexto.update(self._subcontratas_y_proformas(request, obra, pestana))
        contexto["ve_personal"] = puede(request.user, "asignaciones", "ver", obra)
        contexto["ve_partes"] = puede(request.user, "partes", "ver", obra)
        contexto["ve_compras"] = puede(request.user, "compras", "ver", obra)
        contexto["ve_liquidacion"] = puede(request.user, "certificacion", "ver", obra)
        if pestana == "liquidacion":
            from certificacion.views import datos_pestana

            contexto.update(datos_pestana(request, obra, extra.get("form_contradictorio")))
        if pestana == "compras":
            from compras import servicios as compras

            contexto["pedidos"] = list(compras.pedidos_de(obra))
            contexto["pide_compras"] = puede(request.user, "compras", "editar", obra)
            if puede(request.user, "compras", "ver_importes", obra):
                contexto["coste_compras"] = compras.coste_compras(obra)
        if pestana == "partes":
            from jornada.views import datos_pestana_partes

            contexto.update(datos_pestana_partes(request, obra))
        if pestana == "personal":
            from personal.views import datos_pestana_obra

            otros = {k: v for k, v in extra.items() if k in ("form_trabajador", "form_maquina")}
            contexto.update(datos_pestana_obra(request, obra, extra.get("form_asignacion"),
                                               **otros))  # fmt: skip
        if pestana == "presupuestos":
            grupos = servicios.lineas_por_presupuesto(obra)
            contexto.update(grupos=grupos, total=sum(g["importe"] for g in grupos)
                            if ve_importes else None)  # fmt: skip
        elif pestana == "produccion":
            contexto["produccion"] = produccion.produccion_por_linea(obra)
        elif pestana == "valoradas":
            contexto["secciones"] = produccion.secciones_de(obra)
        return render(request, "obras/obra.html", contexto)

    def _subcontratas_y_proformas(self, request, obra, pestana) -> dict:
        """Contadores de las pestañas Subcontratas y Proformas y, en la suya, sus listas, el
        alta de un contrato y el resultado de la obra."""
        from proformas import servicios as proformas
        from subcontratacion import servicios as subcontratacion
        from subcontratacion.formularios import NuevoContratoForm

        from . import produccion, resultado

        usuario = request.user
        ve_contratos = puede(usuario, "subcontratas", "ver", obra)
        ve_emitidas = puede(usuario, "proformas_emitidas", "ver", obra)
        ve_recibidas = puede(usuario, "proformas_recibidas", "ver", obra)
        contratos = list(subcontratacion.contratos_de(obra)) if ve_contratos else []
        emitidas = list(proformas.emitidas_de(obra)) if ve_emitidas else []
        recibidas = list(proformas.recibidas_de(obra)) if ve_recibidas else []
        ve_importes = puede(usuario, PARTE, "ver_importes", obra)
        datos = {
            "ve_contratos": ve_contratos, "contratos": contratos,
            "ve_proformas": ve_emitidas or ve_recibidas, "ve_emitidas": ve_emitidas,
            "ve_recibidas": ve_recibidas, "emitidas": emitidas, "recibidas": recibidas,
            "num_proformas": len(emitidas) + len(recibidas),
            "proformas_pendientes": sum(1 for p in emitidas if p.estado == p.BORRADOR)
            + sum(1 for p in recibidas if p.estado == p.RECIBIDA),
            "ve_importes_emitidas": puede(usuario, "proformas_emitidas", "ver_importes", obra),
            "ve_importes_recibidas": puede(usuario, "proformas_recibidas", "ver_importes", obra),
            "registra_recibidas": puede(usuario, "proformas_recibidas", "crear", obra),
            "ve_resultado": ve_importes,
        }  # fmt: skip
        if pestana == "subcontratas" and subcontratacion.edita(usuario, obra):
            datos["nuevo_contrato"] = NuevoContratoForm(secciones=produccion.secciones_de(obra))
        if pestana == "resultado" and ve_importes:
            from jornada import servicios as jornada

            datos["resultado"] = resultado.resultado(obra)
            datos["horas_objetivo"] = jornada.horas_objetivo(obra)
            datos["ve_margenes"] = puede_ver_margenes(usuario, PARTE, obra)
        return datos


# ── Estados de la obra ─────────────────────────────────────────────────────────


class EstadoObra(ConPermiso, View):
    modulo = PARTE
    http_method_names = ["post"]

    def post(self, request, pk, accion):
        from . import estados

        obra = get_object_or_404(Obra, pk=pk)
        try:
            for aviso in estados.cambiar(obra, accion, request.user,
                                         request.POST.get("motivo", "")):  # fmt: skip
                messages.info(request, aviso)
            obra.refresh_from_db()
            messages.success(request, f"Obra {obra.get_estado_display().lower()}.")
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        return redirect("obras:obra", pk=pk)


# ── Valoradas ──────────────────────────────────────────────────────────────────


def _valorada(request, pk):
    from .models import Valorada

    consulta = Valorada.objects.select_related("obra", "periodo", "seccion", "obra__cliente")
    valorada = get_object_or_404(consulta, pk=pk)
    if not puede(request.user, "valoradas", "ver", valorada.obra):
        raise Http404
    return valorada


class AbrirValorada(ConPermiso, View):
    """Abre la valorada del periodo siguiente de una sección (quien mide)."""

    modulo = "valoradas"
    http_method_names = ["post"]
    metodos_escritura = ()  # el permiso por obra lo mira el servicio

    def post(self, request, pk):
        from empresa.models import Seccion

        from . import produccion

        obra = get_object_or_404(Obra, pk=pk)
        clave = request.POST.get("seccion", "")
        seccion = Seccion.objects.filter(pk=clave).first() if clave.isdigit() else None
        try:
            valorada = produccion.abrir_valorada(obra, seccion, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            return redirect(reverse("obras:obra", args=[pk]) + "?pestana=valoradas")
        messages.success(request, f"{valorada} abierta en borrador ({valorada.periodo}).")
        return redirect("obras:valorada", pk=valorada.pk)


class FichaValorada(ConPermiso, View):
    """La valorada: por línea, contratado, anterior, del periodo y a origen (medición e
    importe), % y diferencia; se escribe la medición a origen."""

    modulo = "valoradas"
    metodos_escritura = ()

    def _pintar(self, request, valorada, errores=None, avisos=None):
        from . import produccion

        obra = valorada.obra
        totales = produccion.calcular(valorada)
        editable = valorada.editable and (
            produccion.revisa(request.user, obra) or valorada.estado == valorada.BORRADOR
            and produccion.mide(request.user, obra))  # fmt: skip
        return render(request, "obras/valorada.html", {
            "valorada": valorada, "obra": obra, "totales": totales, "editable": editable,
            "errores": errores or {}, "avisos": avisos if avisos is not None
            else [f"{f.linea.linea}: {f.aviso}" for f in totales.filas if f.aviso],
            "ve_importes": puede(request.user, "valoradas", "ver_importes", obra),
            "revisa": produccion.revisa(request.user, obra),
            "aprueba": produccion.aprueba(request.user, obra),
            "migas": [*MIGAS, (str(obra), reverse("obras:obra", args=[obra.pk])),
                      (str(valorada), "")],
        })  # fmt: skip

    def get(self, request, pk):
        return self._pintar(request, _valorada(request, pk))

    def post(self, request, pk):
        from core.numeros import numero_o_none

        from . import produccion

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
            avisos = produccion.medir(valorada, mediciones, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            return self._pintar(request, valorada)
        messages.success(request, "Mediciones guardadas.")
        for aviso in avisos:
            messages.info(request, aviso)
        return redirect("obras:valorada", pk=pk)


class EstadoValorada(ConPermiso, View):
    modulo = "valoradas"
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk, accion):
        from . import produccion

        valorada = _valorada(request, pk)
        textos = {"revisar": "Valorada revisada.", "aprobar": "Valorada aprobada: el periodo "
                  "queda cerrado.", "devolver": "Valorada devuelta a borrador."}  # fmt: skip
        if accion not in textos:
            raise Http404
        try:
            if accion == "devolver":
                produccion.devolver(valorada, request.user, request.POST.get("motivo", ""))
            else:
                getattr(produccion, accion)(valorada, request.user)
            messages.success(request, textos[accion])
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        return redirect("obras:valorada", pk=pk)


class ValoradaPdf(ConPermiso, View):
    modulo = "valoradas"

    def get(self, request, pk):
        from presupuestos.vistas_salidas import _documento

        from . import salidas

        valorada = _valorada(request, pk)
        if not puede(request.user, "valoradas", "ver_importes", valorada.obra):
            raise PermissionDenied

        def html(aviso, navegador):
            return salidas.html_valorada(valorada, navegador=navegador).replace(
                "<body>", f'<body>\n<div class="aviso">{aviso}</div>' if aviso else "<body>", 1
            )

        return _documento(request, html, f"{valorada}.pdf".replace(" · ", " "))


class UbicacionObra(LoginRequiredMixin, View):
    def post(self, request, pk):
        from . import estados

        obra = get_object_or_404(Obra, pk=pk)
        try:
            estados.guardar_ubicacion(obra, request.POST.get("direccion"),
                                      request.POST.get("poblacion"),
                                      request.POST.get("provincia"), request.user)  # fmt: skip
            messages.success(request, "Ubicación guardada.")
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        return redirect("obras:obra", pk=obra.pk)
