"""Campos de condiciones en los formularios: vacío = hereda, y se dice qué se hereda."""

from .models import CAMPOS
from .servicios import NOMBRES_ORIGEN, _texto, cadena, heredada


def preparar_condiciones(formulario, objeto, *, obligatorias=False):
    """En los campos de condiciones del formulario, el valor vacío dice qué se hereda
    («Hereda: Transferencia, de la empresa»). Con `obligatorias` (la empresa), vacío es «sin
    definir»."""
    niveles = None if obligatorias else cadena(objeto)
    for campo in CAMPOS:
        field = formulario.fields.get(campo)
        if field is None:
            continue
        if obligatorias:
            texto = "Sin definir"
        else:
            valor, origen = heredada(objeto, campo, niveles)
            texto = (f"Hereda: {_texto(campo, valor)}, {NOMBRES_ORIGEN[origen]}" if origen
                     else "Hereda: sin definir")  # fmt: skip
        if getattr(field, "choices", None):
            field.choices = [("", texto), *[(v, t) for v, t in field.choices if v != ""]]
        else:
            field.widget.attrs["placeholder"] = texto
    return formulario
