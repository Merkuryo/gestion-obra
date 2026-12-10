"""Pantallas de presupuestos. Vistas finas: la lógica está en presupuestos/servicios.py y los
permisos en core/permisos.py.

El editor de capítulos y líneas va por HTMX y no repinta la página: cada acción de fila
devuelve solo lo que cambia (una fila, un nodo nuevo) o nada (subir, bajar, sangrar, sacar y
borrar: la página mueve el nodo; static/presupuestos/editor.js).
"""

from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, F, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views import View

from condiciones.servicios import condiciones_efectivas
from core.listas import Columna, preparar_lista
from core.permisos import (
    ConPermiso,
    edita_contactos,
    edita_presupuestos,
    edita_tercero,
    puede,
    puede_ver,
    ve_todos_los_presupuestos,
)
from terceros import servicios as terceros
from terceros.models import Contacto, Tercero

from . import filtros, servicios, valoracion
from .formularios import (
    CapituloForm,
    ClienteRapidoForm,
    ContactoRapidoForm,
    LineaForm,
    PresupuestoForm,
)
from .models import Capitulo, Licitacion, Linea, Presupuesto, Version
from .vistas_documentos import (
    documentos_de,
    documentos_de_cada_version,
    documentos_del_presupuesto,
)

MODULO = "presupuestos"
MIGAS = [("Presupuestos", "/presupuestos/")]


def migas_presupuesto(usuario, presupuesto) -> list:
    """Las migas hasta el presupuesto: la lista o, para quien solo ve los de sus obras, la
    obra."""
    if ve_todos_los_presupuestos(usuario) or presupuesto.obra_id is None:
        return MIGAS
    return [("Obras", "/obras/"), (str(presupuesto.obra), f"/obras/{presupuesto.obra_id}/")]


MAX_SIN_EMPRESA = 50  # contactos sin empresa que se ofrecen a la vez en el selector

# ── Lista ──────────────────────────────────────────────────────────────────────

COLORES_ESTADO = {"borrador": "secondary", "enviado": "primary", "aceptado": "success",
                  "rechazado": "danger", "caducado": "warning"}  # fmt: skip


def _num_lineas(**filtro):
    """Líneas de la última versión de cada presupuesto (las que cumplan `filtro`), en una
    subconsulta."""
    ultima = (Version.objects.filter(presupuesto=OuterRef(OuterRef("pk")))
              .order_by("-numero").values("pk")[:1])  # fmt: skip
    lineas = (Linea.objects.filter(version=Subquery(ultima), **filtro).order_by()
              .values("version").annotate(n=Count("pk")).values("n"))  # fmt: skip
    return Coalesce(Subquery(lineas), 0)


def _importe_total():
    """El total de la última versión: lo que cuenta (incluidas y alzadas, sin las eliminadas por
    el cliente), como en la ficha."""
    from django.db.models import Sum

    from .valoracion import CLASES_EN_TOTAL

    ultima = (Version.objects.filter(presupuesto=OuterRef(OuterRef("pk")))
              .order_by("-numero").values("pk")[:1])  # fmt: skip
    total = (Linea.objects.filter(version=Subquery(ultima), clase__in=CLASES_EN_TOTAL,
                                  eliminada_cliente=False).order_by().values("version")
             .annotate(t=Sum("importe")).values("t"))  # fmt: skip
    return Subquery(total)


def texto_lineas(presupuesto):
    """«incluidas / total» (las incluidas entran en el precio)."""
    return f"{presupuesto.num_incluidas} / {presupuesto.num_lineas}"


