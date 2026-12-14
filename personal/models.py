"""Personal en el día a día: ausencias, vacaciones y asignación a obra.

- **Ausencias** de cada persona por fechas: vacaciones, baja por enfermedad o por accidente,
  permiso retribuido u otra. Solo el tipo, las fechas y una nota: nada de datos de salud.
- **Vacaciones**: el derecho del año es el de la persona (`Personal.dias_vacaciones`) o el del
  convenio; las disfrutadas son las colectivas del calendario y sus ausencias de vacaciones,
  contadas en sus días laborables (servicios.vacaciones).
- **Asignación a obra** por fechas: quién está en qué obra cada día (una obra por persona y
  día). Al asignar se comprueba su documentación CAE; si le falta un documento que bloquea, solo
  quien puede aprobar las asignaciones la confirma, con motivo.

- **Entrada en obra de los trabajadores de las subcontratas y de las máquinas**, también por
  fechas y con la misma comprobación de su documentación CAE (la de la subcontrata incluida).

Las personas son las de la estructura de costes (`estructura.Personal`).
"""

from django.core.exceptions import ValidationError
from django.db import models
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado

PARTE_PERSONAL = "personal"  # ausencias y vacaciones: como la ficha de la persona
PARTE_ASIGNACIONES = "asignaciones"


class Ausencia(ModeloAuditado):
    VACACIONES, ENFERMEDAD, ACCIDENTE = "vacaciones", "enfermedad", "accidente"
    PERMISO, OTRA = "permiso", "otra"
    TIPOS = [(VACACIONES, "Vacaciones"), (ENFERMEDAD, "Baja por enfermedad"),
             (ACCIDENTE, "Baja por accidente"), (PERMISO, "Permiso retribuido"),
             (OTRA, "Otra")]  # fmt: skip

    personal = models.ForeignKey("estructura.Personal", on_delete=models.CASCADE,
                                 related_name="ausencias", verbose_name="persona")  # fmt: skip
    tipo = models.CharField(max_length=12, choices=TIPOS, default=VACACIONES)
    desde = models.DateField()
    hasta = models.DateField()
    nota = models.CharField(max_length=255, blank=True,
                            help_text="Sin datos de salud: solo lo que haga falta para "
                                      "organizarse.")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_PERSONAL

    class Meta:
        verbose_name = "ausencia"
        verbose_name_plural = "ausencias"
        ordering = ["-desde"]

    def __str__(self):
        return f"{self.get_tipo_display()} de {self.personal} del {self.desde:%d/%m/%Y} al " \
               f"{self.hasta:%d/%m/%Y}"  # fmt: skip

    def clean(self):
        if self.desde and self.hasta and self.hasta < self.desde:
            raise ValidationError({"hasta": "Termina antes de empezar."})


class AsignacionObra(ModeloAuditado):
    personal = models.ForeignKey("estructura.Personal", on_delete=models.PROTECT,
                                 related_name="asignaciones", verbose_name="persona")  # fmt: skip
    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT,
                             related_name="asignaciones_personal")  # fmt: skip
    desde = models.DateField()
    hasta = models.DateField(null=True, blank=True, help_text="Vacío = sin fecha de fin.")
    nota = models.CharField(max_length=255, blank=True)
    # Asignada sin la documentación CAE en regla: quién la confirmó, por qué y qué faltaba
    sin_cae_motivo = models.CharField("motivo para asignar sin la documentación", max_length=255,
                                      blank=True, editable=False)  # fmt: skip
    sin_cae_confirmada_por = models.ForeignKey(
        "core.Usuario", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        editable=False, verbose_name="confirmada sin la documentación por",
    )  # fmt: skip
    sin_cae_faltaba = models.JSONField("documentación que faltaba", default=list, blank=True,
                                       editable=False)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_ASIGNACIONES

    class Meta:
        verbose_name = "asignación a obra"
        verbose_name_plural = "asignaciones a obra"
        ordering = ["-desde"]

    def __str__(self):
        hasta = f" al {self.hasta:%d/%m/%Y}" if self.hasta else " sin fin"
        return f"{self.personal} en {self.obra.codigo} del {self.desde:%d/%m/%Y}{hasta}"

    def clean(self):
        if self.desde and self.hasta and self.hasta < self.desde:
            raise ValidationError({"hasta": "Termina antes de empezar."})

    def cubre(self, dia) -> bool:
        return self.desde <= dia and (self.hasta is None or dia <= self.hasta)


class _AsignacionConCAE(ModeloAuditado):
    """Por fechas en una obra, con el registro de quién la confirmó sin la documentación."""

    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT, related_name="+")
    desde = models.DateField()
    hasta = models.DateField(null=True, blank=True, help_text="Vacío = sin fecha de fin.")
    nota = models.CharField(max_length=255, blank=True)
    sin_cae_motivo = models.CharField("motivo para asignar sin la documentación", max_length=255,
                                      blank=True, editable=False)  # fmt: skip
    sin_cae_confirmada_por = models.ForeignKey(
        "core.Usuario", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        editable=False, verbose_name="confirmada sin la documentación por",
    )  # fmt: skip
    sin_cae_faltaba = models.JSONField("documentación que faltaba", default=list, blank=True,
                                       editable=False)  # fmt: skip

    parte_permisos = PARTE_ASIGNACIONES

    class Meta:
        abstract = True
        ordering = ["-desde"]

    @property
    def titular(self):
        raise NotImplementedError

    def __str__(self):
        hasta = f" al {self.hasta:%d/%m/%Y}" if self.hasta else " sin fin"
        return f"{self.titular} en {self.obra.codigo} del {self.desde:%d/%m/%Y}{hasta}"

    def clean(self):
        if self.desde and self.hasta and self.hasta < self.desde:
            raise ValidationError({"hasta": "Termina antes de empezar."})

    def cubre(self, dia) -> bool:
        return self.desde <= dia and (self.hasta is None or dia <= self.hasta)


class AsignacionTrabajadorSubcontrata(_AsignacionConCAE):
    trabajador = models.ForeignKey("cae.TrabajadorSubcontrata", on_delete=models.PROTECT,
                                   related_name="asignaciones")  # fmt: skip
    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT,
                             related_name="asignaciones_subcontrata")  # fmt: skip

    history = HistoricalRecords()

    class Meta(_AsignacionConCAE.Meta):
        verbose_name = "entrada en obra de un trabajador de subcontrata"
        verbose_name_plural = "entradas en obra de trabajadores de subcontratas"

    @property
    def titular(self):
        return self.trabajador


class AsignacionMaquina(_AsignacionConCAE):
    maquina = models.ForeignKey("cae.Maquina", on_delete=models.PROTECT,
                                related_name="asignaciones", verbose_name="máquina")  # fmt: skip
    obra = models.ForeignKey("obras.Obra", on_delete=models.PROTECT,
                             related_name="asignaciones_maquina")  # fmt: skip
    coste = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                help_text="Copiado de la máquina al darle entrada.")  # fmt: skip
    coste_por = models.CharField("el coste es", max_length=4, default="dia",
                                 choices=[("dia", "por día en obra"),
                                          ("hora", "por hora de uso")])  # fmt: skip
    horas_uso = models.DecimalField("horas de uso", max_digits=8, decimal_places=2, null=True,
                                    blank=True, help_text="Si el coste es por hora.")  # fmt: skip

    history = HistoricalRecords()
    campos_importe = ("coste",)

    class Meta(_AsignacionConCAE.Meta):
        verbose_name = "máquina en obra"
        verbose_name_plural = "máquinas en obra"

    @property
    def titular(self):
        return self.maquina
