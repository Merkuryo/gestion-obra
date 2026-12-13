"""Tesorería: los vencimientos se calculan al vuelo (tesoreria/servicios.py) desde las
proformas recibidas (cobros), las proformas emitidas a subcontratas y las facturas de proveedor
(pagos). Aquí solo se guarda lo que decide una persona: levantar el bloqueo del pago a una
subcontrata con la documentación en rojo."""

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado

PARTE_TESORERIA = "tesoreria"


class LevantamientoBloqueo(ModeloAuditado):
    """Gerencia deja pagar una proforma a una subcontrata aunque su documentación esté en rojo
    (con motivo). Vale para esa proforma."""

    proforma = models.OneToOneField("proformas.ProformaEmitida", on_delete=models.PROTECT,
                                    related_name="levantamiento")  # fmt: skip
    motivo = models.CharField(max_length=255)
    faltaba = models.JSONField("lo que faltaba", default=list, blank=True)
    levantado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                      related_name="+")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_TESORERIA

    class Meta:
        verbose_name = "bloqueo de pago levantado"
        verbose_name_plural = "bloqueos de pago levantados"

    def __str__(self):
        return f"Pago de {self.proforma} sin bloqueo: {self.motivo}"
