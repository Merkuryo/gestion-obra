from django import forms

from core.campos import CamposComunes
from empresa.provincias import OPCIONES as OPCIONES_PROVINCIAS

from .models import Obra


class DestinoForm(CamposComunes, forms.Form):
    """Paso 1 del asistente: obra nueva (con sus datos) o una obra existente del cliente."""

    NUEVA, EXISTENTE = "nueva", "existente"
    destino = forms.ChoiceField(
        label="Las partidas van a", widget=forms.RadioSelect,
        choices=[(NUEVA, "Una obra nueva"), (EXISTENTE, "Una obra existente del cliente")],
    )  # fmt: skip
    obra_existente = forms.ModelChoiceField(
        label="Obra existente", queryset=Obra.objects.none(), required=False,
        empty_label="Elige la obra",
    )  # fmt: skip
    nombre = forms.CharField(label="Nombre de la obra", max_length=200, required=False)
    direccion = forms.CharField(label="Dirección", max_length=255, required=False)
    poblacion = forms.CharField(label="Población", max_length=100, required=False)
    provincia = forms.ChoiceField(label="Provincia", required=False,
                                  choices=[("", "—"), *OPCIONES_PROVINCIAS],
                                  help_text="Para sus festivos autonómicos.")  # fmt: skip

    def __init__(self, *args, obras=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["obra_existente"].queryset = Obra.objects.filter(
            pk__in=[o.pk for o in obras])  # fmt: skip
        if not obras:
            self.fields["destino"].choices = self.fields["destino"].choices[:1]
        for nombre, campo in self.fields.items():
            if nombre != "destino":
                clase = ("form-select" if nombre in ("obra_existente", "provincia")
                         else "form-control")  # fmt: skip
                campo.widget.attrs.setdefault("class", clase)

    def clean(self):
        datos = super().clean()
        if datos.get("destino") == self.EXISTENTE and not datos.get("obra_existente"):
            self.add_error("obra_existente", "Elige la obra.")
        if datos.get("destino") == self.NUEVA and not (datos.get("nombre") or "").strip():
            self.add_error("nombre", "Escribe el nombre de la obra.")
        return datos


class CodigosForm(forms.Form):
    """Paso 2: los códigos propuestos, que se pueden cambiar (p. ej. para seguir la numeración
    que ya tenía la empresa)."""

    codigo_cliente = forms.CharField(label="Código del cliente", max_length=6, required=False)
    sufijo_obra = forms.CharField(label="Número de obra del cliente", max_length=6,
                                  required=False)  # fmt: skip
    nivel_propio = forms.TypedChoiceField(
        label="Nuestro nivel en la subcontratación", coerce=int, initial=1, required=False,
        empty_value=1,
        choices=[(1, "1 · somos subcontrata de una constructora"),
                 (0, "0 · el cliente es la propiedad (somos el contratista principal)")],
        help_text="Para el Libro de Subcontratación; se puede cambiar después en el Libro.",
    )  # fmt: skip

    def __init__(self, *args, cliente_nuevo=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not cliente_nuevo:
            del self.fields["codigo_cliente"]
        for campo in self.fields.values():
            campo.widget.attrs.update({"class": "form-control", "inputmode": "numeric"})
        self.fields["nivel_propio"].widget.attrs = {"class": "form-select"}
