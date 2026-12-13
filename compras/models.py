"""Compras a proveedores: artículos con sus tarifas, pedidos por obra, albaranes contra pedido y
facturas del proveedor contra albaranes, con el cuadre a tres bandas (pedido, albarán y
factura). La lógica está en compras/servicios.py.

- Artículo: lo que se compra (unidad de consumo y, si se compra en otra, su factor) y el tipo
  de coste (material, maquinaria u otros) que toma por defecto la línea del pedido.
- Tarifa: el precio de un artículo con un proveedor desde una fecha (hasta otra, o sin fin).
- Pedido: de una obra a un proveedor, con su número `PC-AAAA-NNNN`. Borrador → enviado
  (condiciones de pago del proveedor copiadas) → recibido en parte → recibido; cerrado (no se
  espera más) o anulado con motivo.
- Albarán: lo que llega contra un pedido (cantidades por línea).
- Factura del proveedor: contra sus albaranes; cada línea, la cantidad y el precio facturados.
  Registrada → conforme (sin diferencias, o aceptadas con motivo) → pagada. Con diferencias en
  cantidad (facturado ≠ recibido) o en precio (facturado ≠ pedido) queda «con diferencias».
"""

from decimal import Decimal

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from condiciones.models import FORMAS_PAGO
from core.models import ModeloAuditado

PARTE_COMPRAS = "compras"
PARTE_FACTURAS = "facturas_proveedor"
PARTE_BANCO = "banco"
CERO = Decimal("0")

MATERIAL, MAQUINARIA, OTROS = "material", "maquinaria", "otros"
TIPOS_COSTE = [(MATERIAL, "Material"), (MAQUINARIA, "Maquinaria"), (OTROS, "Otros")]


def _cantidad(nombre, **extra):
    return models.DecimalField(nombre, max_digits=14, decimal_places=3, **extra)


def _precio(nombre, **extra):
    return models.DecimalField(nombre, max_digits=14, decimal_places=4, **extra)


def _importe(nombre, **extra):
    return models.DecimalField(nombre, max_digits=14, decimal_places=2, default=CERO, **extra)


class Articulo(ModeloAuditado):
    codigo = models.CharField("código", max_length=30, blank=True)
    descripcion = models.CharField("descripción", max_length=255)
    unidad = models.CharField(max_length=20, help_text="La de consumo (m², kg, ud…).")
    unidad_compra = models.CharField("unidad de compra", max_length=20, blank=True,
                                     help_text="Si se compra en otra (caja, palé…).")  # fmt: skip
    factor_compra = models.DecimalField(
        "unidades por unidad de compra", max_digits=12, decimal_places=4, null=True, blank=True,
        help_text="Cuántas unidades de consumo trae cada unidad de compra.",
    )  # fmt: skip
    tipo_coste = models.CharField("tipo de coste", max_length=12, choices=TIPOS_COSTE,
                                  default=MATERIAL)  # fmt: skip
    activo = models.BooleanField(default=True)
    notas = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_BANCO
    baja_si = ("activo", False)

    class Meta:
        verbose_name = "artículo"
        verbose_name_plural = "artículos"
        ordering = ["descripcion", "pk"]

    def __str__(self):
        return f"{self.codigo} {self.descripcion}".strip()


class TarifaProveedor(ModeloAuditado):
    articulo = models.ForeignKey(Articulo, on_delete=models.CASCADE, related_name="tarifas",
                                 verbose_name="artículo")  # fmt: skip
    proveedor = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                  related_name="tarifas",
                                  limit_choices_to={"es_proveedor": True})  # fmt: skip
    referencia = models.CharField("referencia del proveedor", max_length=60, blank=True)
    precio = _precio("precio por unidad de consumo")
    desde = models.DateField("vigente desde")
    hasta = models.DateField("vigente hasta", null=True, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_BANCO
    campos_importe = ("precio",)

    class Meta:
        verbose_name = "tarifa de proveedor"
        verbose_name_plural = "tarifas de proveedor"
        ordering = ["articulo", "proveedor", "-desde"]

    def __str__(self):
        return f"{self.articulo} · {self.proveedor} desde {self.desde:%d/%m/%Y}"


class Contador(models.Model):
    """Último número de cada serie (pedidos por año). Se bloquea al numerar."""

    serie = models.CharField(max_length=20, unique=True)
    ultimo = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.serie}: {self.ultimo}"


