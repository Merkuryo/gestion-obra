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

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from simple_history.models import HistoricalRecords

from condiciones.models import TIPOS_IVA, Condiciones
from core.models import ModeloAuditado

PARTE = "presupuestos"
CERO = Decimal("0")


def pct(verbose, nulo=False, **opciones):
    """Un porcentaje guardado como 12,50 (= 12,5 %). Nulo = hereda."""
    if nulo:
        opciones.update(null=True, blank=True)
    return models.DecimalField(verbose, max_digits=5, decimal_places=2,
                               validators=[MinValueValidator(Decimal("-100")),
                                           MaxValueValidator(Decimal("100"))],
                               **opciones)  # fmt: skip


def d4(verbose, **opciones):
    return models.DecimalField(verbose, max_digits=14, decimal_places=4, **opciones)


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
    obra = models.ForeignKey("obras.Obra", null=True, blank=True, on_delete=models.PROTECT,
                             related_name="presupuestos", editable=False,
                             help_text="La obra que se dio de alta (o a la que se sumó) al "
                                       "aceptarlo.")  # fmt: skip
    duplicado_de = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="duplicados", editable=False)  # fmt: skip
    validez_dias = models.PositiveSmallIntegerField("validez (días)")
    pct_financiero = models.DecimalField("gasto financiero (%)", max_digits=5, decimal_places=2)
    tipo_iva = models.PositiveSmallIntegerField("tipo de IVA (%)", choices=TIPOS_IVA, null=True,
                                                blank=True)  # fmt: skip
    notas = models.TextField(blank=True)

    # Parámetros de la valoración (hoja ÍNDICE de la plantilla de cálculo)
    KM, COMBUSTIBLE = "km", "combustible"
    MODOS_DESPLAZAMIENTO = [(KM, "Por kilómetro (€/km)"),
                            (COMBUSTIBLE, "Por consumo y precio del combustible")]  # fmt: skip
    km_obra = models.DecimalField("distancia a la obra (km, ida)", max_digits=8,
                                  decimal_places=2, default=CERO,
                                  validators=[MinValueValidator(CERO)])  # fmt: skip
    modo_desplazamiento = models.CharField("desplazamiento", max_length=12,
                                           choices=MODOS_DESPLAZAMIENTO, default=KM)  # fmt: skip
    importe_km = d4("importe por km (€/km)", default=Decimal("0.50"),
                    validators=[MinValueValidator(CERO)])  # fmt: skip
    consumo_l_100km = models.DecimalField("consumo del vehículo (L/100 km)", max_digits=5,
                                          decimal_places=2, null=True, blank=True)  # fmt: skip
    precio_combustible = d4("precio del combustible (€/L)", null=True, blank=True)
    peajes_dia = models.DecimalField("peajes y aparcamiento por vehículo y día (€)",
                                     max_digits=8, decimal_places=2, default=CERO,
                                     validators=[MinValueValidator(CERO)])  # fmt: skip
    operarios_desplazados = models.PositiveSmallIntegerField(
        "operarios desplazados", default=2, validators=[MinValueValidator(1)],
        help_text="Los que van juntos a la obra; también el equipo para el plazo.",
    )  # fmt: skip
    horas_viaje = models.DecimalField(
        "tiempo de viaje (h ida y vuelta por día)", max_digits=4, decimal_places=2,
        default=CERO, validators=[MinValueValidator(CERO)],
        help_text="Dentro de la jornada: se paga como trabajo al coste hora.",
    )  # fmt: skip
    pct_desvio = pct("desvío (%)", default=Decimal("2.00"))
    pct_beneficio = pct(
        "beneficio objetivo (%)",
        nulo=True,
        help_text="Sobre el coste total. Por defecto, el de la sección.",
    )
    pct_comercial = pct("incremento comercial (%)", default=CERO)
    fecha_inicio_prevista = models.DateField("inicio previsto de la obra", null=True, blank=True)
    # Trabajos por administración (por horas, fuera del presupuesto de obra)
    precio_hora_administracion = d4(
        "precio hora de administración (€/h)", null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Vacío = el calculado: coste hora × (1 + desvío) × (1 + beneficio).",
    )  # fmt: skip
    incluir_administracion = models.BooleanField(
        "incluir los trabajos por administración en la oferta", default=False,
        help_text="Un apartado fuera del total con el precio hora, el de sábados y festivos y, "
                  "si se escriben, las horas estimadas.",
    )  # fmt: skip
    horas_administracion = models.DecimalField(
        "horas estimadas por administración", max_digits=8, decimal_places=2, null=True,
        blank=True, validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Opcional: la oferta da horas × precio hora como estimación.",
    )  # fmt: skip

    # Rechazo y adjudicación (servicio presupuestos/estados.rechazar)
    PRECIO, PLAZO, PERDIDO, SIN_RESPUESTA, NO_ADJUDICADA = (
        "precio", "plazo", "perdido", "sin_respuesta", "no_adjudicada")  # fmt: skip
    MOTIVOS_RECHAZO = [(PRECIO, "Precio"), (PLAZO, "Plazo"), (PERDIDO, "Perdido"),
                       (SIN_RESPUESTA, "Sin respuesta"),
                       (NO_ADJUDICADA, "No adjudicada")]  # fmt: skip
    motivo_rechazo = models.CharField(
        "motivo del rechazo", max_length=15, choices=MOTIVOS_RECHAZO, blank=True, editable=False
    )
    nota_rechazo = models.CharField("nota del rechazo", max_length=255, blank=True,
                                    editable=False)  # fmt: skip
    adjudicado_a = models.CharField("adjudicado a", max_length=200, blank=True, editable=False)
    precio_adjudicacion = models.DecimalField("precio de adjudicación", max_digits=14,
                                              decimal_places=2, null=True, blank=True,
                                              editable=False)  # fmt: skip
    # Copia de los datos del contacto al enviar (el contacto puede cambiar después)
    # Seguimiento comercial (presupuestos/seguimiento.py)
    responsable = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="presupuestos_responsable",
        help_text="Quien lleva el presupuesto; por defecto, quien lo crea.",
    )  # fmt: skip
    fecha_proximo_seguimiento = models.DateField(
        "próximo seguimiento", null=True, blank=True,
        help_text="Al enviar: la fecha de envío + 7 días en obra en firme o + 15 en estudio "
                  "(se cambia en Ajustes → Empresa).",
    )  # fmt: skip
    atencion_de = models.CharField("a la atención de", max_length=200, blank=True,
                                   editable=False)  # fmt: skip
    telefono = models.CharField("teléfono", max_length=40, blank=True, editable=False)
    email = models.EmailField("correo", blank=True, editable=False)

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_margen = ("pct_desvio", "pct_beneficio", "pct_comercial")
    campos_importe = ("precio_adjudicacion", "precio_hora_administracion")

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
    pdf = models.FileField("PDF enviado", upload_to="presupuestos/ofertas/%Y/%m/", blank=True,
                           editable=False, max_length=255)  # fmt: skip
    # Totales congelados al enviar: lo enviado no cambia aunque cambie el coste hora
    snapshot_totales = models.JSONField("totales al enviar", default=dict, blank=True,
                                        editable=False)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_internos = ("snapshot_totales", "pdf")

    class Meta:
        verbose_name = "versión"
        verbose_name_plural = "versiones"
        ordering = ["presupuesto", "numero"]
        constraints = [models.UniqueConstraint(fields=["presupuesto", "numero"],
                                               name="version_unica")]  # fmt: skip

    @property
    def obra_para_permisos(self):
        """Obra del presupuesto, para el ámbito de importes y márgenes (core.permisos)."""
        return self.presupuesto.obra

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
    pct_beneficio = pct(
        "beneficio objetivo (%)",
        nulo=True,
        help_text="Vacío = el del capítulo de arriba o el del presupuesto.",
    )

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_internos = ["orden"]
    campos_margen = ["pct_beneficio"]

    class Meta:
        verbose_name = "capítulo"
        verbose_name_plural = "capítulos"
        ordering = ["orden", "pk"]
        indexes = [models.Index(fields=["version", "padre", "orden"])]

    @property
    def obra_para_permisos(self):
        """Obra del presupuesto, para el ámbito de importes y márgenes (core.permisos)."""
        return self.version.presupuesto.obra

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

    # Valoración: mano de obra con doble entrada, recursos en `descompuesto`, márgenes
    # que heredan (vacío = el del capítulo o el del presupuesto) y precio fijado a mano.
    PRECIO, RENDIMIENTO = "precio", "rendimiento"
    MODOS_MO = [(PRECIO, "Precio de mano de obra por unidad"),
                (RENDIMIENTO, "Rendimiento (unidades por día y operario)")]  # fmt: skip
    modo_mo = models.CharField("mano de obra por", max_length=12, choices=MODOS_MO,
                               default=PRECIO)  # fmt: skip
    precio_mo_ud = d4("mano de obra por unidad (€)", null=True, blank=True,
                      validators=[MinValueValidator(CERO)])  # fmt: skip
    rendimiento = d4("rendimiento (ud por día y operario)", null=True, blank=True,
                     validators=[MinValueValidator(Decimal("0.0001"))])  # fmt: skip
    categoria_mo = models.CharField("categoría de la mano de obra", max_length=60, blank=True,
                                    help_text="Oficial, ayudante, peón… (para las horas por "
                                              "categoría).")  # fmt: skip
    fijaciones_ud = d4("fijaciones por unidad (€)", default=CERO,
                       validators=[MinValueValidator(CERO)])  # fmt: skip
    transportes_ud = d4("transporte de material por unidad (€)", default=CERO,
                        validators=[MinValueValidator(CERO)])  # fmt: skip
    pct_financiero = pct("gasto financiero (%)", nulo=True)
    pct_desvio = pct("desvío (%)", nulo=True)
    pct_beneficio = pct("beneficio objetivo (%)", nulo=True)
    pct_comercial = pct("margen comercial (%)", nulo=True)
    pct_departamento = pct("margen de departamento (%)", nulo=True)
    precio_fijado = d4(
        "precio de venta fijado (€)",
        null=True,
        blank=True,
        help_text="Vacío = el calculado. Obligatorio en las partidas alzadas.",
    )
    # Lo calculado al valorar (presupuestos/valoracion.py): se congela al guardar
    coste_hora_usado = d4("coste hora usado", null=True, blank=True, editable=False)
    coste_hora_origen = models.CharField(
        "origen del coste hora", max_length=10, blank=True, editable=False,
        choices=[("calculado", "Calculado"), ("manual", "Manual provisional")],
    )  # fmt: skip
    valorada_en = models.DateTimeField("valorada el", null=True, blank=True, editable=False)
    horas_ud = d4("horas por unidad", default=CERO, editable=False)
    coste_directo_ud = d4("coste directo por unidad", null=True, blank=True, editable=False)
    coste_total_ud = d4("coste total por unidad", null=True, blank=True, editable=False)
    precio_ud = d4("precio por unidad", null=True, blank=True, editable=False)
    importe = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                  editable=False)  # fmt: skip
    calculo = models.JSONField(default=dict, blank=True, editable=False)
    huella_parametros = models.CharField(
        max_length=16, blank=True, editable=False,
        help_text="Los parámetros con que se valoró (sin el coste hora): si cambian, la "
                  "valoración no está al día.",
    )  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_importe = ["precio_referencia", "precio_mo_ud", "fijaciones_ud", "transportes_ud",
                      "precio_fijado", "coste_hora_usado", "coste_directo_ud", "coste_total_ud",
                      "precio_ud", "importe"]  # fmt: skip
    campos_margen = ["pct_desvio", "pct_beneficio", "pct_comercial", "pct_departamento"]
    campos_internos = ["orden", "calculo", "horas_ud", "valorada_en", "huella_parametros"]

    class Meta:
        verbose_name = "línea"
        verbose_name_plural = "líneas"
        ordering = ["orden", "pk"]
        indexes = [models.Index(fields=["version", "capitulo", "orden"])]

    @property
    def obra_para_permisos(self):
        """Obra del presupuesto, para el ámbito de importes y márgenes (core.permisos)."""
        return self.version.presupuesto.obra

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


