from decimal import Decimal

from django import forms
from django.core.validators import FileExtensionValidator
from django.forms import inlineformset_factory
from django.urls import reverse

from catalogos.formularios import CampoPartida
from condiciones.formularios import preparar_condiciones
from condiciones.models import CAMPOS as CONDICIONES
from core.campos import CamposComunes, SelectorFichero
from core.formularios import FormularioBootstrap
from importadores.bc3_cliente import es_bc3
from importadores.excel_cliente import tipo_de_fichero
from importadores.pdf_fichero import es_pdf
from terceros.models import Contacto, Tercero

from .models import (
    Capitulo,
    ContactoSeguimiento,
    DocumentoCliente,
    Linea,
    Presupuesto,
    RecursoLinea,
)

CABECERA = ["tipo", "seccion", "cliente", "contacto", "obra_prevista_nombre",
            "obra_prevista_direccion", "obra_prevista_poblacion", "licitacion", "responsable",
            "validez_dias", "pct_financiero", "tipo_iva", "notas"]  # fmt: skip


def nombre_usuario(usuario) -> str:
    return usuario.get_full_name() or usuario.username


def responsables(actual_id=None):
    """Usuarios activos que pueden llevar presupuestos (los editan), más el que ya lo lleva."""

    from core.permisos import usuarios_que_pueden

    return usuarios_que_pueden("presupuestos", "editar", incluir=actual_id).order_by(
        "first_name", "username")  # fmt: skip


