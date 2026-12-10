"""Pantallas de terceros y del banco de contactos. La lógica está en terceros/servicios.py e
importar.py; los permisos, en core/permisos.py:

- ver la parte «terceros»: listas y fichas;
- «editar»: altas y cambios de terceros, archivar y eliminar;
- «crear»: altas y cambios de contactos e importar contactos (Oficina técnica);
- con el ámbito «solo las asignadas» (Jefe de obra), solo los clientes y las personas de
  contacto de sus obras (`terceros_visibles`, `contactos_visibles`); el resto, 403.
"""

import uuid
from datetime import datetime, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.timezone import localtime
from django.views import View

from core import importaciones
from core.envio import filas_de_peticion
from core.listas import Columna, preparar_lista
from core.models import Importacion
from core.permisos import (
    ConPermiso,
    contactos_visibles,
    deshace_importacion,
    edita_contactos,
    edita_tercero,
    edita_terceros,
    puede,
    puede_ver,
    terceros_visibles,
    ve_contacto,
    ve_importacion,
    ve_tercero,
)

from . import importar, servicios
from .formularios import ContactoForm, ImportarContactosForm, TerceroForm
from .models import CARGOS_SUGERIDOS, Contacto, Tercero

MODULO = "terceros"
MIGAS = [("Terceros", "/terceros/")]
SESION_CSV = "importacion_contactos"
CADUCIDAD_IMPORTACION = timedelta(hours=3)
CAMPOS_FILA = ("accion", "empresa", "otra", "nombre", "nombre_propuesto")
PAPELES = {
    "clientes": ("Clientes", Q(es_cliente=True)),
    "subcontratas": ("Subcontratas", Q(es_subcontrata=True)),
    "proveedores": ("Proveedores", Q(es_proveedor=True)),
    "todos": ("Todos", Q()),
}


def _papeles(tercero):
    textos = []
    for _clave, nombre, codigo in tercero.papeles:
        textos.append(f"{nombre} {codigo}" if codigo else nombre)
    if tercero.cliente_potencial:
        textos[0] = "Cliente potencial"
    return " · ".join(textos)


def _tel(valor):
    return (valor, f"tel:{valor.replace(' ', '')}" if valor else "", "bi-telephone")


def _correo(valor):
    return (valor, f"mailto:{valor}" if valor else "", "bi-envelope")


def _archivado(objeto):
    return None if objeto.activo else ("Archivado", "secondary")


COLUMNAS_TERCEROS = [
    Columna("razon_social", "Razón social"),
    Columna("nombre_comercial", "Nombre comercial"),
    Columna("nif", "NIF/CIF"),
    Columna("papeles", "Papeles", ordenable=False, valor=_papeles),
    Columna("poblacion", "Población"),
    Columna("telefono", "Teléfono", tipo="enlace", valor=lambda t: _tel(t.telefono)),
    Columna("num_contactos", "Contactos", numerica=True, decimales=0),
    Columna("activo", "", ordenable=False, tipo="badge", valor=_archivado),
]


def _filtros_url(request, **cambios):
    datos = {k: v for k, v in request.GET.items() if k not in ("orden",)}
    datos.update(cambios)
    return "?" + urlencode({k: v for k, v in datos.items() if v})


class ListaTerceros(ConPermiso, View):
    modulo = MODULO

    def get(self, request):
        papel = request.GET.get("papel", "todos")
        if papel not in PAPELES:
            papel = "todos"
        archivados = request.GET.get("archivados") == "1"
        q = request.GET.get("q", "").strip()
        terceros = terceros_visibles(
            request.user, Tercero.objects.filter(PAPELES[papel][1], activo=not archivados)
        )
        terceros = servicios.buscar_sin_tildes(terceros, q, servicios.CAMPOS_TERCERO)
        terceros = terceros.annotate(num_contactos=Count("contactos", distinct=True))
        lista = preparar_lista(
            request, terceros, COLUMNAS_TERCEROS,
            url_fila=lambda t: reverse("terceros:tercero", args=[t.pk]),
        )  # fmt: skip
        contexto = {
            "lista": lista,
            "q": q,
            "papel": papel,
            "archivados": archivados,
            "crea_clientes": edita_tercero(request.user),
            "pestanas": [
                (clave, nombre, _filtros_url(request, papel=clave))
                for clave, (nombre, _) in PAPELES.items()
            ],  # fmt: skip
            "url_archivados": _filtros_url(request, archivados="" if archivados else "1"),
            "edita": edita_terceros(request.user),
            "migas": [("Terceros", "")],
        }
        return render(request, "terceros/terceros_lista.html", contexto)


