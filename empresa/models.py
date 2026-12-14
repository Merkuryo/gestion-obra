"""Empresa (modelo único) y secciones."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from simple_history.models import HistoricalRecords

from condiciones.models import (
    ORDENES_RETENCION,
    REGIMENES_IVA,
    TIPO_IVA_GENERAL,
    TIPOS_IVA,
    Condiciones,
)
from core.models import ModeloAuditado
from core.validadores import validar_color_hex, validar_nif_cif

PORCENTAJE = [MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))]


def campo_pct(verbose, defecto):
    return models.DecimalField(
        verbose,
        max_digits=5,
        decimal_places=2,
        default=Decimal(defecto),
        validators=PORCENTAJE,
        help_text="En %: 12,50 significa 12,5 %.",
    )


MESES = [(1, "enero"), (2, "febrero"), (3, "marzo"), (4, "abril"), (5, "mayo"), (6, "junio"),
         (7, "julio"), (8, "agosto"), (9, "septiembre"), (10, "octubre"), (11, "noviembre"),
         (12, "diciembre")]  # fmt: skip


COMUNIDADES = [
    ("andalucia", "Andalucía"), ("aragon", "Aragón"), ("asturias", "Asturias"),
    ("baleares", "Illes Balears"), ("canarias", "Canarias"), ("cantabria", "Cantabria"),
    ("castilla_leon", "Castilla y León"), ("castilla_la_mancha", "Castilla-La Mancha"),
    ("cataluna", "Cataluña"), ("valenciana", "Comunitat Valenciana"),
    ("extremadura", "Extremadura"), ("galicia", "Galicia"), ("madrid", "Comunidad de Madrid"),
    ("murcia", "Región de Murcia"), ("navarra", "Navarra"), ("pais_vasco", "País Vasco"),
    ("rioja", "La Rioja"), ("ceuta", "Ceuta"), ("melilla", "Melilla"),
]  # fmt: skip


class Empresa(Condiciones, ModeloAuditado):
    """Una sola empresa por instalación. Siempre tiene pk=1."""

    PK_UNICA = 1

    # Identificación
    razon_social = models.CharField("razón social", max_length=200)
    nombre_comercial = models.CharField(max_length=200, blank=True)
    cif = models.CharField("CIF", max_length=12, validators=[validar_nif_cif])
    direccion = models.CharField("dirección", max_length=255, blank=True)
    cp = models.CharField("código postal", max_length=5, blank=True)
    poblacion = models.CharField("población", max_length=100, blank=True)
    provincia = models.CharField(max_length=100, blank=True)
    comunidad_autonoma = models.CharField(
        "comunidad autónoma", max_length=20, blank=True, choices=COMUNIDADES,
        help_text="Para los festivos autonómicos del calendario laboral.",
    )  # fmt: skip
    telefono = models.CharField("teléfono", max_length=20, blank=True)
    email = models.EmailField("correo electrónico", blank=True)
    web = models.URLField(blank=True)

    # Imagen y documentos
    logo = models.ImageField(upload_to="empresa/", blank=True)
    color_primario = models.CharField(
        max_length=7, default="#1F6FEB", validators=[validar_color_hex]
    )
    iban = models.CharField("IBAN", max_length=34, blank=True)
    pie_legal = models.TextField(blank=True, help_text="Registro mercantil, protección de datos…")

    # Anchos de los códigos analíticos de cliente y obra: se eligen al instalar y quedan fijos
    ancho_cliente = models.PositiveSmallIntegerField(
        default=3, validators=[MinValueValidator(3), MaxValueValidator(6)]
    )
    ancho_obra = models.PositiveSmallIntegerField(
        default=4, validators=[MinValueValidator(4), MaxValueValidator(6)]
    )

    # Parámetros económicos de la empresa: desvío, jornada, recargos y umbrales de aviso
    pct_desvio_defecto = campo_pct("% desvío por defecto", "2.00")
    pct_desvio_tope = campo_pct("% desvío máximo", "4.00")
    jornada_horas = models.DecimalField(
        "jornada (h)",
        max_digits=4,
        decimal_places=2,
        default=Decimal("8.00"),
        validators=[MinValueValidator(Decimal("1")), MaxValueValidator(Decimal("12"))],
    )
    dias_vacaciones_convenio = models.PositiveSmallIntegerField(
        "vacaciones por convenio (días laborables)", default=22,
        validators=[MaxValueValidator(60)],
        help_text="Días de vacaciones por trabajador y año. Se descuentan de las horas "
                  "productivas del año caigan donde caigan; es el valor de los calendarios "
                  "nuevos.",
    )  # fmt: skip
    recargo_festivos = campo_pct("recargo sábados y festivos (%)", "50.00")
    mes_revision_precios = models.PositiveSmallIntegerField(
        "mes de revisión de precios", null=True, blank=True, choices=MESES,
        help_text="Para la cláusula de revisión anual de precios ({mes_revision_precios}).",
    )  # fmt: skip
    dias_seguimiento_firme = models.PositiveSmallIntegerField(
        "seguimiento de una obra en firme (días desde el envío)", default=7,
        validators=[MinValueValidator(1), MaxValueValidator(90)],
    )  # fmt: skip
    dias_seguimiento_estudio = models.PositiveSmallIntegerField(
        "seguimiento de un estudio (días desde el envío)", default=15,
        validators=[MinValueValidator(1), MaxValueValidator(90)],
    )  # fmt: skip
    dias_aviso_cae = models.CharField(
        "avisos de caducidad de la documentación CAE (días antes)", max_length=40,
        default="30,15,7", help_text="Separados por comas: 30, 15, 7.",
    )  # fmt: skip
    dias_aviso_pago = models.PositiveSmallIntegerField(
        "plazo máximo de pago para aviso (días)", default=60
    )
    umbral_aviso_coste_hora = campo_pct(
        "aviso de desviación del coste hora frente al último mes cerrado (%)", "15.00"
    )
    # Provisional: solo se usa mientras no hay coste hora calculado (sin calendario o sin
    # personal productivo). En cuanto se puede calcular, manda el calculado.
    coste_hora_manual = models.DecimalField(
        "coste hora manual provisional (€/h)", max_digits=8, decimal_places=4, null=True,
        blank=True, validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Opcional. Se usa solo mientras no haya calendario laboral y personal "
        "productivo para calcularlo en Costes.",
    )  # fmt: skip

    # Valores por defecto de los presupuestos nuevos (cada presupuesto guarda su copia)
    pct_financiero_defecto = campo_pct("gasto financiero por defecto (%)", "0.00")
    # Preparado: % de estructura sobre la producción subcontratada. Las subcontratas no
    # entran en el coste hora; con este % cargan su parte de estructura en la partida.
    pct_estructura_subcontrata = campo_pct("estructura sobre lo subcontratado (%)", "0.00")
    tipo_iva = models.PositiveSmallIntegerField(
        "tipo de IVA por defecto (%)", choices=TIPOS_IVA, default=TIPO_IVA_GENERAL,
        help_text="El de los presupuestos nuevos; pasa a la obra al aceptarlos y se usa en las "
        "proformas con IVA general.",
    )  # fmt: skip
    # Lo que se retiene a las subcontratas (la subcontrata y cada contrato pueden cambiarlo)
    pct_retencion_subcontratas = campo_pct("retención de garantía a las subcontratas (%)",
                                           "5.00")  # fmt: skip
    meses_devolucion_subcontratas = models.PositiveSmallIntegerField(
        "devolución de la retención a las subcontratas (meses)", default=12,
        help_text="Desde la certificación final.",
    )  # fmt: skip
    nivel_maximo_subcontratacion = models.PositiveSmallIntegerField(
        "nivel máximo de subcontratación", default=3,
        validators=[MinValueValidator(1), MaxValueValidator(9)],
        help_text="No se aprueba un contrato de subcontrata por encima de este nivel.",
    )  # fmt: skip
    umbral_evaluacion = models.DecimalField(
        "evaluación mínima de subcontratas y proveedores", max_digits=3, decimal_places=2,
        default=Decimal("3.00"), validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="De 1 a 5. Por debajo de esta media, el comparativo avisa al elegirlos.",
    )  # fmt: skip
    validez_dias_defecto = models.PositiveSmallIntegerField(
        "validez de los presupuestos (días)", default=30,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
    )  # fmt: skip

    # Condiciones comerciales por defecto (condiciones.Condiciones): las heredan los clientes y
    # las obras salvo condición especial. Vacías = sin definir. ISP y retención sobre la base
    # imponible, por defecto.
    regimen_iva = models.CharField("régimen de IVA", max_length=10, choices=REGIMENES_IVA,
                                   blank=True, default="isp")  # fmt: skip
    orden_retencion_iva = models.CharField("retención e IVA", max_length=10,
                                           choices=ORDENES_RETENCION, blank=True,
                                           default="base")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = "ajustes"  # quién ve su historial (core/historial.py)
    campos_margen = ("coste_hora_manual",)

    class Meta:
        verbose_name = "empresa"
        verbose_name_plural = "empresa"
        constraints = [
            models.CheckConstraint(condition=models.Q(pk=1), name="empresa_unica"),
        ]

    def __str__(self):
        return self.nombre_comercial or self.razon_social

    def clean(self):
        errores = {}
        if self.pct_desvio_defecto is not None and self.pct_desvio_tope is not None:
            if self.pct_desvio_defecto > self.pct_desvio_tope:
                errores["pct_desvio_defecto"] = "El desvío por defecto no puede superar el máximo."
        if self.cif:
            self.cif = self.cif.replace(" ", "").replace("-", "").upper()
        if errores:
            raise ValidationError(errores)

    def save(self, *args, **kwargs):
        if self._state.adding and type(self).objects.filter(pk=self.PK_UNICA).exists():
            raise ValidationError("Ya existe una empresa: solo puede haber una por instalación.")
        self.pk = self.PK_UNICA
        super().save(*args, **kwargs)

    @classmethod
    def actual(cls):
        """La empresa configurada, o None si aún no se ha dado de alta."""
        return cls.objects.filter(pk=cls.PK_UNICA).first()


class Seccion(ModeloAuditado):
    """Sección o departamento. Las define cada empresa según sus oficios, p. ej.
    ALB (albañilería), INS (instalaciones), CAR (carpintería), PYL (pladur), PT (pintura)."""

    codigo = models.CharField(
        "código",
        max_length=4,
        unique=True,
        validators=[RegexValidator(r"^[A-Z0-9]{1,4}$", "Hasta 4 letras MAYÚSCULAS o números.")],
    )
    nombre = models.CharField(max_length=100)
    activa = models.BooleanField(default=True)
    pct_beneficio_defecto = campo_pct("% beneficio objetivo por defecto", "15.00")
    plantilla_fases = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Fases de avance para certificar una partida por partes, opcionales; "
            'p. ej. [{"nombre": "Replanteo", "pct": 10}, …]. Los % deben sumar 100. '
            "Vacía si la sección no usa fases."
        ),
    )

    history = HistoricalRecords()
    parte_permisos = "ajustes"
    # Solo con «ver márgenes»: oculto en listas, formularios e historial
    campos_margen = ("pct_beneficio_defecto",)
    baja_si = {"activa": False}  # archivar cuenta como baja en el historial

    class Meta:
        verbose_name = "sección"
        verbose_name_plural = "secciones"
        ordering = ["codigo"]

    def __str__(self):
        return f"{self.codigo} — {self.nombre}"

    def save(self, *args, **kwargs):
        # El código es inmutable una vez creada la sección: los documentos se pasan de una
        # sección a otra, no se renombra la sección.
        if not self._state.adding:
            guardadas = type(self).objects.filter(pk=self.pk)
            original = guardadas.values_list("codigo", flat=True).first()
            if original is not None and original != self.codigo:
                raise ValidationError(
                    {"codigo": "El código de una sección no se puede cambiar una vez creada."}
                )
        super().save(*args, **kwargs)

    def clean(self):
        if not self.plantilla_fases:
            return
        if not isinstance(self.plantilla_fases, list):
            raise ValidationError({"plantilla_fases": "Debe ser una lista de fases."})
        total = Decimal("0")
        for fase in self.plantilla_fases:
            if not isinstance(fase, dict) or not fase.get("nombre") or "pct" not in fase:
                raise ValidationError({"plantilla_fases": "Cada fase necesita 'nombre' y 'pct'."})
            total += Decimal(str(fase["pct"]))
        if total != Decimal("100"):
            raise ValidationError(
                {"plantilla_fases": f"Los % de las fases deben sumar 100 (suman {total})."}
            )
