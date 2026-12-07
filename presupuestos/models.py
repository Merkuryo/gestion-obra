"""Presupuesto base: presupuesto con su obra prevista, versiones, capítulos y líneas.

- El presupuesto va contra un **cliente** (que puede ser potencial, sin código) y una **obra
  prevista** (nombre, dirección, población y persona de contacto del banco de contactos), sin
  crear la obra: la obra se da de alta al aceptarlo.
- Número `AAAAMMDD[-n]`, global por día (`servicios.numerar_presupuesto`); no se reutiliza.
- Guarda las **condiciones especiales de la obra prevista** (condiciones.Condiciones; vacías =
  heredan del cliente y de la empresa), que se copian a la obra al aceptar.
- Cada presupuesto tiene versiones (la primera sin marca; después `R2`, `R3`…); cada versión,
  su árbol de capítulos (anidados) y líneas. Hermanos ordenados por `orden`: capítulos y
  líneas de un mismo nivel comparten la numeración.
- La línea guarda lo que llega del cliente (código, orden, unidad, descripción original,
  medición) y lo propio (descripción de trabajo, medición revisada, clase). Sin valorar: la
  valoración llega con el presupuestador.
- Las **líneas de medición** (`LineaMedicion`) son el detalle que trae el documento del cliente
  (comentario, uds, largo, ancho, alto y parcial); se ven, no se editan.
- El **documento del cliente** (`DocumentoCliente`) es el PDF, el Excel o el BC3 que se importa
  a una versión (presupuestos/documentos.py): guarda el estado de la importación mientras se
  hace y, al terminar, el PDF con las páginas importadas o el Excel o el BC3 enteros.
"""

from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from simple_history.models import HistoricalRecords

from condiciones.models import Condiciones
from core.models import ModeloAuditado

PARTE = "presupuestos"


class Licitacion(ModeloAuditado):
    """Grupo de licitación: el mismo estudio ofertado a varios clientes."""

    nombre = models.CharField(max_length=200, help_text="El de la obra prevista.")
    notas = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE

    class Meta:
        verbose_name = "grupo de licitación"
        verbose_name_plural = "grupos de licitación"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class ContadorDiario(ModeloAuditado):
    """Cuántos presupuestos se han numerado cada día (se bloquea con select_for_update)."""

    fecha = models.DateField(unique=True)
    ultimo = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "contador diario de presupuestos"
        verbose_name_plural = "contadores diarios de presupuestos"

    def __str__(self):
        return f"{self.fecha:%Y%m%d}: {self.ultimo}"


