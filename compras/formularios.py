from django import forms

from core.formularios import FormularioBootstrap

from .models import MATERIAL, TIPOS_COSTE, Articulo, LineaPedido, TarifaProveedor

FECHA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class ArticuloForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Articulo
        fields = ["codigo", "descripcion", "unidad", "unidad_compra", "factor_compra",
                  "tipo_coste", "activo", "notas"]  # fmt: skip
        widgets = {"notas": forms.Textarea(attrs={"rows": 2})}


class TarifaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = TarifaProveedor
        fields = ["proveedor", "referencia", "precio", "desde", "hasta"]
        widgets = {"desde": FECHA, "hasta": FECHA}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "proveedor" in self.fields:
            self.fields["proveedor"].queryset = self.fields["proveedor"].queryset.filter(
                activo=True).order_by("razon_social")  # fmt: skip


class LineaPedidoForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = LineaPedido
        fields = ["articulo", "descripcion", "unidad", "cantidad", "precio", "tipo_coste",
                  "linea_contrato"]  # fmt: skip

    def __init__(self, *args, obra=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["descripcion"].required = False
        self.fields["unidad"].required = False
        if "precio" in self.fields:
            self.fields["precio"].required = False
            self.fields["precio"].help_text = "Vacío con artículo: el de su tarifa."
        self.fields["articulo"].queryset = Articulo.objects.filter(activo=True)
        if obra is not None:
            self.fields["linea_contrato"].queryset = obra.lineas.order_by("orden")
            self.fields["linea_contrato"].required = False
        self.fields["tipo_coste"].required = False
        self.fields["tipo_coste"].choices = [("", "Del artículo (o material)"),
                                             *TIPOS_COSTE]  # fmt: skip

    def clean(self):
        datos = super().clean()
        if not datos.get("tipo_coste"):
            articulo = datos.get("articulo")
            datos["tipo_coste"] = articulo.tipo_coste if articulo else MATERIAL
            self.instance.tipo_coste = datos["tipo_coste"]
        return datos


class ArchivoForm(FormularioBootstrap, forms.Form):
    """El escaneado de un albarán o de una factura (opcional)."""

    archivo = forms.FileField(label="Escaneado (opcional)", required=False)