class FichaTercero(ConPermiso, View):
    modulo = MODULO

    def _pintar(self, request, form, tercero):
        edita = edita_terceros(request.user)
        acciones = []
        if tercero and edita:
            if servicios.se_puede_eliminar(tercero):
                url = reverse("terceros:tercero_eliminar", args=[tercero.pk])
                acciones.append({"texto": "Eliminar", "icono": "bi-trash", "post": True,
                                 "clase": "btn-outline-danger", "url": url})  # fmt: skip
            acciones.append({
                "texto": "Archivar" if tercero.activo else "Recuperar",
                "icono": "bi-archive" if tercero.activo else "bi-arrow-counterclockwise",
                "post": True, "url": reverse("terceros:tercero_archivar", args=[tercero.pk]),
            })  # fmt: skip
        contactos = (
            contactos_visibles(request.user, tercero.contactos.order_by("-activo", "nombre"))
            if tercero
            else []
        )
        contexto = {
            "form": form,
            "tercero": tercero,
            "contactos": contactos,
            "presupuestos": _presupuestos(request, cliente=tercero) if tercero else None,
            "mapeo_excel": _mapeo_excel(request, tercero) if tercero else None,
            "crea_presupuestos": tercero is not None
            and tercero.es_cliente
            and puede(request.user, "presupuestos", "editar"),
            "acciones": acciones,
            "edita_contactos": edita_contactos(request.user),
            "url_lista": reverse("terceros:terceros"),
            "migas": [*MIGAS, (str(tercero or "Nuevo tercero"), "")],
        }
        return render(request, "terceros/tercero_form.html", contexto)

    def _form(self, request, tercero, datos=None, initial=None):
        """Con «editar», todo. Con solo «crear» (Oficina técnica), clientes potenciales: el
        papel queda fijo en cliente."""
        edita = edita_tercero(request.user, tercero)
        return TerceroForm(datos, instance=tercero, initial=initial, solo_lectura=not edita,
                           solo_cliente=edita and not edita_terceros(request.user),
                           usuario=request.user)  # fmt: skip

    def get(self, request, pk=None):
        tercero = get_object_or_404(Tercero, pk=pk) if pk else None
        if tercero is None and not edita_tercero(request.user):
            raise PermissionDenied
        if tercero is not None and not ve_tercero(request.user, tercero):
            raise PermissionDenied
        initial = {}
        papel = request.GET.get("papel")
        if tercero is None and papel in ("cliente", "subcontrata", "proveedor"):
            initial[f"es_{papel}"] = True
        return self._pintar(request, self._form(request, tercero, initial=initial), tercero)

    def post(self, request, pk=None):
        tercero = get_object_or_404(Tercero, pk=pk) if pk else None
        if not edita_tercero(request.user, tercero):
            raise PermissionDenied
        if tercero is not None and not ve_tercero(request.user, tercero):
            raise PermissionDenied
        form = self._form(request, tercero, request.POST)
        if form.is_valid():
            try:
                guardado = servicios.guardar_tercero(form.save(commit=False), request.user)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, f"{guardado} guardado.")
                return redirect("terceros:tercero", pk=guardado.pk)
        return self._pintar(request, form, tercero)


class AccionTercero(ConPermiso, View):
    """Archivar, recuperar o eliminar (POST)."""

    modulo = MODULO
    http_method_names = ["post"]
    accion = "archivar"

    def post(self, request, pk):
        if not edita_terceros(request.user):
            raise PermissionDenied
        tercero = get_object_or_404(Tercero, pk=pk)
        if self.accion == "eliminar":
            try:
                servicios.eliminar(tercero, request.user)
            except ValidationError as error:
                messages.warning(request, error.messages[0])
                return redirect("terceros:tercero", pk=pk)
            messages.success(request, f"{tercero} eliminado.")
            return redirect("terceros:terceros")
        servicios.archivar(tercero, request.user, activo=not tercero.activo)
        messages.success(request, f"{tercero} {'recuperado' if tercero.activo else 'archivado'}.")
        return redirect("terceros:tercero", pk=pk)


# ── Banco de contactos ─────────────────────────────────────────────────────────

