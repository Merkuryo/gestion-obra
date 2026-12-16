"""Final de la obra:

- **Precio contradictorio** (`PrecioContradictorio`): una partida nueva de la obra con su precio.
  Propuesto (Oficina técnica o Administración) → aprobado (Gerencia) → aceptado por el cliente
  (con fecha y su referencia). Al aceptarlo se crea su línea de contrato, que ya se mide en las
  valoradas como las demás. Rechazado o anulado con motivo; nunca se borra.
- **Certificación final** (`CertificacionFinal`), una por obra y sección: las mediciones finales
  a origen (la última valorada aprobada) frente a lo contratado, con las partidas de más y de
  menos y los precios contradictorios; lo reconocido por el cliente (sus proformas), la
  desviación a origen y cómo se cierra (reconocida o asumida, con motivo), y las retenciones
  pendientes con su fecha de devolución. Borrador → aprobada (Gerencia): al aprobar se congelan
  los importes y, con todas las secciones certificadas, la obra pasa a liquidada y empieza la
  garantía. Anulada con motivo (el número no se reutiliza).
- **Devolución de retenciones** (`DevolucionRetencion`): lo que el cliente nos devuelve y lo que
  devolvemos a cada subcontrata. Con todo devuelto, la obra en garantía se cierra.

La lógica está en certificacion/servicios.py."""

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado

PARTE = "certificacion"


def _importe(nombre, **opciones):
    return models.DecimalField(nombre, max_digits=14, decimal_places=2, default=0, **opciones)


class PrecioContradictorio(ModeloAuditado):
    PROPUESTO, APROBADO, ACEPTADO, RECHAZADO, ANULADO = (
        "propuesto", "aprobado", "aceptado", "rechazado", "anulado")  # fmt: skip
    ESTADOS = [(PROPUESTO, "Propuesto"), (APROBADO, "Aprobado por Gerencia"),
               (ACEPTADO, "Aceptado por el cliente"), (RECHAZADO, "Rechazado"),
               (ANULADO, "Anulado")]  # fmt: skip

    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT,
                             related_name="contradictorios")  # fmt: skip
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    orden = models.PositiveIntegerField(editable=False)
    numero = models.CharField("número", max_length=60, editable=False)
    codigo = models.CharField("código", max_length=40, blank=True,
                              help_text="Vacío: el número del contradictorio.")  # fmt: skip
    unidad = models.CharField(max_length=20)
    descripcion = models.TextField("descripción")
    precio = models.DecimalField(max_digits=14, decimal_places=4)
    medicion_estimada = models.DecimalField(
        "medición estimada", max_digits=14, decimal_places=3, default=0,
        help_text="La que se espera ejecutar; pasa a ser la contratada de su línea.",
    )  # fmt: skip
    justificacion = models.TextField(
        "justificación", blank=True, help_text="Por qué hace falta y cómo se ha calculado."
    )
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PROPUESTO, editable=False)
    aprobado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+",
                                     editable=False)  # fmt: skip
    aprobado_en = models.DateTimeField(null=True, blank=True, editable=False)
    fecha_aceptacion = models.DateField("aceptado por el cliente el", null=True, blank=True,
                                        editable=False)  # fmt: skip
    referencia_cliente = models.CharField(
        "referencia de la aceptación", max_length=150, blank=True, editable=False,
        help_text="Documento, correo o persona del cliente que lo acepta.",
    )  # fmt: skip
    motivo = models.CharField("motivo del rechazo o la anulación", max_length=255, blank=True,
                              editable=False)  # fmt: skip
    linea = models.OneToOneField("obras.LineaContrato", null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="contradictorio",
                                 editable=False, verbose_name="línea de contrato")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_importe = ("precio",)

    class Meta:
        verbose_name = "precio contradictorio"
        verbose_name_plural = "precios contradictorios"
        ordering = ["obra", "orden"]
        constraints = [
            models.UniqueConstraint(fields=["obra", "orden"], name="orden_unico_de_contradictorio"),
        ]

    def __str__(self):
        return f"{self.numero} {self.descripcion[:60]}".strip()

    @property
    def editable(self) -> bool:
        return self.estado == self.PROPUESTO

    @property
    def importe_estimado(self):
        from decimal import ROUND_HALF_UP, Decimal

        return (self.medicion_estimada * self.precio).quantize(Decimal("0.01"), ROUND_HALF_UP)


