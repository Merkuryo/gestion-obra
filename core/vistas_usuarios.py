"""Ajustes → Usuarios: altas, bajas y enlace para la contraseña; los roles de cada usuario y
sus permisos propios, que sustituyen a los de sus roles en lo que se personalice.

Solo para quien gestiona usuarios y roles (core.permisos.ConGestionRoles). La lógica está en
core/servicios.py y core/usuarios.py.
"""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.postgres.aggregates import StringAgg
from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from . import servicios, usuarios
from .formularios import PermisosUsuarioForm, UsuarioAltaForm, UsuarioPermisosForm
from .listas import Columna, preparar_lista
from .models import PermisosPropiosUsuario, PermisoUsuario, Rol
from .permisos import ACCIONES, ConGestionRoles

SESION_ENLACE = "enlace_contrasena"  # {usuario: pk, url}: se enseña una vez y se borra


def _estado(usuario):
    return ("Activo", "success") if usuario.is_active else ("De baja", "secondary")


def _personalizado(usuario):
    return ("Personalizados", "warning") if usuario.personalizado else None


COLUMNAS = [
    Columna("username", "Usuario"),
    Columna("first_name", "Nombre", valor=lambda u: u.get_full_name()),
    Columna("nombres_roles", "Roles", valor=lambda u: u.nombres_roles or "Sin rol"),
    Columna("personalizado", "Permisos", tipo="badge", valor=_personalizado, ordenable=False),
    Columna("is_active", "Estado", tipo="badge", valor=_estado),
]


def usuarios_con_resumen():
    propios = PermisosPropiosUsuario.objects.filter(usuario=OuterRef("pk")).exclude(
        ver_margenes="", ver_nominas="")  # fmt: skip
    return get_user_model().objects.annotate(
        nombres_roles=StringAgg("groups__name", ", ", order_by="groups__name", distinct=True),
        personalizado=Exists(PermisoUsuario.objects.filter(usuario=OuterRef("pk")))
        | Exists(propios),
    )  # fmt: skip


def resumen_por_roles(usuario):
    """{parte: texto} con lo que le dan sus roles activos en cada parte (sin lo personalizado)."""
    permisos = {}
    for rol in Rol.objects.filter(activo=True, grupo__user=usuario).prefetch_related("permisos"):
        for p in rol.permisos.all():
            permisos.setdefault(p.parte, []).append(p)
    resumen = {}
    for parte, lista in permisos.items():
        acciones = [texto for a, texto in ACCIONES.items() if any(getattr(p, a) for p in lista)]
        if not acciones:
            continue
        texto = ", ".join(acciones)
        if all(p.ambito == "asignadas" for p in lista):
            texto += " · solo las asignadas"
        resumen[parte] = texto
    return resumen


class ListaUsuarios(ConGestionRoles, View):
    def get(self, request):
        lista = preparar_lista(
            request,
            usuarios_con_resumen(),
            COLUMNAS,
            buscar_en=("username", "first_name", "last_name"),
            url_fila=lambda u: reverse("usuario", args=[u.pk]),
        )
        migas = [("Ajustes", "/ajustes/"), ("Usuarios", "")]
        return render(request, "core/usuarios_lista.html", {"lista": lista, "migas": migas})


