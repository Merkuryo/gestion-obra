from django import forms

from condiciones.formularios import preparar_condiciones
from condiciones.models import CAMPOS as CONDICIONES
from core.formularios import CampoMayusculas, ColorInput, FormularioBootstrap
from core.validadores import validar_logo

from .models import Empresa, Seccion

GRUPOS = [
    (
        "Identificación",
        [
            "razon_social",
            "nombre_comercial",
            "cif",
            "direccion",
            "cp",
            "poblacion",
            "provincia",
            "comunidad_autonoma",
            "telefono",
            "email",
            "web",
        ],
    ),
    ("Imagen y documentos", ["logo", "quitar_logo", "color_primario", "iban", "pie_legal"]),
    ("Códigos analíticos", ["ancho_cliente", "ancho_obra"]),
    (
        "Parámetros económicos",
        [
            "pct_desvio_defecto",
            "pct_desvio_tope",
            "jornada_horas",
            "dias_vacaciones_convenio",
            "recargo_festivos",
            "mes_revision_precios",
            "dias_seguimiento_firme",
            "dias_seguimiento_estudio",
            "dias_aviso_pago",
            "umbral_aviso_coste_hora",
            "coste_hora_manual",
        ],
    ),
    (
        "Presupuestos",
        ["validez_dias_defecto", "pct_financiero_defecto", "pct_estructura_subcontrata"],
    ),
    ("Condiciones por defecto", [*CONDICIONES, "tipo_iva"]),
    (
        "Subcontratas",
        [
            "pct_retencion_subcontratas",
            "meses_devolucion_subcontratas",
            "nivel_maximo_subcontratacion",
            "umbral_evaluacion",
        ],
    ),
    ("Documentación CAE", ["dias_aviso_cae"]),
]


class EmpresaForm(FormularioBootstrap, forms.ModelForm):
    def clean_dias_aviso_cae(self):
        from cae.servicios import leer_dias_aviso

        return leer_dias_aviso(self.cleaned_data.get("dias_aviso_cae"))

    # Sin esquema (www.demo.es) se interpreta como https
    web = forms.URLField(required=False, assume_scheme="https")
    quitar_logo = forms.BooleanField(required=False, label="Quitar el logo actual")

    grupos = GRUPOS

    class Meta:
        model = Empresa
        fields = [c for _, campos in GRUPOS for c in campos if c != "quitar_logo"]
        widgets = {
            "logo": forms.FileInput(attrs={"accept": ".png,.jpg,.jpeg,image/png,image/jpeg"}),
            "color_primario": ColorInput(),
            "pie_legal": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        preparar_condiciones(self, self.instance, obligatorias=True)
        self.fields["logo"].validators.append(validar_logo)
        self.fields["logo"].help_text = "PNG o JPG, máximo 2 MB. No se admite SVG."
        if not self.instance.logo:
            del self.fields["quitar_logo"]  # nada que quitar
        # Los anchos de código se eligen al instalar y quedan fijos: cambiarlos rompería la lectura
        # de los códigos ya asignados.
        # Un campo desactivado ignora lo que llegue en el POST y conserva el valor guardado.
        if self.instance.pk:
            for nombre in ("ancho_cliente", "ancho_obra"):
                self.fields[nombre].disabled = True
                self.fields[nombre].help_text = "Fijo tras la instalación."

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("quitar_logo") and self.files.get("logo"):
            self.add_error("quitar_logo", "Sube un logo nuevo o quita el actual, no las dos cosas.")
        return cleaned


class SeccionForm(FormularioBootstrap, forms.ModelForm):
    # Se escribe en mayúsculas (si llega en minúsculas se convierte). Inmutable tras crearla.
    codigo = CampoMayusculas(
        label="Código",
        max_length=4,
        help_text="Hasta 4 letras MAYÚSCULAS o números. No se puede cambiar después.",
        widget=forms.TextInput(attrs={"class": "text-uppercase", "autocomplete": "off"}),
    )

    # Las fases de avance (plantilla_fases) aún no tienen pantalla propia: se editan en el admin.
    class Meta:
        model = Seccion
        fields = ["codigo", "nombre", "pct_beneficio_defecto", "activa"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:  # un campo desactivado ignora el POST y conserva el valor guardado
            self.fields["codigo"].disabled = True
