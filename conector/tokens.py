"""Tokens personales para conectar el asistente de IA del usuario por MCP.

El token se enseña una sola vez, al crearlo; en la base de datos solo queda su huella
(SHA-256: el token es aleatorio de 256 bits, no hace falta un hash lento) y su principio para
reconocerlo. Vale mientras no se revoque, no caduque y el usuario siga activo.
"""

import hashlib
import secrets
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import TokenPersonal

PREFIJO = "go_"
LARGO_VISIBLE = 8  # caracteres del token que se enseñan después del prefijo
ACTUALIZAR_USO_CADA = timedelta(minutes=1)


class TokenNoValido(Exception):
    """El token no sirve; el mensaje dice por qué, sin repetir el token."""

    def __init__(self, mensaje, token=None):
        super().__init__(mensaje)
        self.token = token  # el TokenPersonal, si existe (para el registro)


def huella(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


def _registrar(token, actor, motivo):
    if token._state.adding:
        token.creado_por = actor
    token.modificado_por = actor
    token._change_reason = motivo
    token._history_user = actor
    token.save()


@transaction.atomic
def crear(usuario, nombre: str, dias: int, actor) -> tuple[TokenPersonal, str]:
    """(token guardado, texto del token). El texto no se guarda: hay que enseñarlo ahora."""
    nombre = (nombre or "").strip()
    if not nombre:
        raise ValidationError("Ponle un nombre para reconocerlo (p. ej. «Portátil»).")
    if dias not in {d for d, _ in TokenPersonal.CADUCIDADES}:
        raise ValidationError("Elige una caducidad de la lista.")
    texto = PREFIJO + secrets.token_urlsafe(32)
    token = TokenPersonal(
        usuario=usuario, nombre=nombre[:100], prefijo=texto[: len(PREFIJO) + LARGO_VISIBLE],
        huella=huella(texto),
        caduca_en=timezone.now() + timedelta(days=dias) if dias else None,
    )  # fmt: skip
    _registrar(token, actor, "Token creado")
    return token, texto


@transaction.atomic
def revocar(token: TokenPersonal, actor) -> TokenPersonal:
    token = TokenPersonal.objects.select_for_update().get(pk=token.pk)
    if token.revocado_en is None:
        token.revocado_en, token.revocado_por = timezone.now(), actor
        _registrar(token, actor, "Token revocado")
    return token


def comprobar(texto: str | None) -> TokenPersonal:
    """El token activo con ese texto (con su usuario), o TokenNoValido con el motivo."""
    texto = (texto or "").strip()
    if not texto:
        raise TokenNoValido("Falta el token personal (créalo en tu perfil de la app).")
    token = (TokenPersonal.objects.select_related("usuario")
             .filter(huella=huella(texto)).first())  # fmt: skip
    if token is None:
        raise TokenNoValido("El token no es válido.")
    if token.estado == TokenPersonal.REVOCADO:
        raise TokenNoValido("El token está revocado: crea otro en tu perfil.", token)
    if token.estado == TokenPersonal.CADUCADO:
        raise TokenNoValido("El token ha caducado: crea otro en tu perfil.", token)
    if not token.usuario.is_active:
        raise TokenNoValido("El usuario del token está dado de baja.", token)
    return token


def marcar_uso(token: TokenPersonal):
    """Fecha de último uso, como mucho una vez por minuto y sin historial."""
    ahora = timezone.now()
    if token.ultimo_uso is None or ahora - token.ultimo_uso >= ACTUALIZAR_USO_CADA:
        TokenPersonal.objects.filter(pk=token.pk).update(ultimo_uso=ahora)
        token.ultimo_uso = ahora