COLUMNAS_CONTACTOS = [
    Columna("nombre", "Nombre"),
    Columna("cargo", "Cargo"),
    Columna("tercero__razon_social", "Empresa", valor=lambda c: c.tercero or "Sin empresa"),
    Columna("telefono", "Teléfono", tipo="enlace", valor=lambda c: _tel(c.telefono)),
    Columna("movil", "Móvil", tipo="enlace", valor=lambda c: _tel(c.movil)),
    Columna("email", "Correo", tipo="enlace", valor=lambda c: _correo(c.email)),
    Columna("activo", "", ordenable=False, tipo="badge", valor=_archivado),
]


def _mapeo_excel(request, tercero):
    """Las columnas de su Excel guardadas (None si no hay o no ve presupuestos)."""
    from presupuestos.vistas_documentos import mapeo_de

    return mapeo_de(tercero, request.user)


def _presupuestos(request, **filtro):
    """Los presupuestos de un cliente o de una persona de contacto, para su ficha (None si no
    puede ver presupuestos)."""
    from core.permisos import presupuestos_visibles
    from presupuestos.views import presupuestos_de

    if not puede_ver(request.user, "presupuestos"):
        return None
    return presupuestos_visibles(request.user, presupuestos_de(**filtro))


def filtrar_contactos(queryset, *, tercero=None, cargo="", q="", obra=""):
    """Filtros de la vista de contactos. `obra`: contactos de los presupuestos cuya obra
    prevista (nombre, dirección o población) o número contiene ese texto. Cuando existan las
    obras, también las suyas."""
    for palabra in obra.split():
        queryset = queryset.filter(
            Q(presupuestos__obra_prevista_nombre__unaccent__icontains=palabra)
            | Q(presupuestos__obra_prevista_direccion__unaccent__icontains=palabra)
            | Q(presupuestos__obra_prevista_poblacion__unaccent__icontains=palabra)
            | Q(presupuestos__numero__icontains=palabra)
        ).distinct()
    if tercero == "sin":
        queryset = queryset.filter(tercero__isnull=True)
    elif tercero:
        queryset = queryset.filter(tercero_id=tercero)
    if cargo:
        queryset = queryset.filter(cargo__unaccent__icontains=cargo)
    return servicios.buscar_sin_tildes(queryset, q, servicios.CAMPOS_CONTACTO)


class ListaContactos(ConPermiso, View):
    modulo = MODULO

    def get(self, request):
        archivados = request.GET.get("archivados") == "1"
        tercero = request.GET.get("tercero", "")
        tercero = tercero if tercero == "sin" or tercero.isdigit() else ""
        cargo = request.GET.get("cargo", "").strip()
        q = request.GET.get("q", "").strip()
        obra = request.GET.get("obra", "").strip()
        contactos = filtrar_contactos(
            contactos_visibles(
                request.user,
                Contacto.objects.select_related("tercero").filter(activo=not archivados),
            ),
            tercero=tercero, cargo=cargo, q=q, obra=obra,
        )  # fmt: skip
        lista = preparar_lista(
            request, contactos, COLUMNAS_CONTACTOS,
            url_fila=lambda c: reverse("terceros:contacto", args=[c.pk]),
        )  # fmt: skip
        contexto = {
            "lista": lista,
            "q": q,
            "cargo": cargo,
            "obra": obra,
            "tercero": tercero,
            "archivados": archivados,
            "terceros": terceros_visibles(
                request.user, Tercero.objects.filter(contactos__isnull=False).distinct()
            ).order_by("razon_social"),
            "cargos": CARGOS_SUGERIDOS,
            "url_archivados": _filtros_url(request, archivados="" if archivados else "1"),
            "edita": edita_contactos(request.user),
            "migas": [*MIGAS, ("Contactos", "")],
        }  # fmt: skip
        return render(request, "terceros/contactos_lista.html", contexto)