COLUMNAS = [
    Columna("numero", "Número"),
    Columna("cliente__razon_social", "Cliente", valor=lambda p: p.cliente),
    Columna("obra_prevista_nombre", "Obra prevista",
            valor=lambda p: ", ".join(x for x in (p.obra_prevista_nombre,
                                                  p.obra_prevista_poblacion) if x)),
    Columna("contacto__nombre", "Contacto", valor=lambda p: p.contacto or "—", en_tarjeta=False),
    Columna("tipo", "Tipo", tipo="badge", valor=lambda p: (
        p.get_tipo_display(), "primary" if p.tipo == Presupuesto.FIRME else "light")),
    Columna("estado", "Estado", tipo="badge",
            valor=lambda p: (p.get_estado_display(), COLORES_ESTADO.get(p.estado, "light"))),
    Columna("num_lineas", "Líneas (incluidas / total)", valor=texto_lineas, en_tarjeta=False),
]  # fmt: skip
COLUMNA_IMPORTE = Columna("importe_total", "Importe", numerica=True)
BUSCAR_EN = ("numero", "cliente__razon_social", "cliente__nombre_comercial",
             "obra_prevista_nombre", "obra_prevista_poblacion", "contacto__nombre")  # fmt: skip


def filtrar_presupuestos(queryset, *, cliente="", contacto="", tipo=""):
    """Filtros de la lista (y de las fichas de tercero y contacto)."""
    if cliente.isdigit():
        queryset = queryset.filter(cliente_id=cliente)
    if contacto.isdigit():
        queryset = queryset.filter(contacto_id=contacto)
    if tipo in dict(Presupuesto.TIPOS):
        queryset = queryset.filter(tipo=tipo)
    return queryset


def presupuestos_con_lineas():
    return (Presupuesto.objects.select_related("cliente", "contacto", "seccion")
            .annotate(num_lineas=_num_lineas(),
                      num_incluidas=_num_lineas(clase=Linea.INCLUIDA),
                      importe_total=_importe_total()))  # fmt: skip


def _fecha_corta(fecha):
    return fecha.strftime("%d/%m/%Y") if fecha else ""


def _seguimiento(p):
    """Próximo seguimiento, en rojo si está vencido (solo en los enviados)."""
    if p.estado != Presupuesto.ENVIADO or not p.fecha_proximo_seguimiento:
        return None
    vencido = p.fecha_proximo_seguimiento <= timezone.localdate()
    return (_fecha_corta(p.fecha_proximo_seguimiento), "danger" if vencido else "light")


COLUMNAS_SEGUIMIENTO = [
    Columna("responsable__first_name", "Responsable",
            valor=lambda p: (p.responsable.get_full_name() or p.responsable.username)
            if p.responsable else "", en_tarjeta=False),
    Columna("fecha_proximo_seguimiento", "Próximo seguimiento", tipo="badge", valor=_seguimiento),
]  # fmt: skip


def opciones_filtros(usuario):
    """Lo que ofrecen los desplegables de los filtros (solo lo que tiene presupuestos)."""
    from django.contrib.auth import get_user_model

    from core.permisos import obras_visibles
    from empresa.models import Seccion
    from obras.models import Obra

    from .formularios import nombre_usuario

    con = Presupuesto.objects.values("pk")
    return {
        "tipos": Presupuesto.TIPOS,
        "estados": Presupuesto.ESTADOS,
        "clientes": Tercero.objects.filter(presupuestos__in=con).distinct()
        .order_by("razon_social"),
        "secciones": Seccion.objects.filter(presupuestos__in=con).distinct().order_by("codigo"),
        "responsables": [(u.pk, nombre_usuario(u)) for u in get_user_model().objects
                         .filter(presupuestos_responsable__in=con).distinct()
                         .order_by("first_name", "username")],
        "contactos": Contacto.objects.filter(presupuestos__in=con).distinct().order_by("nombre"),
        "licitaciones": Licitacion.objects.filter(presupuestos__in=con).distinct()
        .order_by("nombre"),
        "obras": obras_visibles(usuario, Obra.objects.filter(presupuestos__in=con).distinct()
                                .order_by("-codigo")),
        "rapidos": filtros.RAPIDOS,
        "agrupar": filtros.AGRUPAR,
    }  # fmt: skip


