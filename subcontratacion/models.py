"""Subcontratación: el contrato con una subcontrata en una obra y sección, con las líneas de
contrato de la obra que se le asignan (todas o algunas) a un precio cerrado propio, y sus
valoradas (medición a origen de lo asignado, como la valorada propia).

- Contrato: borrador (se preparan las líneas y los precios) → aprobado (Gerencia; ya se puede
  valorar) · anulado (con motivo, solo sin valoradas). La retención de garantía, el régimen de
  IVA y la forma de pago se copian al crearlo y se pueden cambiar mientras está en borrador.
- Valorada de subcontrata: borrador → revisada → aprobada (inmutable), periodo a periodo con
  el mismo día de corte que la obra.

La lógica está en subcontratacion/servicios.py."""

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from condiciones.models import FORMAS_PAGO, REGIMENES_IVA
from core.models import ModeloAuditado

PARTE_CONTRATOS = "subcontratas"
PARTE_VALORADAS_SUB = "valoradas_subcontrata"


CAMPOS_LIBRO = [
    "objeto",
    "responsable_direccion",
    "representante_trabajadores",
    "fecha_plan_seguridad",
    "fecha_instrucciones_seguridad",
]


class ContratoSubcontrata(ModeloAuditado):
    BORRADOR, APROBADO, CERRADO, ANULADO = "borrador", "aprobado", "cerrado", "anulado"
    ESTADOS = [(BORRADOR, "Borrador"), (APROBADO, "Aprobado"), (CERRADO, "Cerrado"),
               (ANULADO, "Anulado")]  # fmt: skip
    # Los que obligan: el cerrado sigue contando (Libro, resultado, retenciones), pero ya no
    # se valora
    VIGENTES = (APROBADO, CERRADO)

    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT,
                             related_name="contratos_subcontrata")  # fmt: skip
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    subcontrata = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                    related_name="contratos_subcontrata",
                                    limit_choices_to={"es_subcontrata": True})  # fmt: skip
    estado = models.CharField(max_length=10, choices=ESTADOS, default=BORRADOR, editable=False)
    pct_retencion = models.DecimalField(
        "retención de garantía (%)", max_digits=5, decimal_places=2,
        help_text="La que se practica a la subcontrata en cada proforma, sobre la base.",
    )  # fmt: skip
    meses_devolucion = models.PositiveSmallIntegerField(
        "devolución de la retención (meses)", default=12,
        help_text="Desde la certificación final.",
    )  # fmt: skip
    regimen_iva = models.CharField("régimen de IVA", max_length=10, choices=REGIMENES_IVA)
    forma_pago = models.CharField("forma de pago", max_length=20, choices=FORMAS_PAGO,
                                  blank=True)  # fmt: skip
    plazo_pago_dias = models.PositiveSmallIntegerField("plazo de pago (días)", null=True,
                                                       blank=True)  # fmt: skip
    comitente = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="subcontratados",
        verbose_name="subcontratada por",
        help_text="Si no la contratamos nosotros, el contrato de la subcontrata que la contrata.",
    )  # fmt: skip
    notas = models.TextField(blank=True)
    # Datos del Libro de Subcontratación (opcionales; se pueden completar con el contrato aprobado)
    objeto = models.CharField("objeto del contrato", max_length=255, blank=True,
                              help_text="Vacío: el nombre de la sección.")  # fmt: skip
    responsable_direccion = models.CharField("responsable de la dirección de los trabajos",
                                             max_length=150, blank=True)  # fmt: skip
    representante_trabajadores = models.CharField("representante de los trabajadores",
                                                  max_length=150, blank=True)  # fmt: skip
    fecha_plan_seguridad = models.DateField("entrega del plan de seguridad y salud", null=True,
                                            blank=True)  # fmt: skip
    fecha_instrucciones_seguridad = models.DateField("entrega de las instrucciones de seguridad",
                                                     null=True, blank=True)  # fmt: skip
    aprobado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+",
                                     editable=False)  # fmt: skip
    aprobado_en = models.DateTimeField(null=True, blank=True, editable=False)
    cerrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+",
                                    editable=False)  # fmt: skip
    cerrado_en = models.DateTimeField(null=True, blank=True, editable=False)
    motivo_anulacion = models.CharField("motivo de la anulación", max_length=255, blank=True,
                                        editable=False)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_CONTRATOS

    class Meta:
        verbose_name = "contrato de subcontrata"
        verbose_name_plural = "contratos de subcontrata"
        ordering = ["obra", "seccion", "subcontrata"]
        constraints = [
            models.UniqueConstraint(
                fields=["obra", "seccion", "subcontrata"], condition=~models.Q(estado="anulado"),
                name="un_contrato_por_subcontrata_obra_y_seccion", nulls_distinct=False,
                violation_error_message="Esa subcontrata ya tiene contrato en esta obra y "
                "sección.",
            ),
        ]  # fmt: skip

    def __str__(self):
        seccion = f" {self.seccion.codigo}" if self.seccion_id else ""
        codigo = self.subcontrata.codigo_subcontrata or self.subcontrata
        return f"Contrato {codigo}{seccion} · {self.obra.codigo}"

    @property
    def editable(self) -> bool:
        return self.estado == self.BORRADOR

    @property
    def objeto_libro(self) -> str:
        return self.objeto or (self.seccion.nombre if self.seccion_id else "")

    @property
    def nivel(self) -> int:
        """Nivel en la cadena de subcontratación: uno más que quien la contrata (nosotros, con
        el nivel propio de la obra, o la subcontrata comitente)."""
        if self.comitente_id:
            return self.comitente.nivel + 1
        return self.obra.nivel_propio + 1

    @property
    def es_isp(self) -> bool:
        return self.regimen_iva == "isp"


