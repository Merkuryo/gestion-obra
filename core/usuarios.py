"""Altas, bajas y contraseñas de los usuarios (Ajustes → Usuarios). Las vistas llaman aquí.

- Alta sin contraseña: el usuario la pone con un enlace (el restablecimiento de contraseña de
  Django), que se le manda por correo o, si no se puede, se enseña una vez en pantalla.
- Baja = desactivar, nunca borrar (se conserva su historial). Se puede reactivar.
- Las salvaguardas de core/servicios.py valen también aquí (y la del modelo, fuera de la app).
"""

from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .correo import remitente
from .servicios import _comprobar_salvaguardas, _gestores, guardar_permisos_usuario

CAMPOS_DATOS = ("first_name", "last_name", "username", "email")


def _guardar(usuario, actor, motivo):
    usuario._history_user = actor
    usuario._change_reason = motivo
    usuario.save()


@transaction.atomic
def crear_usuario(datos, roles, activo, actor):
    """Alta con nombre, apellidos, usuario, correo, roles y si está activo. Sin contraseña:
    se pone con `enviar_enlace`."""
    usuario = get_user_model()(**{c: datos.get(c, "") for c in CAMPOS_DATOS}, is_active=activo)
    usuario.set_unusable_password()
    _guardar(usuario, actor, "Alta")
    guardar_permisos_usuario(usuario, set(roles), {}, {}, actor)
    return usuario


@transaction.atomic
def guardar_datos(usuario, datos, actor):
    """Nombre, apellidos y correo (el nombre de usuario no cambia)."""
    cambios = {c: datos[c] for c in ("first_name", "last_name", "email")
               if c in datos and getattr(usuario, c) != datos[c]}  # fmt: skip
    if cambios:
        for campo, valor in cambios.items():
            setattr(usuario, campo, valor)
        _guardar(usuario, actor, None)
    return usuario


@transaction.atomic
def desactivar(usuario, actor):
    """Baja: el usuario ya no entra, pero se conserva con su historial."""
    if usuario.pk == actor.pk:
        raise ValidationError("No puedes darte de baja a ti mismo.")
    if not usuario.is_active:
        return usuario
    gestores_antes = _gestores()
    usuario.is_active = False
    _guardar(usuario, actor, "Baja")
    _comprobar_salvaguardas(actor, gestores_antes)
    return usuario


@transaction.atomic
def reactivar(usuario, actor):
    if not usuario.is_active:
        usuario.is_active = True
        _guardar(usuario, actor, "Reactivado")
    return usuario


def enlace(usuario, request) -> str:
    """Enlace para poner la contraseña (caduca según PASSWORD_RESET_TIMEOUT; deja de valer en
    cuanto se usa o cambia la contraseña)."""
    ruta = reverse("password_reset_confirm", kwargs={
        "uidb64": urlsafe_base64_encode(force_bytes(usuario.pk)),
        "token": default_token_generator.make_token(usuario)})  # fmt: skip
    base = getattr(settings, "URL_APLICACION", "").rstrip("/")
    return f"{base}{ruta}" if base else request.build_absolute_uri(ruta)


@dataclass
class EnvioEnlace:
    enviado: bool  # por correo
    url: str  # para enseñarlo una vez si no se ha podido mandar
    motivo: str = ""  # por qué no se ha mandado


def enviar_enlace(usuario, request) -> EnvioEnlace:
    """Manda por correo el enlace para poner o cambiar la contraseña. Sin correo configurado,
    sin dirección o si falla el envío, devuelve el enlace para enseñarlo una vez."""
    if not usuario.is_active:
        raise ValidationError("El usuario está dado de baja: reactívalo antes.")
    url = enlace(usuario, request)
    if not getattr(settings, "CORREO_CONFIGURADO", True):
        return EnvioEnlace(False, url, "No hay correo configurado.")
    if not usuario.email:
        return EnvioEnlace(False, url, "El usuario no tiene correo.")
    from empresa.models import Empresa

    empresa = Empresa.objects.first()
    contexto = {"usuario": usuario, "url": url, "empresa": empresa,
                "dias": settings.PASSWORD_RESET_TIMEOUT // 86400}  # fmt: skip
    try:
        send_mail(
            f"Tu contraseña de {empresa or 'gestión de obra'}",
            render_to_string("core/correo_contrasena.txt", contexto),
            remitente(),
            [usuario.email],
        )
    except OSError:
        return EnvioEnlace(False, url, "No se ha podido enviar el correo.")
    return EnvioEnlace(True, url)