class PedidoCompra(ModeloAuditado):
    BORRADOR, ENVIADO, PARCIAL, RECIBIDO, CERRADO, ANULADO = (
        "borrador", "enviado", "parcial", "recibido", "cerrado", "anulado")  # fmt: skip
    ESTADOS = [(BORRADOR, "Borrador"), (ENVIADO, "Enviado"), (PARCIAL, "Recibido en parte"),
               (RECIBIDO, "Recibido"), (CERRADO, "Cerrado"), (ANULADO, "Anulado")]  # fmt: skip

    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT, related_name="pedidos")
    proveedor = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                  related_name="pedidos",
                                  limit_choices_to={"es_proveedor": True})  # fmt: skip
    numero = models.CharField("número", max_length=20, blank=True, editable=False)
    fecha = models.DateField("fecha del pedido")
    entrega_prevista = models.DateField("entrega prevista", null=True, blank=True)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=BORRADOR, editable=False)
    # Condiciones de pago del proveedor, copiadas al enviar
    forma_pago = models.CharField("forma de pago", max_length=20, choices=FORMAS_PAGO,
                                  blank=True, editable=False)  # fmt: skip
    plazo_pago_dias = models.PositiveSmallIntegerField("plazo de pago (días)", null=True,
                                                       blank=True, editable=False)  # fmt: skip
    dias_pago_fijos = models.CharField("días de pago fijos", max_length=40, blank=True,
                                       editable=False)  # fmt: skip
    notas = models.TextField(blank=True)
    motivo_anulacion = models.CharField("motivo", max_length=255, blank=True, editable=False)

    history = HistoricalRecords()
    parte_permisos = PARTE_COMPRAS

    class Meta:
        verbose_name = "pedido de compra"
        verbose_name_plural = "pedidos de compra"
        ordering = ["-fecha", "-pk"]

    def __str__(self):
        return f"Pedido {self.numero or '(borrador)'} · {self.proveedor}"

    @property
    def editable(self) -> bool:
        return self.estado == self.BORRADOR


class LineaPedido(ModeloAuditado):
    pedido = models.ForeignKey(PedidoCompra, on_delete=models.CASCADE, related_name="lineas")
    articulo = models.ForeignKey(Articulo, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="artículo")  # fmt: skip
    descripcion = models.CharField("descripción", max_length=255)
    unidad = models.CharField(max_length=20)
    cantidad = _cantidad("cantidad")
    precio = _precio("precio")
    tipo_coste = models.CharField("tipo de coste", max_length=12, choices=TIPOS_COSTE,
                                  default=MATERIAL)  # fmt: skip
    linea_contrato = models.ForeignKey("obras.LineaContrato", null=True, blank=True,
                                       on_delete=models.SET_NULL, related_name="+",
                                       verbose_name="partida")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_COMPRAS
    campos_importe = ("precio",)

    class Meta:
        verbose_name = "línea del pedido"
        verbose_name_plural = "líneas del pedido"
        ordering = ["pedido", "pk"]

    def __str__(self):
        return self.descripcion

    @property
    def obra_para_permisos(self):
        return self.pedido.obra

    @property
    def importe(self) -> Decimal:
        return (self.cantidad * self.precio).quantize(Decimal("0.01"))


