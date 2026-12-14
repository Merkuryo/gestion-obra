from django import forms

from core.formularios import FormularioBootstrap
from core.permisos import solo_asignadas

from .models import PARTE_JORNADA, Fichaje

FECHA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
HORA = forms.TimeInput(attrs={"type": "time"}, format="%H:%M")


class FichajeForm(FormularioBootstrap, forms.ModelForm):
    """Un tramo del registro de jornada. Quien solo lleva sus obras elige una de ellas."""

    class Meta:
        model = Fichaje
        fields = ["personal", "fecha", "entrada", "salida", "obra", "nota"]
        widgets = {"fecha": FECHA, "entrada": HORA, "salida": HORA}

    def __init__(self, *args, personas=None, usuario=None, **kwargs):
        super().__init__(*args, usuario=usuario, **kwargs)
        from obras.models import Obra

        if personas is not None:
            self.fields["personal"].queryset = personas
        obras = Obra.objects.exclude(estado__in=("liquidada", "cerrada")).order_by("codigo")
        if usuario is not None and solo_asignadas(usuario, PARTE_JORNADA, "crear"):
            obras = obras.filter(asignados=usuario)
            self.fields["obra"].required = True
        self.fields["obra"].queryset = obras
