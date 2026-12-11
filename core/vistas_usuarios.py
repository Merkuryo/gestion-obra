"""Ajustes → Usuarios: los roles de cada usuario y sus permisos propios, que sustituyen a los de
sus roles en lo que se personalice.

Solo para quien gestiona usuarios y roles (core.permisos.ConGestionRoles). La lógica está en
core/servicios.py.
"""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.postgres.aggregates import StringAgg
from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from . import servicios
from .formularios import PermisosUsuarioForm, UsuarioPermisosForm
from .listas import Columna, preparar_lista
from .models import PermisosPropiosUsuario, PermisoUsuario, Rol
from .permisos import ACCIONES, ConGestionRoles


def _personalizado(usuario):
    return ("Personalizados", "warning") if usuario.personalizado else None


COLUMNAS = [
    Columna("username", "Usuario"),
    Columna("first_name", "Nombre", valor=lambda u: u.get_full_name()),
    Columna("nombres_roles", "Roles", valor=lambda u: u.nombres_roles or "Sin rol"),
    Columna("personalizado", "Permisos", tipo="badge", valor=_personalizado, ordenable=False),
]


def usuarios_con_resumen():
    propios = PermisosPropiosUsuario.objects.filter(usuario=OuterRef("pk")).exclude(
        ver_margenes="", ver_nominas="")  # fmt: skip
    return get_user_model().objects.filter(is_active=True).annotate(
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
            "migas": [("Ajustes", "/ajustes/"), ("Usuarios", url_lista), (str(usuario), "")],
        }  # fmt: skip
        return render(request, "core/usuario_form.html", contexto)

    def get(self, request, pk):
        usuario = get_object_or_404(get_user_model(), pk=pk, is_active=True)
        propios, partes = servicios.permisos_de_usuario(usuario)
        form = UsuarioPermisosForm(
            initial={**propios, "roles": list(Rol.objects.filter(grupo__user=usuario))},
            usuario=request.user,
        )
        permisos_form = PermisosUsuarioForm(permisos=partes,
                                            segun_roles=resumen_por_roles(usuario))  # fmt: skip
        return self._pintar(request, usuario, form, permisos_form)

    def post(self, request, pk):
        usuario = get_object_or_404(get_user_model(), pk=pk, is_active=True)
        form = UsuarioPermisosForm(request.POST, usuario=request.user)
        permisos_form = PermisosUsuarioForm(request.POST, segun_roles=resumen_por_roles(usuario))
        if form.is_valid() and permisos_form.is_valid():
            datos = form.cleaned_data
            try:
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
