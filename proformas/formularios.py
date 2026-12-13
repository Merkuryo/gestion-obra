from django import forms

from core.campos import CamposComunes
from core.formularios import FormularioBootstrap
from obras.models import LineaContrato, Valorada

from .models import ProformaRecibida

FECHA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
FILAS_DETALLE = 8
MAX_MB = 20


class RecibidaForm(FormularioBootstrap, forms.ModelForm):
    """Alta de la proforma del cliente: los datos de su documento (con los de tu valorada y
    las condiciones de la obra como punto de partida)."""

    class Meta:
        model = ProformaRecibida
        fields = [
            "seccion",
            "numero_cliente",
            "fecha",
            "desde",
            "hasta",
            "documento",
            "base",
            "pct_retencion",
            "regimen_iva",
            "pct_iva",
            "valorada",
            "notas",
        ]
        widgets = {"fecha": FECHA, "desde": FECHA, "hasta": FECHA,
                   "notas": forms.Textarea(attrs={"rows": 2})}  # fmt: skip
        help_texts = {
            "valorada": "Tu valorada del mismo periodo (para el cruce; se puede elegir después).",
            "base": "La del documento del cliente.",
        }  # fmt: skip

    def __init__(self, *args, obra=None, secciones=(), **kwargs):
        super().__init__(*args, **kwargs)
        campo = self.fields["seccion"]
        pks = [s.pk for s in secciones if s is not None]
        campo.queryset = campo.queryset.filter(pk__in=pks)
        campo.required = None not in secciones
        if None in secciones:
            campo.empty_label = "Sin sección"
        self.fields["valorada"].queryset = Valorada.objects.filter(
            obra=obra, estado=Valorada.APROBADA
        ).select_related("periodo", "seccion")
        self.fields["valorada"].label_from_instance = lambda v: (
            f"Valorada {v.numero}{' ' + v.seccion.codigo if v.seccion_id else ''} ({v.periodo})"
        )
        self.fields["valorada"].required = False
        self.obra = obra

    def clean_documento(self):
        fichero = self.cleaned_data.get("documento")
        if fichero and hasattr(fichero, "size"):
            if not fichero.name.lower().endswith(".pdf"):
                raise forms.ValidationError("Sube el PDF de la proforma del cliente.")
            if fichero.size > MAX_MB * 1024 * 1024:
                raise forms.ValidationError(f"El PDF pasa de {MAX_MB} MB.")
        return fichero

    def clean(self):
        datos = super().clean()
        valorada = datos.get("valorada")
        if valorada and valorada.seccion_id != getattr(datos.get("seccion"), "pk", None):
            self.add_error("valorada", "La valorada es de otra sección.")
        return datos


class CruceForm(CamposComunes, forms.Form):
    valorada = forms.ModelChoiceField(label="Tu valorada del periodo",
                                      queryset=Valorada.objects.none(),
                                      empty_label="Elige la valorada")  # fmt: skip
    estado = forms.ChoiceField(label="Estado del cruce", choices=ProformaRecibida.ESTADOS_CRUCE)
    motivo = forms.CharField(label="Motivo", max_length=255, required=False,
                             help_text="Obligatorio si no es conforme.")  # fmt: skip
    notas = forms.CharField(label="Notas", required=False,
                            widget=forms.Textarea(attrs={"rows": 2}))  # fmt: skip

    def __init__(self, *args, proforma=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["valorada"].queryset = Valorada.objects.filter(
            obra=proforma.obra, seccion=proforma.seccion, estado=Valorada.APROBADA,
        ).select_related("periodo").order_by("-numero")  # fmt: skip
        self.fields["valorada"].label_from_instance = lambda v: f"Valorada {v.numero} ({v.periodo})"
        for nombre, campo in self.fields.items():
            clase = "form-select" if nombre in ("valorada", "estado") else "form-control"
            campo.widget.attrs.setdefault("class", clase)


def lineas_detalle(datos, obra) -> tuple[list, list[str]]:
    """Las filas del detalle por partida del formulario de alta: [(concepto, importe, línea)]
    y los errores. Filas vacías, fuera."""
    from core.numeros import numero_o_none

    lineas_obra = {str(linea.pk): linea for linea in LineaContrato.objects.filter(obra=obra)}
    filas, errores = [], []
    for i in range(FILAS_DETALLE):
        concepto = (datos.get(f"concepto_{i}") or "").strip()
        texto = (datos.get(f"importe_{i}") or "").strip()
        if not concepto and not texto:
            continue
        importe = numero_o_none(texto) if texto else None
        if not concepto or importe is None:
            errores.append(f"Fila {i + 1} del detalle: escribe el concepto y el importe.")
            continue
        filas.append((concepto, importe, lineas_obra.get(datos.get(f"linea_{i}") or "")))
    return filas, errores
