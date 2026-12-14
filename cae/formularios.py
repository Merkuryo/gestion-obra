from django import forms
from django.core.exceptions import ValidationError

from core.campos import SelectorFichero
from core.formularios import FormularioBootstrap

from . import exportar
from .models import (
    DocumentoCAE,
    Maquina,
    PlantillaExportacionCAE,
    TipoDocumentoCAE,
    TrabajadorSubcontrata,
)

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
                  "bloquea_entrada", "para_estructura", "para_subcontratas", "solo_apto",
                  "orden", "activo"]  # fmt: skip


class MaquinaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Maquina
        fields = ["nombre", "identificador", "coste", "coste_por", "notas", "activa"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "coste_por" in self.fields:
            self.fields["coste_por"].required = False

    def clean_coste_por(self):
        return self.cleaned_data.get("coste_por") or "dia"


class TrabajadorForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = TrabajadorSubcontrata
        fields = ["nombre", "nif", "categoria", "notas", "activo"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:  # el alta, siempre en activo
            del self.fields["activo"]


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


class SubirEstadosForm(FormularioBootstrap, forms.Form):
    fichero = forms.FileField(
        label="Excel de estados de la plataforma",
        help_text="El que descargas a mano de la plataforma de CAE (.xlsx o .csv, hasta 10 MB).",
        widget=SelectorFichero(attrs={"accept": ".xlsx,.xlsm,.csv,.xls"}),
    )  # fmt: skip


class ColumnasEstadosForm(FormularioBootstrap, forms.Form):
    """Un desplegable por cabecera y, si hay columna con el nombre del documento, uno por cada
    nombre de la plataforma con nuestros tipos."""

    nombre = forms.CharField(
        label="Nombre para recordar estas columnas", required=False, max_length=120,
        help_text="Por ejemplo, el de la plataforma.",
    )  # fmt: skip

    def __init__(self, *args, cabeceras=(), opciones=(), nombres=(), tipos=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.cabeceras = list(cabeceras)
        self.nombres = list(nombres)
        for i, cabecera in enumerate(self.cabeceras):
            self.fields[f"c{i}"] = forms.ChoiceField(label=cabecera, choices=opciones,
                                                     required=False)  # fmt: skip
        elegir = [("", "No importar")] + [(str(t.pk), str(t)) for t in tipos]
        for i, nombre in enumerate(self.nombres):
            self.fields[f"t{i}"] = forms.ChoiceField(label=nombre, choices=elegir, required=False)
        for campo in self.fields.values():
            if isinstance(campo, forms.ChoiceField):
                campo.widget.attrs["class"] = "form-select form-select-sm"

    def campos_columnas(self):
        return [self[f"c{i}"] for i in range(len(self.cabeceras))]

    def campos_tipos(self):
        return [self[f"t{i}"] for i in range(len(self.nombres))]

    def columnas(self) -> dict:
        return {c: self.cleaned_data.get(f"c{i}") or "" for i, c in enumerate(self.cabeceras)}

    def tipos(self) -> dict:
        return {n: self.cleaned_data.get(f"t{i}") or "" for i, n in enumerate(self.nombres)}
