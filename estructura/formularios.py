from decimal import ROUND_HALF_UP, Decimal

from django import forms
from django.db import models

from catalogos.formularios import CampoPartida
from core.campos import adaptar_campos
from core.formularios import FormularioBootstrap, SelectorMultiple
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
        fields = ["nombre", "primer_apellido", "segundo_apellido", "nif", "categoria", "tipo",
                  "pct_obra", "seccion", "fecha_alta",
                  "fecha_baja", "dias_vacaciones", "notas", "usuario"]  # fmt: skip
        widgets = {"fecha_alta": FECHA, "fecha_baja": FECHA,
                   "notas": forms.Textarea(attrs={"rows": 2})}  # fmt: skip

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, usuario=usuario, **kwargs)
        self._coste_obligatorio = False
        if "usuario" in self.fields:  # usuarios activos sin otra persona enlazada
            from django.contrib.auth import get_user_model

            libres = (
                get_user_model()
                .objects.filter(is_active=True)
                .filter(models.Q(persona__isnull=True) | models.Q(persona=self.instance.pk or 0))
            )
            self.fields["usuario"].queryset = libres.order_by("first_name", "username")
            self.fields["usuario"].label_from_instance = lambda u: (
                f"{u.get_full_name() or u.username} ({u.username})"
            )
        if not self.instance._state.adding or usuario is None or not puede_ver_nominas(usuario):
            del self.fields["coste_mensual"]
            self._quitar_calculo()
        elif self.solo_lectura:
            self._quitar_calculo()
        else:
            self._coste_obligatorio = True
        if "primer_apellido" in self.fields and not self.solo_lectura:
            self.fields["primer_apellido"].required = True
        if self.instance.nombre_por_revisar:
            self.fields["nombre"].help_text = (
                "Partido automáticamente en nombre y apellidos: revísalo y guarda.")  # fmt: skip

    def clean(self):
        datos = super().clean()
        self.instance.nombre_por_revisar = False
        return datos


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


# ── Análisis del coste hora y simulador ────────────────────────────────────────


class PrecioReferenciaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        from .models import PrecioHoraReferencia

        model = PrecioHoraReferencia
        fields = ["importe", "vigente_desde", "descripcion"]
        widgets = {"vigente_desde": FECHA}


PERIODICIDADES_NUEVO_GASTO = [("mensual", "Mensual"), ("trimestral", "Trimestral"),
                              ("anual", "Anual")]  # fmt: skip
GASTOS_NUEVOS = 3  # filas para gastos nuevos en el simulador


