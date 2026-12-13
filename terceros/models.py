"""Terceros (clientes, subcontratas y proveedores) y su banco de contactos.

- Un tercero puede tener varios papeles. Cada papel tiene su código: el de cliente se asigna
  al aceptar su primer presupuesto (hasta entonces es un cliente potencial, sin código); el de
  subcontrata (`S012`) y el de proveedor (`PV034`), al darle ese papel. Los códigos no cambian
  nunca (terceros/servicios.py).
- Un tercero con contactos o documentos no se borra: se archiva.
- Un contacto es una persona de su tercero actual. Si cambia de empresa, se cambia su tercero
  y el historial conserva dónde estuvo y desde cuándo (`Contacto.trayectoria`).
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from simple_history.models import HistoricalRecords

from condiciones.models import FORMAS_PAGO, Condiciones, CondicionesSubcontrata
from core.models import ModeloAuditado
from core.validadores import normalizar_documento

CARGOS_SUGERIDOS = [
    "Jefe de obra",
    "Jefe de producción",
    "Técnico de estudios",
    "Encargado",
    "Compras",
    "Administración",
    "Gerencia",
]


class Tercero(Condiciones, CondicionesSubcontrata, ModeloAuditado):
    CLIENTE, SUBCONTRATA, PROVEEDOR = "cliente", "subcontrata", "proveedor"
    PAPELES = [(CLIENTE, "Cliente"), (SUBCONTRATA, "Subcontrata"), (PROVEEDOR, "Proveedor")]

    razon_social = models.CharField("razón social", max_length=200)
    nombre_comercial = models.CharField(max_length=200, blank=True)
    nif = models.CharField(
        "NIF/CIF", max_length=15, blank=True,
        help_text="Se puede dejar vacío en un cliente potencial; si se pone, se comprueba.",
    )  # fmt: skip
    direccion = models.CharField("dirección", max_length=255, blank=True)
    poblacion = models.CharField("población", max_length=100, blank=True)
    provincia = models.CharField(max_length=100, blank=True)
    cp = models.CharField("CP", max_length=10, blank=True)
    telefono = models.CharField("teléfono", max_length=30, blank=True)
    email = models.EmailField("correo electrónico", blank=True)
    web = models.CharField(max_length=200, blank=True)
    notas_condiciones = models.TextField("notas de condiciones", blank=True)
    POR_PARTIDA, SOLO_TOTALES = "partida", "totales"
    detalle_proforma = models.CharField(
        "detalle de sus proformas", max_length=10, default=SOLO_TOTALES,
        choices=[(SOLO_TOTALES, "Solo totales"), (POR_PARTIDA, "Por partida")],
        help_text="Cliente: si sus proformas traen el detalle por partida (se guarda como "
        "información; el cruce con la valorada es por importe).",
    )  # fmt: skip
    notas = models.TextField(blank=True)
    # Condiciones como proveedor (vacío = las de la empresa)
    prov_forma_pago = models.CharField("forma de pago", max_length=20, choices=FORMAS_PAGO,
                                       blank=True)  # fmt: skip
    prov_plazo_pago_dias = models.PositiveSmallIntegerField("plazo de pago (días)", null=True,
                                                            blank=True)  # fmt: skip
    prov_dias_pago_fijos = models.CharField(
        "días de pago fijos", max_length=40, blank=True,
        help_text="Días del mes separados por comas (10, 25) o «ninguno». Vacío = los de la "
                  "empresa.",
    )  # fmt: skip

    es_cliente = models.BooleanField("cliente", default=False)
    es_subcontrata = models.BooleanField("subcontrata", default=False)
    es_proveedor = models.BooleanField("proveedor", default=False)
    # Vacíos hasta que se asignan (terceros/servicios.py); después no cambian
    codigo_cliente = models.CharField("código de cliente", max_length=10, blank=True,
                                      editable=False)  # fmt: skip
    codigo_subcontrata = models.CharField("código de subcontrata", max_length=10, blank=True,
                                          editable=False)  # fmt: skip
    codigo_proveedor = models.CharField("código de proveedor", max_length=10, blank=True,
                                        editable=False)  # fmt: skip
    activo = models.BooleanField(default=True, help_text="Desmarcado: archivado.")

    history = HistoricalRecords()
    parte_permisos = "terceros"
    baja_si = {"activo": False}

    class Meta:
        verbose_name = "tercero"
        verbose_name_plural = "terceros"
        ordering = ["razon_social"]
        constraints = [
            models.UniqueConstraint(fields=["nif"], condition=~Q(nif=""), name="tercero_nif_unico"),
            *[
                models.UniqueConstraint(fields=[campo], condition=~Q(**{campo: ""}),
                                        name=f"tercero_{campo}_unico")
                for campo in ("codigo_cliente", "codigo_subcontrata", "codigo_proveedor")
            ],
        ]  # fmt: skip

    def __str__(self):
        return self.nombre_comercial or self.razon_social

    def save(self, *args, **kwargs):
        self.nif = normalizar_documento(self.nif)
        super().save(*args, **kwargs)

    @property
    def papeles(self):
        """[(papel, nombre, código o None)] de los papeles que tiene."""
        return [
            (clave, nombre, getattr(self, f"codigo_{clave}"))
            for clave, nombre in self.PAPELES
            if getattr(self, f"es_{clave}")
        ]

    @property
    def cliente_potencial(self):
        return self.es_cliente and not self.codigo_cliente

    def tiene_documentos(self) -> bool:
        """¿Hay presupuestos, obras, contratos de subcontrata u otros documentos suyos?"""
        return (self.presupuestos.exists() or self.obras.exists()
                or self.contratos_subcontrata.exists())  # fmt: skip


class Contacto(ModeloAuditado):
    tercero = models.ForeignKey(
        Tercero, null=True, blank=True, on_delete=models.PROTECT, related_name="contactos",
        verbose_name="empresa", help_text="Su empresa actual. Vacío: sin empresa.",
    )  # fmt: skip
    nombre = models.CharField(max_length=200)
    cargo = models.CharField(max_length=100, blank=True)
    email = models.EmailField("correo electrónico", blank=True)
    telefono = models.CharField("teléfono", max_length=30, blank=True)
    movil = models.CharField("móvil", max_length=30, blank=True)
    notas = models.TextField(blank=True)
    activo = models.BooleanField(default=True, help_text="Desmarcado: archivado.")

    history = HistoricalRecords()
    parte_permisos = "terceros"
    baja_si = {"activo": False}

    class Meta:
        verbose_name = "contacto"
        verbose_name_plural = "contactos"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre

    def tiene_documentos(self) -> bool:
        """¿Algún presupuesto u obra lo usa?"""
        return self.presupuestos.exists() or self.obras.exists()

    def trayectoria(self):
        """[(tercero o None, desde, hasta o None)] de la más reciente a la más antigua, sacada
        del historial: en qué empresa estuvo y desde cuándo."""
        tramos = []
        actual, desde = object(), None
        for registro in self.history.order_by("history_date", "history_id"):
            if registro.tercero_id != actual:
                if tramos:
                    tramos[-1][2] = registro.history_date
                actual, desde = registro.tercero_id, registro.history_date
                tramos.append([actual, desde, None])
        terceros = Tercero.objects.in_bulk([t for t, _, _ in tramos if t])
        return [(terceros.get(t), d, h) for t, d, h in reversed(tramos)]


class ContadorCodigo(ModeloAuditado):
    """Último número dado a cada serie de códigos («S», «PV», «cliente»). Se bloquea con
    select_for_update para que dos altas a la vez no se lleven el mismo código."""

    serie = models.CharField(max_length=10, unique=True)
    ultimo = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "contador de códigos"
        verbose_name_plural = "contadores de códigos"

    def __str__(self):
        return f"{self.serie}: {self.ultimo}"


class PalabraEmpresa(ModeloAuditado):
    """Lo que un usuario eligió en el paso «Empresas» al importar contactos: qué palabra (o qué
    organización) es qué empresa. Se propone igual en su siguiente importación."""

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="palabras_empresa")  # fmt: skip
    clave = models.CharField(max_length=200, help_text="«p:palabra» u «o:organización».")
    empresa = models.CharField(max_length=200)
    tercero = models.ForeignKey(Tercero, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")  # fmt: skip

    class Meta:
        verbose_name = "palabra de empresa recordada"
        verbose_name_plural = "palabras de empresa recordadas"
        constraints = [
            models.UniqueConstraint(fields=["usuario", "clave"], name="palabra_empresa_unica")
        ]

    def __str__(self):
        return f"{self.clave} → {self.empresa}"
