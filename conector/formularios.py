from django import forms

from core.formularios import FormularioBootstrap

from .models import TokenPersonal


class TokenForm(FormularioBootstrap, forms.Form):
    nombre = forms.CharField(max_length=100, help_text="Para reconocerlo, p. ej. «Portátil».")
    dias = forms.TypedChoiceField(label="Caduca", choices=TokenPersonal.CADUCIDADES, coerce=int,
                                  initial=90)  # fmt: skip
