"""Campos comunes de formulario que no dependen del idioma del navegador:

- **Números** (`CampoDecimal`, `CampoEntero`, con el widget `NumeroInput`): se escriben como
  texto con `inputmode="decimal"` (o `numeric`) y se leen con `core.numeros.leer_numero`
  (coma decimal siempre, punto si no hay ambigüedad, miles con punto al pegar). Un campo
  `type="number"` enseña y acepta los números según el idioma del navegador.
- **Ficheros** (`SelectorFichero`): botón «Elegir fichero» y el nombre del elegido o «Ningún
  fichero elegido», siempre en español (static/componentes/selector-fichero.js). El botón
  propio del navegador sale en su idioma.

`adaptar_campos(formulario)` cambia a estos los campos de números y ficheros de cualquier
formulario. `FormularioBootstrap` lo hace solo; los demás formularios heredan `CamposComunes`.
"""

from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from .numeros import leer_numero, para_editar


class NumeroInput(forms.TextInput):
    """Número como texto: se ve con coma decimal y el teclado del móvil es el numérico."""

    def __init__(self, attrs=None, entero=False):
        attrs = {"inputmode": "numeric" if entero else "decimal", "autocomplete": "off",
                 **(attrs or {})}  # fmt: skip
        for quitar in ("step", "min", "max"):
            attrs.pop(quitar, None)
        clase = attrs.get("class", "")
        if "cifra" not in clase.split():
            attrs["class"] = f"{clase} cifra".strip()
        super().__init__(attrs)

    def format_value(self, value):
        return para_editar(value) or None


class _LeeNumero:
    def _leer(self, value):
        if value in self.empty_values:
            return None
        if isinstance(value, (Decimal, int)) and not isinstance(value, bool):
            return Decimal(value)
        try:
            return leer_numero(value)
        except ValueError as error:
            raise ValidationError(str(error), code="invalid") from error

    def widget_attrs(self, widget):
        return {}  # sin step, min ni max: no es un campo type="number"


class CampoDecimal(_LeeNumero, forms.DecimalField):
    widget = NumeroInput

    def to_python(self, value):
        return self._leer(value)


class CampoEntero(_LeeNumero, forms.IntegerField):
    widget = NumeroInput

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", NumeroInput(entero=True))
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        numero = self._leer(value)
        if numero is None:
            return None
        if numero != numero.to_integral_value():
            raise ValidationError(f"«{value}» no es un número entero.", code="invalid")
        return int(numero)


class SelectorFichero(forms.FileInput):
    """Botón «Elegir fichero» y el nombre del fichero elegido, en español."""

    template_name = "componentes/_selector_fichero.html"
    sin_clases = True  # FormularioBootstrap no le pone form-control


def adaptar_campos(formulario):
    """Campos de números y ficheros del formulario → los comunes. Conserva etiqueta, ayuda,
    obligatoriedad, límites y validadores (se cambia la clase del campo, que no guarda nada
    más que su madre) y los atributos del widget."""
    for campo in formulario.fields.values():
        widget = campo.widget
        if isinstance(campo, (CampoDecimal, CampoEntero)):
            continue
        if isinstance(campo, forms.DecimalField):
            campo.__class__ = CampoDecimal
        elif isinstance(campo, forms.IntegerField):
            campo.__class__ = CampoEntero
        elif isinstance(campo, forms.FileField) and isinstance(widget, forms.FileInput):
            if not isinstance(widget, SelectorFichero):
                attrs = {k: v for k, v in widget.attrs.items() if k != "class"}
                campo.widget = SelectorFichero(attrs=attrs)
            continue
        else:
            continue
        if isinstance(widget, forms.NumberInput) or type(widget) is forms.TextInput:
            entero = isinstance(campo, CampoEntero)
            campo.widget = NumeroInput(attrs=dict(widget.attrs), entero=entero)
            campo.widget.is_required = campo.required


class CamposComunes:
    """Para formularios que no heredan FormularioBootstrap: números y ficheros comunes."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        adaptar_campos(self)
