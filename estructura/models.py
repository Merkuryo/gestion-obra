"""Estructura de costes: lo que cuesta tener la empresa abierta y, de ahí, el coste hora.

- **Calendario laboral** por año (el de la empresa): jornada, días de vacaciones por convenio,
  sus días no laborables (cierres y festivos escritos a mano), los **festivos oficiales** que le
  aplican (nacionales, los de su comunidad y los de su municipio) y sus **periodos de
  vacaciones colectivas** → horas productivas del año por operario.
- **Gastos de estructura**: lo que no se imputa a una obra, con periodicidad y vigencia; se
  prorratean al mes (anual ÷ 12, trimestral ÷ 3, puntual en su mes o en N meses).
- **Personal**: altas y bajas por fecha, tipo (productivo, estructura o mixto con % de obra) y
  su coste mensual (nómina + Seguridad Social) con vigencia por fechas (`NominaPersonal`).
- **Cierre mensual**: el coste real del mes frente al previsto; cerrado, es inmutable.

El coste hora en tiempo real (previsto) no se guarda: se calcula al momento para cualquier fecha
(estructura/servicios.coste_hora_a_fecha). Los presupuestos guardan su copia.
"""

from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado
from core.validadores import validar_nif_cif

PARTE_ESTRUCTURA = "estructura"
PARTE_PERSONAL = "personal"
PARTE_CIERRE = "cierre"
CERO = Decimal("0")


def importe(verbose, **opciones):
    return models.DecimalField(verbose, max_digits=12, decimal_places=2, **opciones)


class CalendarioLaboral(ModeloAuditado):
    anio = models.PositiveSmallIntegerField(
        "año", unique=True, validators=[MinValueValidator(2000), MaxValueValidator(2100)]
    )
    jornada_horas = models.DecimalField(
        "jornada (h)", max_digits=4, decimal_places=2, default=Decimal("8.00"),
        validators=[MinValueValidator(Decimal("1")), MaxValueValidator(Decimal("12"))],
    )  # fmt: skip
    dias_vacaciones = models.PositiveSmallIntegerField(
        "vacaciones y otros días no trabajados", default=22,
        validators=[MaxValueValidator(120)],
        help_text="Días laborables por trabajador y año que no se trabajan (vacaciones, "
                  "asuntos propios…), según el convenio aplicable.",
    )  # fmt: skip
    coef_productividad = models.DecimalField(
        "coeficiente de productividad (%)", max_digits=5, decimal_places=2,
        default=Decimal("100.00"),
        validators=[MinValueValidator(Decimal("1")), MaxValueValidator(Decimal("100"))],
        help_text="Parte de las horas de trabajo que acaba produciendo en obra.",
    )  # fmt: skip
    notas = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_ESTRUCTURA

    class Meta:
        verbose_name = "calendario laboral"
        verbose_name_plural = "calendarios laborales"
        ordering = ["-anio"]

    def __str__(self):
        return f"Calendario laboral {self.anio}"


class DiaNoLaborable(ModeloAuditado):
    NACIONAL, AUTONOMICO, LOCAL, EMPRESA = "nacional", "autonomico", "local", "empresa"
    TIPOS = [(NACIONAL, "Festivo nacional"), (AUTONOMICO, "Festivo autonómico"),
             (LOCAL, "Festivo local"), (EMPRESA, "Cierre de la empresa")]  # fmt: skip

    calendario = models.ForeignKey(CalendarioLaboral, on_delete=models.CASCADE,
                                   related_name="dias_no_laborables")  # fmt: skip
    fecha = models.DateField()
    tipo = models.CharField(max_length=10, choices=TIPOS, default=NACIONAL)
    descripcion = models.CharField("descripción", max_length=100, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_ESTRUCTURA

    class Meta:
        verbose_name = "día no laborable"
        verbose_name_plural = "días no laborables"
        ordering = ["fecha"]
        constraints = [models.UniqueConstraint(fields=["calendario", "fecha"],
                                               name="dia_no_laborable_unico")]  # fmt: skip

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y} {self.descripcion}".strip()