class CertificacionFinal(ModeloAuditado):
    BORRADOR, APROBADA, ANULADA = "borrador", "aprobada", "anulada"
    ESTADOS = [(BORRADOR, "Borrador"), (APROBADA, "Aprobada"), (ANULADA, "Anulada")]
    SIN_DESVIACION, RECONOCIDA, ASUMIDA = "", "reconocida", "asumida"
    CIERRES = [(RECONOCIDA, "Reconocida por el cliente"), (ASUMIDA, "Asumida por la empresa")]

    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT,
                             related_name="certificaciones")  # fmt: skip
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    orden = models.PositiveIntegerField(editable=False)
    numero = models.CharField("número", max_length=60, editable=False)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=BORRADOR, editable=False)
    fecha = models.DateField("fecha de la certificación", null=True, blank=True, editable=False,
                             help_text="La de su aprobación: de ella cuenta la devolución de "
                             "las retenciones.")  # fmt: skip
    cierre_desviacion = models.CharField("cierre de la desviación", max_length=12,
                                         choices=CIERRES, blank=True)  # fmt: skip
    motivo_desviacion = models.CharField("motivo", max_length=255, blank=True)
    notas = models.TextField(blank=True)
    # Lo que se liquidó (congelado al aprobar)
    valorada = models.ForeignKey("obras.Valorada", null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="+", editable=False,
                                 verbose_name="última valorada")  # fmt: skip
    ultima_proforma = models.ForeignKey("proformas.ProformaRecibida", null=True, blank=True,
                                        on_delete=models.PROTECT, related_name="+",
                                        editable=False)  # fmt: skip
    contratado = _importe("contratado", editable=False)
    ejecutado = _importe("ejecutado a origen", editable=False)
    de_mas = _importe("partidas de más", editable=False)
    de_menos = _importe("partidas de menos", editable=False)
    contradictorios = _importe("precios contradictorios", editable=False)
    reconocido = _importe("reconocido por el cliente", editable=False)
    desviacion = _importe("desviación a origen", editable=False)
    retencion_cliente = _importe("retención del cliente", editable=False)
    retencion_subcontratas = _importe("retenciones a subcontratas", editable=False)
    devolucion_cliente = models.DateField("devolución de la retención del cliente", null=True,
                                          blank=True, editable=False)  # fmt: skip
    detalle = models.JSONField(default=dict, blank=True, editable=False)
    datos_empresa = models.JSONField(default=dict, blank=True, editable=False)
    aprobada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+",
                                     editable=False)  # fmt: skip
    aprobada_en = models.DateTimeField(null=True, blank=True, editable=False)
    motivo_anulacion = models.CharField("motivo de la anulación", max_length=255, blank=True,
                                        editable=False)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_importe = ("contratado", "ejecutado", "de_mas", "de_menos", "contradictorios",
                      "reconocido", "desviacion", "retencion_cliente",
                      "retencion_subcontratas")  # fmt: skip
    campos_internos = ("detalle", "datos_empresa")

    class Meta:
        verbose_name = "certificación final"
        verbose_name_plural = "certificaciones finales"
        ordering = ["obra", "seccion", "orden"]
        constraints = [
            models.UniqueConstraint(
                fields=["obra", "seccion"], condition=~models.Q(estado="anulada"),
                name="una_certificacion_final_por_obra_y_seccion", nulls_distinct=False,
                violation_error_message="Esta obra ya tiene certificación final en esa sección.",
            ),
            models.UniqueConstraint(fields=["obra", "orden"],
                                    name="orden_unico_de_certificacion_final"),
        ]  # fmt: skip

    def __str__(self):
        return f"Certificación final {self.numero}"

    @property
    def editable(self) -> bool:
        return self.estado == self.BORRADOR


class DevolucionRetencion(ModeloAuditado):
    """Retención de garantía devuelta: la que nos devuelve el cliente (cobro, por obra y
    sección) o la que devolvemos a una subcontrata (pago, por contrato)."""

    COBRO, PAGO = "cobro", "pago"
    TIPOS = [(COBRO, "Nos la devuelve el cliente"), (PAGO, "La devolvemos a la subcontrata")]

    tipo = models.CharField(max_length=5, choices=TIPOS)
    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT,
                             related_name="devoluciones_retencion")  # fmt: skip
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    contrato = models.ForeignKey("subcontratacion.ContratoSubcontrata", null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="devoluciones")  # fmt: skip
    fecha = models.DateField()
    importe = models.DecimalField(max_digits=14, decimal_places=2)
    nota = models.CharField(max_length=255, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_importe = ("importe",)

    class Meta:
        verbose_name = "devolución de retención"
        verbose_name_plural = "devoluciones de retención"
        ordering = ["obra", "fecha", "pk"]

    def __str__(self):
        return f"Devolución de retención del {self.fecha:%d/%m/%Y}"
