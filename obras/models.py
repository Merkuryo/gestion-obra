"""Obras: nacen al aceptar un presupuesto (obras/servicios.py), con su código analítico
(código del cliente + sufijo de obra, de ancho fijo) y las líneas de contrato copiadas de las
partidas del presupuesto aceptado, a precio cerrado. Antes de aceptar no hay obra: el
presupuesto lleva una «obra prevista».

La obra es el centro de coste: en 1B colgarán de ella la producción, las valoradas y las
proformas. `tiene_movimientos()` dice si ya tiene algo de eso (hoy, nada), porque deshacer la
aceptación solo se puede sin movimientos."""

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from condiciones.models import TIPO_IVA_GENERAL, TIPOS_IVA, Condiciones
from core.models import ModeloAuditado
from empresa.provincias import OPCIONES as OPCIONES_PROVINCIAS

PARTE = "obras"
PARTE_ACEPTACION = "aceptacion"


class Obra(Condiciones, ModeloAuditado):
    EN_PREPARACION, EN_PRODUCCION, PARALIZADA = "preparacion", "produccion", "paralizada"
    TERMINADA, LIQUIDADA, EN_GARANTIA, CERRADA = "terminada", "liquidada", "garantia", "cerrada"
    ESTADOS = [
        (EN_PREPARACION, "En preparación"), (EN_PRODUCCION, "En producción"),
        (PARALIZADA, "Paralizada"), (TERMINADA, "Terminada"), (LIQUIDADA, "Liquidada"),
        (EN_GARANTIA, "En garantía"), (CERRADA, "Cerrada"),
    ]  # fmt: skip

    cliente = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                related_name="obras")  # fmt: skip
    codigo = models.CharField("código", max_length=12, unique=True, editable=False,
                              help_text="Código del cliente + sufijo de obra.")  # fmt: skip
    nombre = models.CharField(max_length=200)
    direccion = models.CharField("dirección", max_length=255, blank=True)
    poblacion = models.CharField("población", max_length=100, blank=True)
    provincia = models.CharField(max_length=20, blank=True, choices=OPCIONES_PROVINCIAS,
                                 help_text="De ella sale la comunidad autónoma: sus festivos "
                                           "cuentan para quien está asignado.")  # fmt: skip
    km_base = models.DecimalField("distancia desde la base (km)", max_digits=8,
                                  decimal_places=2, null=True, blank=True)  # fmt: skip
    nivel_propio = models.PositiveSmallIntegerField(
        "nuestro nivel en la cadena de subcontratación", default=1,
        help_text="0: somos el contratista principal; 1: subcontrata de primer nivel del "
        "contratista; 2: de segundo nivel…",
    )  # fmt: skip
    fecha_inicio_prevista = models.DateField("inicio previsto", null=True, blank=True)
    fecha_inicio_real = models.DateField("inicio real", null=True, blank=True)
    fecha_fin_prevista = models.DateField("fin previsto", null=True, blank=True)
    fecha_fin_real = models.DateField("fin real", null=True, blank=True)
    estado = models.CharField(max_length=12, choices=ESTADOS, default=EN_PREPARACION,
                              editable=False)  # fmt: skip
    contactos = models.ManyToManyField("terceros.Contacto", blank=True, related_name="obras",
                                       verbose_name="personas de contacto")  # fmt: skip
    secciones = models.ManyToManyField("empresa.Seccion", blank=True, related_name="obras")
    asignados = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="obras_asignadas",
        verbose_name="personas asignadas",
        help_text="Quien ve la obra con el ámbito «solo las asignadas» (p. ej. su jefe de obra).",
    )  # fmt: skip
    sin_isp = models.BooleanField("sin inversión del sujeto pasivo", default=False)
    tipo_iva = models.PositiveSmallIntegerField(
        "tipo de IVA (%)", choices=TIPOS_IVA, default=TIPO_IVA_GENERAL,
        help_text="Copiado del presupuesto al aceptarlo; el de las proformas con IVA general.",
    )  # fmt: skip
    # El presupuesto con el que se dio de alta: deshacer su aceptación borra la obra
    presupuesto_alta = models.ForeignKey(
        "presupuestos.Presupuesto", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", editable=False, verbose_name="dada de alta con el presupuesto",
    )  # fmt: skip

    history = HistoricalRecords(m2m_fields=[contactos, secciones, asignados])
    parte_permisos = PARTE

    class Meta:
        verbose_name = "obra"
        verbose_name_plural = "obras"
        ordering = ["-codigo"]

    @property
    def comunidad_autonoma(self) -> str:
        """La de su provincia («» sin provincia)."""
        from empresa.provincias import comunidad_de

        return comunidad_de(self.provincia)

    def __str__(self):
        return f"{self.codigo} {self.nombre}"

    def esta_asignada(self, usuario) -> bool:
        """Para el ámbito «solo las asignadas» de los permisos (core/permisos.py)."""
        return self.asignados.filter(pk=usuario.pk).exists()

    def tiene_movimientos(self) -> bool:
        """Producción, valoradas, contratos de subcontrata, proformas recibidas o precios
        contradictorios."""
        return (self.valoradas.exists() or self.contratos_subcontrata.exists()
                or self.proformas_recibidas.exists()
                or self.contradictorios.exists())  # fmt: skip