class PresupuestoForm(FormularioBootstrap, forms.ModelForm):
    """Cabecera del presupuesto y condiciones especiales de la obra prevista (vacías =
    heredan del cliente y de la empresa)."""

    asignar_contacto = forms.BooleanField(required=False, label="Asignarlo a este cliente")
    grupos = [("Cabecera", CABECERA), ("Condiciones de la obra", list(CONDICIONES))]

    class Meta:
        model = Presupuesto
        fields = [*CABECERA, *CONDICIONES]
        widgets = {"notas": forms.Textarea(attrs={"rows": 2})}
        help_texts = {
            "validez_dias": "Copiada de la empresa al crearlo.",
            "pct_financiero": "Copiado de la empresa al crearlo; se aplica al valorar.",
            "tipo_iva": "Copiado de la empresa al crearlo; pasa a la obra al aceptarlo.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        clientes = Tercero.objects.filter(activo=True, es_cliente=True)
        actual = self.instance.cliente_id
        if actual:
            clientes = clientes | Tercero.objects.filter(pk=actual)
        self.fields["cliente"].queryset = clientes.order_by("razon_social")
        self.fields["cliente"].empty_label = "Elige el cliente"
        self.fields["contacto"].queryset = Contacto.objects.filter(activo=True) | (
            Contacto.objects.filter(pk=self.instance.contacto_id)
        )
        self.fields["tipo"].choices = [("", "Elige: estudio u obra en firme"), *Presupuesto.TIPOS]
        self.fields["responsable"].queryset = responsables(self.instance.responsable_id)
        self.fields["responsable"].empty_label = "Quien lo crea"
        self.fields["responsable"].label_from_instance = nombre_usuario
        if self.instance.pk is None:
            for campo in ("validez_dias", "pct_financiero"):
                self.fields[campo].required = False
        self.fields["tipo_iva"].choices = [c for c in self.fields["tipo_iva"].choices if c[0]]
        if self.instance.pk is None:
            self.fields["tipo_iva"].choices = [
                ("", "El de la empresa"),
                *self.fields["tipo_iva"].choices,
            ]
        cliente = self._cliente_elegido()
        referencia = Presupuesto(cliente=cliente) if cliente else Presupuesto()
        preparar_condiciones(self, referencia)
        # Al cambiar el cliente se recargan las personas de contacto (HTMX)
        self.fields["cliente"].widget.attrs.update({
            "hx-get": reverse("presupuestos:selector_contacto"),
            "hx-trigger": "change, cliente-cambiado from:body",
            "hx-target": "#selector-contacto", "hx-swap": "outerHTML",
            "hx-include": "#id_cliente, #contacto-q, #id_contacto",
        })  # fmt: skip

    @property
    def campos_condiciones(self):
        return [self[campo] for campo in CONDICIONES]

    def _cliente_elegido(self):
        """El cliente que se ve elegido: el enviado, el de la dirección (?cliente=) o el del
        presupuesto."""
        if self.is_bound:
            valor = self.data.get(self.add_prefix("cliente"))
        else:
            valor = self.initial.get("cliente") or self.instance.cliente_id
        if not valor or not str(valor).isdigit():
            return None
        if self.instance.cliente_id and int(valor) == self.instance.cliente_id:
            return self.instance.cliente
        return Tercero.objects.filter(pk=valor).first()

    def clean(self):
        datos = super().clean()
        cliente, contacto = datos.get("cliente"), datos.get("contacto")
        if contacto and cliente and contacto.tercero_id not in (None, cliente.pk):
            self.add_error("contacto", f"{contacto} es de {contacto.tercero}, no de {cliente}.")
        return datos


class CapituloForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Capitulo
        fields = ["codigo", "titulo"]


class LineaForm(FormularioBootstrap, forms.ModelForm):
    partida = CampoPartida(required=False)

    class Meta:
        model = Linea
        fields = ["codigo", "orden_cliente", "unidad", "resumen", "medicion_cliente",
                  "medicion_revisada", "precio_referencia", "clase", "motivo",
                  "descripcion_original", "descripcion_trabajo"]  # fmt: skip
        widgets = {"descripcion_original": forms.Textarea(attrs={"rows": 3}),
                   "descripcion_trabajo": forms.Textarea(attrs={"rows": 3})}  # fmt: skip

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # El texto del cliente tiene valor contractual: se escribe al darla de alta (o lo
        # trae la importación) y después no se cambia
        if self.instance.pk and self.instance.descripcion_original:
            self.fields["descripcion_original"].disabled = True
        # Con una partida del banco, el resumen puede quedar vacío: lo toma de ella
        self.fields["resumen"].required = False
        if self.instance.resumen == "Línea nueva":
            self.initial["resumen"] = ""
        for campo in self.fields.values():  # controles pequeños: va dentro de la fila
            clase = campo.widget.attrs.get("class", "")
            clase = clase.replace("form-control", "form-control form-control-sm")
            campo.widget.attrs["class"] = clase.replace("form-select", "form-select form-select-sm")

    def clean(self):
        datos = super().clean()
        if not (datos.get("resumen") or "").strip() and not datos.get("partida"):
            self.add_error("resumen", "Escribe el resumen o elige una partida del banco.")
        return datos


class ClienteRapidoForm(FormularioBootstrap, forms.ModelForm):
    """Alta rápida de un cliente potencial (sin código hasta que acepte un presupuesto)."""

    class Meta:
        model = Tercero
        fields = ["razon_social", "nif", "telefono", "email"]

    def clean_nif(self):
        from core.validadores import es_nif_cif_valido, normalizar_documento
        from terceros import servicios

        nif = normalizar_documento(self.cleaned_data.get("nif", ""))
        if nif and not es_nif_cif_valido(nif):
            raise forms.ValidationError(f"NIF/CIF no válido: {nif}.")
        otro = servicios.duplicado_nif(nif, None)
        if otro is not None:
            raise forms.ValidationError(f"Ya está dado de alta: {otro}. Elígelo en la lista.")
        return nif


class ContactoRapidoForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Contacto
        fields = ["nombre", "cargo", "telefono", "movil", "email"]


MAX_PDF_MB = 100
MAX_EXCEL_MB = 20
MAX_BC3_MB = 20
EXTENSIONES = ["pdf", "xlsx", "xlsm", "xls", "bc3"]


class SubirDocumentoForm(CamposComunes, forms.Form):
    """El PDF, el Excel o el BC3 del cliente. `cleaned_data["formato"]`: «pdf», «excel» o
    «bc3»."""

    fichero = forms.FileField(
        label="PDF, Excel o BC3 del cliente",
        validators=[
            FileExtensionValidator(
                EXTENSIONES, "El fichero debe ser un PDF, un Excel (.xlsx o .xlsm) o un BC3."
            )
        ],  # fmt: skip
        help_text=(
            f"El libro del proyecto o las páginas de mediciones y presupuesto (PDF, hasta "
            f"{MAX_PDF_MB} MB), la hoja de partidas (Excel, hasta {MAX_EXCEL_MB} MB) o el "
            f"presupuesto en BC3 (hasta {MAX_BC3_MB} MB). Antes de guardar eliges las páginas o "
            "las columnas y revisas las partidas."
        ),  # fmt: skip
        widget=SelectorFichero(attrs={"accept": ".pdf,.xlsx,.xlsm,.xls,.bc3"}),
    )

    def __init__(self, *args, actualiza=False, **kwargs):
        """Con `actualiza` (la versión ya tiene líneas del cliente), se elige entre añadir al
        final o actualizar las mediciones en una versión nueva."""
        super().__init__(*args, **kwargs)
        if actualiza:
            self.fields["modo"] = forms.ChoiceField(
                label="Qué hacer con sus partidas", choices=DocumentoCliente.MODOS,
                initial=DocumentoCliente.ANADIR, widget=forms.RadioSelect, required=False,
                help_text="Para el proyecto modificado: la versión actual queda cerrada y se "
                          "crea otra con las mediciones nuevas; antes ves y eliges los cambios.",
            )  # fmt: skip

    def clean_fichero(self):
        fichero = self.cleaned_data["fichero"]
        inicio = fichero.read(1024)
        fichero.seek(0)
        if fichero.name.lower().endswith(".pdf"):
            if fichero.size > MAX_PDF_MB * 1024 * 1024:
                raise forms.ValidationError(f"El PDF pasa de {MAX_PDF_MB} MB.")
            if not es_pdf(inicio):
                raise forms.ValidationError("El fichero no es un PDF.")
            self.cleaned_data["formato"] = "pdf"
            return fichero
        if fichero.name.lower().endswith(".bc3"):
            if fichero.size > MAX_BC3_MB * 1024 * 1024:
                raise forms.ValidationError(f"El BC3 pasa de {MAX_BC3_MB} MB.")
            if not es_bc3(inicio):
                raise forms.ValidationError("El fichero no es un BC3.")
            self.cleaned_data["formato"] = "bc3"
            return fichero
        tipo = tipo_de_fichero(inicio)
        if tipo == "xls" or fichero.name.lower().endswith(".xls"):
            raise forms.ValidationError("Es un Excel antiguo (.xls): ábrelo en tu hoja de cálculo, "
                                        "guárdalo como .xlsx y súbelo otra vez.")  # fmt: skip
        if fichero.size > MAX_EXCEL_MB * 1024 * 1024:
            raise forms.ValidationError(f"El Excel pasa de {MAX_EXCEL_MB} MB.")
        if tipo != "xlsx":
            raise forms.ValidationError("El fichero no es un Excel (.xlsx o .xlsm).")
        self.cleaned_data["formato"] = "excel"
        return fichero


# ── Valoración ─────────────────────────────────────────────────────────────────

PARAMETROS = [
    ("Desplazamiento", ["km_obra", "modo_desplazamiento", "importe_km", "consumo_l_100km",
                        "precio_combustible", "peajes_dia", "operarios_desplazados",
                        "horas_viaje"]),
    ("Márgenes y gastos", ["pct_desvio", "pct_beneficio", "pct_comercial", "pct_financiero"]),
    ("Plazo", ["fecha_inicio_prevista"]),
    ("Administración", ["incluir_administracion", "precio_hora_administracion",
                        "horas_administracion"]),
]  # fmt: skip


class ParametrosForm(FormularioBootstrap, forms.ModelForm):
    """Los parámetros de la valoración del presupuesto (hoja ÍNDICE de la plantilla)."""

    grupos = PARAMETROS

    class Meta:
        model = Presupuesto
        fields = [c for _, campos in PARAMETROS for c in campos]
        widgets = {"fecha_inicio_prevista": forms.DateInput(attrs={"type": "date"},
                                                            format="%Y-%m-%d")}  # fmt: skip


VALORACION = ["clase", "motivo", "modo_mo", "precio_mo_ud", "rendimiento", "categoria_mo",
              "fijaciones_ud", "transportes_ud", "pct_financiero", "pct_desvio",
              "pct_beneficio", "pct_comercial", "pct_departamento", "precio_fijado"]  # fmt: skip


class ValoracionLineaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Linea
        fields = VALORACION
        widgets = {"modo_mo": forms.RadioSelect}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre in ("pct_financiero", "pct_desvio", "pct_beneficio", "pct_comercial",
                       "pct_departamento"):  # fmt: skip
            if nombre in self.fields and nombre not in self.ocultos:
                self.fields[nombre].widget.attrs["placeholder"] = "hereda"
        for nombre in ("fijaciones_ud", "transportes_ud"):  # vacío = 0
            if nombre in self.fields:
                self.fields[nombre].required = False

    def clean(self):
        datos = super().clean()
        for nombre in ("fijaciones_ud", "transportes_ud"):
            if nombre in self.fields and datos.get(nombre) is None:
                datos[nombre] = Decimal("0")
        if datos.get("clase") == Linea.EXCLUIDA and not (datos.get("motivo") or "").strip():
            self.add_error("motivo", "Di por qué se excluye (pasa a la lista de exclusiones).")
        return datos


class RecursoLineaForm(CamposComunes, forms.ModelForm):
    class Meta:
        model = RecursoLinea
        fields = ["tipo", "codigo", "descripcion", "unidad", "consumo", "merma_pct", "precio",
                  "dto_pct", "precio_origen", "precio_fecha", "recurso"]  # fmt: skip
        widgets = {"precio_fecha": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "recurso": forms.HiddenInput}  # fmt: skip

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["descripcion"].required = False
        self.fields["merma_pct"].required = self.fields["dto_pct"].required = False  # vacío = 0
        for nombre, campo in self.fields.items():
            if nombre == "recurso":
                continue
            seleccion = isinstance(campo.widget, forms.Select)
            clase = "form-select form-select-sm" if seleccion else "form-control form-control-sm"
            if nombre in ("consumo", "merma_pct", "precio", "dto_pct"):
                clase += " cifra"
            campo.widget.attrs["class"] = clase

    def clean(self):
        datos = super().clean()
        if self.has_changed() and not datos.get("DELETE") and not datos.get("descripcion"):
            self.add_error("descripcion", "Escribe qué es.")
        for nombre in ("merma_pct", "dto_pct"):
            if datos.get(nombre) is None:
                datos[nombre] = Decimal("0")
        return datos


RecursosFormSet = inlineformset_factory(
    Linea, RecursoLinea, form=RecursoLineaForm, fk_name="linea", extra=3, can_delete=True,
)  # fmt: skip


class RechazoForm(CamposComunes, forms.Form):
    motivo = forms.ChoiceField(
        label="Motivo", choices=[("", "Elige el motivo"), *Presupuesto.MOTIVOS_RECHAZO],
        help_text="«No adjudicada»: la obra se la adjudicó otra constructora del grupo de "
        "licitación.",
    )  # fmt: skip
    nota = forms.CharField(label="Nota", max_length=255, required=False)
    adjudicado_a = forms.CharField(
        label="Adjudicado a",
        max_length=200,
        required=False,
        help_text="Si se sabe: la empresa que se llevó la obra.",
    )
    precio_adjudicacion = forms.DecimalField(
        label="Precio de adjudicación (€)",
        max_digits=14,
        decimal_places=2,
        required=False,
        min_value=0,
    )

    def __init__(self, *args, ve_importes=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not ve_importes:
            del self.fields["precio_adjudicacion"]
        for campo in self.fields.values():
            seleccion = isinstance(campo.widget, forms.Select)
            campo.widget.attrs.setdefault("class", "form-select" if seleccion else "form-control")


class DuplicarForm(CamposComunes, forms.Form):
    """Cliente de la copia y, de ese cliente, la persona de contacto (al cambiar el cliente, la
    lista de contactos se actualiza: `DuplicarContactos`)."""

    cliente = forms.ModelChoiceField(label="Cliente de la copia", queryset=Tercero.objects.none(),
                                     empty_label="Elige el cliente")  # fmt: skip
    contacto = forms.ModelChoiceField(label="Persona de contacto", required=False,
                                      queryset=Contacto.objects.none(),
                                      empty_label="Sin persona de contacto")  # fmt: skip

    def __init__(self, *args, url_contactos="", **kwargs):
        super().__init__(*args, **kwargs)
        clientes = Tercero.objects.filter(activo=True, es_cliente=True).order_by("razon_social")
        self.fields["cliente"].queryset = clientes
        elegido = self.data.get("cliente") or self.initial.get("cliente")
        elegido = getattr(elegido, "pk", elegido)
        self.fields["contacto"].queryset = (
            Contacto.objects.filter(activo=True, tercero_id=elegido).order_by("nombre")
            if str(elegido or "").isdigit() else Contacto.objects.none())  # fmt: skip
        if not str(elegido or "").isdigit():
            self.fields["contacto"].help_text = "Elige antes el cliente."
        for campo in self.fields.values():
            campo.widget.attrs.setdefault("class", "form-select")
        if url_contactos:
            self.fields["cliente"].widget.attrs.update({
                "hx-get": url_contactos, "hx-trigger": "change", "hx-target": "#campo-contacto",
                "hx-swap": "outerHTML", "hx-include": "this"})  # fmt: skip

    def clean(self):
        datos = super().clean()
        cliente, contacto = datos.get("cliente"), datos.get("contacto")
        if cliente and contacto and contacto.tercero_id not in (None, cliente.pk):
            self.add_error("contacto", "Esa persona es de otra empresa: elige una del cliente.")
        return datos


class ContactoSeguimientoForm(FormularioBootstrap, forms.ModelForm):
    """Registrar una llamada, un correo o una visita de seguimiento."""

    class Meta:
        model = ContactoSeguimiento
        fields = ["fecha", "medio", "contacto", "resultado", "nota", "proxima_fecha"]
        widgets = {
            "fecha": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "proxima_fecha": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "nota": forms.Textarea(attrs={"rows": 2}),
        }
        help_texts = {
            "resultado": "Por ejemplo: «la licitación se resuelve en noviembre».",
            "proxima_fecha": "Propuesta: hoy + los días de su tipo. Vacía = sin próximo.",
        }

    def __init__(self, *args, presupuesto, **kwargs):
        super().__init__(*args, **kwargs)
        from django.db.models import Q

        self.fields["contacto"].queryset = Contacto.objects.filter(
            Q(tercero=presupuesto.cliente_id) | Q(tercero__isnull=True), activo=True
        ).order_by("nombre")
        self.fields["contacto"].empty_label = "Sin persona concreta"
        self.fields["fecha"].required = True