class FichaUsuario(ConGestionRoles, View):
    """Roles del usuario, sus permisos propios (márgenes y nóminas) y las partes personalizadas."""

    def _pintar(self, request, usuario, form, permisos_form):
        url_lista = reverse("usuarios")
        ajuste = PermisosPropiosUsuario.objects.filter(usuario=usuario).first()
        personalizado = PermisoUsuario.objects.filter(usuario=usuario).exists() or bool(
            ajuste and (ajuste.ver_margenes or ajuste.ver_nominas))  # fmt: skip
        contexto = {
            "form": form, "permisos_form": permisos_form, "usuario_editado": usuario,
            "ajuste": ajuste, "personalizado": personalizado, "url_lista": url_lista,
            "enlace": _enlace_una_vez(request, usuario),
            "migas": [("Ajustes", "/ajustes/"), ("Usuarios", url_lista), (str(usuario), "")],
        }  # fmt: skip
        return render(request, "core/usuario_form.html", contexto)

    def get(self, request, pk):
        usuario = get_object_or_404(get_user_model(), pk=pk)
        propios, partes = servicios.permisos_de_usuario(usuario)
        datos = {c: getattr(usuario, c) for c in ("first_name", "last_name", "email")}
        form = UsuarioPermisosForm(
            initial={**datos, **propios, "roles": list(Rol.objects.filter(grupo__user=usuario))},
            usuario=request.user,
        )
        permisos_form = PermisosUsuarioForm(permisos=partes,
                                            segun_roles=resumen_por_roles(usuario))  # fmt: skip
        return self._pintar(request, usuario, form, permisos_form)

    def post(self, request, pk):
        usuario = get_object_or_404(get_user_model(), pk=pk)
        form = UsuarioPermisosForm(request.POST, usuario=request.user)
        permisos_form = PermisosUsuarioForm(request.POST, segun_roles=resumen_por_roles(usuario))
        if form.is_valid() and permisos_form.is_valid():
            datos = form.cleaned_data
            try:
                # Solo los datos que llegan (nombre, apellidos, correo)
                usuarios.guardar_datos(
                    usuario,
                    {
                        c: datos[c]
                        for c in ("first_name", "last_name", "email")
                        if c in request.POST
                    },
                    request.user,
                )
                servicios.guardar_permisos_usuario(
                    usuario,
                    set(datos["roles"]),
                    {c: datos[c] for c in ("ver_margenes", "ambito_margenes", "ver_nominas")},
                    permisos_form.como_dict(),
                    request.user,
                )
            except ValidationError as error:
                form.add_error(None, error.messages)
            else:
                messages.success(request, f"Permisos de «{usuario}» guardados.")
                return redirect("usuarios")
        return self._pintar(request, usuario, form, permisos_form)


def _enlace_una_vez(request, usuario):
    """El enlace para la contraseña que no se pudo mandar: se enseña una sola vez."""
    guardado = request.session.get(SESION_ENLACE)
    if guardado and guardado.get("usuario") == usuario.pk:
        del request.session[SESION_ENLACE]
        return guardado
    return None


def _mandar_enlace(request, usuario):
    envio = usuarios.enviar_enlace(usuario, request)
    if envio.enviado:
        messages.success(request, f"Enlace para la contraseña enviado a {usuario.email}.")
    else:
        request.session[SESION_ENLACE] = {"usuario": usuario.pk, "url": envio.url,
                                          "motivo": envio.motivo}  # fmt: skip


class AltaUsuario(ConGestionRoles, View):
    def _pintar(self, request, form):
        url_lista = reverse("usuarios")
        contexto = {"form": form, "url_lista": url_lista,
                    "migas": [("Ajustes", "/ajustes/"), ("Usuarios", url_lista),
                              ("Nuevo usuario", "")]}  # fmt: skip
        return render(request, "core/usuario_alta.html", contexto)

    def get(self, request):
        return self._pintar(request, UsuarioAltaForm(usuario=request.user))

    def post(self, request):
        form = UsuarioAltaForm(request.POST, usuario=request.user)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                nuevo = usuarios.crear_usuario(datos, datos["roles"], datos["is_active"],
                                               request.user)  # fmt: skip
            except ValidationError as error:
                form.add_error(None, error.messages)
            else:
                messages.success(request, f"Usuario «{nuevo.username}» dado de alta.")
                if nuevo.is_active:
                    _mandar_enlace(request, nuevo)
                return redirect("usuario", pk=nuevo.pk)
        return self._pintar(request, form)


class AccionUsuario(ConGestionRoles, View):
    """Dar de baja, reactivar y mandar el enlace para la contraseña."""

    http_method_names = ["post"]

    def post(self, request, pk, accion):
        usuario = get_object_or_404(get_user_model(), pk=pk)
        try:
            if accion == "baja":
                usuarios.desactivar(usuario, request.user)
                messages.success(request, f"«{usuario.username}» dado de baja: ya no puede "
                                          "entrar. Se conserva con su historial.")  # fmt: skip
            elif accion == "reactivar":
                usuarios.reactivar(usuario, request.user)
                messages.success(request, f"«{usuario.username}» reactivado.")
            elif accion == "enlace":
                _mandar_enlace(request, usuario)
            else:
                raise Http404
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        return redirect("usuario", pk=usuario.pk)