class LineaContrato(ModeloAuditado):
    """Una partida del presupuesto aceptado, copiada a la obra a precio cerrado. Es la base de
    las valoradas (1B): las mediciones se irán sumando a origen hasta la contratada."""

    obra = models.ForeignKey(Obra, on_delete=models.CASCADE, related_name="lineas")
    presupuesto = models.ForeignKey(
        "presupuestos.Presupuesto", null=True, blank=True, on_delete=models.PROTECT,
        related_name="lineas_contrato",
        help_text="Vacío en la línea de un precio contradictorio aceptado por el cliente.",
    )  # fmt: skip
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    partida_origen = models.ForeignKey("presupuestos.Linea", null=True, blank=True,
                                       on_delete=models.SET_NULL, related_name="+",
                                       verbose_name="partida del presupuesto")  # fmt: skip
    orden = models.PositiveIntegerField(default=0)
    capitulo = models.CharField("capítulo", max_length=255, blank=True)
    codigo = models.CharField("código", max_length=40, blank=True)
    unidad = models.CharField(max_length=20, blank=True)
    descripcion = models.TextField("descripción")
    medicion_contratada = models.DecimalField(max_digits=14, decimal_places=3)
    precio = models.DecimalField(max_digits=14, decimal_places=4)
    importe = models.DecimalField(max_digits=14, decimal_places=2)
    pct_aviso_exceso = models.DecimalField("aviso de exceso (%)", max_digits=5,
                                           decimal_places=2, default=10)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_importe = ("precio", "importe")

    class Meta:
        verbose_name = "línea de contrato"
        verbose_name_plural = "líneas de contrato"
        ordering = ["obra", "presupuesto", "orden"]

    def __str__(self):
        return f"{self.codigo} {self.descripcion[:60]}".strip()


class AltaPreparada(ModeloAuditado):
    """Lo que Administración deja preparado en el asistente de aceptación (obra nueva o
    existente, datos y códigos propuestos) para que Gerencia lo revise y lo confirme."""

    presupuesto = models.OneToOneField("presupuestos.Presupuesto", on_delete=models.CASCADE,
                                       related_name="alta_preparada")  # fmt: skip
    obra_existente = models.ForeignKey(Obra, null=True, blank=True, on_delete=models.CASCADE,
                                       related_name="+")  # fmt: skip
    nombre = models.CharField(max_length=200, blank=True)
    direccion = models.CharField("dirección", max_length=255, blank=True)
    poblacion = models.CharField("población", max_length=100, blank=True)
    provincia = models.CharField(max_length=20, blank=True, choices=OPCIONES_PROVINCIAS)
    codigo_cliente = models.CharField(max_length=6, blank=True)
    sufijo_obra = models.CharField(max_length=6, blank=True)
    nivel_propio = models.PositiveSmallIntegerField("nuestro nivel en la subcontratación",
                                                    default=1)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_ACEPTACION

    class Meta:
        verbose_name = "alta de obra preparada"
        verbose_name_plural = "altas de obra preparadas"

    def __str__(self):
        return f"Alta preparada de {self.presupuesto}"


PARTE_VALORADAS = "valoradas"