class RecursoLinea(ModeloAuditado):
    """Una línea del descompuesto de una línea del presupuesto: material, maquinaria,
    subcontrata u otro, por unidad de la línea. Copia independiente del banco: si
    viene de un recurso del banco, `recurso` lo recuerda para agrupar el despiece."""

    MATERIAL, MAQUINARIA, SUBCONTRATA, OTRO = "material", "maquinaria", "subcontrata", "otro"
    TIPOS = [(MATERIAL, "Material"), (MAQUINARIA, "Maquinaria y medios"),
             (SUBCONTRATA, "Subcontrata"), (OTRO, "Otro")]  # fmt: skip

    linea = models.ForeignKey(Linea, on_delete=models.CASCADE, related_name="descompuesto")
    orden = models.PositiveIntegerField(default=0)
    tipo = models.CharField(max_length=12, choices=TIPOS, default=MATERIAL)
    recurso = models.ForeignKey("catalogos.Recurso", null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="+")  # fmt: skip
    codigo = models.CharField("código", max_length=40, blank=True)
    descripcion = models.CharField("descripción", max_length=255)
    unidad = models.CharField(max_length=20, blank=True)
    consumo = d4("consumo por unidad", default=CERO, validators=[MinValueValidator(CERO)])
    merma_pct = models.DecimalField("merma (%)", max_digits=5, decimal_places=2, default=CERO,
                                    validators=[MinValueValidator(CERO)])  # fmt: skip
    precio = d4("precio", null=True, blank=True, validators=[MinValueValidator(CERO)])
    dto_pct = models.DecimalField(
        "descuento (%)",
        max_digits=5,
        decimal_places=2,
        default=CERO,
        validators=[MinValueValidator(CERO), MaxValueValidator(Decimal("100"))],
    )
    precio_origen = models.CharField("origen del precio", max_length=255, blank=True,
                                     help_text="Tarifa, proveedor, banco o manual.")  # fmt: skip
    precio_fecha = models.DateField("fecha del precio", null=True, blank=True)

    history = HistoricalRecords()
    parte_permisos = PARTE
    campos_importe = ["precio"]
    campos_internos = ["orden"]

    class Meta:
        verbose_name = "recurso de la línea"
        verbose_name_plural = "descompuesto de la línea"
        ordering = ["orden", "pk"]

    @property
    def obra_para_permisos(self):
        """Obra del presupuesto, para el ámbito de importes y márgenes (core.permisos)."""
        return self.linea.version.presupuesto.obra

    def __str__(self):
        return f"{self.codigo} {self.descripcion}".strip()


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