class PeriodoVacaciones(ModeloAuditado):
    """Vacaciones colectivas de la empresa en un año: uno o varios periodos, en cualquier mes.
    Cuentan dentro de los días de vacaciones del año (no además) y dicen en qué meses caen,
    para el cierre mensual. Si las vacaciones van repartidas sin cierre colectivo, no hay
    periodos."""

    calendario = models.ForeignKey(CalendarioLaboral, on_delete=models.CASCADE,
                                   related_name="periodos_vacaciones")  # fmt: skip
    desde = models.DateField()
    hasta = models.DateField()
    descripcion = models.CharField("descripción", max_length=100, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_ESTRUCTURA

    class Meta:
        verbose_name = "periodo de vacaciones"
        verbose_name_plural = "periodos de vacaciones"
        ordering = ["desde"]
        constraints = [models.CheckConstraint(condition=models.Q(desde__lte=models.F("hasta")),
                                              name="periodo_vacaciones_ordenado")]  # fmt: skip

    def __str__(self):
        return f"{self.desde:%d/%m/%Y}-{self.hasta:%d/%m/%Y} {self.descripcion}".strip()


class FestivoOficial(ModeloAuditado):
    """Festivos oficiales de un año en tres niveles: nacionales, autonómicos (por comunidad) y
    locales (por municipio). Se cargan cada año y se editan a mano. El calendario de la
    empresa toma los que le aplican (los de su comunidad y su municipio)."""

    NACIONAL, AUTONOMICO, LOCAL = "nacional", "autonomico", "local"
    AMBITOS = [(NACIONAL, "Nacional"), (AUTONOMICO, "Autonómico"), (LOCAL, "Local")]

    fecha = models.DateField()
    ambito = models.CharField("ámbito", max_length=10, choices=AMBITOS)
    comunidad = models.CharField("comunidad autónoma", max_length=20, blank=True)
    municipio = models.CharField(max_length=100, blank=True)
    descripcion = models.CharField("descripción", max_length=100, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_ESTRUCTURA

    class Meta:
        verbose_name = "festivo oficial"
        verbose_name_plural = "festivos oficiales"
        ordering = ["fecha", "ambito", "comunidad", "municipio"]
        constraints = [models.UniqueConstraint(fields=["fecha", "ambito", "comunidad", "municipio"],
                                               name="festivo_oficial_unico")]  # fmt: skip

    @property
    def lugar(self) -> str:
        """El nombre de la comunidad o el municipio («» en los nacionales)."""
        from empresa.models import COMUNIDADES

        return dict(COMUNIDADES).get(self.comunidad, self.comunidad) or self.municipio

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y} {self.descripcion} ({self.lugar or 'nacional'})"


class GastoEstructura(ModeloAuditado):
    CATEGORIAS = [
        ("local", "Local y oficina"),
        ("seguros", "Seguros"),
        ("personal", "Personal de estructura (fuera de nómina)"),
        ("auxiliar", "Plantilla auxiliar fuera de obra"),
        ("vehiculos", "Vehículos"),
        ("maquinaria", "Maquinaria no imputada"),
        ("profesionales", "Servicios profesionales"),
        ("software", "Software y comunicaciones"),
        ("financieros", "Financieros"),
        ("otros", "Otros"),
    ]
    MENSUAL, TRIMESTRAL, ANUAL, PUNTUAL = "mensual", "trimestral", "anual", "puntual"
    PERIODICIDADES = [(MENSUAL, "Mensual"), (TRIMESTRAL, "Trimestral"), (ANUAL, "Anual"),
                      (PUNTUAL, "Puntual")]  # fmt: skip

    categoria = models.CharField("categoría", max_length=15, choices=CATEGORIAS)
    concepto = models.CharField(max_length=200)
    importe = importe("importe", validators=[MinValueValidator(CERO)],
                      help_text="Lo que se paga cada periodo (cuota completa en hipotecas y "
                                "préstamos).")  # fmt: skip
    periodicidad = models.CharField(max_length=10, choices=PERIODICIDADES, default=MENSUAL)
    prorrateo_meses = models.PositiveSmallIntegerField(
        "vida útil (meses)", default=1, validators=[MinValueValidator(1), MaxValueValidator(240)],
        help_text="Solo gastos puntuales: se amortizan en estos meses desde el suyo (1 = todo en "
                  "su mes).",
    )  # fmt: skip
    vigente_desde = models.DateField("desde")
    vigente_hasta = models.DateField("hasta", null=True, blank=True,
                                     help_text="Vacío = sigue vigente.")  # fmt: skip
    seccion = models.ForeignKey("empresa.Seccion", verbose_name="sección", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+",
                                help_text="Vacía = común a todas las secciones.")  # fmt: skip
    notas = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_ESTRUCTURA
    campos_importe = ("importe",)

    class Meta:
        verbose_name = "gasto de estructura"
        verbose_name_plural = "gastos de estructura"
        ordering = ["categoria", "concepto"]

    def __str__(self):
        return self.concepto


class Personal(ModeloAuditado):
    PRODUCTIVO, ESTRUCTURA, MIXTO = "productivo", "estructura", "mixto"
    TIPOS = [(PRODUCTIVO, "Productivo (obra)"), (ESTRUCTURA, "Estructura"),
             (MIXTO, "Mixto")]  # fmt: skip

    nombre = models.CharField(max_length=200)
    primer_apellido = models.CharField("primer apellido", max_length=100, blank=True)
    segundo_apellido = models.CharField("segundo apellido", max_length=100, blank=True)
    nombre_por_revisar = models.BooleanField(
        "nombre por revisar", default=False, editable=False,
        help_text="Partido en nombre y apellidos automáticamente: se quita al guardar la ficha.",
    )  # fmt: skip
    nif = models.CharField("NIF o NIE", max_length=15, blank=True,
                           validators=[validar_nif_cif],
                           help_text="Para el registro de jornada y la documentación "
                                     "CAE.")  # fmt: skip
    categoria = models.CharField("categoría", max_length=60, blank=True,
                                 help_text="Oficial, ayudante, peón, administrativo…")  # fmt: skip
    tipo = models.CharField(max_length=10, choices=TIPOS, default=PRODUCTIVO)
    pct_obra = models.DecimalField(
        "dedicación a obra (%)", max_digits=5, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(CERO), MaxValueValidator(Decimal("100"))],
        help_text="Solo personal mixto.",
    )  # fmt: skip
    seccion = models.ForeignKey("empresa.Seccion", verbose_name="sección", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    fecha_alta = models.DateField("fecha de incorporación")
    fecha_baja = models.DateField("fecha de baja", null=True, blank=True,
                                  help_text="Deja de contar desde esta fecha.")  # fmt: skip
    dias_vacaciones = models.PositiveSmallIntegerField(
        "vacaciones al año (días laborables)", null=True, blank=True,
        help_text="Vacío = las del convenio (las del calendario laboral del año o, sin él, las "
                  "de Empresa).",
    )  # fmt: skip
    notas = models.TextField(blank=True)
    usuario = models.OneToOneField(
        "core.Usuario", null=True, blank=True, on_delete=models.SET_NULL, related_name="persona",
        verbose_name="usuario de la app",
        help_text="Con él ficha desde el móvil y ve sus partes y su calendario (nada más).",
    )  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_PERSONAL

    class Meta:
        verbose_name = "persona de la plantilla"
        verbose_name_plural = "personal"
        ordering = ["nombre", "primer_apellido", "segundo_apellido"]

    def __str__(self):
        return self.nombre_completo

    @property
    def nombre_completo(self) -> str:
        from .nombres import nombre_completo

        return nombre_completo(self.nombre, self.primer_apellido, self.segundo_apellido)

    @property
    def apellidos(self) -> str:
        return " ".join(p for p in (self.primer_apellido, self.segundo_apellido) if p)

    @property
    def dedicacion(self) -> Decimal:
        """Parte de su tiempo que produce en obra: productivo 1, estructura 0, mixto su %."""
        if self.tipo == self.PRODUCTIVO:
            return Decimal("1")
        if self.tipo == self.MIXTO:
            return (self.pct_obra or CERO) / Decimal("100")
        return CERO

    def historial_relacionado(self):
        from core.historial import Relacionado

        return [Relacionado(NominaPersonal.history.filter(personal_id=self.pk),
                            lambda r: f"Nómina desde {r.vigente_desde:%d/%m/%Y}",
                            excluir=("personal",))]  # fmt: skip


AYUDA_COSTE_EMPRESA = (
    "Coste empresa: salario bruto + Seguridad Social a cargo de la empresa, con las pagas "
    "extra prorrateadas (el coste de un año entre 12)."
)


class NominaPersonal(ModeloAuditado):
    """Coste mensual de una persona (nómina + Seguridad Social a cargo de la empresa) desde una
    fecha. Vale hasta la siguiente."""

    personal = models.ForeignKey(Personal, on_delete=models.CASCADE, related_name="nominas")
    vigente_desde = models.DateField("desde")
    coste_mensual = importe(
        "coste empresa mensual",
        validators=[MinValueValidator(CERO)],
        help_text=AYUDA_COSTE_EMPRESA,
    )

    history = HistoricalRecords()
    parte_permisos = PARTE_PERSONAL
    campos_nominas = ("coste_mensual",)

    class Meta:
        verbose_name = "nómina"
        verbose_name_plural = "nóminas"
        ordering = ["personal", "vigente_desde"]
        constraints = [models.UniqueConstraint(fields=["personal", "vigente_desde"],
                                               name="nomina_unica_por_fecha")]  # fmt: skip

    def __str__(self):
        return f"{self.personal} desde {self.vigente_desde:%d/%m/%Y}"


class RegistroCosteHora(ModeloAuditado):
    """Historial del coste hora vigente: cada vez que cambia (al cambiar el personal, una
    nómina, un gasto o el calendario, o al llegar la fecha de un alta o una baja) queda aquí con
    su importe, su desglose y el motivo."""

    fecha = models.DateTimeField(auto_now_add=True)
    coste_hora = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    desglose = models.JSONField(default=dict, blank=True)
    motivo = models.CharField(max_length=255)

    parte_permisos = PARTE_CIERRE
    campos_margen = ("coste_hora",)

    class Meta:
        verbose_name = "cambio del coste hora"
        verbose_name_plural = "historial del coste hora"
        ordering = ["-fecha", "-pk"]

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y %H:%M} {self.motivo}"


