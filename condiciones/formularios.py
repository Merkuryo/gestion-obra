"""Campos de condiciones en los formularios: vacío = hereda, y se dice qué se hereda."""

from .models import CAMPOS, PREFIJO_SUBCONTRATA
from .servicios import NOMBRES_ORIGEN, _texto, cadena, heredada

# En el juego «como subcontrata», la retención y su devolución se heredan de los valores de la
# empresa para las subcontratas; el resto, de sus condiciones por defecto
DE_EMPRESA_PARA_SUBCONTRATAS = {
    "pct_retencion_garantia": "pct_retencion_subcontratas",
    "meses_devolucion_retencion": "meses_devolucion_subcontratas",
}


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


def condicion_subcontrata_heredada(campo: str):
    """Lo que hereda de la empresa el campo del juego «como subcontrata» (sin prefijo)."""
    from empresa.models import Empresa

    empresa = Empresa.actual()
    if empresa is None:
        return None
    return getattr(empresa, DE_EMPRESA_PARA_SUBCONTRATAS.get(campo, campo))


def preparar_condiciones_subcontrata(formulario):
    """Como `preparar_condiciones`, para el juego «como subcontrata» del tercero (`sub_…`),
    que hereda de la empresa."""
    for campo in CAMPOS:
        field = formulario.fields.get(PREFIJO_SUBCONTRATA + campo)
        if field is None:
            continue
        valor = condicion_subcontrata_heredada(campo)
        texto = (f"Hereda: {_texto(campo, valor)}, {NOMBRES_ORIGEN['empresa']}"
                 if valor not in (None, "") else "Hereda: sin definir")  # fmt: skip
        if getattr(field, "choices", None):
            field.choices = [("", texto), *[(v, t) for v, t in field.choices if v != ""]]
        else:
            field.widget.attrs["placeholder"] = texto
    return formulario
