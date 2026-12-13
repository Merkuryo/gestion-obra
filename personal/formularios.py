from django import forms

from core.formularios import FormularioBootstrap

from .models import AsignacionObra, Ausencia

FECHA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class AusenciaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Ausencia
        fields = ["tipo", "desde", "hasta", "nota"]
        widgets = {"desde": FECHA, "hasta": FECHA}


class AsignacionForm(FormularioBootstrap, forms.ModelForm):
    """Alta de una asignación desde la obra: persona, fechas y nota. Si le falta documentación
    que bloquea, se vuelve a enseñar con el motivo para confirmarla."""

    motivo_sin_cae = forms.CharField(
        label="Motivo para asignarla sin la documentación en regla", required=False,
        max_length=255, widget=forms.TextInput(),
    )  # fmt: skip

    class Meta:
        model = AsignacionObra
        fields = ["personal", "desde", "hasta", "nota"]
        widgets = {"desde": FECHA, "hasta": FECHA}

    def __init__(self, *args, personas=None, **kwargs):
        super().__init__(*args, **kwargs)
        if personas is not None:
            self.fields["personal"].queryset = personas


class CambioAsignacionForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = AsignacionObra
        fields = ["desde", "hasta", "nota"]
        widgets = {"desde": FECHA, "hasta": FECHA}
