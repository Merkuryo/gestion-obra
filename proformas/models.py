"""Proformas. La proforma la emite el que paga:

- **Emitida a una subcontrata** (`ProformaEmitida`): la emites tú desde una valorada de
  subcontrata aprobada. Borrador → emitida (número definitivo, importes y datos congelados) →
  facturada por la subcontrata → pagada; anulada con motivo (el número no se reutiliza). Su
  suma es el coste de subcontratas.
- **Recibida del cliente** (`ProformaRecibida`): la emite el cliente; se archiva con su PDF y
  su número y se cruza con tu valorada propia del mismo periodo (desviación del mes y a
  origen). Recibida → cruzada → facturada → cobrada parcialmente → cobrada, con cobros
  parciales. Su suma es la facturación.

La lógica está en proformas/servicios.py."""

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from condiciones.models import REGIMENES_IVA
from core.models import ModeloAuditado

PARTE_EMITIDAS = "proformas_emitidas"
PARTE_RECIBIDAS = "proformas_recibidas"
LEYENDA_ISP = ("Operación con inversión del sujeto pasivo conforme al art. 84.Uno.2.º f) de "
               "la Ley 37/1992 del IVA.")  # fmt: skip


def _importe(nombre):
    return models.DecimalField(nombre, max_digits=14, decimal_places=2, default=0)


def _pct(nombre):
    return models.DecimalField(nombre, max_digits=5, decimal_places=2, default=0)


class Importes(models.Model):
    """Base, retención (sobre la base), IVA o ISP y total = base + IVA − retención."""

    base = _importe("base imponible")
    pct_retencion = _pct("retención de garantía (%)")
    retencion = _importe("retención")
    regimen_iva = models.CharField("régimen de IVA", max_length=10, choices=REGIMENES_IVA,
                                   default="isp")  # fmt: skip
    pct_iva = _pct("IVA (%)")
    iva = _importe("IVA")
    total = _importe("total")

    campos_importe = ("base", "retencion", "iva", "total")

    class Meta:
        abstract = True

    @property
    def es_isp(self) -> bool:
        return self.regimen_iva == "isp"


class ProformaEmitida(Importes, ModeloAuditado):
    BORRADOR, EMITIDA, FACTURADA, PAGADA, ANULADA = (
        "borrador", "emitida", "facturada", "pagada", "anulada")  # fmt: skip
    ESTADOS = [(BORRADOR, "Borrador"), (EMITIDA, "Emitida"),
               (FACTURADA, "Facturada por la subcontrata"), (PAGADA, "Pagada"),
               (ANULADA, "Anulada")]  # fmt: skip

    contrato = models.ForeignKey(
        "subcontratacion.ContratoSubcontrata", on_delete=models.PROTECT, related_name="proformas"
    )
    valorada = models.ForeignKey(
        "subcontratacion.ValoradaSubcontrata", on_delete=models.PROTECT, related_name="proformas"
    )
    estado = models.CharField(max_length=10, choices=ESTADOS, default=BORRADOR, editable=False)
    orden = models.PositiveIntegerField(
        null=True, blank=True, editable=False, help_text="Correlativo del contrato al emitir."
    )
    numero = models.CharField("número", max_length=60, blank=True, editable=False)
    fecha = models.DateField("fecha de emisión", null=True, blank=True, editable=False)
    # Copia de los datos del momento de emitir
    datos_empresa = models.JSONField(default=dict, blank=True, editable=False)
    datos_subcontrata = models.JSONField(default=dict, blank=True, editable=False)
    retencion_acumulada = models.DecimalField(max_digits=14, decimal_places=2, null=True,
                                              blank=True, editable=False)  # fmt: skip
    factura_subcontrata = models.CharField("número de la factura de la subcontrata",
                                           max_length=60, blank=True)  # fmt: skip
    fecha_pago = models.DateField("fecha de pago", null=True, blank=True)
    notas = models.TextField(blank=True)
    motivo_anulacion = models.CharField("motivo de la anulación", max_length=255, blank=True,
                                        editable=False)  # fmt: skip
    emitida_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+",
                                    editable=False)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_EMITIDAS
    campos_importe = (*Importes.campos_importe, "retencion_acumulada")

    class Meta:
        verbose_name = "proforma emitida"
        verbose_name_plural = "proformas emitidas"
        ordering = ["contrato", "orden", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["valorada"], condition=~models.Q(estado="anulada"),
                                    name="una_proforma_por_valorada_subcontrata",
                                    violation_error_message="Esa valorada ya tiene proforma."),
            models.UniqueConstraint(fields=["contrato", "orden"],
                                    name="orden_unico_de_proforma_emitida"),
        ]  # fmt: skip

    def __str__(self):
        if self.numero:
            return f"Proforma {self.numero}"
        return f"Proforma en borrador · {self.valorada}"

    @property
    def obra_para_permisos(self):
        return self.contrato.obra

    @property
    def obra(self):
        return self.contrato.obra