class ContactoSeguimiento(ModeloAuditado):
    """Un contacto con el cliente sobre un presupuesto enviado: llamada, correo o visita, con
    quién (del banco de contactos), resultado, nota y la fecha del siguiente seguimiento."""

    LLAMADA, CORREO, VISITA = "llamada", "correo", "visita"
    MEDIOS = [(LLAMADA, "Llamada"), (CORREO, "Correo"), (VISITA, "Visita")]

    presupuesto = models.ForeignKey(Presupuesto, on_delete=models.CASCADE,
                                    related_name="seguimientos")  # fmt: skip
    fecha = models.DateField()
    medio = models.CharField(max_length=10, choices=MEDIOS, default=LLAMADA)
    contacto = models.ForeignKey("terceros.Contacto", null=True, blank=True,
                                 on_delete=models.SET_NULL, related_name="seguimientos",
                                 verbose_name="con quién")  # fmt: skip
    resultado = models.CharField(max_length=200, blank=True)
    nota = models.TextField(blank=True)
    proxima_fecha = models.DateField("próximo seguimiento", null=True, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
                                related_name="+", editable=False)  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE

    class Meta:
        verbose_name = "contacto de seguimiento"
        verbose_name_plural = "contactos de seguimiento"
        ordering = ["-fecha", "-pk"]

    def __str__(self):
        return f"{self.get_medio_display()} del {self.fecha:%d/%m/%Y} ({self.presupuesto})"


class FiltroGuardado(ModeloAuditado):
    """Un filtro de la lista de presupuestos guardado como favorito por un usuario: su nombre
    y los parámetros de la dirección (`tipo=firme&estado=enviado…`)."""

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="filtros_presupuestos")  # fmt: skip
    nombre = models.CharField(max_length=80)
    parametros = models.CharField(max_length=1000)

    class Meta:
        verbose_name = "filtro guardado"
        verbose_name_plural = "filtros guardados"
        ordering = ["nombre"]
        constraints = [models.UniqueConstraint(fields=["usuario", "nombre"],
                                               name="filtro_unico_por_usuario")]  # fmt: skip

    def __str__(self):
        return self.nombre


@receiver(post_delete, sender=DocumentoCliente)
def _borrar_ficheros(sender, instance, **kwargs):
    for fichero in (instance.original, instance.rango):
        if fichero:
            fichero.delete(save=False)