class ListaPresupuestos(ConPermiso, View):
    """Lista con búsqueda (también en el texto de las partidas), filtros combinables y
    rápidos, agrupación con totales, vista kanban por estado y filtros favoritos."""

    modulo = MODULO

    def get(self, request):
        from .models import FiltroGuardado
        from .vistas_seguimiento import parametros_limpios

        ve_importes = puede(request.user, MODULO, "ver_importes")
        f = filtros.Filtros.desde(request.GET)
        presupuestos = f.aplicar(presupuestos_con_lineas().select_related("responsable"),
                                 request.user, ve_importes)  # fmt: skip
        columnas = COLUMNAS + COLUMNAS_SEGUIMIENTO + ([COLUMNA_IMPORTE] if ve_importes
                                                      else [])  # fmt: skip
        lista = preparar_lista(request, presupuestos, columnas,
                               url_fila=lambda p: reverse("presupuestos:presupuesto",
                                                          args=[p.pk]))  # fmt: skip
        vista = "kanban" if request.GET.get("vista") == "kanban" else "lista"
        grupos = filtros.agrupar(lista["filas"], f.agrupar) if f.agrupar else None
        for grupo in grupos or ():
            grupo.lista = {**lista, "filas": grupo.presupuestos, "num_registros": grupo.num,
                           "totales": None, "seccion": None}  # fmt: skip
        parametros = parametros_limpios(request.GET.urlencode())
        contexto = {
            "lista": lista,
            "f": f,
            "vista": vista,
            "parametros": parametros,
            "grupos": grupos,
            "kanban": filtros.kanban(fila["objeto"] for fila in lista["filas"])
            if vista == "kanban" else None,
            "favoritos": FiltroGuardado.objects.filter(usuario=request.user),
            "ve_importes": ve_importes,
            "total": sum((getattr(fila["objeto"], "importe_total", None) or 0
                          for fila in lista["filas"]), Decimal("0")),
            "edita": edita_presupuestos(request.user),
            "migas": [("Presupuestos", "")],
            **opciones_filtros(request.user),
        }  # fmt: skip
        return render(request, "presupuestos/lista.html", contexto)


# ── Alta y ficha ───────────────────────────────────────────────────────────────


def _contexto_cabecera(request, form, presupuesto):
    """Lo que necesita la cabecera: el selector de contacto y las altas rápidas."""
    cliente = form._cliente_elegido()
    contacto = form["contacto"].value() if form.is_bound else presupuesto.contacto_id
    return {
        "form": form,
        "selector_contacto": _selector_contacto(cliente, contacto, ""),
        "crea_clientes": edita_tercero(request.user),
        "crea_contactos": edita_contactos(request.user),
        "form_cliente": ClienteRapidoForm(usuario=request.user, auto_id="cliente_rapido_%s"),
        "form_contacto": ContactoRapidoForm(usuario=request.user, auto_id="contacto_rapido_%s"),
    }


class NuevoPresupuesto(ConPermiso, View):
    modulo = MODULO
    metodos_escritura = ("GET", "POST")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not edita_presupuestos(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def _pintar(self, request, form):
        contexto = _contexto_cabecera(request, form, Presupuesto())
        contexto["migas"] = [*MIGAS, ("Nuevo presupuesto", "")]
        return render(request, "presupuestos/nuevo.html", contexto)

    def get(self, request):
        inicial = {}
        if request.GET.get("cliente", "").isdigit():
            inicial["cliente"] = request.GET["cliente"]
        return self._pintar(request, PresupuestoForm(initial=inicial, usuario=request.user))

    def post(self, request):
        form = PresupuestoForm(request.POST, usuario=request.user)
        if form.is_valid():
            presupuesto = form.save(commit=False)
            try:
                presupuesto = servicios.crear_presupuesto(presupuesto, request.user)
                if form.cleaned_data.get("asignar_contacto"):
                    servicios.guardar_cabecera(presupuesto, request.user, asignar_contacto=True)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"Presupuesto {presupuesto} creado.")
                return redirect("presupuestos:presupuesto", pk=presupuesto.pk)
        return self._pintar(request, form)


def _con_lineas_del_cliente(nodos) -> bool:
    """¿Hay en el árbol alguna línea que viene del cliente? (sin otra consulta)."""
    for nodo in nodos:
        if nodo.es_capitulo:
            if _con_lineas_del_cliente(nodo.hijos):
                return True
        elif nodo.objeto.orden_cliente is not None or nodo.objeto.medicion_cliente is not None:
            return True
    return False