class FichaContacto(ConPermiso, View):
    modulo = MODULO

    def _pintar(self, request, form, contacto):
        acciones = []
        if contacto:
            if contacto.telefono or contacto.movil:
                numero = (contacto.movil or contacto.telefono).replace(" ", "")
                acciones.append({"texto": "Llamar", "icono": "bi-telephone",
                                 "url": f"tel:{numero}"})  # fmt: skip
            if contacto.email:
                acciones.append({"texto": "Escribir", "icono": "bi-envelope",
                                 "url": f"mailto:{contacto.email}"})  # fmt: skip
            if edita_terceros(request.user):
                if servicios.se_puede_eliminar(contacto):
                    acciones.append({"texto": "Eliminar", "icono": "bi-trash", "post": True,
                                     "clase": "btn-outline-danger",
                                     "url": reverse("terceros:contacto_eliminar",
                                                    args=[contacto.pk])})  # fmt: skip
                acciones.append({
                    "texto": "Archivar" if contacto.activo else "Recuperar",
                    "icono": "bi-archive" if contacto.activo else "bi-arrow-counterclockwise",
                    "post": True, "url": reverse("terceros:contacto_archivar", args=[contacto.pk]),
                })  # fmt: skip
        trayectoria = contacto.trayectoria() if contacto else []
        ids = {t.pk for t, _, _ in trayectoria if t}
        if contacto and contacto.tercero_id:
            ids.add(contacto.tercero_id)
        contexto = {
            "form": form,
            "contacto": contacto,
            "terceros_con_enlace": set(
                terceros_visibles(request.user, Tercero.objects.filter(pk__in=ids))
                .values_list("pk", flat=True)
            ),
            "presupuestos": _presupuestos(request, contacto=contacto) if contacto else None,
            "acciones": acciones,
            "trayectoria": trayectoria,
            "cargos": CARGOS_SUGERIDOS,
            "url_lista": reverse("terceros:contactos"),
            "migas": [*MIGAS, ("Contactos", reverse("terceros:contactos")),
                      (str(contacto or "Nuevo contacto"), "")],
        }  # fmt: skip
        return render(request, "terceros/contacto_form.html", contexto)

    def get(self, request, pk=None):
        contacto = (
            get_object_or_404(Contacto.objects.select_related("tercero"), pk=pk) if pk else None
        )
        edita = edita_contactos(request.user)
        if contacto is None and not edita:
            raise PermissionDenied
        if contacto is not None and not ve_contacto(request.user, contacto):
            raise PermissionDenied
        initial = {}
        if contacto is None and request.GET.get("tercero", "").isdigit():
            initial["tercero"] = request.GET["tercero"]
        form = ContactoForm(instance=contacto, initial=initial, solo_lectura=not edita,
                            usuario=request.user)  # fmt: skip
        return self._pintar(request, form, contacto)

    def post(self, request, pk=None):
        if not edita_contactos(request.user):
            raise PermissionDenied
        contacto = get_object_or_404(Contacto, pk=pk) if pk else None
        if contacto is not None and not ve_contacto(request.user, contacto):
            raise PermissionDenied
        form = ContactoForm(request.POST, instance=contacto, usuario=request.user)
        if form.is_valid():
            guardado = servicios.guardar_contacto(form.save(commit=False), request.user)
            messages.success(request, f"Contacto {guardado} guardado.")
            return redirect("terceros:contacto", pk=guardado.pk)
        return self._pintar(request, form, contacto)


class AccionContacto(ConPermiso, View):
    modulo = MODULO
    http_method_names = ["post"]
    accion = "archivar"

    def post(self, request, pk):
        if not edita_terceros(request.user):
            raise PermissionDenied
        contacto = get_object_or_404(Contacto, pk=pk)
        if self.accion == "eliminar":
            try:
                servicios.eliminar(contacto, request.user)
            except ValidationError as error:
                messages.warning(request, error.messages[0])
                return redirect("terceros:contacto", pk=pk)
            messages.success(request, f"Contacto {contacto} eliminado.")
            return redirect("terceros:contactos")
        servicios.archivar(contacto, request.user, activo=not contacto.activo)
        estado = "recuperado" if contacto.activo else "archivado"
        messages.success(request, f"Contacto {contacto} {estado}.")
        return redirect("terceros:contacto", pk=pk)


# ── Importar contactos de un CSV ───────────────────────────────────────────────


def _borrar_subida(request):
    datos = request.session.pop(SESION_CSV, None)
    if datos and default_storage.exists(datos["ruta"]):
        default_storage.delete(datos["ruta"])


def _estado(request):
    """El estado de la importación en curso (fichero subido y lo elegido en cada paso), o None
    si no hay o ha caducado."""
    estado = request.session.get(SESION_CSV)
    if not estado or not default_storage.exists(estado["ruta"]):
        return None
    creado = datetime.fromisoformat(estado.get("creado", "2000-01-01T00:00:00+00:00"))
    if timezone.now() - creado > CADUCIDAD_IMPORTACION:
        _borrar_subida(request)
        return None
    return estado