class CierreMensual(ModeloAuditado):
    """Control del mes: el coste hora real (costes reales ÷ la parte del año de las horas
    productivas) frente al vigente usado. No alimenta los presupuestos. Cerrado, sus cifras no
    cambian; solo Gerencia lo reabre, con motivo."""

    ABIERTO, CERRADO, REABIERTO = "abierto", "cerrado", "reabierto"
    ESTADOS = [(ABIERTO, "Abierto"), (CERRADO, "Cerrado"), (REABIERTO, "Reabierto")]

    anio = models.PositiveSmallIntegerField("año")
    mes = models.PositiveSmallIntegerField(validators=[MinValueValidator(1),
                                                       MaxValueValidator(12)])  # fmt: skip
    estado = models.CharField(max_length=10, choices=ESTADOS, default=ABIERTO, editable=False)
    dias_laborables = models.PositiveSmallIntegerField("días laborables", default=0)
    jornada = models.DecimalField("jornada (h)", max_digits=4, decimal_places=2, default=CERO)
    operarios_productivos = models.DecimalField(max_digits=8, decimal_places=2, default=CERO)
    personas_estructura = models.DecimalField(max_digits=8, decimal_places=2, default=CERO)
    nominas_productivas = importe("nóminas productivas", default=CERO)
    nominas_estructura = importe("nóminas de estructura", default=CERO)
    gastos_estructura = importe("gastos de estructura", default=CERO)
    otros_costes = importe("otros costes del mes", default=CERO,
                           help_text="Lo que falte en los gastos registrados.")  # fmt: skip
    nota_otros_costes = models.CharField("qué son los otros costes", max_length=255, blank=True)
    horas_teoricas = models.DecimalField(max_digits=12, decimal_places=2, default=CERO)
    horas_efectivas = models.DecimalField("horas del mes", max_digits=12, decimal_places=2,
                                          default=CERO)  # fmt: skip
    pct_horas_efectivas = models.DecimalField("horas del mes frente a la parte del año (%)",
                                              max_digits=6, decimal_places=2,
                                              default=CERO)  # fmt: skip
    coste_hora_real = models.DecimalField(max_digits=12, decimal_places=4, null=True,
                                          blank=True)  # fmt: skip
    coste_hora_previsto = models.DecimalField("coste hora vigente usado", max_digits=12,
                                              decimal_places=4, null=True, blank=True)  # fmt: skip
    desviacion_pct = models.DecimalField("desviación (%)", max_digits=7, decimal_places=2,
                                         null=True, blank=True)  # fmt: skip
    aviso_desviacion = models.BooleanField(default=False)
    por_seccion = models.JSONField(default=list, blank=True)
    con_ausencias = models.BooleanField("horas con las ausencias reales", default=False)
    dias_ausencia = models.DecimalField("días de ausencia del personal de obra", max_digits=8,
                                        decimal_places=2, default=CERO)  # fmt: skip
    cerrado_por = models.ForeignKey("core.Usuario", null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+")  # fmt: skip
    cerrado_en = models.DateTimeField(null=True, blank=True)
    motivo_reapertura = models.CharField("motivo de la reapertura", max_length=255, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_CIERRE
    campos_importe = ("nominas_productivas", "nominas_estructura", "gastos_estructura",
                      "otros_costes", "coste_hora_real", "coste_hora_previsto")  # fmt: skip
    campos_internos = ("por_seccion",)

    class Meta:
        verbose_name = "cierre mensual"
        verbose_name_plural = "cierres mensuales"
        ordering = ["-anio", "-mes"]
        constraints = [models.UniqueConstraint(fields=["anio", "mes"], name="cierre_unico_mes")]

    def __str__(self):
        return f"Cierre de {NOMBRES_MES[self.mes - 1]} de {self.anio}"

    @property
    def cerrado(self) -> bool:
        return self.estado == self.CERRADO

    @property
    def costes_reales(self) -> Decimal:
        return (self.nominas_productivas + self.nominas_estructura + self.gastos_estructura
                + self.otros_costes)  # fmt: skip


NOMBRES_MES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
               "septiembre", "octubre", "noviembre", "diciembre"]  # fmt: skip


# ── Análisis del coste hora y simulador ────────────────────────────────────────

PARTE_ANALISIS = "analisis"


class PrecioHoraReferencia(ModeloAuditado):
    """El precio hora con el que se compara el coste hora (de mercado, el de la competencia, el
    que se suele cobrar…). Vale el último que ya ha empezado."""

    importe = models.DecimalField("precio hora (€/h)", max_digits=10, decimal_places=2,
                                  validators=[MinValueValidator(Decimal("0.01"))])  # fmt: skip
    vigente_desde = models.DateField("desde")
    descripcion = models.CharField(
        "de dónde sale", max_length=200, blank=True,
        help_text="Por ejemplo: «precio habitual de la zona».",
    )  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_ANALISIS
    campos_importe = ("importe",)

    class Meta:
        verbose_name = "precio hora de referencia"
        verbose_name_plural = "precios hora de referencia"
        ordering = ["-vigente_desde", "-pk"]

    def __str__(self):
        return f"{self.importe} €/h desde {self.vigente_desde:%d/%m/%Y}"


class EscenarioCosteHora(ModeloAuditado):
    """Una simulación guardada con nombre: solo los cambios que se prueban (operarios, personal
    de estructura, sueldos, gastos, vacaciones, jornada) y la partida tipo. No toca el personal,
    los gastos ni el calendario reales; se recalcula siempre con los datos del día."""

    nombre = models.CharField(max_length=120, unique=True)
    notas = models.TextField(blank=True)
    cambios = models.JSONField(default=dict, blank=True)
    partida = models.ForeignKey(
        "catalogos.Partida", verbose_name="partida tipo", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_ANALISIS
    campos_importe = ("cambios",)

    class Meta:
        verbose_name = "escenario del simulador"
        verbose_name_plural = "escenarios del simulador"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre
