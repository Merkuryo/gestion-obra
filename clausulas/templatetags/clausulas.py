"""Texto de las cláusulas: «**…**» en negrita (único formato) y variables resaltadas."""

import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()
NEGRITA = re.compile(r"\*\*(.+?)\*\*", re.S)
VARIABLE = re.compile(r"\{([a-z_]+)\}")


@register.filter
def clausula(texto):
    """Texto con su negrita, escapado (para la oferta y las pantallas)."""
    return mark_safe(NEGRITA.sub(r"<strong>\1</strong>", escape(texto or "")))


@register.filter
def clausula_con_variables(texto):
    """Como `clausula`, con las variables sin resolver resaltadas (para editar)."""
    html = NEGRITA.sub(r"<strong>\1</strong>", escape(texto or ""))
    return mark_safe(VARIABLE.sub(r"<code>{\1}</code>", html))