class Presupuesto(Condiciones, ModeloAuditado):
    ESTUDIO, FIRME = "estudio", "firme"
    TIPOS = [(ESTUDIO, "Estudio"), (FIRME, "Obra en firme")]
    BORRADOR, ENVIADO, ACEPTADO, RECHAZADO, CADUCADO = (
        "borrador", "enviado", "aceptado", "rechazado", "caducado")  # fmt: skip
    ESTADOS = [(BORRADOR, "Borrador"), (ENVIADO, "Enviado"), (ACEPTADO, "Aceptado"),
               (RECHAZADO, "Rechazado"), (CADUCADO, "Caducado")]  # fmt: skip

    numero = models.CharField("número", max_length=20, unique=True, editable=False)
    fecha = models.DateField(editable=False)
    seccion = models.ForeignKey("empresa.Seccion", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="presupuestos",
                                verbose_name="sección")  # fmt: skip
    tipo = models.CharField(max_length=10, choices=TIPOS)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=BORRADOR, editable=False)
    cliente = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT,
                                related_name="presupuestos")  # fmt: skip
    contacto = models.ForeignKey(
        "terceros.Contacto", null=True, blank=True, on_delete=models.PROTECT,
        related_name="presupuestos", verbose_name="persona de contacto",
        help_text="Jefe de obra o de producción, del banco de contactos.",
    )  # fmt: skip
    obra_prevista_nombre = models.CharField("obra prevista", max_length=200)
    obra_prevista_direccion = models.CharField("dirección de la obra", max_length=255,
                                               blank=True)  # fmt: skip
    obra_prevista_poblacion = models.CharField("población de la obra", max_length=100,
                                               blank=True)  # fmt: skip
    licitacion = models.ForeignKey(Licitacion, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="presupuestos",
                                   verbose_name="grupo de licitación")  # fmt: skip
    duplicado_de = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="duplicados", editable=False)  # fmt: skip
    validez_dias = models.PositiveSmallIntegerField("validez (días)")
    pct_financiero = models.DecimalField("gasto financiero (%)", max_digits=5, decimal_places=2)
    notas = models.TextField(blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE

    class Meta:
        verbose_name = "presupuesto"
        verbose_name_plural = "presupuestos"
        ordering = ["-fecha", "-numero"]

    def __str__(self):
        return self.numero

    @property
    def version_actual(self):
        return self.versiones.order_by("-numero").first()


class Version(ModeloAuditado):
    """Una versión del presupuesto. Al actualizar las mediciones con un documento nuevo del
    cliente (presupuestos/versiones.py) se crea otra copiando esta, que queda **cerrada**:
    se consulta y no se cambia. `anterior` es la versión de la que se copió y
    `documento_origen`, el documento del cliente que la originó."""

    ABIERTA, ENVIADA, ACEPTADA, CERRADA = "abierta", "enviada", "aceptada", "cerrada"
    ESTADOS = [(ABIERTA, "Abierta"), (ENVIADA, "Enviada"), (ACEPTADA, "Aceptada"),
               (CERRADA, "Cerrada")]  # fmt: skip

    presupuesto = models.ForeignKey(Presupuesto, on_delete=models.PROTECT,
                                    related_name="versiones")  # fmt: skip
    numero = models.PositiveSmallIntegerField("número", default=1)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=ABIERTA)
    fecha_envio = models.DateTimeField(null=True, blank=True)
    nota = models.CharField(max_length=100, blank=True,
                            help_text="Por ejemplo, «Proyecto modificado nº 2».")  # fmt: skip
    anterior = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+", editable=False)  # fmt: skip
    documento_origen = models.ForeignKey(
        "DocumentoCliente", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        editable=False, verbose_name="documento del cliente que la originó",
    )  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE

    class Meta:
        verbose_name = "versión"
        verbose_name_plural = "versiones"
        ordering = ["presupuesto", "numero"]
        constraints = [models.UniqueConstraint(fields=["presupuesto", "numero"],
                                               name="version_unica")]  # fmt: skip

    def __str__(self):
        return f"{self.presupuesto.numero}{f' R{self.numero}' if self.numero > 1 else ''}"

    @property
    def editable(self):
        return self.estado == self.ABIERTA


class Capitulo(ModeloAuditado):
    version = models.ForeignKey(Version, on_delete=models.CASCADE, related_name="capitulos")
    padre = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE,
                              related_name="subcapitulos")  # fmt: skip
    orden = models.PositiveIntegerField(default=0)
    codigo = models.CharField("código", max_length=40, blank=True)
    titulo = models.CharField("título", max_length=255)

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_internos = ["orden"]

    class Meta:
        verbose_name = "capítulo"
        verbose_name_plural = "capítulos"
        ordering = ["orden", "pk"]
        indexes = [models.Index(fields=["version", "padre", "orden"])]

    def __str__(self):
        return f"{self.codigo} {self.titulo}".strip()


