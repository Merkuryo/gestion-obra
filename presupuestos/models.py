"""Presupuesto base: presupuesto con su obra prevista, versiones, capítulos y líneas.

- El presupuesto va contra un **cliente** (que puede ser potencial, sin código) y una **obra
  prevista** (nombre, dirección, población y persona de contacto del banco de contactos), sin
  crear la obra: la obra se da de alta al aceptarlo.
- Número `AAAAMMDD[-n]`, global por día (`servicios.numerar_presupuesto`); no se reutiliza.
- Guarda las **condiciones especiales de la obra prevista** (condiciones.Condiciones; vacías =
  heredan del cliente y de la empresa), que se copian a la obra al aceptar.
- Cada presupuesto tiene versiones (la primera sin marca; después `R2`, `R3`…); cada versión,
  su árbol de capítulos (anidados) y líneas. Hermanos ordenados por `orden`: capítulos y
  líneas de un mismo nivel comparten la numeración.
- La línea guarda lo que llega del cliente (código, orden, unidad, descripción original,
  medición) y lo propio (descripción de trabajo, medición revisada, clase). Sin valorar: la
  valoración llega con el presupuestador.
"""

from django.db import models
from simple_history.models import HistoricalRecords

from condiciones.models import Condiciones
from core.models import ModeloAuditado

PARTE = "presupuestos"


class Licitacion(ModeloAuditado):
    """Grupo de licitación: el mismo estudio ofertado a varios clientes."""

    nombre = models.CharField(max_length=200, help_text="El de la obra prevista.")
    notas = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE

    class Meta:
        verbose_name = "grupo de licitación"
        verbose_name_plural = "grupos de licitación"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class ContadorDiario(ModeloAuditado):
    """Cuántos presupuestos se han numerado cada día (se bloquea con select_for_update)."""

    fecha = models.DateField(unique=True)
    ultimo = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "contador diario de presupuestos"
        verbose_name_plural = "contadores diarios de presupuestos"

    def __str__(self):
        return f"{self.fecha:%Y%m%d}: {self.ultimo}"


class Presupuesto(Condiciones, ModeloAuditado):
    ESTUDIO, FIRME = "estudio", "firme"
    TIPOS = [(ESTUDIO, "Estudio"), (FIRME, "Obra en firme")]
    BORRADOR, ENVIADO, ACEPTADO, RECHAZADO, CADUCADO = (
        "borrador", "enviado", "aceptado", "rechazado", "caducado")  # fmt: skip
    ESTADOS = [(BORRADOR, "Borrador"), (ENVIADO, "Enviado"), (ACEPTADO, "Aceptado"),
               (RECHAZADO, "Rechazado"), (CADUCADO, "Caducado")]  # fmt: skip

    numero = models.CharField("número", max_length=20, unique=True, editable=False)
    fecha = models.DateField(editable=False)
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="presupuestos",
                                verbose_name="sección")  # fmt: skip
    tipo = models.CharField(max_length=10, choices=TIPOS)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=BORRADOR, editable=False)
    cliente = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                related_name="presupuestos")  # fmt: skip
    contacto = models.ForeignKey(
        "terceros.Contacto", null=True, blank=True, on_delete=models.PROTECT,
        related_name="presupuestos", verbose_name="persona de contacto",
        help_text="Jefe de obra o de producción, del banco de contactos.",
    )  # fmt: skip
    obra_prevista_nombre = models.CharField("obra prevista", max_length=200)
    obra_prevista_direccion = models.CharField("dirección de la obra", max_length=255,
                                               blank=True)  # fmt: skip
    obra_prevista_poblacion = models.CharField("población de la obra", max_length=100,
                                               blank=True)  # fmt: skip
    licitacion = models.ForeignKey(Licitacion, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="presupuestos",
                                   verbose_name="grupo de licitación")  # fmt: skip
    duplicado_de = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="duplicados", editable=False)  # fmt: skip
    validez_dias = models.PositiveSmallIntegerField("validez (días)")
    pct_financiero = models.DecimalField("gasto financiero (%)", max_digits=5, decimal_places=2)
    notas = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE

    class Meta:
        verbose_name = "presupuesto"
        verbose_name_plural = "presupuestos"
        ordering = ["-fecha", "-numero"]

    def __str__(self):
        return self.numero

    @property
    def version_actual(self):
        return self.versiones.order_by("-numero").first()


