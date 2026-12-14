"""Evaluación de una subcontrata (por su contrato) o de un proveedor (por su pedido) en una
obra: calidad, plazo, documentación y precio, de 1 a 5. Una por contrato o pedido; la media
sale en la ficha del tercero y el comparativo avisa si está por debajo del umbral de la
empresa."""

from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado

CRITERIOS = [("calidad", "Calidad"), ("plazo", "Plazo"), ("documentacion", "Documentación"),
             ("precio", "Precio")]  # fmt: skip


def _nota(nombre):
    return models.PositiveSmallIntegerField(nombre, validators=[MinValueValidator(1),
                                                                MaxValueValidator(5)])  # fmt: skip


class Evaluacion(ModeloAuditado):
    tercero = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                related_name="evaluaciones")  # fmt: skip
    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT, related_name="evaluaciones")
    contrato = models.OneToOneField(
        "subcontratacion.ContratoSubcontrata",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="evaluacion",
    )
    pedido = models.OneToOneField("compras.PedidoCompra", null=True, blank=True,
                                  on_delete=models.PROTECT, related_name="evaluacion")  # fmt: skip
    fecha = models.DateField()
    calidad = _nota("calidad")
    plazo = _nota("plazo")
    documentacion = _nota("documentación")
    precio = _nota("precio")
    nota = models.CharField("comentario", max_length=255, blank=True)

    history = HistoricalRecords()

    class Meta:
        verbose_name = "evaluación"
        verbose_name_plural = "evaluaciones"
        ordering = ["-fecha", "-pk"]
        constraints = [models.CheckConstraint(
            condition=Q(contrato__isnull=False, pedido__isnull=True)
            | Q(contrato__isnull=True, pedido__isnull=False),
            name="evaluacion_de_contrato_o_pedido")]  # fmt: skip

    def __str__(self):
        return f"Evaluación de {self.tercero} en {self.obra.codigo}"

    @property
    def parte_permisos(self) -> str:
        return "subcontratas" if self.contrato_id else "compras"

    @property
    def media(self) -> Decimal:
        total = sum(getattr(self, c) for c, _ in CRITERIOS)
        return (Decimal(total) / len(CRITERIOS)).quantize(Decimal("0.01"))

    @property
    def notas(self):
        return [(nombre, getattr(self, clave)) for clave, nombre in CRITERIOS]
