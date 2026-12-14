from django import forms

from core.formularios import FormularioBootstrap

from .models import CertificacionFinal, PrecioContradictorio

FECHA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class ContradictorioForm(FormularioBootstrap, forms.ModelForm):
    """Alta de un precio contradictorio (la partida nueva con su precio)."""

    class Meta:
        model = PrecioContradictorio
        fields = ["seccion", "codigo", "unidad", "descripcion", "precio", "medicion_estimada",
                  "justificacion"]  # fmt: skip
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 2}),
                   "justificacion": forms.Textarea(attrs={"rows": 2})}  # fmt: skip

    def __init__(self, *args, secciones=(), **kwargs):
        super().__init__(*args, **kwargs)
        campo = self.fields["seccion"]
        campo.queryset = campo.queryset.filter(pk__in=[s.pk for s in secciones if s])
        campo.required = None not in secciones
        if None in secciones:
            campo.empty_label = "Sin sección"


class AceptacionForm(forms.Form):
    fecha = forms.DateField(label="Aceptado por el cliente el", widget=FECHA)
    referencia = forms.CharField(label="Referencia", max_length=150,
                                 help_text="Documento, correo o persona del cliente.")  # fmt: skip


class CierreForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = CertificacionFinal
        fields = ["cierre_desviacion", "motivo_desviacion", "notas"]
        widgets = {"notas": forms.Textarea(attrs={"rows": 2})}


class DevolucionForm(forms.Form):
    clave = forms.CharField(widget=forms.HiddenInput)
    fecha = forms.DateField(widget=FECHA)
    importe = forms.CharField(max_length=20)
    nota = forms.CharField(max_length=255, required=False)
