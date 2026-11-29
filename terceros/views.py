"""Pantallas de terceros y del banco de contactos. La lógica está en terceros/servicios.py e
importar.py; los permisos, en core/permisos.py:

- ver la parte «terceros»: listas y fichas;
- «editar»: altas y cambios de terceros, archivar y eliminar;
- «crear»: altas y cambios de contactos e importar contactos (Oficina técnica y Jefe de obra).
"""

import uuid
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.listas import Columna, preparar_lista
from core.permisos import ConPermiso, edita_contactos, edita_tercero, edita_terceros
from core.textos import contar

from . import importar, servicios
from .formularios import ContactoForm, ImportarContactosForm, TerceroForm
from .models import CARGOS_SUGERIDOS, Contacto, Tercero

MODULO = "terceros"
MIGAS = [("Terceros", "/terceros/")]
SESION_CSV = "importacion_contactos"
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
        terceros = Tercero.objects.filter(PAPELES[papel][1], activo=not archivados)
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
        contactos = tercero.contactos.order_by("-activo", "nombre") if tercero else []
        contexto = {
            "form": form,
            "tercero": tercero,
            "contactos": contactos,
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
        initial = {}
        papel = request.GET.get("papel")
        if tercero is None and papel in ("cliente", "subcontrata", "proveedor"):
            initial[f"es_{papel}"] = True
        return self._pintar(request, self._form(request, tercero, initial=initial), tercero)

    def post(self, request, pk=None):
        tercero = get_object_or_404(Tercero, pk=pk) if pk else None
        if not edita_tercero(request.user, tercero):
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
    Columna("email", "Email", tipo="enlace", valor=lambda c: _correo(c.email)),
    Columna("activo", "", ordenable=False, tipo="badge", valor=_archivado),
]


def filtrar_contactos(queryset, *, tercero=None, cargo="", q=""):
    """Filtros de la vista de contactos. Cuando existan presupuestos y obras se añadirán aquí
    los filtros por presupuesto u obra prevista y por obra (contactos que los llevan)."""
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
        contactos = filtrar_contactos(
            Contacto.objects.select_related("tercero").filter(activo=not archivados),
            tercero=tercero, cargo=cargo, q=q,
        )  # fmt: skip
        lista = preparar_lista(
            request, contactos, COLUMNAS_CONTACTOS,
            url_fila=lambda c: reverse("terceros:contacto", args=[c.pk]),
        )  # fmt: skip
        contexto = {
            "lista": lista,
            "q": q,
            "cargo": cargo,
            "tercero": tercero,
            "archivados": archivados,
            "terceros": Tercero.objects.filter(contactos__isnull=False).distinct()
            .order_by("razon_social"),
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
        contexto = {
            "form": form,
            "contacto": contacto,
            "acciones": acciones,
            "trayectoria": contacto.trayectoria() if contacto else [],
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


def _elecciones(request):
    post = request.POST
    try:
        total = int(post.get("num_filas", 0))
    except ValueError:
        total = 0
    campos = ("accion", "empresa", "nombre", "nombre_propuesto")
    ajustes = {i: {k: post[f"{k}_{i}"] for k in campos if f"{k}_{i}" in post} for i in range(total)}
    # Lo elegido para todos los contactos de una empresa detectada: «grupo:<clave>»
    grupos = {k.removeprefix("grupo:"): v for k, v in post.items() if k.startswith("grupo:")}
    # Variantes que el usuario separa y nombre con el que se crea la empresa de un grupo
    separar = [k.removeprefix("separar:") for k in post if k.startswith("separar:")]
    nombres = {k.removeprefix("nombre_grupo:"): v for k, v in post.items()
               if k.startswith("nombre_grupo:")}  # fmt: skip
    return {
        "mapeo": importar.mapeo_de_peticion(post),
        "ajustes": ajustes,
        "grupos": grupos,
        "separar": separar,
        "nombres_grupo": nombres,
        "papel_nuevas": post.get("papel_nuevas", "cliente"),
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

    def post(self, request):
        if "cancelar" in request.POST:
            _borrar_subida(request)
            messages.info(request, "Importación cancelada; no se ha guardado nada.")
            return redirect("terceros:contactos")
        if "confirmar" in request.POST or "recalcular" in request.POST:
            datos = request.session.get(SESION_CSV)
            if not datos or not default_storage.exists(datos["ruta"]):
                messages.warning(request, "La subida ha caducado: vuelve a elegir el fichero.")
                return redirect("terceros:importar_contactos")
            with default_storage.open(datos["ruta"], "rb") as f:
                contenido = f.read()
            elecciones = _elecciones(request)
            if "recalcular" in request.POST:
                vista = importar.preparar_contactos(contenido, datos["fichero"], request.user,
                                                    **elecciones)  # fmt: skip
                return self._pintar(request, vista)
            try:
                resumen = importar.importar_contactos(contenido, datos["fichero"], request.user,
                                                      **elecciones)  # fmt: skip
            except ValidationError:
                vista = importar.preparar_contactos(contenido, datos["fichero"], request.user,
                                                    **elecciones)  # fmt: skip
                return self._pintar(request, vista)
            _borrar_subida(request)
            messages.success(request, (
                f"Contactos importados: {contar(resumen.creados, 'nuevo', 'nuevos')}, "
                f"{contar(resumen.unidos, 'unido', 'unidos')} a los que ya había, "
                f"{contar(resumen.omitidos, 'omitido', 'omitidos')} y "
                f"{contar(resumen.empresas, 'empresa nueva', 'empresas nuevas')}."
            ))  # fmt: skip
            return redirect("terceros:contactos")

        form = ImportarContactosForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, "terceros/importar_contactos.html",
                          {"form": form, "migas": self.migas})  # fmt: skip
        fichero = form.cleaned_data["fichero"]
        contenido = fichero.read()
        _borrar_subida(request)
        ruta = default_storage.save(f"importaciones/contactos/{uuid.uuid4().hex}.csv",
                                    ContentFile(contenido))  # fmt: skip
        request.session[SESION_CSV] = {"ruta": ruta, "fichero": fichero.name}
        return self._pintar(request, importar.preparar_contactos(contenido, fichero.name,
                                                                 request.user))  # fmt: skip
