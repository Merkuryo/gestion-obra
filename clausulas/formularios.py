from django import forms

from core.formularios import FormularioBootstrap

from .models import CategoriaClausula, Clausula


class ClausulaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Clausula
        fields = ["categoria", "texto", "seccion", "tipo_presupuesto", "por_defecto", "activa"]
        widgets = {"texto": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        campo = self.fields["categoria"]
        actual = getattr(self.instance, "categoria_id", None)
        campo.queryset = CategoriaClausula.objects.filter(activa=True) | (
            CategoriaClausula.objects.filter(pk=actual))  # fmt: skip


class CategoriaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = CategoriaClausula
        fields = ["nombre", "activa"]