class Linea(ModeloAuditado):
    INCLUIDA, EXCLUIDA, OPCIONAL, IN_SITU, ALZADA = (
        "incluida", "excluida", "opcional", "in_situ", "alzada")  # fmt: skip
    CLASES = [(INCLUIDA, "Incluida"), (EXCLUIDA, "Excluida"), (OPCIONAL, "Opcional"),
              (IN_SITU, "A valorar in situ"), (ALZADA, "Partida alzada")]  # fmt: skip
    MANUAL, BANCO = "manual", "banco"
    ORIGENES = [(MANUAL, "Manual"), (BANCO, "Banco de precios")]

    version = models.ForeignKey(Version, on_delete=models.CASCADE, related_name="lineas")
    capitulo = models.ForeignKey(Capitulo, null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="lineas", verbose_name="capítulo")  # fmt: skip
    orden = models.PositiveIntegerField(default=0)
    codigo = models.CharField("código", max_length=40, blank=True,
                              help_text="El del cliente, si lo trae.")  # fmt: skip
    orden_cliente = models.PositiveIntegerField("orden del cliente", null=True, blank=True)
    unidad = models.CharField(max_length=20, blank=True)
    resumen = models.CharField(max_length=255)
    descripcion_original = models.TextField(
        "descripción original", blank=True,
        help_text="El texto del cliente, con valor contractual: no se cambia después del alta.",
    )  # fmt: skip
    descripcion_trabajo = models.TextField("descripción de trabajo", blank=True)
    medicion_cliente = models.DecimalField("medición del cliente", max_digits=14,
                                           decimal_places=3, null=True, blank=True)  # fmt: skip
    medicion_revisada = models.DecimalField("medición revisada", max_digits=14,
                                            decimal_places=3, null=True, blank=True)  # fmt: skip
    precio_referencia = models.DecimalField(
        "precio del proyectista", max_digits=14, decimal_places=4, null=True, blank=True,
        help_text="Solo como referencia, para ver la baja de la oferta.",
    )  # fmt: skip
    clase = models.CharField(max_length=10, choices=CLASES, default=INCLUIDA)
    motivo = models.CharField(max_length=255, blank=True,
                              help_text="Por qué se excluye o queda fuera.")  # fmt: skip
    origen = models.CharField(max_length=10, choices=ORIGENES, default=MANUAL, editable=False)
    partida_banco = models.ForeignKey("catalogos.Partida", null=True, blank=True,
                                      on_delete=models.SET_NULL, related_name="+",
                                      verbose_name="partida del banco")  # fmt: skip
    eliminada_cliente = models.BooleanField(
        "eliminada por el cliente", default=False, editable=False,
        help_text="No viene en el último documento del cliente: no cuenta en el total y se "
                  "puede recuperar.",
    )  # fmt: skip
    linea_anterior = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="+", editable=False,
                                       verbose_name="copiada de")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_importe = ["precio_referencia"]
    campos_internos = ["orden"]

    class Meta:
        verbose_name = "línea"
        verbose_name_plural = "líneas"
        ordering = ["orden", "pk"]
        indexes = [models.Index(fields=["version", "capitulo", "orden"])]

    def __str__(self):
        return f"{self.codigo} {self.resumen}".strip()

    @property
    def notas_leidas(self):
        """Las notas y avisos (ya leídos por `servicios.arbol`, o de la base de datos)."""
        leido = getattr(self, "_notas", None)
        return leido if leido is not None else list(self.notas.all())

    @property
    def detalle_medicion(self):
        """Las líneas de medición (ya leídas por `servicios.arbol`, o de la base de datos)."""
        leido = getattr(self, "_detalle_medicion", None)
        return leido if leido is not None else list(self.mediciones.all())


class NotaLinea(ModeloAuditado):
    """Una nota o un aviso sobre una línea (p. ej. «la medición del cliente no incluye los
    huecos»). Se copian a la versión nueva con su línea."""

    NOTA, AVISO = "nota", "aviso"
    TIPOS = [(NOTA, "Nota"), (AVISO, "Aviso")]
    MANUAL, ASISTENTE = "manual", "asistente"
    ORIGENES = [(MANUAL, "Manual"), (ASISTENTE, "Propuesta del asistente")]

    linea = models.ForeignKey(Linea, on_delete=models.CASCADE, related_name="notas")
    tipo = models.CharField(max_length=5, choices=TIPOS, default=NOTA)
    texto = models.TextField()
    origen = models.CharField(max_length=10, choices=ORIGENES, default=MANUAL, editable=False)

    history = HistoricalRecords()
    parte_permisos = PARTE

    class Meta:
        verbose_name = "nota de línea"
        verbose_name_plural = "notas de línea"
        ordering = ["creado_en", "pk"]

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.texto[:60]}"