class SimuladorForm(FormularioBootstrap, forms.Form):
    """Lo que se prueba en el simulador. Nada de esto toca el personal, los gastos ni el
    calendario reales."""

    operarios_nuevos = forms.IntegerField(label="Operarios nuevos", min_value=0,
                                          max_value=10000, required=False)  # fmt: skip
    coste_operario = forms.DecimalField(
        label="Coste empresa mensual de cada uno (€)",
        max_digits=10,
        decimal_places=2,
        min_value=0,
        required=False,
        help_text="Vacío: la media de los productivos de alta.",
    )
    estructura_nuevos = forms.IntegerField(label="Personas de estructura nuevas", min_value=0,
                                           max_value=1000, required=False)  # fmt: skip
    coste_estructura = forms.DecimalField(
        label="Coste empresa mensual de cada una (€)",
        max_digits=10,
        decimal_places=2,
        min_value=0,
        required=False,
        help_text="Vacío: la media de las de estructura de alta.",
    )
    quitar_personas = forms.TypedMultipleChoiceField(
        label="Quitar personas", coerce=int, required=False, widget=SelectorMultiple
    )
    pct_sueldos_productivos = forms.DecimalField(
        label="Sueldos del personal productivo (± %)",
        max_digits=6,
        decimal_places=2,
        min_value=-90,
        max_value=500,
        required=False,
        help_text="Por ejemplo, 3 = un 3 % más.",
    )
    pct_sueldos_estructura = forms.DecimalField(
        label="Sueldos del personal de estructura (± %)",
        max_digits=6,
        decimal_places=2,
        min_value=-90,
        max_value=500,
        required=False,
    )
    quitar_gastos = forms.TypedMultipleChoiceField(
        label="Quitar gastos", coerce=int, required=False, widget=SelectorMultiple
    )
    dias_vacaciones = forms.IntegerField(
        label="Días de vacaciones al año",
        min_value=0,
        max_value=120,
        required=False,
        help_text="Vacío: los del calendario.",
    )
    jornada = forms.DecimalField(label="Jornada (h)", max_digits=4, decimal_places=2,
                                 min_value=1, max_value=12, required=False,
                                 help_text="Vacío: la del calendario.")  # fmt: skip
    partida = CampoPartida(required=False, label="Partida tipo")

    def __init__(self, *args, personas=(), gastos=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["quitar_personas"].choices = [(p.pk, str(p)) for p in personas]
        self.fields["quitar_gastos"].choices = [(g.pk, g.concepto) for g in gastos]
        for n in range(1, GASTOS_NUEVOS + 1):
            self.fields[f"gasto_{n}_concepto"] = forms.CharField(
                label=f"Gasto nuevo {n}", max_length=100, required=False
            )
            self.fields[f"gasto_{n}_importe"] = forms.DecimalField(
                label="Importe (€)", max_digits=12, decimal_places=2, min_value=0, required=False
            )
            self.fields[f"gasto_{n}_periodicidad"] = forms.ChoiceField(
                label="Cada", choices=PERIODICIDADES_NUEVO_GASTO, required=False
            )
        adaptar_campos(self)
        for n in range(1, GASTOS_NUEVOS + 1):
            for sufijo in ("concepto", "importe", "periodicidad"):
                campo = self.fields[f"gasto_{n}_{sufijo}"]
                self._poner_clases(campo)
                campo.disabled = self.solo_lectura

    def gastos_nuevos(self):
        """[(n, concepto, importe, periodicidad)] para pintar las filas."""
        return [(n, self[f"gasto_{n}_concepto"], self[f"gasto_{n}_importe"],
                 self[f"gasto_{n}_periodicidad"]) for n in range(1, GASTOS_NUEVOS + 1)]  # fmt: skip

    def cambios(self) -> dict:
        """Los cambios en el formato del escenario guardado (estructura/analisis.cambios_de)."""
        d = self.cleaned_data
        gastos = []
        for n in range(1, GASTOS_NUEVOS + 1):
            importe = d.get(f"gasto_{n}_importe")
            if importe:
                gastos.append(
                    {
                        "concepto": d.get(f"gasto_{n}_concepto") or f"Gasto nuevo {n}",
                        "importe": str(importe),
                        "periodicidad": d.get(f"gasto_{n}_periodicidad") or "mensual",
                    }
                )
        texto = {k: (None if d.get(k) is None else str(d[k]))
                 for k in ("coste_operario", "coste_estructura", "pct_sueldos_productivos",
                           "pct_sueldos_estructura", "jornada")}  # fmt: skip
        return {
            "operarios_nuevos": d.get("operarios_nuevos") or 0,
            "estructura_nuevos": d.get("estructura_nuevos") or 0,
            "quitar_personas": d.get("quitar_personas") or [],
            "quitar_gastos": d.get("quitar_gastos") or [],
            "dias_vacaciones": d.get("dias_vacaciones"),
            "gastos_nuevos": gastos, **texto,
        }  # fmt: skip

    @classmethod
    def inicial(cls, cambios: dict) -> dict:
        """Los cambios de un escenario guardado como datos iniciales del formulario."""
        datos = {k: v for k, v in (cambios or {}).items() if k != "gastos_nuevos"}
        for n, gasto in enumerate((cambios or {}).get("gastos_nuevos", [])[:GASTOS_NUEVOS], 1):
            datos[f"gasto_{n}_concepto"] = gasto.get("concepto", "")
            datos[f"gasto_{n}_importe"] = gasto.get("importe")
            datos[f"gasto_{n}_periodicidad"] = gasto.get("periodicidad", "mensual")
        return datos


class EscenarioForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        from .models import EscenarioCosteHora

        model = EscenarioCosteHora
        fields = ["nombre", "notas"]
        widgets = {"notas": forms.Textarea(attrs={"rows": 2})}