class Version(ModeloAuditado):
    ABIERTA, ENVIADA, ACEPTADA = "abierta", "enviada", "aceptada"
    ESTADOS = [(ABIERTA, "Abierta"), (ENVIADA, "Enviada"), (ACEPTADA, "Aceptada")]

    presupuesto = models.ForeignKey(Presupuesto, on_delete=models.PROTECT,
                                    related_name="versiones")  # fmt: skip
    numero = models.PositiveSmallIntegerField("número", default=1)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=ABIERTA)
    fecha_envio = models.DateTimeField(null=True, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE

    class Meta:
        verbose_name = "versión"
        verbose_name_plural = "versiones"
        ordering = ["presupuesto", "numero"]
        constraints = [models.UniqueConstraint(fields=["presupuesto", "numero"],
                                               name="version_unica")]  # fmt: skip

    def __str__(self):
        return f"{self.presupuesto.numero}{f' R{self.numero}' if self.numero > 1 else ''}"

    @property
    def editable(self):
        return self.estado == self.ABIERTA


class Capitulo(ModeloAuditado):
    version = models.ForeignKey(Version, on_delete=models.CASCADE, related_name="capitulos")
    padre = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE,
                              related_name="subcapitulos")  # fmt: skip
    orden = models.PositiveIntegerField(default=0)
    codigo = models.CharField("código", max_length=40, blank=True)
    titulo = models.CharField("título", max_length=255)

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_internos = ["orden"]

    class Meta:
        verbose_name = "capítulo"
        verbose_name_plural = "capítulos"
        ordering = ["orden", "pk"]
        indexes = [models.Index(fields=["version", "padre", "orden"])]

    def __str__(self):
        return f"{self.codigo} {self.titulo}".strip()


class Linea(ModeloAuditado):
    INCLUIDA, EXCLUIDA, OPCIONAL, IN_SITU, ALZADA = (
        "incluida", "excluida", "opcional", "in_situ", "alzada")  # fmt: skip
    CLASES = [(INCLUIDA, "Incluida"), (EXCLUIDA, "Excluida"), (OPCIONAL, "Opcional"),
              (IN_SITU, "A valorar in situ"), (ALZADA, "Partida alzada")]  # fmt: skip
    MANUAL, BANCO = "manual", "banco"
    ORIGENES = [(MANUAL, "Manual"), (BANCO, "Banco de precios")]

    version = models.ForeignKey(Version, on_delete=models.CASCADE, related_name="lineas")
    capitulo = models.ForeignKey(Capitulo, null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="lineas", verbose_name="capítulo")  # fmt: skip
    orden = models.PositiveIntegerField(default=0)
    codigo = models.CharField("código", max_length=40, blank=True,
                              help_text="El del cliente, si lo trae.")  # fmt: skip
    orden_cliente = models.PositiveIntegerField("orden del cliente", null=True, blank=True)
    unidad = models.CharField(max_length=20, blank=True)
    resumen = models.CharField(max_length=255)
    descripcion_original = models.TextField(
        "descripción original", blank=True,
        help_text="El texto del cliente, con valor contractual: no se cambia después del alta.",
    )  # fmt: skip
    descripcion_trabajo = models.TextField("descripción de trabajo", blank=True)
    medicion_cliente = models.DecimalField("medición del cliente", max_digits=14,
                                           decimal_places=3, null=True, blank=True)  # fmt: skip
    medicion_revisada = models.DecimalField("medición revisada", max_digits=14,
                                            decimal_places=3, null=True, blank=True)  # fmt: skip
    precio_referencia = models.DecimalField(
        "precio del proyectista", max_digits=14, decimal_places=4, null=True, blank=True,
        help_text="Solo como referencia, para ver la baja de la oferta.",
    )  # fmt: skip
    clase = models.CharField(max_length=10, choices=CLASES, default=INCLUIDA)
    motivo = models.CharField(max_length=255, blank=True,
                              help_text="Por qué se excluye o queda fuera.")  # fmt: skip
    origen = models.CharField(max_length=10, choices=ORIGENES, default=MANUAL, editable=False)
    partida_banco = models.ForeignKey("catalogos.Partida", null=True, blank=True,
                                      on_delete=models.SET_NULL, related_name="+",
                                      verbose_name="partida del banco")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_importe = ["precio_referencia"]
    campos_internos = ["orden"]

    class Meta:
        verbose_name = "línea"
        verbose_name_plural = "líneas"
        ordering = ["orden", "pk"]
        indexes = [models.Index(fields=["version", "capitulo", "orden"])]

    def __str__(self):
        return f"{self.codigo} {self.resumen}".strip()
