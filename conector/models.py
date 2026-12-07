"""Conexión del asistente de IA de cada usuario con la app por MCP (conector/servidor.py).

- `TokenPersonal`: lo crea y lo revoca cada usuario en su perfil; se guarda solo su huella
  (SHA-256) y se enseña una vez. Cada conexión actúa como su usuario, con sus permisos.
- `LlamadaMCP`: el registro de cada llamada a una herramienta (lo consulta quien gestiona
  usuarios y roles).
"""

from django.conf import settings
from django.db import models
from django.utils import timezone
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado


class TokenPersonal(ModeloAuditado):
    ACTIVO, CADUCADO, REVOCADO = "activo", "caducado", "revocado"
    # Días de validez que se pueden elegir al crearlo (0 = sin caducidad)
    CADUCIDADES = [(30, "30 días"), (90, "90 días"), (365, "1 año"), (0, "Sin caducidad")]

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="tokens_mcp")  # fmt: skip
    nombre = models.CharField(max_length=100, help_text="Para reconocerlo, p. ej. «Portátil».")
    prefijo = models.CharField(max_length=16, help_text="El principio del token, para verlo.")
    huella = models.CharField(max_length=64, unique=True, editable=False)  # SHA-256 del token
    caduca_en = models.DateTimeField("caduca", null=True, blank=True)
    ultimo_uso = models.DateTimeField("último uso", null=True, blank=True)
    revocado_en = models.DateTimeField(null=True, blank=True)
    revocado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+")  # fmt: skip

    history = HistoricalRecords(excluded_fields=["ultimo_uso"])
    parte_permisos = "roles"  # su historial, como el de los usuarios: quien gestiona roles
    campos_internos = ("huella",)

    class Meta:
        verbose_name = "token personal"
        verbose_name_plural = "tokens personales"
        ordering = ["-creado_en", "-pk"]

    def __str__(self):
        return f"{self.nombre} ({self.prefijo}…)"

    @property
    def estado(self) -> str:
        if self.revocado_en:
            return self.REVOCADO
        if self.caduca_en and self.caduca_en <= timezone.now():
            return self.CADUCADO
        return self.ACTIVO

    @property
    def activo(self) -> bool:
        return self.estado == self.ACTIVO


class LlamadaMCP(models.Model):
    """Una llamada a una herramienta: quién, con qué token, qué pidió (resumido) y qué pasó."""

    BIEN, DENEGADA, ERROR = "bien", "denegada", "error"
    RESULTADOS = [(BIEN, "Bien"), (DENEGADA, "Denegada"), (ERROR, "Error")]

    creado_en = models.DateTimeField("fecha", auto_now_add=True, db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="+")  # fmt: skip
    token = models.ForeignKey(TokenPersonal, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="llamadas")  # fmt: skip
    herramienta = models.CharField(max_length=60)
    argumentos = models.CharField(max_length=500, blank=True)
    resultado = models.CharField(max_length=10, choices=RESULTADOS)
    mensaje = models.CharField(max_length=255, blank=True)
    duracion_ms = models.PositiveIntegerField("duración (ms)", default=0)

    class Meta:
        verbose_name = "llamada por MCP"
        verbose_name_plural = "llamadas por MCP"
        ordering = ["-creado_en", "-pk"]

    def __str__(self):
        return f"{self.herramienta} · {self.get_resultado_display()}"


class Propuesta(ModeloAuditado):
    """Lo que el asistente de IA del usuario propone por MCP; no cambia nada hasta que alguien con
    permiso la acepta en la app (conector/propuestas.py). `datos` es lo propuesto (se puede
    editar antes de aceptar); `resultado`, lo que se hizo al aceptarla (para deshacerla)."""

    PARTIDA, DESCOMPUESTO, NOTA = "partida", "descompuesto", "nota"
    TIPOS = [(PARTIDA, "Partida del banco para una línea"), (DESCOMPUESTO, "Descompuesto nuevo"),
             (NOTA, "Nota o aviso en una línea")]  # fmt: skip
    PENDIENTE, ACEPTADA, RECHAZADA, DESHECHA = "pendiente", "aceptada", "rechazada", "deshecha"
    ESTADOS = [(PENDIENTE, "Pendiente"), (ACEPTADA, "Aceptada"), (RECHAZADA, "Rechazada"),
               (DESHECHA, "Deshecha")]  # fmt: skip

    tipo = models.CharField(max_length=12, choices=TIPOS)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PENDIENTE, editable=False)
    presupuesto = models.ForeignKey(
        "presupuestos.Presupuesto",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="propuestas",
    )
    linea = models.ForeignKey(
        "presupuestos.Linea",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="propuestas",
        verbose_name="línea",
    )
    # Lo propuesto: se ve en la propuesta; en el historial, un resumen de lo que se edita
    datos = models.JSONField("lo propuesto", default=dict)
    explicacion = models.TextField(
        "explicación", blank=True, help_text="Por qué lo propone (lo escribe el asistente)."
    )
    token = models.ForeignKey(TokenPersonal, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="propuestas", editable=False)  # fmt: skip
    resuelta_en = models.DateTimeField(null=True, blank=True, editable=False)
    resuelta_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+",
                                     editable=False)  # fmt: skip
    motivo = models.CharField(max_length=255, blank=True,
                              help_text="Por qué se rechaza o se deshace.")  # fmt: skip
    resultado = models.JSONField(default=dict, blank=True, editable=False)

    history = HistoricalRecords()
    campos_internos = ("resultado", "datos")

    class Meta:
        verbose_name = "propuesta del asistente"
        verbose_name_plural = "propuestas del asistente"
        ordering = ["-creado_en", "-pk"]
        indexes = [models.Index(fields=["presupuesto", "estado"]),
                   models.Index(fields=["estado", "tipo"])]  # fmt: skip

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.get_estado_display()}"

    @property
    def parte_permisos(self):
        """Las del presupuesto, en presupuestos; las del banco (descompuesto suelto), en banco."""
        return "presupuestos" if self.presupuesto_id else "banco"

    @property
    def pendiente(self):
        return self.estado == self.PENDIENTE
