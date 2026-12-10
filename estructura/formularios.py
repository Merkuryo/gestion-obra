from decimal import ROUND_HALF_UP, Decimal

from django import forms

from core.formularios import FormularioBootstrap
from core.permisos import puede_ver_nominas

from .models import (
    AYUDA_COSTE_EMPRESA,
    CalendarioLaboral,
    CierreMensual,
    GastoEstructura,
    NominaPersonal,
    Personal,
)

FECHA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class GastoForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = GastoEstructura
        fields = ["categoria", "concepto", "importe", "periodicidad", "prorrateo_meses",
                  "vigente_desde", "vigente_hasta", "seccion", "notas"]  # fmt: skip
        widgets = {"vigente_desde": FECHA, "vigente_hasta": FECHA,
                   "notas": forms.Textarea(attrs={"rows": 2})}  # fmt: skip


def _bruto_anual():
    return forms.DecimalField(
        label="o calcúlalo: salario bruto anual", max_digits=12, decimal_places=2, min_value=0,
        required=False, help_text="Con todas las pagas (también las extra).",
    )  # fmt: skip


def _pct_ss_empresa():
    return forms.DecimalField(
        label="Seguridad Social a cargo de la empresa (%)", max_digits=5, decimal_places=2,
        min_value=0, max_value=100, required=False,
    )  # fmt: skip


class CosteEmpresa:
    """Coste empresa mensual escrito o calculado desde el bruto anual y el % de Seguridad
    Social a cargo de la empresa: (bruto anual + SS) ÷ 12, con las pagas extra prorrateadas."""

    CALCULO = ["bruto_anual", "pct_ss_empresa"]
    _coste_obligatorio = False

    def _quitar_calculo(self):
        for nombre in self.CALCULO:
            self.fields.pop(nombre, None)

    def clean(self):
        datos = super().clean()
        if "coste_mensual" not in self.fields:
            return datos
        bruto, pct = datos.get("bruto_anual"), datos.get("pct_ss_empresa")
        if datos.get("coste_mensual") is None and bruto is not None:
            if pct is None:
                self.add_error("pct_ss_empresa", "Escribe el % de Seguridad Social de la empresa.")
            else:
                datos["coste_mensual"] = coste_empresa_mensual(bruto, pct)
        if self._coste_obligatorio and datos.get("coste_mensual") is None:
            if not self.has_error("pct_ss_empresa") and not self.has_error("coste_mensual"):
                self.add_error("coste_mensual", "Escribe el coste empresa mensual o calcúlalo.")
        return datos


def coste_empresa_mensual(bruto_anual: Decimal, pct_ss: Decimal) -> Decimal:
    """(bruto anual + Seguridad Social a cargo de la empresa) ÷ 12, a 2 decimales."""
    anual = bruto_anual * (1 + pct_ss / 100)
    return (anual / 12).quantize(Decimal("0.01"), ROUND_HALF_UP)


class PersonalForm(CosteEmpresa, FormularioBootstrap, forms.ModelForm):
    """Alta y cambios de una persona. En el alta pide también su coste empresa mensual, que
    solo ve y escribe quien tiene el permiso de nóminas."""

    coste_mensual = forms.DecimalField(
        label="Coste empresa mensual", max_digits=12, decimal_places=2, min_value=0,
        required=False, help_text=AYUDA_COSTE_EMPRESA,
    )  # fmt: skip
    bruto_anual = _bruto_anual()
    pct_ss_empresa = _pct_ss_empresa()

    class Meta:
        model = Personal
        fields = ["nombre", "categoria", "tipo", "pct_obra", "seccion", "fecha_alta",
                  "fecha_baja", "notas"]  # fmt: skip
        widgets = {"fecha_alta": FECHA, "fecha_baja": FECHA,
                   "notas": forms.Textarea(attrs={"rows": 2})}  # fmt: skip

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, usuario=usuario, **kwargs)
        self._coste_obligatorio = False
        if not self.instance._state.adding or usuario is None or not puede_ver_nominas(usuario):
            del self.fields["coste_mensual"]
            self._quitar_calculo()
        elif self.solo_lectura:
            self._quitar_calculo()
        else:
            self._coste_obligatorio = True


class NominaForm(CosteEmpresa, FormularioBootstrap, forms.ModelForm):
    bruto_anual = _bruto_anual()
    pct_ss_empresa = _pct_ss_empresa()

    class Meta:
        model = NominaPersonal
        fields = ["vigente_desde", "coste_mensual"]
        widgets = {"vigente_desde": FECHA}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._coste_obligatorio = not self.solo_lectura
        if self.solo_lectura:
            self._quitar_calculo()
        else:
            self.fields["coste_mensual"].required = False


class CalendarioForm(FormularioBootstrap, forms.ModelForm):
    dias = forms.CharField(
        label="Cierres y festivos propios", required=False,
        widget=forms.Textarea(attrs={"rows": 6}),
        help_text="Los que no estén en los festivos oficiales, uno por línea: fecha, tipo "
                  "(nacional, autonómico, local o empresa; si no se pone, nacional) y "
                  "descripción. Por ejemplo: «24/12/2026 empresa Cierre de Navidad».",
    )  # fmt: skip
    vacaciones = forms.CharField(
        label="Vacaciones colectivas", required=False, widget=forms.Textarea(attrs={"rows": 4}),
        help_text="Periodos en que cierra toda la empresa, en cualquier mes y tantos como haga "
                  "falta, uno por línea: «03/08/2026-21/08/2026 Verano» o una sola fecha. "
                  "Cuentan dentro de los días de vacaciones del año (no además); solo dicen en "
                  "qué meses caen, para el cierre mensual. Si se reparten sin cierre colectivo, "
                  "déjalo vacío.",
    )  # fmt: skip

    class Meta:
        model = CalendarioLaboral
        fields = ["anio", "jornada_horas", "dias_vacaciones", "coef_productividad", "notas"]
        widgets = {"notas": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance._state.adding:
            self.fields["anio"].disabled = True


class OtrosCostesForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = CierreMensual
        fields = ["otros_costes", "nota_otros_costes"]