class Albaran(ModeloAuditado):
    pedido = models.ForeignKey(PedidoCompra, on_delete=models.PROTECT, related_name="albaranes")
    numero = models.CharField("número del albarán", max_length=60)
    fecha = models.DateField()
    archivo = models.FileField("albarán escaneado", upload_to="compras/albaranes/%Y/",
                               blank=True)  # fmt: skip
    notas = models.CharField(max_length=255, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_COMPRAS

    class Meta:
        verbose_name = "albarán"
        verbose_name_plural = "albaranes"
        ordering = ["pedido", "fecha", "pk"]

    def __str__(self):
        return f"Albarán {self.numero} ({self.fecha:%d/%m/%Y})"

    @property
    def obra_para_permisos(self):
        return self.pedido.obra


class LineaAlbaran(ModeloAuditado):
    albaran = models.ForeignKey(Albaran, on_delete=models.CASCADE, related_name="lineas")
    linea_pedido = models.ForeignKey(LineaPedido, on_delete=models.PROTECT,
                                     related_name="recibidas")  # fmt: skip
    cantidad = _cantidad("cantidad recibida")

    history = HistoricalRecords()
    parte_permisos = PARTE_COMPRAS

    class Meta:
        verbose_name = "línea del albarán"
        verbose_name_plural = "líneas del albarán"
        ordering = ["albaran", "pk"]

    @property
    def obra_para_permisos(self):
        return self.albaran.pedido.obra


class FacturaProveedor(ModeloAuditado):
    REGISTRADA, DIFERENCIAS, CONFORME, PAGADA = "registrada", "diferencias", "conforme", "pagada"
    ESTADOS = [(REGISTRADA, "Registrada"), (DIFERENCIAS, "Con diferencias"),
               (CONFORME, "Conforme"), (PAGADA, "Pagada")]  # fmt: skip

    proveedor = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                  related_name="facturas_proveedor",
                                  limit_choices_to={"es_proveedor": True})  # fmt: skip
    numero = models.CharField("número de la factura", max_length=60)
    fecha = models.DateField("fecha de la factura")
    vencimiento = models.DateField(editable=False, null=True, blank=True)
    albaranes = models.ManyToManyField(Albaran, related_name="facturas", blank=True)
    base = _importe("base imponible", editable=False)
    pct_iva = models.DecimalField("IVA (%)", max_digits=5, decimal_places=2, default=Decimal("21"))
    iva = _importe("IVA", editable=False)
    total = _importe("total", editable=False)
    archivo = models.FileField("factura escaneada", upload_to="compras/facturas/%Y/", blank=True)
    estado = models.CharField(max_length=12, choices=ESTADOS, default=REGISTRADA, editable=False)
    diferencias = models.JSONField(default=list, blank=True, editable=False)
    motivo_conformidad = models.CharField("motivo para aceptar las diferencias", max_length=255,
                                          blank=True, editable=False)  # fmt: skip
    conforme_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+",
                                     editable=False)  # fmt: skip
    fecha_pago = models.DateField("fecha de pago", null=True, blank=True, editable=False)
    notas = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_FACTURAS
    campos_importe = ("base", "iva", "total")

    class Meta:
        verbose_name = "factura de proveedor"
        verbose_name_plural = "facturas de proveedor"
        ordering = ["-fecha", "-pk"]
        constraints = [models.UniqueConstraint(fields=["proveedor", "numero"],
                                               name="factura_unica_por_proveedor",
                                               violation_error_message="Ese proveedor ya tiene "
                                               "una factura con ese número.")]  # fmt: skip

    def __str__(self):
        return f"Factura {self.numero} · {self.proveedor}"

    @property
    def obras(self):
        from obras.models import Obra

        return Obra.objects.filter(pedidos__albaranes__facturas=self).distinct()

    @property
    def editable(self) -> bool:
        """Se corrige con lo que dice la factura hasta que se paga o se aceptan sus
        diferencias."""
        return self.estado != self.PAGADA and not self.motivo_conformidad


class LineaFactura(ModeloAuditado):
    factura = models.ForeignKey(FacturaProveedor, on_delete=models.CASCADE,
                                related_name="lineas")  # fmt: skip
    linea_albaran = models.ForeignKey(LineaAlbaran, on_delete=models.PROTECT,
                                      related_name="facturadas")  # fmt: skip
    cantidad = _cantidad("cantidad facturada")
    precio = _precio("precio facturado")

    history = HistoricalRecords()
    parte_permisos = PARTE_FACTURAS
    campos_importe = ("precio",)

    class Meta:
        verbose_name = "línea de la factura"
        verbose_name_plural = "líneas de la factura"
        ordering = ["factura", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["factura", "linea_albaran"],
                                    name="linea_albaran_una_vez_por_factura"),
        ]  # fmt: skip

    @property
    def importe(self) -> Decimal:
        return (self.cantidad * self.precio).quantize(Decimal("0.01"))
