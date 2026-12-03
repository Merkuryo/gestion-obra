from django import template

from importadores.pdf_cliente import es

register = template.Library()


@register.filter
def es_numero(valor):
    """Un número guardado como texto («3435.24») en formato español («3.435,24»)."""
    return "" if valor in (None, "") else es(valor)