class LineaMedicion(ModeloAuditado):
    """Una línea del detalle de la medición, tal como la trae el documento del cliente."""

    linea = models.ForeignKey(Linea, on_delete=models.CASCADE, related_name="mediciones")
    orden = models.PositiveIntegerField(default=0)
    comentario = models.CharField(max_length=255, blank=True)
    uds = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    largo = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    ancho = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    alto = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    parcial = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    subtotal = models.BooleanField(default=False, help_text="Subtotal del BC3: su parcial repite "
                                   "las líneas de encima y no se suma.")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_internos = ["orden"]

    class Meta:
        verbose_name = "línea de medición"
        verbose_name_plural = "líneas de medición"
        ordering = ["orden", "pk"]

    def __str__(self):
        return f"{self.linea.codigo} {self.comentario}".strip()


class DocumentoCliente(ModeloAuditado):
    """PDF, Excel o BC3 del cliente importado (o importándose) en una versión. Mientras se
    importa guarda el fichero subido, lo leído y lo que el usuario corrige. Al importar un PDF,
    el fichero subido se borra y queda `rango`: un PDF con solo las páginas importadas; el Excel
    y el BC3 se guardan enteros en `original`."""

    PDF, EXCEL, BC3 = "pdf", "excel", "bc3"
    FORMATOS = [(PDF, "PDF"), (EXCEL, "Excel"), (BC3, "BC3")]

    LEYENDO, ELEGIR, REVISAR, IMPORTADO, ERROR, CANCELADO, DESHECHO = (
        "leyendo", "elegir", "revisar", "importado", "error", "cancelado", "deshecho")  # fmt: skip
    COMPARAR = "comparar"
    ESTADOS = [
        (LEYENDO, "Leyendo"), (ELEGIR, "Elegir las páginas"), (REVISAR, "Revisar"),
        (COMPARAR, "Comparar con la versión"), (IMPORTADO, "Importado"), (ERROR, "Error"),
        (CANCELADO, "Cancelado"), (DESHECHO, "Deshecho"),
    ]  # fmt: skip
    ANADIR, ACTUALIZAR = "anadir", "actualizar"
    MODOS = [(ANADIR, "Añadir al final"),
             (ACTUALIZAR, "Actualizar mediciones en una versión nueva")]  # fmt: skip
    SECCIONES, PARTIDAS, COLUMNAS = "secciones", "partidas", "columnas"
    PASOS = [(SECCIONES, "Buscar las secciones"), (PARTIDAS, "Leer las partidas"),
             (COLUMNAS, "Elegir la hoja y las columnas")]  # fmt: skip

    version = models.ForeignKey(Version, on_delete=models.CASCADE, related_name="documentos")
    formato = models.CharField(max_length=5, choices=FORMATOS, default=PDF)
    modo = models.CharField(max_length=10, choices=MODOS, default=ANADIR)
    nombre = models.CharField(max_length=255, help_text="Nombre del fichero subido.")
    tamano = models.PositiveBigIntegerField("tamaño", default=0)
    paginas = models.PositiveIntegerField("páginas", default=0)
    original = models.FileField(upload_to="presupuestos/documentos/%Y/%m/", blank=True,
                                max_length=255)  # fmt: skip
    rango = models.FileField("PDF de las páginas importadas", blank=True, max_length=255,
                             upload_to="presupuestos/documentos/%Y/%m/")  # fmt: skip
    paginas_rango = models.CharField("páginas importadas", max_length=255, blank=True)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=LEYENDO)
    paso = models.CharField(max_length=10, choices=PASOS, default=SECCIONES)
    progreso = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=255, blank=True)
    primeras_lineas = models.JSONField(default=list, blank=True)
    sin_texto = models.JSONField(default=list, blank=True)
    secciones = models.JSONField(default=list, blank=True)
    tramos = models.JSONField(default=list, blank=True)
    lectura = models.JSONField(default=dict, blank=True)
    # Excel: [{"nombre", "partidas"}] de cada hoja y la hoja, la fila de cabecera (desde 1) y
    # las columnas elegidas ({"hoja", "fila", "columnas": {campo: índice}, "origen", "aviso"})
    hojas = models.JSONField(default=list, blank=True)
    mapeo = models.JSONField(default=dict, blank=True)
    # Actualizar mediciones: las filas de la comparación con la versión (presupuestos/versiones.py)
    comparacion = models.JSONField(default=dict, blank=True)
    importacion = models.ForeignKey("core.Importacion", null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+")  # fmt: skip

    history = HistoricalRecords(excluded_fields=["progreso", "primeras_lineas", "sin_texto",
                                                 "secciones", "lectura", "hojas",
                                                 "comparacion"])  # fmt: skip
    parte_permisos = PARTE
    campos_internos = ["progreso", "primeras_lineas", "sin_texto", "secciones", "tramos",
                       "lectura", "paso", "original", "hojas", "mapeo", "comparacion"]  # fmt: skip

    class Meta:
        verbose_name = "documento del cliente"
        verbose_name_plural = "documentos del cliente"
        ordering = ["-creado_en", "-pk"]

    def __str__(self):
        return self.nombre

    @property
    def en_curso(self) -> bool:
        return self.estado in (self.LEYENDO, self.ELEGIR, self.REVISAR, self.COMPARAR,
                               self.ERROR)  # fmt: skip

    @property
    def actualiza(self) -> bool:
        """¿Actualiza las mediciones en una versión nueva (en vez de añadir al final)?"""
        return self.modo == self.ACTUALIZAR

    @property
    def es_excel(self) -> bool:
        return self.formato == self.EXCEL

    @property
    def es_bc3(self) -> bool:
        return self.formato == self.BC3

    @property
    def guarda_original(self) -> bool:
        """El fichero se guarda entero al importar (Excel y BC3); del PDF, solo el rango."""
        return self.formato in (self.EXCEL, self.BC3)

    @property
    def tipo_texto(self) -> str:
        return f"{self.get_formato_display()} del cliente"


class MapeoImportacion(ModeloAuditado):
    """Las columnas del Excel de un cliente: cada cliente usa siempre su mismo formato, así que
    la próxima vez se aplica solo. Las columnas se guardan por el texto de su cabecera (la
    letra, solo si la cabecera está vacía): {campo: {"cabecera", "letra"}}."""

    EXCEL = "excel"
    FORMATOS = [(EXCEL, "Excel")]

    tercero = models.ForeignKey("terceros.Tercero", on_delete=models.CASCADE,
                                related_name="mapeos_importacion")  # fmt: skip
    formato = models.CharField(max_length=5, choices=FORMATOS, default=EXCEL)
    hoja = models.CharField(max_length=100)
    fila_cabecera = models.PositiveIntegerField("fila de cabecera")
    columnas = models.JSONField(default=dict)

    history = HistoricalRecords()
    parte_permisos = PARTE

    class Meta:
        verbose_name = "mapeo de columnas"
        verbose_name_plural = "mapeos de columnas"
        constraints = [models.UniqueConstraint(fields=["tercero", "formato"],
                                               name="mapeo_unico_por_tercero")]  # fmt: skip

    def __str__(self):
        return f"Columnas del Excel de {self.tercero}"


@receiver(post_delete, sender=DocumentoCliente)
def _borrar_ficheros(sender, instance, **kwargs):
    for fichero in (instance.original, instance.rango):
        if fichero:
            fichero.delete(save=False)
