from django import template

from importadores.pdf_cliente import es

register = template.Library()


@register.filter
def es_numero(valor, decimales=None):
    """Un número guardado como texto («3435.24») en formato español («3.435,24»). Con
    `decimales` (2 en importes y precios, 3 en mediciones), siempre con esos."""
    if valor in (None, ""):
        return ""
    return es(valor, None if decimales in (None, "") else int(decimales))
