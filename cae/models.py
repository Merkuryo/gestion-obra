"""Documentación CAE (coordinación de actividades empresariales).

- **Tipos de documento** configurables: de empresa (las subcontratas), de trabajador o de
  máquina; si caducan (y a cuántos meses, para proponer la fecha), si son obligatorios, si
  bloquean la entrada a obra, si se piden también al personal de estructura (la revisión
  médica) y si solo guardan «apto / no apto» (la aptitud médica: nada más, por protección de
  datos, y sin archivo).
- **Documentos** de cada trabajador, subcontrata o máquina, con su expedición, su caducidad y
  su archivo.
- **Plantillas de exportación**: las columnas del Excel de carga de las plataformas de CAE,
  configurables (cabecera = dato).
"""

from django.core.exceptions import ValidationError
from django.db import models
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado

PARTE_CAE = "cae"


class TipoDocumentoCAE(ModeloAuditado):
    EMPRESA, TRABAJADOR, MAQUINA = "empresa", "trabajador", "maquina"
    AMBITOS = [(EMPRESA, "De empresa (subcontratas)"), (TRABAJADOR, "De trabajador"),
               (MAQUINA, "De máquina")]  # fmt: skip

    nombre = models.CharField(max_length=120)
    aplica_a = models.CharField("de", max_length=12, choices=AMBITOS, default=TRABAJADOR)
    caduca = models.BooleanField(default=True)
    meses_validez = models.PositiveSmallIntegerField(
        "validez (meses)", null=True, blank=True,
        help_text="Para proponer la caducidad desde la expedición. Vacío = se escribe a mano.",
    )  # fmt: skip
    obligatorio = models.BooleanField(default=True, help_text="Se pide a todos los de su tipo.")
    bloquea_entrada = models.BooleanField(
        "bloquea la entrada a obra", default=False,
        help_text="Sin él (o caducado), asignar a una obra pide la confirmación de quien "
                  "aprueba las asignaciones.",
    )  # fmt: skip
    para_estructura = models.BooleanField(
        "también al personal de estructura", default=False,
        help_text="El personal de estructura (y el mixto sin obra) solo necesita estos: la "
                  "revisión médica.",
    )  # fmt: skip
    solo_apto = models.BooleanField(
        "solo apto o no apto", default=False,
        help_text="Aptitud médica: solo apto / no apto y la fecha, sin archivo.",
    )  # fmt: skip
    activo = models.BooleanField(default=True)
    orden = models.PositiveSmallIntegerField(default=0)

    history = HistoricalRecords()
    parte_permisos = PARTE_CAE

    class Meta:
        verbose_name = "tipo de documento CAE"
        verbose_name_plural = "tipos de documento CAE"
        ordering = ["aplica_a", "orden", "nombre"]

    def __str__(self):
        return self.nombre


class Maquina(ModeloAuditado):
    nombre = models.CharField(max_length=120)
    identificador = models.CharField("matrícula o número de serie", max_length=60, blank=True)
    notas = models.TextField(blank=True)
    activa = models.BooleanField(default=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_CAE

    class Meta:
        verbose_name = "máquina"
        verbose_name_plural = "máquinas"
        ordering = ["nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.identificador})" if self.identificador else self.nombre


class DocumentoCAE(ModeloAuditado):
    tipo = models.ForeignKey(TipoDocumentoCAE, on_delete=models.PROTECT,
                             related_name="documentos")  # fmt: skip
    personal = models.ForeignKey("estructura.Personal", null=True, blank=True,
                                 on_delete=models.CASCADE, related_name="documentos_cae",
                                 verbose_name="trabajador")  # fmt: skip
    tercero = models.ForeignKey("terceros.Tercero", null=True, blank=True,
                                on_delete=models.CASCADE, related_name="documentos_cae",
                                verbose_name="subcontrata")  # fmt: skip
    maquina = models.ForeignKey(Maquina, null=True, blank=True, on_delete=models.CASCADE,
                                related_name="documentos", verbose_name="máquina")  # fmt: skip
    fecha_expedicion = models.DateField("expedición", null=True, blank=True)
    fecha_caducidad = models.DateField("caducidad", null=True, blank=True)
    apto = models.BooleanField(null=True, blank=True, help_text="Solo en la aptitud médica.")
    archivo = models.FileField(upload_to="cae/%Y/", blank=True, max_length=200)
    notas = models.CharField(max_length=255, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_CAE

    class Meta:
        verbose_name = "documento CAE"
        verbose_name_plural = "documentos CAE"
        ordering = ["tipo__orden", "tipo__nombre", "-fecha_caducidad"]

    def __str__(self):
        return f"{self.tipo} de {self.titular}"

    @property
    def titular(self):
        return self.personal or self.tercero or self.maquina

    def clean(self):
        titulares = [t for t in (self.personal_id, self.tercero_id, self.maquina_id) if t]
        if len(titulares) != 1:
            raise ValidationError("Un documento es de un trabajador, una subcontrata o una "
                                  "máquina.")  # fmt: skip
        if self.tipo_id is None:
            return
        campo = {TipoDocumentoCAE.TRABAJADOR: self.personal_id,
                 TipoDocumentoCAE.EMPRESA: self.tercero_id,
                 TipoDocumentoCAE.MAQUINA: self.maquina_id}[self.tipo.aplica_a]  # fmt: skip
        if not campo:
            ambito = self.tipo.get_aplica_a_display().lower()
            raise ValidationError({"tipo": f"Ese tipo de documento es {ambito}."})
        if self.tipo.solo_apto:
            if self.archivo:
                raise ValidationError({"archivo": "De la aptitud médica solo se guarda apto o no "
                                                  "apto y la fecha, sin archivo."})  # fmt: skip
            if self.apto is None:
                raise ValidationError({"apto": "Di si es apto o no apto."})
        elif self.apto is not None:
            self.apto = None
        if self.tipo.caduca and not self.fecha_caducidad:
            raise ValidationError({"fecha_caducidad": "Este documento caduca: escribe la fecha."})
        if (self.fecha_expedicion and self.fecha_caducidad
                and self.fecha_caducidad < self.fecha_expedicion):  # fmt: skip
            raise ValidationError({"fecha_caducidad": "Caduca antes de expedirse."})


class PlantillaExportacionCAE(ModeloAuditado):
    """Columnas del Excel de carga de una plataforma de CAE: una por línea, «Cabecera = dato»
    (los datos posibles están en cae/exportar.py)."""

    nombre = models.CharField(max_length=120, unique=True)
    columnas = models.TextField(help_text="Una por línea: «Cabecera = dato».")
    por_defecto = models.BooleanField(default=False)

    history = HistoricalRecords()
    parte_permisos = PARTE_CAE

    class Meta:
        verbose_name = "plantilla de exportación CAE"
        verbose_name_plural = "plantillas de exportación CAE"
        ordering = ["-por_defecto", "nombre"]

    def __str__(self):
        return self.nombre
