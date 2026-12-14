from django import forms

from core.formularios import FormularioBootstrap

from .models import AsignacionMaquina, AsignacionObra, AsignacionTrabajadorSubcontrata, Ausencia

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


class _EntradaForm(FormularioBootstrap, forms.ModelForm):
    motivo_sin_cae = forms.CharField(
        label="Motivo para dejarle entrar sin la documentación en regla", required=False,
        max_length=255, widget=forms.TextInput(),
    )  # fmt: skip
    campo = ""

    def __init__(self, *args, opciones=None, **kwargs):
        super().__init__(*args, **kwargs)
        if opciones is not None:
            self.fields[self.campo].queryset = opciones

    @property
    def titular(self):
        return self[self.campo]


class EntradaTrabajadorForm(_EntradaForm):
    campo = "trabajador"

    class Meta:
        model = AsignacionTrabajadorSubcontrata
        fields = ["trabajador", "desde", "hasta", "nota"]
        widgets = {"desde": FECHA, "hasta": FECHA}
        labels = {"trabajador": "Trabajador de subcontrata"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["trabajador"].label_from_instance = lambda t: f"{t} ({t.subcontrata})"


class EntradaMaquinaForm(_EntradaForm):
    campo = "maquina"

    class Meta:
        model = AsignacionMaquina
        fields = ["maquina", "desde", "hasta", "nota"]
        widgets = {"desde": FECHA, "hasta": FECHA}