def _guardar_cambios(request, estado):
    """Guarda en la sesión lo que llega del paso que se estaba viendo («desde»). Con el script
    de envío por filas, de las filas y palabras solo llega lo que el usuario ha cambiado, en un
    campo JSON; sin él, todos los campos (y entonces vale tal cual)."""
    post = request.POST
    desde = post.get("desde")
    if desde == "columnas":
        mapeo = importar.mapeo_de_peticion(post)
        if mapeo is not None:
            estado["mapeo"] = mapeo
    elif desde == "empresas":
        estado["papel_nuevas"] = post.get("papel_nuevas", "cliente")
        cambios = filas_de_peticion(post, "candidatas")
        if cambios is None:  # todas las marcadas
            marcadas = [k.removeprefix("es:") for k in post if k.startswith("es:")]
            estado["empresas"] = {k: post.get(f"emp:{k}", "") for k in marcadas}
        else:
            empresas = dict(estado.get("empresas") or {})
            for clave, campos in cambios.items():
                if campos.get("es") == "on":
                    empresas[clave] = campos.get("emp", "")
                else:
                    empresas.pop(clave, None)
            estado["empresas"] = empresas
    elif desde == "contactos":
        cambios = filas_de_peticion(post, "filas")
        if cambios is None:  # todas las filas, campo a campo
            try:
                total = int(post.get("num_filas", 0))
            except ValueError:
                total = 0
            cambios = {str(i): {k: post[f"{k}_{i}"] for k in CAMPOS_FILA if f"{k}_{i}" in post}
                       for i in range(total)}  # fmt: skip
        ajustes = dict(estado.get("ajustes") or {})
        for clave, campos in cambios.items():
            if clave.isdigit():
                ajustes[clave] = {k: v for k, v in campos.items() if k in CAMPOS_FILA}
        estado["ajustes"] = ajustes
    request.session.modified = True


def _elecciones(estado):
    return {
        "mapeo": estado.get("mapeo"),
        "ajustes": {int(k): v for k, v in (estado.get("ajustes") or {}).items()},
        "empresas": estado.get("empresas"),
        "papel_nuevas": estado.get("papel_nuevas", "cliente"),
    }


class ImportarContactos(ConPermiso, View):
    """Subida del CSV → vista previa (mapeo, empresa y qué hacer por fila) → confirmación."""

    modulo = MODULO
    migas = [*MIGAS, ("Contactos", "/terceros/contactos/"), ("Importar CSV", "")]

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not edita_contactos(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return render(request, "terceros/importar_contactos.html",
                      {"form": ImportarContactosForm(), "migas": self.migas})  # fmt: skip

    def _pintar(self, request, vista):
        contexto = {"vista": vista, "papeles": importar.PAPELES_NUEVAS, "migas": self.migas}
        return render(request, "terceros/vista_previa_contactos.html", contexto)

    def _confirmar(self, request, contenido, estado):
        try:
            resumen = importar.importar_contactos(contenido, estado["fichero"], request.user,
                                                  **_elecciones(estado))  # fmt: skip
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            return None
        _borrar_subida(request)
        messages.success(request, (
            f"Contactos importados: {resumen.texto()}. Si algo no ha ido bien, puedes deshacer "
            f"la importación durante {importaciones.DIAS_PARA_DESHACER} días."
        ))  # fmt: skip
        return redirect("terceros:importacion", pk=resumen.importacion.pk)

    def post(self, request):
        if "cancelar" in request.POST:
            _borrar_subida(request)
            messages.info(request, "Importación cancelada; no se ha guardado nada.")
            return redirect("terceros:contactos")
        if "fichero" not in request.FILES:
            estado = _estado(request)
            if estado is None:
                messages.warning(request, "La subida ha caducado: vuelve a elegir el fichero.")
                return redirect("terceros:importar_contactos")
            with default_storage.open(estado["ruta"], "rb") as f:
                contenido = f.read()
            paso = request.POST.get("paso") or request.POST.get("desde") or "contactos"
            try:
                _guardar_cambios(request, estado)
            except ValidationError as error:
                messages.warning(request, " ".join(error.messages))
                paso = request.POST.get("desde") or paso
            else:
                if "confirmar" in request.POST:
                    respuesta = self._confirmar(request, contenido, estado)
                    if respuesta is not None:
                        return respuesta
            vista = importar.preparar_contactos(contenido, estado["fichero"], request.user,
                                                paso=paso, **_elecciones(estado))  # fmt: skip
            if vista.paso == "empresas":  # lo que se ve marcado pasa a ser lo elegido
                estado["empresas"] = {c.clave: c.nombre for c in vista.candidatas if c.elegida}
                request.session.modified = True
            return self._pintar(request, vista)

        form = ImportarContactosForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, "terceros/importar_contactos.html",
                          {"form": form, "migas": self.migas})  # fmt: skip
        fichero = form.cleaned_data["fichero"]
        contenido = fichero.read()
        _borrar_subida(request)
        ruta = default_storage.save(f"importaciones/contactos/{uuid.uuid4().hex}.csv",
                                    ContentFile(contenido))  # fmt: skip
        request.session[SESION_CSV] = {"ruta": ruta, "fichero": fichero.name,
                                       "creado": timezone.now().isoformat()}  # fmt: skip
        return self._pintar(request, importar.preparar_contactos(contenido, fichero.name,
                                                                 request.user))  # fmt: skip


