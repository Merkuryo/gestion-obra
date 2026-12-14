"""Documentación CAE (coordinación de actividades empresariales).

- **Tipos de documento** configurables: de empresa (las subcontratas), de trabajador o de
  máquina; si caducan (y a cuántos meses, para proponer la fecha), si son obligatorios, si
  bloquean la entrada a obra, si se piden también al personal de estructura (la revisión
  médica) y si solo guardan «apto / no apto» (la aptitud médica: nada más, por protección de
  datos, y sin archivo).
- **Trabajadores de las subcontratas** (`TrabajadorSubcontrata`): con sus documentos de
  trabajador, como los propios, para comprobarlos al entrar en obra.
- **Documentos** de cada trabajador (propio o de subcontrata), subcontrata o máquina, con su
  expedición, su caducidad, su archivo y lo que dice de él la plataforma de CAE (si se importa
  su Excel de estados).
- **Plantillas de exportación**: las columnas del Excel de carga de las plataformas de CAE,
  configurables (cabecera = dato).
- **Mapeos de importación** (`MapeoImportacionCAE`): qué es cada columna del Excel de estados
  que se descarga de una plataforma y a qué tipo de documento corresponde cada nombre suyo; se
  reaplica cuando llega otro Excel con las mismas cabeceras.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado
from core.validadores import validar_nif_cif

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
    para_subcontratas = models.BooleanField(
        "también a los trabajadores de subcontratas", default=True,
        help_text="Los de trabajador se piden también a los de las subcontratas, salvo los que "
                  "son cosa de su empresa (el contrato de trabajo).",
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


POR_DIA, POR_HORA = "dia", "hora"
COSTES_POR = [(POR_DIA, "por día en obra"), (POR_HORA, "por hora de uso")]


class Maquina(ModeloAuditado):
    nombre = models.CharField(max_length=120)
    identificador = models.CharField("matrícula o número de serie", max_length=60, blank=True)
    coste = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        help_text="El de alquiler o el propio; se copia a cada entrada en obra (y allí se cambia).",
    )  # fmt: skip
    coste_por = models.CharField("el coste es", max_length=4, choices=COSTES_POR,
                                 default=POR_DIA)  # fmt: skip
    notas = models.TextField(blank=True)
    activa = models.BooleanField(default=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_CAE
    campos_importe = ("coste",)

    class Meta:
        verbose_name = "máquina"
        verbose_name_plural = "máquinas"
        ordering = ["nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.identificador})" if self.identificador else self.nombre


class TrabajadorSubcontrata(ModeloAuditado):
    """Trabajador de una subcontrata: solo lo necesario para su documentación y su entrada en
    obra (no es personal propio: no cuenta en el coste hora ni hace partes)."""

    subcontrata = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                    related_name="trabajadores_cae",
                                    limit_choices_to={"es_subcontrata": True})  # fmt: skip
    nombre = models.CharField(max_length=200)
    nif = models.CharField("NIF o NIE", max_length=15, blank=True, validators=[validar_nif_cif])
    categoria = models.CharField("categoría", max_length=60, blank=True)
    activo = models.BooleanField(default=True, help_text="Ya no trabaja para la subcontrata.")
    notas = models.CharField(max_length=255, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_CAE
    baja_si = {"activo": False}

    class Meta:
        verbose_name = "trabajador de subcontrata"
        verbose_name_plural = "trabajadores de subcontratas"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre

    def clean(self):
        self.nif = (self.nif or "").strip().upper()
        if self.nif and self.subcontrata_id:
            otro = TrabajadorSubcontrata.objects.filter(subcontrata_id=self.subcontrata_id,
                                                        nif=self.nif)  # fmt: skip
            if otro.exclude(pk=self.pk).exists():
                raise ValidationError({"nif": "Ya hay un trabajador de esta subcontrata con ese "
                                              "NIF."})  # fmt: skip


class DocumentoCAE(ModeloAuditado):
    # Lo que dice la plataforma de CAE del documento (Excel de estados importado), resumido
    VALIDO, PENDIENTE, RECHAZADO, CADUCADO = "valido", "pendiente", "rechazado", "caducado"
    ESTADOS_PLATAFORMA = [(VALIDO, "Válido"), (PENDIENTE, "Pendiente de revisar"),
                          (RECHAZADO, "Rechazado"), (CADUCADO, "Caducado")]  # fmt: skip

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
    trabajador_subcontrata = models.ForeignKey(
        TrabajadorSubcontrata, null=True, blank=True, on_delete=models.CASCADE,
        related_name="documentos", verbose_name="trabajador de subcontrata",
    )  # fmt: skip
    fecha_expedicion = models.DateField("expedición", null=True, blank=True)
    fecha_caducidad = models.DateField("caducidad", null=True, blank=True)
    apto = models.BooleanField(null=True, blank=True, help_text="Solo en la aptitud médica.")
    archivo = models.FileField(upload_to="cae/%Y/", blank=True, max_length=200)
    notas = models.CharField(max_length=255, blank=True)
    estado_plataforma = models.CharField("estado en la plataforma", max_length=10, blank=True,
                                         choices=ESTADOS_PLATAFORMA, editable=False)  # fmt: skip
    texto_plataforma = models.CharField("lo que pone la plataforma", max_length=80, blank=True,
                                        editable=False)  # fmt: skip
    fecha_plataforma = models.DateField("importado de la plataforma el", null=True, blank=True,
                                        editable=False)  # fmt: skip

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
        return self.personal or self.tercero or self.maquina or self.trabajador_subcontrata

    def clean(self):
        titulares = [t for t in (self.personal_id, self.tercero_id, self.maquina_id,
                                 self.trabajador_subcontrata_id) if t]  # fmt: skip
        if len(titulares) != 1:
            raise ValidationError("Un documento es de un trabajador, una subcontrata o una "
                                  "máquina.")  # fmt: skip
        if self.tipo_id is None:
            return
        campo = {TipoDocumentoCAE.TRABAJADOR: self.personal_id or self.trabajador_subcontrata_id,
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


class MapeoImportacionCAE(ModeloAuditado):
    """Cómo se lee el Excel de estados de una plataforma de CAE: el dato de cada columna y, si
    trae el nombre del documento en una columna, a qué tipo nuestro corresponde cada nombre.
    Se reconoce por las cabeceras (las mismas, en cualquier orden)."""

    nombre = models.CharField(max_length=120, blank=True, help_text="Para reconocerlo.")
    cabeceras = models.JSONField(default=list)  # ordenadas y en minúsculas: la clave
    columnas = models.JSONField(default=dict)  # {cabecera: dato}
    tipos = models.JSONField(default=dict)  # {nombre en la plataforma: pk del tipo o ""}

    history = HistoricalRecords()
    parte_permisos = PARTE_CAE

    class Meta:
        verbose_name = "mapeo de importación CAE"
        verbose_name_plural = "mapeos de importación CAE"
        ordering = ["nombre", "pk"]

    def __str__(self):
        return self.nombre or f"Excel de {len(self.cabeceras)} columnas"


class ImportacionEstadosCAE(ModeloAuditado):
    """Una importación del Excel de estados: qué documentos creó y cómo estaban los que
    actualizó, para poder deshacer la última (con motivo)."""

    fichero = models.CharField(max_length=255, blank=True)
    creados = models.PositiveIntegerField(default=0)
    actualizados = models.PositiveIntegerField(default=0)
    # [{"documento": pk, "creado": bool, "antes": {campo: valor}, "despues": {campo: valor}}]
    cambios = models.JSONField(default=list, editable=False)
    deshecha_en = models.DateTimeField(null=True, blank=True, editable=False)
    deshecha_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+",
                                     editable=False)  # fmt: skip
    motivo_deshacer = models.CharField("motivo", max_length=255, blank=True, editable=False)

    history = HistoricalRecords()
    parte_permisos = PARTE_CAE
    campos_internos = ("cambios",)

    class Meta:
        verbose_name = "importación de estados CAE"
        verbose_name_plural = "importaciones de estados CAE"
        ordering = ["-pk"]

    def __str__(self):
        return f"Importación de «{self.fichero}» del {self.creado_en:%d/%m/%Y %H:%M}"
