"""Registro de las llamadas por MCP: quién, qué herramienta, los argumentos resumidos y qué
pasó. Se guarda un año (`limpiar`, con el comando limpiar_registro_mcp)."""

import json
from datetime import timedelta

from django.utils import timezone

from .models import LlamadaMCP

LARGO_ARGUMENTOS = 500
LARGO_MENSAJE = 255
DIAS_REGISTRO = 365
OCULTAR = ("token", "clave", "password", "secreto")  # por si algún día llega algo así


def _corto(texto: str, largo: int) -> str:
    return texto if len(texto) <= largo else texto[: largo - 1] + "…"


def resumir(argumentos: dict) -> str:
    """Los argumentos en una línea, sin lo vacío ni nada que parezca secreto, recortados."""
    limpios = {}
    for clave, valor in (argumentos or {}).items():
        if valor in (None, "", [], {}):
            continue
        limpios[clave] = "(oculto)" if any(o in clave.lower() for o in OCULTAR) else valor
    texto = json.dumps(limpios, ensure_ascii=False, default=str, separators=(", ", ": "))
    return _corto(texto, LARGO_ARGUMENTOS)


def registrar(*, token, herramienta, argumentos, resultado, mensaje="", duracion_ms=0):
    return LlamadaMCP.objects.create(
        usuario=token.usuario if token else None, token=token, herramienta=herramienta[:60],
        argumentos=resumir(argumentos), resultado=resultado,
        mensaje=_corto(mensaje or "", LARGO_MENSAJE), duracion_ms=max(0, int(duracion_ms)),
    )  # fmt: skip


def limpiar(dias: int = DIAS_REGISTRO) -> int:
    """Borra las llamadas de hace más de `dias` días; devuelve cuántas."""
    borradas, _ = LlamadaMCP.objects.filter(
        creado_en__lt=timezone.now() - timedelta(days=dias)).delete()  # fmt: skip
    return borradas