class LineaSubcontrato(ModeloAuditado):
    """Una línea de contrato de la obra asignada a la subcontrata, con la medición asignada
    (toda o parte) y el precio pactado con ella (cerrado, sin gastos generales ni beneficio)."""

    contrato = models.ForeignKey(ContratoSubcontrata, on_delete=models.CASCADE,
                                 related_name="lineas")  # fmt: skip
    linea = models.ForeignKey(
        "obras.LineaContrato",
        on_delete=models.PROTECT,
        related_name="subcontratos",
        verbose_name="línea de contrato",
    )
    medicion = models.DecimalField("medición asignada", max_digits=14, decimal_places=3)
    precio = models.DecimalField("precio de la subcontrata", max_digits=14, decimal_places=4)

    history = HistoricalRecords()
    parte_permisos = PARTE_CONTRATOS
    campos_importe = ("precio",)

    class Meta:
        verbose_name = "línea del contrato de subcontrata"
        verbose_name_plural = "líneas del contrato de subcontrata"
        ordering = ["contrato", "linea__presupuesto__numero", "linea__orden"]
        constraints = [
            models.UniqueConstraint(fields=["contrato", "linea"],
                                    name="linea_unica_en_subcontrato"),
        ]  # fmt: skip

    def __str__(self):
        return f"{self.linea} · {self.medicion}"

    @property
    def obra_para_permisos(self):
        return self.contrato.obra


class ValoradaSubcontrata(ModeloAuditado):
    """Valorada de la subcontrata de un periodo: la medición a origen de lo que tiene asignado.
    Igual que la valorada propia: borrador → revisada → aprobada, inmutable al aprobar."""

    BORRADOR, REVISADA, APROBADA = "borrador", "revisada", "aprobada"
    ESTADOS = [(BORRADOR, "Borrador"), (REVISADA, "Revisada"), (APROBADA, "Aprobada")]

    contrato = models.ForeignKey(ContratoSubcontrata, on_delete=models.PROTECT,
                                 related_name="valoradas")  # fmt: skip
    numero = models.PositiveIntegerField("número", editable=False)
    desde = models.DateField()
    hasta = models.DateField()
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
    importe_origen = models.DecimalField(max_digits=14, decimal_places=2, null=True,
                                         blank=True, editable=False)  # fmt: skip
    importe_anterior = models.DecimalField(max_digits=14, decimal_places=2, null=True,
                                           blank=True, editable=False)  # fmt: skip
    importe_periodo = models.DecimalField(max_digits=14, decimal_places=2, null=True,
                                          blank=True, editable=False)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_VALORADAS_SUB
    campos_importe = ("importe_origen", "importe_anterior", "importe_periodo")

    class Meta:
        verbose_name = "valorada de subcontrata"
        verbose_name_plural = "valoradas de subcontrata"
        ordering = ["contrato", "numero"]
        constraints = [
            models.UniqueConstraint(fields=["contrato", "numero"],
                                    name="valorada_subcontrata_unica_por_numero"),
            models.UniqueConstraint(
                fields=["contrato"], condition=~models.Q(estado="aprobada"),
                name="una_valorada_subcontrata_abierta",
                violation_error_message="Ya hay una valorada abierta en este contrato.",
            ),
        ]  # fmt: skip

    def __str__(self):
        return f"Valorada {self.numero} · {self.contrato}"

    @property
    def obra_para_permisos(self):
        return self.contrato.obra

    @property
    def obra(self):
        return self.contrato.obra

    @property
    def editable(self) -> bool:
        return self.estado != self.APROBADA

    @property
    def periodo(self) -> str:
        return f"{self.desde:%d/%m/%Y} – {self.hasta:%d/%m/%Y}"


class LineaValoradaSubcontrata(ModeloAuditado):
    valorada = models.ForeignKey(ValoradaSubcontrata, on_delete=models.CASCADE,
                                 related_name="lineas")  # fmt: skip
    linea = models.ForeignKey(LineaSubcontrato, on_delete=models.PROTECT,
                              related_name="mediciones")  # fmt: skip
    medicion_anterior = models.DecimalField(max_digits=14, decimal_places=3, default=0,
                                            editable=False)  # fmt: skip
    medicion_origen = models.DecimalField("medición a origen", max_digits=14, decimal_places=3,
                                          default=0)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_VALORADAS_SUB

    class Meta:
        verbose_name = "línea de la valorada de subcontrata"
        verbose_name_plural = "líneas de la valorada de subcontrata"
        ordering = ["valorada", "linea__linea__orden"]
        constraints = [
            models.UniqueConstraint(fields=["valorada", "linea"],
                                    name="linea_unica_en_valorada_subcontrata"),
        ]  # fmt: skip

    def __str__(self):
        return f"{self.linea.linea} · {self.medicion_origen}"

    @property
    def obra_para_permisos(self):
        return self.valorada.contrato.obra

    @property
    def medicion_periodo(self):
        return self.medicion_origen - self.medicion_anterior
