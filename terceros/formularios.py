from django import forms
from django.core.validators import FileExtensionValidator

from condiciones.formularios import preparar_condiciones, preparar_condiciones_subcontrata
from condiciones.models import CAMPOS as CONDICIONES
from condiciones.models import CAMPOS_SUBCONTRATA
from core.formularios import FormularioBootstrap
from core.validadores import es_nif_cif_valido, normalizar_documento

from . import servicios
from .models import CARGOS_SUGERIDOS, Contacto, Tercero

MAX_CSV_MB = 5
CAMPOS_PROVEEDOR = ["prov_forma_pago", "prov_plazo_pago_dias", "prov_dias_pago_fijos"]


class TerceroForm(FormularioBootstrap, forms.ModelForm):
    grupos = [
        ("Datos", ["razon_social", "nombre_comercial", "nif", "es_cliente", "es_subcontrata",
                   "es_proveedor"]),
        ("Contacto y dirección", ["telefono", "email", "web", "direccion", "cp", "poblacion",
                                  "provincia"]),
        ("Condiciones como cliente", [*CONDICIONES, "notas_condiciones", "detalle_proforma"]),
        ("Condiciones como subcontrata", CAMPOS_SUBCONTRATA),
        ("Condiciones como proveedor", CAMPOS_PROVEEDOR),
        ("Notas", ["notas"]),
    ]  # fmt: skip

    class Meta:
        model = Tercero
        fields = ["razon_social", "nombre_comercial", "nif", "es_cliente", "es_subcontrata",
                  "es_proveedor", "telefono", "email", "web", "direccion", "cp", "poblacion",
                  "provincia", *CONDICIONES, "notas_condiciones", "detalle_proforma",
                  *CAMPOS_SUBCONTRATA, *CAMPOS_PROVEEDOR,
                  "notas"]  # fmt: skip
        widgets = {
            "notas_condiciones": forms.Textarea(attrs={"rows": 3}),
            "notas": forms.Textarea(attrs={"rows": 4}),
        }
        help_texts = {
            "es_cliente": "Sin código hasta que acepte su primer presupuesto (cliente potencial).",
            "es_subcontrata": "Recibe un código S### al guardar.",
            "es_proveedor": "Recibe un código PV### al guardar.",
            "notas_condiciones": "Lo que no cabe en las condiciones de arriba, en texto.",
        }

    def __init__(self, *args, solo_cliente=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.solo_cliente = solo_cliente
        # Condiciones vacías = heredan las de la empresa (se dice cuáles)
        preparar_condiciones(self, self.instance)
        preparar_condiciones_subcontrata(self)
        ayuda = "En los contratos manda la obra: ISP salvo obra sin ISP."
        self.fields["sub_regimen_iva"].help_text = ayuda
        # Sin elegir, se queda como está (en un alta, «solo totales»)
        self.fields["detalle_proforma"].required = False
        if solo_cliente:
            # Oficina técnica: clientes potenciales; los demás papeles, Gerencia y Administración
            self.initial["es_cliente"] = True
            for campo in ("es_cliente", "es_subcontrata", "es_proveedor"):
                self.fields[campo].disabled = True
            self.fields["es_cliente"].help_text = (
                "Puedes dar de alta y corregir clientes potenciales; los demás papeles los da "
                "Gerencia o Administración."
            )

    def clean_detalle_proforma(self):
        return self.cleaned_data.get("detalle_proforma") or (
            self.instance.detalle_proforma or Tercero.SOLO_TOTALES
        )

    def clean_prov_dias_pago_fijos(self):
        from condiciones.servicios import normalizar_dias_fijos

        try:
            return normalizar_dias_fijos(self.cleaned_data.get("prov_dias_pago_fijos", ""))
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error

    def clean_nif(self):
        nif = normalizar_documento(self.cleaned_data.get("nif", ""))
        if nif and not es_nif_cif_valido(nif):
            raise forms.ValidationError(f"NIF/CIF no válido: {nif}.")
        otro = servicios.duplicado_nif(nif, self.instance.pk)
        if otro is not None:
            raise forms.ValidationError(
                f"Ya está dado de alta: {otro} ({otro.nif}). Ábrelo en vez de duplicarlo."
            )
        return nif

    def clean(self):
        datos = super().clean()
        if not any(datos.get(c) for c in ("es_cliente", "es_subcontrata", "es_proveedor")):
            raise forms.ValidationError(
                "Marca al menos un papel: cliente, subcontrata o proveedor."
            )
        return datos


class ContactoForm(FormularioBootstrap, forms.ModelForm):
    grupos = [("Contacto", ["nombre", "tercero", "cargo", "telefono", "movil", "email", "notas"])]

    class Meta:
        model = Contacto
        fields = ["nombre", "tercero", "cargo", "telefono", "movil", "email", "notas"]
        widgets = {
            "cargo": forms.TextInput(attrs={"list": "cargos-sugeridos", "autocomplete": "off"}),
            "notas": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts = {"cargo": "Escribe o elige: " + ", ".join(CARGOS_SUGERIDOS).lower() + "…"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        campo = self.fields["tercero"]
        actual = self.instance.tercero_id if self.instance else None
        terceros = Tercero.objects.filter(activo=True)
        if actual:
            terceros = Tercero.objects.filter(pk=actual) | terceros
        if self.solo_lectura:  # solo se ve la suya: no enseñar la lista de terceros
            terceros = Tercero.objects.filter(pk=actual) if actual else Tercero.objects.none()
        campo.queryset = terceros.order_by("razon_social")
        campo.empty_label = "Sin empresa"


class ImportarContactosForm(FormularioBootstrap, forms.Form):
    fichero = forms.FileField(
        label="Fichero CSV",
        validators=[FileExtensionValidator(["csv", "txt"])],
        help_text=f"Exportado de la agenda de contactos o de una hoja de cálculo (máx. "
        f"{MAX_CSV_MB} MB). Separado por comas, punto y coma o tabuladores.",
    )

    def clean_fichero(self):
        fichero = self.cleaned_data["fichero"]
        if fichero.size > MAX_CSV_MB * 1024 * 1024:
            raise forms.ValidationError(f"El fichero pasa de {MAX_CSV_MB} MB.")
        return fichero
