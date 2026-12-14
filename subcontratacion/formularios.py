from django import forms

from core.formularios import FormularioBootstrap
from terceros.models import Tercero

from .models import CAMPOS_LIBRO, ContratoSubcontrata

FECHA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class NuevoContratoForm(forms.Form):
    """Desde la ficha de la obra: sección (las que tienen líneas de contrato) y subcontrata."""

    seccion = forms.ChoiceField(label="Sección", required=False)
    subcontrata = forms.ModelChoiceField(
        label="Subcontrata", empty_label="Elige la subcontrata",
        queryset=Tercero.objects.filter(es_subcontrata=True, activo=True).order_by(
            "razon_social"),
    )  # fmt: skip

    def __init__(self, *args, secciones=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["seccion"].choices = [
            ("" if s is None else str(s.pk), "Sin sección" if s is None else str(s))
            for s in secciones]  # fmt: skip
        self.fields["seccion"].widget.attrs["class"] = "form-select"
        self.fields["subcontrata"].widget.attrs["class"] = "form-select"
        self.fields["subcontrata"].label_from_instance = lambda t: (
            f"{t.codigo_subcontrata} {t}".strip()
        )


class DatosLibroForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = ContratoSubcontrata
        fields = CAMPOS_LIBRO
        widgets = {"fecha_plan_seguridad": FECHA, "fecha_instrucciones_seguridad": FECHA}


class ContratoForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = ContratoSubcontrata
        fields = ["pct_retencion", "meses_devolucion", "regimen_iva", "forma_pago",
                  "plazo_pago_dias", "comitente", "notas"]  # fmt: skip
        widgets = {"notas": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "comitente" in self.fields:
            contrato = self.instance
            otros = ContratoSubcontrata.objects.filter(obra_id=contrato.obra_id).exclude(
                estado=ContratoSubcontrata.ANULADO).exclude(pk=contrato.pk)  # fmt: skip
            self.fields["comitente"].queryset = otros.select_related("subcontrata", "obra")
            self.fields["comitente"].empty_label = "Nosotros"