# ── Importaciones de contactos: historial y deshacer ───────────────────────────


def _estado_importacion(importacion):
    if importacion.deshecha_en:
        return ("deshecha", "secondary")
    if importaciones.se_puede_deshacer(importacion):
        return ("se puede deshacer", "success")
    return ("fuera de plazo", "light")


COLUMNAS_IMPORTACIONES = [
    Columna("creado_en", "Fecha", valor=lambda i: date_format(localtime(i.creado_en),
                                                             "SHORT_DATETIME_FORMAT")),
    Columna("creado_por__username", "Quién", valor=lambda i: i.creado_por or "—"),
    Columna("fichero", "Fichero"),
    Columna("resumen", "Qué hizo", ordenable=False),
    Columna("deshecha_en", "", ordenable=False, tipo="badge", valor=_estado_importacion),
]  # fmt: skip


def _importaciones_visibles(usuario):
    importaciones_ = Importacion.objects.filter(tipo=Importacion.CONTACTOS)
    if not edita_terceros(usuario):
        importaciones_ = importaciones_.filter(creado_por=usuario)
    return importaciones_.select_related("creado_por")


class ListaImportaciones(ConPermiso, View):
    modulo = MODULO

    def get(self, request):
        if not edita_contactos(request.user):
            raise PermissionDenied
        lista = preparar_lista(
            request, _importaciones_visibles(request.user), COLUMNAS_IMPORTACIONES,
            buscar_en=("fichero",),
            url_fila=lambda i: reverse("terceros:importacion", args=[i.pk]),
        )  # fmt: skip
        contexto = {
            "lista": lista,
            "dias": importaciones.DIAS_PARA_DESHACER,
            "migas": [*MIGAS, ("Contactos", reverse("terceros:contactos")),
                      ("Importaciones", "")],
        }  # fmt: skip
        return render(request, "terceros/importaciones_lista.html", contexto)


class FichaImportacion(ConPermiso, View):
    """Lo que hizo una importación y, con confirmación, deshacerla."""

    modulo = MODULO

    def _importacion(self, request, pk):
        importacion = get_object_or_404(_importaciones_visibles(request.user), pk=pk)
        if not ve_importacion(request.user, importacion):
            raise PermissionDenied
        return importacion

    def get(self, request, pk):
        importacion = self._importacion(request, pk)
        estados = importaciones.estado(importacion)
        intactos = [s for s in estados if s.intacto]
        contexto = {
            "importacion": importacion,
            "estado": _estado_importacion(importacion),
            "plazo": importaciones.plazo(importacion),
            "se_puede": importaciones.se_puede_deshacer(importacion)
            and deshace_importacion(request.user, importacion) and bool(intactos),
            "se_borran": [s for s in intactos if s.elemento.accion == "creado"],
            "se_revierten": [s for s in intactos if s.elemento.accion == "unido"],
            "no_se_tocan": [s for s in estados if not s.intacto and not s.elemento.deshecho],
            "deshechos": [s for s in estados if s.elemento.deshecho],
            "migas": [*MIGAS, ("Contactos", reverse("terceros:contactos")),
                      ("Importaciones", reverse("terceros:importaciones")),
                      (str(importacion), "")],
        }  # fmt: skip
        return render(request, "terceros/importacion_ficha.html", contexto)

    def post(self, request, pk):
        importacion = self._importacion(request, pk)
        if not deshace_importacion(request.user, importacion):
            raise PermissionDenied
        if request.POST.get("confirmo") != "1":
            messages.warning(request, "Marca la casilla para confirmar que quieres deshacerla.")
            return redirect("terceros:importacion", pk=pk)
        try:
            resultado = importaciones.deshacer(importacion, request.user)
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
        else:
            messages.success(request, f"Importación deshecha: {resultado.texto()}.")
        return redirect("terceros:importacion", pk=pk)
