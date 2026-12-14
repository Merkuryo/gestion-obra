"""Comparativo de ofertas para una o varias líneas de una obra, de subcontratas o de
proveedores: cada oferta con su precio por línea, el total, las diferencias entre ellas y con
el coste estimado propio. Adjudicar una oferta crea el contrato de subcontrata (en borrador,
lo aprueba Gerencia como siempre) o el pedido de compra (en borrador). La lógica está en
comparativos/servicios.py.

Permisos: los de la parte que crea lo adjudicado («subcontratas» o «compras»), con su ámbito."""

from django.db import models
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado

SUBCONTRATA, PROVEEDOR = "subcontrata", "proveedor"
TIPOS = [(SUBCONTRATA, "Subcontratas"), (PROVEEDOR, "Proveedores")]
PARTE_DEL_TIPO = {SUBCONTRATA: "subcontratas", PROVEEDOR: "compras"}


class Comparativo(ModeloAuditado):
    ABIERTO, ADJUDICADO, ANULADO = "abierto", "adjudicado", "anulado"
    ESTADOS = [(ABIERTO, "Abierto"), (ADJUDICADO, "Adjudicado"), (ANULADO, "Anulado")]

    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT, related_name="comparativos")
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+")  # fmt: skip
    tipo = models.CharField(max_length=12, choices=TIPOS)
    orden = models.PositiveIntegerField(editable=False)
    numero = models.CharField("número", max_length=60, editable=False)
    descripcion = models.CharField("qué se pide", max_length=255)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=ABIERTO, editable=False)
    adjudicada = models.ForeignKey("Oferta", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+", editable=False)  # fmt: skip
    motivo = models.CharField("motivo de la adjudicación o la anulación", max_length=255,
                              blank=True, editable=False)  # fmt: skip
    contrato = models.ForeignKey("subcontratacion.ContratoSubcontrata", null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="comparativos",
                                 editable=False)  # fmt: skip
    pedido = models.ForeignKey("compras.PedidoCompra", null=True, blank=True,
                               on_delete=models.PROTECT, related_name="comparativos",
                               editable=False)  # fmt: skip

    history = HistoricalRecords()

    class Meta:
        verbose_name = "comparativo"
        verbose_name_plural = "comparativos"
        ordering = ["obra", "-orden"]
        constraints = [
            models.UniqueConstraint(fields=["obra", "orden"], name="orden_unico_de_comparativo"),
        ]

    def __str__(self):
        return f"Comparativo {self.numero}"

    @property
    def parte_permisos(self) -> str:
        return PARTE_DEL_TIPO.get(self.tipo, "subcontratas")

    @property
    def abierto(self) -> bool:
        return self.estado == self.ABIERTO


class LineaComparativo(ModeloAuditado):
    comparativo = models.ForeignKey(Comparativo, on_delete=models.CASCADE, related_name="lineas")
    orden = models.PositiveIntegerField(default=0)
    linea_contrato = models.ForeignKey("obras.LineaContrato", null=True, blank=True,
                                       on_delete=models.PROTECT, related_name="+",
                                       verbose_name="línea de contrato")  # fmt: skip
    articulo = models.ForeignKey("compras.Articulo", null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="+",
                                 verbose_name="artículo")  # fmt: skip
    descripcion = models.CharField("descripción", max_length=255)
    unidad = models.CharField(max_length=20)
    cantidad = models.DecimalField(max_digits=14, decimal_places=3)
    coste_estimado = models.DecimalField(
        "coste estimado propio (por unidad)", max_digits=14, decimal_places=4, null=True,
        blank=True,
        help_text="Subcontratas: el coste con mis medios de la partida; proveedores: la tarifa "
        "vigente más barata del artículo. Se puede cambiar.",
    )  # fmt: skip

    history = HistoricalRecords()
    campos_importe = ("coste_estimado",)

    class Meta:
        verbose_name = "línea del comparativo"
        verbose_name_plural = "líneas del comparativo"
        ordering = ["comparativo", "orden", "pk"]

    def __str__(self):
        return self.descripcion

    @property
    def parte_permisos(self) -> str:
        return self.comparativo.parte_permisos

    @property
    def obra_para_permisos(self):
        return self.comparativo.obra


class Oferta(ModeloAuditado):
    comparativo = models.ForeignKey(Comparativo, on_delete=models.CASCADE,
                                    related_name="ofertas")  # fmt: skip
    tercero = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                related_name="ofertas")  # fmt: skip
    fecha = models.DateField("fecha de la oferta")
    notas = models.CharField(max_length=255, blank=True)

    history = HistoricalRecords()

    class Meta:
        verbose_name = "oferta"
        verbose_name_plural = "ofertas"
        ordering = ["comparativo", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["comparativo", "tercero"],
                                    name="una_oferta_por_tercero_y_comparativo",
                                    violation_error_message="Ese tercero ya tiene oferta en "
                                    "este comparativo."),
        ]  # fmt: skip

    def __str__(self):
        return f"Oferta de {self.tercero}"

    @property
    def parte_permisos(self) -> str:
        return self.comparativo.parte_permisos

    @property
    def obra_para_permisos(self):
        return self.comparativo.obra


class PrecioOferta(ModeloAuditado):
    oferta = models.ForeignKey(Oferta, on_delete=models.CASCADE, related_name="precios")
    linea = models.ForeignKey(LineaComparativo, on_delete=models.CASCADE, related_name="precios")
    precio = models.DecimalField(max_digits=14, decimal_places=4)

    history = HistoricalRecords()
    campos_importe = ("precio",)

    class Meta:
        verbose_name = "precio de la oferta"
        verbose_name_plural = "precios de las ofertas"
        constraints = [
            models.UniqueConstraint(fields=["oferta", "linea"], name="un_precio_por_linea"),
        ]

    def __str__(self):
        return f"{self.linea}: {self.precio}"
