from django import forms
from django.core.exceptions import ValidationError

from core.formularios import FormularioBootstrap

from . import exportar
from .models import DocumentoCAE, Maquina, PlantillaExportacionCAE, TipoDocumentoCAE

FECHA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
APTO = [("", "—"), ("si", "Apto"), ("no", "No apto")]


class DocumentoForm(FormularioBootstrap, forms.ModelForm):
    """Alta de un documento de un titular: los tipos de su ámbito. La aptitud médica, solo
    apto / no apto y la fecha."""

    resultado = forms.ChoiceField(label="Aptitud", choices=APTO, required=False,
                                  help_text="Solo en la aptitud médica.")  # fmt: skip

    class Meta:
        model = DocumentoCAE
        fields = ["tipo", "fecha_expedicion", "fecha_caducidad", "archivo", "notas"]
        widgets = {"fecha_expedicion": FECHA, "fecha_caducidad": FECHA}
        help_texts = {"fecha_caducidad": "Vacía con validez en meses: se calcula desde la "
                                         "expedición."}  # fmt: skip

    def __init__(self, *args, ambito=None, **kwargs):
        super().__init__(*args, **kwargs)
        tipos = TipoDocumentoCAE.objects.filter(activo=True)
        if ambito:
            tipos = tipos.filter(aplica_a=ambito)
        self.fields["tipo"].queryset = tipos
        self.fields["fecha_caducidad"].required = False

    def clean(self):
        datos = super().clean()
        tipo = datos.get("tipo")
        resultado = datos.get("resultado")
        if tipo and tipo.solo_apto:
            if not resultado:
                self.add_error("resultado", "Di si es apto o no apto.")
            self.instance.apto = resultado == "si"
        elif resultado:
            self.add_error("resultado", "Solo la aptitud médica lleva apto o no apto.")
        return datos

    def _post_clean(self):
        # La caducidad calculada desde la expedición la pone el servicio antes de validar.
        tipo = self.cleaned_data.get("tipo")
        if (tipo and tipo.caduca and tipo.meses_validez and self.cleaned_data.get(
                "fecha_expedicion") and not self.cleaned_data.get("fecha_caducidad")):  # fmt: skip
            from .servicios import sumar_meses

            self.cleaned_data["fecha_caducidad"] = sumar_meses(
                self.cleaned_data["fecha_expedicion"], tipo.meses_validez)  # fmt: skip
        super()._post_clean()


class TipoForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = TipoDocumentoCAE
        fields = ["nombre", "aplica_a", "caduca", "meses_validez", "obligatorio",
                  "bloquea_entrada", "para_estructura", "solo_apto", "orden", "activo"]  # fmt: skip


class MaquinaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Maquina
        fields = ["nombre", "identificador", "notas", "activa"]


class PlantillaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = PlantillaExportacionCAE
        fields = ["nombre", "columnas", "por_defecto"]
        widgets = {"columnas": forms.Textarea(attrs={"rows": 10})}

    def clean_columnas(self):
        texto = self.cleaned_data["columnas"]
        columnas = exportar.leer_columnas(texto)
        malos = exportar.datos_desconocidos(columnas)
        if malos:
            raise ValidationError("Datos que no existen: " + ", ".join(malos) + ".")
        return texto
