"""Partes de trabajo y registro de jornada.

- **Parte de trabajo** (`ParteTrabajo`): uno por obra y día, con varias personas
  (`HorasParte`: horas, partida opcional = línea de contrato, nota). Lo rellenan el encargado y
  el jefe de obra de sus obras. Las horas alimentan el resultado de la obra (horas × coste hora).
- **Registro de jornada** (`Fichaje`): entrada y salida de cada persona por día (uno o varios
  tramos), con la obra si es en una. Es el registro diario de jornada que se enseña a la
  inspección de trabajo: totales por semana y por mes, en CSV y PDF.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado

PARTE_PARTES = "partes"
PARTE_JORNADA = "jornada"


class ParteTrabajo(ModeloAuditado):
    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT, related_name="partes")
    fecha = models.DateField()
    nota = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_PARTES

    class Meta:
        verbose_name = "parte de trabajo"
        verbose_name_plural = "partes de trabajo"
        ordering = ["-fecha"]
        constraints = [models.UniqueConstraint(fields=["obra", "fecha"],
                                               name="un_parte_por_obra_y_dia")]  # fmt: skip

    def __str__(self):
        return f"Parte de {self.obra.codigo} del {self.fecha:%d/%m/%Y}"


class HorasParte(ModeloAuditado):
    parte = models.ForeignKey(ParteTrabajo, on_delete=models.CASCADE, related_name="horas")
    personal = models.ForeignKey("estructura.Personal", on_delete=models.PROTECT,
                                 related_name="horas_partes", verbose_name="persona")  # fmt: skip
    linea = models.ForeignKey("obras.LineaContrato", null=True, blank=True,
                              on_delete=models.PROTECT, related_name="horas_partes",
                              verbose_name="partida")  # fmt: skip
    horas = models.DecimalField(max_digits=5, decimal_places=2,
                                validators=[MinValueValidator(Decimal("0.25")),
                                            MaxValueValidator(Decimal("24"))])  # fmt: skip
    nota = models.CharField(max_length=255, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_PARTES

    class Meta:
        verbose_name = "horas de un parte"
        verbose_name_plural = "horas de los partes"
        ordering = ["personal__nombre", "pk"]

    def __str__(self):
        return f"{self.personal}: {self.horas} h"

    @property
    def obra_para_permisos(self):
        return self.parte.obra


class Fichaje(ModeloAuditado):
    personal = models.ForeignKey("estructura.Personal", on_delete=models.PROTECT,
                                 related_name="fichajes", verbose_name="persona")  # fmt: skip
    fecha = models.DateField()
    entrada = models.TimeField()
    salida = models.TimeField(null=True, blank=True, help_text="Vacío = aún no ha salido.")
    obra = models.ForeignKey("obras.Obra", null=True, blank=True, on_delete=models.PROTECT,
                             related_name="fichajes")  # fmt: skip
    nota = models.CharField(max_length=255, blank=True)
    por_el_trabajador = models.BooleanField("fichado por el trabajador", default=False,
                                            editable=False)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_JORNADA

    class Meta:
        verbose_name = "fichaje"
        verbose_name_plural = "registro de jornada"
        ordering = ["fecha", "entrada"]

    def __str__(self):
        salida = f"{self.salida:%H:%M}" if self.salida else "…"
        return f"{self.personal} {self.fecha:%d/%m/%Y} {self.entrada:%H:%M}-{salida}"

    def clean(self):
        if self.entrada and self.salida and self.salida <= self.entrada:
            raise ValidationError({"salida": "La salida ha de ser después de la entrada."})

    @property
    def horas(self) -> Decimal:
        if not self.salida:
            return Decimal("0")
        minutos = (self.salida.hour * 60 + self.salida.minute) - (
            self.entrada.hour * 60 + self.entrada.minute)  # fmt: skip
        return (Decimal(minutos) / 60).quantize(Decimal("0.01"))