class ProformaRecibida(Importes, ModeloAuditado):
    RECIBIDA, CRUZADA, FACTURADA, COBRADA_PARCIAL, COBRADA = (
        "recibida", "cruzada", "facturada", "cobrada_parcial", "cobrada")  # fmt: skip
    ESTADOS = [(RECIBIDA, "Recibida"), (CRUZADA, "Cruzada"), (FACTURADA, "Facturada"),
               (COBRADA_PARCIAL, "Cobrada parcialmente"), (COBRADA, "Cobrada")]  # fmt: skip
    CONFORME, DISCUSION, REGULARIZA, RECLAMADA = (
        "conforme", "discusion", "regulariza", "reclamada")  # fmt: skip
    ESTADOS_CRUCE = [(CONFORME, "Conforme"), (DISCUSION, "En discusión"),
                     (REGULARIZA, "Se regulariza el mes siguiente"),
                     (RECLAMADA, "Reclamada")]  # fmt: skip

    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT,
                             related_name="proformas_recibidas")  # fmt: skip
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    orden = models.PositiveIntegerField(editable=False)
    numero = models.CharField("número interno", max_length=60, editable=False)
    numero_cliente = models.CharField("número del cliente", max_length=60)
    fecha = models.DateField("fecha de la proforma")
    desde = models.DateField("periodo desde")
    hasta = models.DateField("periodo hasta")
    documento = models.FileField("PDF del cliente", upload_to="proformas/recibidas/%Y/",
                                 blank=True)  # fmt: skip
    estado = models.CharField(max_length=16, choices=ESTADOS, default=RECIBIDA, editable=False)
    numero_factura = models.CharField("número de nuestra factura", max_length=60, blank=True)
    fecha_factura = models.DateField("fecha de nuestra factura", null=True, blank=True,
                                     editable=False)  # fmt: skip
    fecha_conformidad = models.DateField("fecha de conformidad", null=True, blank=True,
                                         editable=False)  # fmt: skip
    # Cruce con la valorada propia del periodo
    valorada = models.ForeignKey("obras.Valorada", null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="proformas_recibidas",
                                 verbose_name="valorada propia")  # fmt: skip
    estado_cruce = models.CharField("estado del cruce", max_length=12, choices=ESTADOS_CRUCE,
                                    blank=True)  # fmt: skip
    motivo_cruce = models.CharField("motivo", max_length=255, blank=True)
    notas_cruce = models.TextField("notas del cruce", blank=True)
    notas = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_RECIBIDAS

    class Meta:
        verbose_name = "proforma recibida"
        verbose_name_plural = "proformas recibidas"
        ordering = ["obra", "seccion", "orden"]
        constraints = [
            models.UniqueConstraint(fields=["obra", "seccion", "orden"],
                                    name="orden_unico_de_proforma_recibida",
                                    nulls_distinct=False),
        ]  # fmt: skip

    def __str__(self):
        return f"Proforma {self.numero} (cliente {self.numero_cliente})"

    @property
    def periodo(self) -> str:
        return f"{self.desde:%d/%m/%Y} – {self.hasta:%d/%m/%Y}"


class LineaProformaRecibida(ModeloAuditado):
    """Detalle por partida que da el cliente, solo como información: el cruce es por importe.
    Se puede enlazar a mano con una línea de contrato."""

    proforma = models.ForeignKey(ProformaRecibida, on_delete=models.CASCADE,
                                 related_name="lineas")  # fmt: skip
    concepto = models.CharField(max_length=255)
    importe = models.DecimalField(max_digits=14, decimal_places=2)
    linea = models.ForeignKey("obras.LineaContrato", null=True, blank=True,
                              on_delete=models.SET_NULL, related_name="+",
                              verbose_name="línea de contrato")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_RECIBIDAS
    campos_importe = ("importe",)

    class Meta:
        verbose_name = "línea de la proforma recibida"
        verbose_name_plural = "líneas de la proforma recibida"
        ordering = ["proforma", "pk"]

    def __str__(self):
        return self.concepto

    @property
    def obra_para_permisos(self):
        return self.proforma.obra


class Cobro(ModeloAuditado):
    proforma = models.ForeignKey(ProformaRecibida, on_delete=models.PROTECT,
                                 related_name="cobros")  # fmt: skip
    fecha = models.DateField()
    importe = models.DecimalField(max_digits=14, decimal_places=2)
    nota = models.CharField(max_length=255, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_RECIBIDAS
    campos_importe = ("importe",)

    class Meta:
        verbose_name = "cobro"
        verbose_name_plural = "cobros"
        ordering = ["proforma", "fecha", "pk"]

    def __str__(self):
        return f"Cobro del {self.fecha:%d/%m/%Y}"

    @property
    def obra_para_permisos(self):
        return self.proforma.obra