class Periodo(ModeloAuditado):
    """Periodo de producción de una sección de la obra: del día siguiente al corte anterior al
    día de corte (sin día de corte, el mes natural). Abierto hasta aprobar su valorada; solo
    uno abierto por obra y sección."""

    ABIERTO, CERRADO = "abierto", "cerrado"
    ESTADOS = [(ABIERTO, "Abierto"), (CERRADO, "Cerrado")]

    obra = models.ForeignKey(Obra, on_delete=models.CASCADE, related_name="periodos")
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    desde = models.DateField()
    hasta = models.DateField()
    estado = models.CharField(max_length=8, choices=ESTADOS, default=ABIERTO, editable=False)

    history = HistoricalRecords()
    parte_permisos = PARTE_VALORADAS

    class Meta:
        verbose_name = "periodo"
        verbose_name_plural = "periodos"
        ordering = ["obra", "seccion", "desde"]
        constraints = [
            models.UniqueConstraint(
                fields=["obra", "seccion"], condition=models.Q(estado="abierto"),
                name="un_periodo_abierto_por_obra_y_seccion", nulls_distinct=False,
                violation_error_message="Ya hay un periodo abierto en esta obra y sección.",
            ),
        ]  # fmt: skip

    def __str__(self):
        return f"{self.desde:%d/%m/%Y} – {self.hasta:%d/%m/%Y}"


class Valorada(ModeloAuditado):
    """Valorada propia de un periodo: la medición a origen de cada línea de contrato de la
    sección. Borrador (mide el jefe de obra) → revisada (oficina técnica) → aprobada
    (Gerencia): aprobada no cambia nunca; los errores se corrigen en la medición a origen del
    periodo siguiente."""

    BORRADOR, REVISADA, APROBADA = "borrador", "revisada", "aprobada"
    ESTADOS = [(BORRADOR, "Borrador"), (REVISADA, "Revisada"), (APROBADA, "Aprobada")]

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="valoradas")
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    periodo = models.OneToOneField(Periodo, on_delete=models.PROTECT, related_name="valorada")
    numero = models.PositiveIntegerField("número", editable=False,
                                         help_text="1, 2, 3… por obra y sección.")  # fmt: skip
    estado = models.CharField(max_length=10, choices=ESTADOS, default=BORRADOR, editable=False)
    notas = models.TextField(blank=True)
    revisada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+",
                                     editable=False)  # fmt: skip
    revisada_en = models.DateTimeField(null=True, blank=True, editable=False)
    aprobada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+",
                                     editable=False)  # fmt: skip
    aprobada_en = models.DateTimeField(null=True, blank=True, editable=False)
    # Importes congelados al aprobar (antes se calculan al vuelo)
    importe_origen = models.DecimalField(max_digits=14, decimal_places=2, null=True,
                                         blank=True, editable=False)  # fmt: skip
    importe_anterior = models.DecimalField(max_digits=14, decimal_places=2, null=True,
                                           blank=True, editable=False)  # fmt: skip
    importe_periodo = models.DecimalField(max_digits=14, decimal_places=2, null=True,
                                          blank=True, editable=False)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_VALORADAS
    campos_importe = ("importe_origen", "importe_anterior", "importe_periodo")

    class Meta:
        verbose_name = "valorada"
        verbose_name_plural = "valoradas"
        ordering = ["obra", "seccion", "numero"]
        constraints = [
            models.UniqueConstraint(fields=["obra", "seccion", "numero"],
                                    name="valorada_unica_por_numero", nulls_distinct=False),
        ]  # fmt: skip

    def __str__(self):
        seccion = f" {self.seccion.codigo}" if self.seccion_id else ""
        return f"Valorada {self.numero}{seccion} · {self.obra.codigo}"

    @property
    def editable(self) -> bool:
        return self.estado != self.APROBADA


class LineaValorada(ModeloAuditado):
    """Medición de una línea de contrato en una valorada. Se escribe la medición a origen; la
    anterior es la a origen de la valorada aprobada anterior y la del periodo, la diferencia
    (puede ser negativa si se corrige un error)."""

    valorada = models.ForeignKey(Valorada, on_delete=models.CASCADE, related_name="lineas")
    linea = models.ForeignKey(LineaContrato, on_delete=models.PROTECT, related_name="mediciones")
    medicion_anterior = models.DecimalField(max_digits=14, decimal_places=3, default=0,
                                            editable=False)  # fmt: skip
    medicion_origen = models.DecimalField("medición a origen", max_digits=14, decimal_places=3,
                                          default=0)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_VALORADAS

    class Meta:
        verbose_name = "línea de la valorada"
        verbose_name_plural = "líneas de la valorada"
        ordering = ["valorada", "linea__orden"]
        constraints = [
            models.UniqueConstraint(fields=["valorada", "linea"], name="linea_unica_en_valorada"),
        ]

    def __str__(self):
        return f"{self.linea} · {self.medicion_origen}"

    @property
    def medicion_periodo(self):
        return self.medicion_origen - self.medicion_anterior