def versiones_de(presupuesto, documentos) -> list[dict]:
    """Cada versión con su fecha, su nota y el documento del cliente que la originó (o los
    importados en ella) con su enlace de descarga, de la más nueva a la más vieja."""
    lista = list(presupuesto.versiones.select_related("anterior").order_by("-numero"))
    suyos = documentos_de_cada_version(lista, documentos)
    return [{"version": v, "documentos": suyos[v.pk]} for v in lista]


def _con_propuestas(pk):
    """El presupuesto con cuántas propuestas del asistente tiene (y pendientes), en la misma
    consulta."""
    return get_object_or_404(Presupuesto.objects.annotate(
        num_propuestas=Count("propuestas"),
        propuestas_pendientes=Count("propuestas", filter=Q(propuestas__estado="pendiente")),
    ), pk=pk)  # fmt: skip


def _contexto_estado(usuario, presupuesto, version_actual) -> dict:
    from core.permisos import acepta_presupuestos, prepara_aceptacion
    from obras.models import AltaPreparada

    from .estados import vence
    from .vistas_estados import acciones_de_estado

    final = {Presupuesto.RECHAZADO: "Rechazado", Presupuesto.CADUCADO: "Caducado"}.get(
        presupuesto.estado, "Aceptado")  # fmt: skip
    clave_final = presupuesto.estado if presupuesto.estado in (
        Presupuesto.RECHAZADO, Presupuesto.CADUCADO) else Presupuesto.ACEPTADO  # fmt: skip
    return {
        "etapas": [(Presupuesto.BORRADOR, "Borrador"), (Presupuesto.ENVIADO, "Enviado"),
                   (clave_final, final)],
        "acciones_estado": acciones_de_estado(usuario, presupuesto),
        "edita_estado": edita_presupuestos(usuario), "acepta": acepta_presupuestos(usuario),
        "prepara_aceptacion": prepara_aceptacion(usuario),
        "alta_preparada": presupuesto.estado == Presupuesto.ENVIADO
        and AltaPreparada.objects.filter(presupuesto=presupuesto).exists(),
        "vence": vence(presupuesto, version_actual)
        if presupuesto.estado in (Presupuesto.ENVIADO, Presupuesto.CADUCADO) else None,
    }  # fmt: skip


class FichaPresupuesto(ConPermiso, View):
    modulo = MODULO

    def _pintar(self, request, form, presupuesto):
        documentos = documentos_del_presupuesto(presupuesto)
        versiones = versiones_de(presupuesto, documentos)
        actual = versiones[0]["version"]
        pedida = request.GET.get("version", "")
        version = next((v["version"] for v in versiones if str(v["version"].numero) == pedida),
                       actual)  # fmt: skip
        edita = edita_presupuestos(request.user) and version.editable
        arbol = servicios.arbol(version)
        contexto = _contexto_cabecera(request, form, presupuesto)
        contexto.update({
            "presupuesto": presupuesto,
            "version": version,
            "edita": edita,
            "condiciones": condiciones_efectivas(presupuesto),
            "arbol": arbol,
            "num_lineas": servicios.numero_de_lineas(version),
            "se_puede_eliminar": edita_presupuestos(request.user)
            and servicios.se_puede_eliminar(presupuesto),
            "ve_importes": puede(request.user, MODULO, "ver_importes"),
            "ve_banco": puede_ver(request.user, "banco"),
            "migas": [*migas_presupuesto(request.user, presupuesto), (str(presupuesto), "")],
            "version_actual": actual,
            "versiones": versiones,
            "pone_notas": edita_presupuestos(request.user),
            "propuestas": {"total": presupuesto.num_propuestas,
                           "pendientes": presupuesto.propuestas_pendientes},
            **documentos_de(version, request.user, documentos=documentos,
                            con_lineas_del_cliente=_con_lineas_del_cliente(arbol)),
        })  # fmt: skip
        contexto.update(_contexto_estado(request.user, presupuesto, actual))
        if contexto["ve_importes"]:
            coste_hora, origen = valoracion.coste_hora_vigente()
            resumen = valoracion.resumen(version)
            contexto.update({
                "valoracion": resumen, "coste_hora": coste_hora,
                "coste_origen": origen,
                "aviso_coste": valoracion.aviso_coste_hora(version, coste_hora),
                "aviso_parametros": valoracion.aviso_parametros(version, resumen["valoradas"]),
                "edita_valoracion": edita,
            })  # fmt: skip
        return render(request, "presupuestos/ficha.html", contexto)

    def get(self, request, pk):
        from .estados import caducar_vencidos

        caducar_vencidos(solo=pk)  # al pasar la validez, caduca (sin esperar a nadie)
        presupuesto = _con_propuestas(pk)
        edita = edita_presupuestos(request.user)
        form = PresupuestoForm(instance=presupuesto, usuario=request.user, solo_lectura=not edita)
        return self._pintar(request, form, presupuesto)

    def post(self, request, pk):
        presupuesto = _con_propuestas(pk)
        form = PresupuestoForm(request.POST, instance=presupuesto, usuario=request.user)
        if form.is_valid():
            try:
                asignar = form.cleaned_data["asignar_contacto"]
                servicios.guardar_cabecera(form.save(commit=False), request.user,
                                           asignar_contacto=asignar)  # fmt: skip
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"Presupuesto {presupuesto} guardado.")
                return redirect("presupuestos:presupuesto", pk=pk)
        return self._pintar(request, form, presupuesto)


class EliminarPresupuesto(ConPermiso, View):
    """Elimina un borrador que no se ha enviado nunca, con confirmación."""

    modulo = MODULO
    http_method_names = ["post"]

    def post(self, request, pk):
        if not edita_presupuestos(request.user):
            raise PermissionDenied
        presupuesto = get_object_or_404(Presupuesto, pk=pk)
        if request.POST.get("confirmo") != "1":
            messages.warning(request, "Marca la casilla para confirmar que quieres eliminarlo.")
            return redirect("presupuestos:presupuesto", pk=pk)
        numero = presupuesto.numero
        try:
            servicios.eliminar_presupuesto(presupuesto, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            return redirect("presupuestos:presupuesto", pk=pk)
        messages.success(request, f"Presupuesto {numero} eliminado. Su número no se reutiliza.")
        return redirect("presupuestos:lista")


# ── Cliente y contacto: selector y altas rápidas ───────────────────────────────


def _selector_contacto(cliente, elegido, q):
    """Contexto del selector de contacto: los del cliente y los que no tienen empresa (con
    búsqueda; como mucho MAX_SIN_EMPRESA a la vez, más el elegido)."""
    elegido = str(elegido or "")
    del_cliente = list(Contacto.objects.filter(tercero=cliente, activo=True)) if cliente else []
    sin_empresa = Contacto.objects.filter(tercero__isnull=True, activo=True)
    sin_empresa = terceros.buscar_sin_tildes(sin_empresa, q, ("nombre", "cargo", "email"))
    sin_empresa = list(sin_empresa.order_by("nombre")[:MAX_SIN_EMPRESA])
    contacto = None
    if elegido.isdigit():
        contacto = Contacto.objects.select_related("tercero").filter(pk=elegido).first()
        if contacto and contacto.tercero_id is None and contacto not in sin_empresa:
            sin_empresa.insert(0, contacto)
    return {
        "cliente": cliente,
        "del_cliente": del_cliente,
        "sin_empresa": sin_empresa,
        "elegido": elegido,
        "ofrece_asignar": bool(contacto and contacto.tercero_id is None and cliente),
        "q": q,
        "hay_mas": len(sin_empresa) >= MAX_SIN_EMPRESA,
    }


class SelectorContacto(ConPermiso, View):
    """Opciones de contacto (HTMX) al cambiar el cliente, buscar o elegir uno."""

    modulo = MODULO

    def get(self, request):
        cliente_pk = request.GET.get("cliente", "")
        cliente = Tercero.objects.filter(pk=cliente_pk).first() if cliente_pk.isdigit() else None
        contexto = _selector_contacto(cliente, request.GET.get("contacto"),
                                      request.GET.get("contacto_q", "").strip())  # fmt: skip
        return render(request, "presupuestos/_selector_contacto.html", contexto)


class ClienteRapido(ConPermiso, View):
    """Alta rápida de un cliente potencial desde la cabecera, sin salir de la pantalla."""

    modulo = MODULO

    def post(self, request):
        if not edita_tercero(request.user):
            raise PermissionDenied
        form = ClienteRapidoForm(request.POST, usuario=request.user, auto_id="cliente_rapido_%s")
        if not form.is_valid():
            html = render_to_string("presupuestos/_cliente_rapido.html",
                                    {"form_cliente": form}, request=request)  # fmt: skip
            return HttpResponse(html)
        tercero = form.save(commit=False)
        tercero.es_cliente = True
        tercero._change_reason = "Alta rápida desde un presupuesto"
        tercero = terceros.guardar_tercero(tercero, request.user)
        clientes = Tercero.objects.filter(activo=True, es_cliente=True).order_by("razon_social")
        respuesta = render(request, "presupuestos/_opciones_cliente.html",
                           {"clientes": clientes, "elegido": tercero.pk})  # fmt: skip
        respuesta["HX-Retarget"] = "#id_cliente"
        respuesta["HX-Reswap"] = "innerHTML"
        respuesta["HX-Trigger"] = '{"cerrar-modal": "", "cliente-cambiado": ""}'
        return respuesta


class ContactoRapido(ConPermiso, View):
    """Alta rápida de una persona de contacto del cliente elegido."""

    modulo = MODULO

    def post(self, request):
        if not edita_contactos(request.user):
            raise PermissionDenied
        form = ContactoRapidoForm(request.POST, usuario=request.user,
                                  auto_id="contacto_rapido_%s")  # fmt: skip
        cliente_pk = request.POST.get("cliente", "")
        cliente = Tercero.objects.filter(pk=cliente_pk).first() if cliente_pk.isdigit() else None
        if not form.is_valid():
            html = render_to_string("presupuestos/_contacto_rapido.html",
                                    {"form_contacto": form}, request=request)  # fmt: skip
            return HttpResponse(html)
        contacto = form.save(commit=False)
        contacto.tercero = cliente
        contacto._change_reason = "Alta rápida desde un presupuesto"
        contacto = terceros.guardar_contacto(contacto, request.user)
        respuesta = render(request, "presupuestos/_selector_contacto.html",
                           _selector_contacto(cliente, contacto.pk, ""))  # fmt: skip
        respuesta["HX-Retarget"] = "#selector-contacto"
        respuesta["HX-Reswap"] = "outerHTML"
        respuesta["HX-Trigger"] = "cerrar-modal"
        return respuesta


# ── Editor de capítulos y líneas (HTMX) ────────────────────────────────────────


def _form_fila(objeto, usuario, datos=None):
    """Formulario de una fila con id propios («l12_unidad»): puede haber varias filas en
    edición a la vez."""
    forma = CapituloForm if isinstance(objeto, Capitulo) else LineaForm
    return forma(datos, instance=objeto, usuario=usuario,
                 auto_id=f"{servicios.clave(objeto)}_%s")  # fmt: skip


class EditorBase(ConPermiso, View):
    """Acciones sobre el árbol de la versión actual. Todas exigen poder editar presupuestos."""

    modulo = MODULO
    metodos_escritura = ("GET", "POST")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not edita_presupuestos(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def version(self, pk):
        self.presupuesto = get_object_or_404(Presupuesto, pk=pk)
        return self.presupuesto.version_actual

    def nodo_html(self, request, objeto, form):
        """Un nodo recién creado (sin hijos), con su fila en edición."""
        contexto = {"nodo": servicios.Nodo(objeto), "presupuesto": self.presupuesto,
                    "edita": True, "form_fila": form,
                    "ve_importes": puede(request.user, MODULO, "ver_importes")}  # fmt: skip
        return render_to_string("presupuestos/_nodo.html", contexto, request=request)

    @staticmethod
    def error(error):
        texto = " ".join(error.messages) if isinstance(error, ValidationError) else str(error)
        return HttpResponse(texto, status=422, content_type="text/plain; charset=utf-8")


class NodoNuevo(EditorBase):
    """Capítulo o línea nueva, dentro de un capítulo (al final) o detrás de otro elemento.
    Devuelve el nodo, la línea ya en edición."""

    def post(self, request, pk):
        version = self.version(pk)
        tipo = request.POST.get("tipo")
        try:
            dentro = request.POST.get("dentro", "")
            despues = request.POST.get("despues", "")
            dentro = servicios.de_clave(version, dentro) if dentro else None
            despues = servicios.de_clave(version, despues) if despues else None
            if dentro is not None and not isinstance(dentro, Capitulo):
                raise ValidationError("Solo se añade dentro de un capítulo.")
            if tipo == "capitulo":
                objeto = servicios.nuevo_capitulo(version, request.user, dentro_de=dentro,
                                                  despues_de=despues)  # fmt: skip
            else:
                objeto = servicios.nueva_linea(version, request.user, dentro_de=dentro,
                                               despues_de=despues)  # fmt: skip
        except ValidationError as error:
            return self.error(error)
        return HttpResponse(self.nodo_html(request, objeto, _form_fila(objeto, request.user)))


class Nodo(EditorBase):
    """GET: la fila (para cancelar una edición); con ?editar=1, el formulario. POST: guarda."""

    def get(self, request, pk, clave):
        version = self.version(pk)
        try:
            objeto = servicios.de_clave(version, clave)
        except ValidationError as error:
            return self.error(error)
        form = _form_fila(objeto, request.user) if request.GET.get("editar") else None
        return HttpResponse(self.fila_html(request, objeto, form))

    def post(self, request, pk, clave):
        version = self.version(pk)
        try:
            objeto = servicios.de_clave(version, clave)
        except ValidationError as error:
            return self.error(error)
        form = _form_fila(objeto, request.user, request.POST)
        aviso = ""
        if form.is_valid():
            try:
                if isinstance(objeto, Capitulo):
                    servicios.guardar_capitulo(form.save(commit=False), request.user)
                else:
                    partida = form.cleaned_data.get("partida")
                    guardada = servicios.guardar_linea(form.save(commit=False), request.user,
                                                       partida=partida)  # fmt: skip
                    aviso = guardada.aviso
            except ValidationError as error:
                form.add_error(None, error)
            else:
                objeto.refresh_from_db()
                return HttpResponse(self.fila_html(request, objeto, None, aviso))
        return HttpResponse(self.fila_html(request, objeto, form))

    def fila_html(self, request, objeto, form, aviso=""):
        contexto = {"objeto": objeto, "es_capitulo": isinstance(objeto, Capitulo),
                    "presupuesto": self.presupuesto, "edita": True, "form_fila": form,
                    "aviso": aviso, "clave": servicios.clave(objeto),
                    "ve_importes": puede(request.user, MODULO, "ver_importes"),
                    "ve_banco": puede_ver(request.user, "banco")}  # fmt: skip
        return render_to_string("presupuestos/_fila.html", contexto, request=request)


ACCIONES = {
    "arriba": lambda o, u: servicios.mover(o, "arriba", u),
    "abajo": lambda o, u: servicios.mover(o, "abajo", u),
    "sangrar": servicios.sangrar,
    "sacar": servicios.sacar,
    "borrar": servicios.borrar,
    "recuperar": servicios.recuperar,
}


class AccionNodo(EditorBase):
    """Subir, bajar, sangrar, sacar o borrar. Sin contenido si sale bien (la página mueve el
    nodo); 422 con el motivo si no se puede."""

    def post(self, request, pk, clave, accion):
        version = self.version(pk)
        if accion not in ACCIONES:
            return self.error("Acción desconocida.")
        try:
            ACCIONES[accion](servicios.de_clave(version, clave), request.user)
        except ValidationError as error:
            return self.error(error)
        return HttpResponse(status=204)


# ── Presupuestos de un tercero o de un contacto (para sus fichas) ──────────────


def presupuestos_de(*, cliente=None, contacto=None):
    filtro = Q()
    if cliente is not None:
        filtro &= Q(cliente=cliente)
    if contacto is not None:
        filtro &= Q(contacto=contacto)
    return presupuestos_con_lineas().filter(filtro).order_by(F("fecha").desc(), "-numero")
