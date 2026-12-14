"""Condiciones comerciales heredables: empresa → cliente → obra.

`Condiciones` es un modelo abstracto con los campos de las condiciones. Lo heredan la
empresa (valores por defecto), el tercero (el cliente) y el presupuesto (la obra prevista:
al aceptarlo se copian a la obra). En el tercero y el presupuesto, un campo vacío significa
**hereda** del nivel anterior; con valor, es una **condición especial**. La condición
efectiva y de dónde viene: `condiciones.servicios.resolver_condicion`.
"""

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

FORMAS_PAGO = [
    ("transferencia", "Transferencia"),
    ("confirming", "Confirming"),
    ("pagare", "Pagaré"),
    ("recibo", "Recibo domiciliado"),
    ("otra", "Otra (ver notas)"),
]
BASES_COMPUTO = [
    ("proforma", "Fecha de la proforma"),
    ("factura", "Fecha de la factura"),
    ("conformidad", "Fecha de conformidad"),
]
REGIMENES_IVA = [("general", "General"), ("isp", "Inversión del sujeto pasivo (ISP)")]
ORDENES_RETENCION = [
    ("base", "Retención sobre la base imponible (sin IVA)"),
    ("total", "Retención sobre el total (con IVA)"),
]
SIN_DIAS_FIJOS = "ninguno"
TIPOS_IVA = [(21, "21 % (general)"), (10, "10 % (reducido)"), (4, "4 % (superreducido)")]
TIPO_IVA_GENERAL = 21


class Condiciones(models.Model):
    forma_pago = models.CharField("forma de pago", max_length=20, choices=FORMAS_PAGO,
                                  blank=True)  # fmt: skip
    plazo_pago_dias = models.PositiveSmallIntegerField("plazo de pago (días)", null=True,
                                                       blank=True)  # fmt: skip
    base_computo = models.CharField("el plazo cuenta desde", max_length=20,
                                    choices=BASES_COMPUTO, blank=True)  # fmt: skip
    dias_pago_fijos = models.CharField(
        "días de pago fijos", max_length=40, blank=True,
        help_text="Días del mes separados por comas (10, 25) o «ninguno».",
    )  # fmt: skip
    pct_retencion_garantia = models.DecimalField(
        "retención de garantía (%)", max_digits=5, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )  # fmt: skip
    meses_devolucion_retencion = models.PositiveSmallIntegerField(
        "devolución de la retención (meses)", null=True, blank=True
    )
    regimen_iva = models.CharField("régimen de IVA", max_length=10, choices=REGIMENES_IVA,
                                   blank=True)  # fmt: skip
    dia_corte_certificacion = models.PositiveSmallIntegerField(
        "día de corte de la certificación", null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(31)],
    )  # fmt: skip
    orden_retencion_iva = models.CharField("retención e IVA", max_length=10,
                                           choices=ORDENES_RETENCION, blank=True)  # fmt: skip

    class Meta:
        abstract = True

    def clean(self):
        from django.core.exceptions import ValidationError

        from .servicios import normalizar_dias_fijos

        super().clean()
        try:
            self.dias_pago_fijos = normalizar_dias_fijos(self.dias_pago_fijos)
        except ValueError as error:
            raise ValidationError({"dias_pago_fijos": str(error)}) from error


CAMPOS = [f.name for f in Condiciones._meta.fields]

# Segundo juego, el del tercero «como subcontrata» (el de `Condiciones` es «como cliente»):
# los mismos campos con el prefijo `sub_`. Vacío = hereda de la empresa.
PREFIJO_SUBCONTRATA = "sub_"
CAMPOS_SUBCONTRATA = [PREFIJO_SUBCONTRATA + c for c in CAMPOS]


def _juego_subcontrata():
    atributos = {"__module__": __name__, "Meta": type("Meta", (), {"abstract": True})}
    for campo in Condiciones._meta.fields:
        atributos[PREFIJO_SUBCONTRATA + campo.name] = campo.clone()

    def clean(self):
        from django.core.exceptions import ValidationError

        from .servicios import normalizar_dias_fijos

        super(CondicionesSubcontrata, self).clean()
        try:
            self.sub_dias_pago_fijos = normalizar_dias_fijos(self.sub_dias_pago_fijos)
        except ValueError as error:
            raise ValidationError({"sub_dias_pago_fijos": str(error)}) from error

    atributos["clean"] = clean
    return type("CondicionesSubcontrata", (models.Model,), atributos)


CondicionesSubcontrata = _juego_subcontrata()
