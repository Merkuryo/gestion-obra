"""Cláusulas de la oferta.

- **Biblioteca** de la empresa (`Clausula`) por categorías (`CategoriaClausula`): texto plano
  con **negrita** (`**…**`) como único formato y variables `{nombre}` que se rellenan solas
  (clausulas/servicios.VARIABLES). Cada cláusula es general o de una sección, para todos los
  presupuestos o solo para un tipo, y puede ir por defecto. No se borran: se desactivan.
- Las **coletillas** (la categoría de clave `coletillas`) son texto libre sin variables.
- En el presupuesto, cada versión lleva su **copia** (`ClausulaPresupuesto`): se edita sin
  tocar la biblioteca. Al enviar se guarda el texto final con las variables resueltas.
"""

from django.db import models
from simple_history.models import HistoricalRecords

from core.models import ModeloAuditado

PARTE_CLAUSULAS = "clausulas"
CLAVE_COLETILLAS = "coletillas"
CLAVE_CLIENTE = "cliente"  # «Por cuenta del cliente»: recibe las exclusiones de la oferta


class CategoriaClausula(ModeloAuditado):
    nombre = models.CharField(max_length=120)
    clave = models.CharField(
        max_length=20, blank=True, editable=False,
        help_text="Las categorías de partida tienen clave (la app sabe cuál es la de las "
                  "coletillas y la de «Por cuenta del cliente»); las nuevas, no.",
    )  # fmt: skip
    orden = models.PositiveSmallIntegerField(default=0)
    activa = models.BooleanField(default=True)

    history = HistoricalRecords()
    parte_permisos = PARTE_CLAUSULAS

    class Meta:
        verbose_name = "categoría de cláusulas"
        verbose_name_plural = "categorías de cláusulas"
        ordering = ["orden", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["clave"],
                condition=~models.Q(clave=""),
                name="categoria_clausula_clave_unica",
            ),  # fmt: skip
        ]

    def __str__(self):
        return self.nombre

    @property
    def es_coletilla(self) -> bool:
        return self.clave == CLAVE_COLETILLAS


class Clausula(ModeloAuditado):
    TODOS = ""
    TIPOS = [(TODOS, "Todos los presupuestos"), ("estudio", "Solo estudios"),
             ("firme", "Solo obras en firme")]  # fmt: skip

    categoria = models.ForeignKey(CategoriaClausula, verbose_name="categoría",
                                  on_delete=models.PROTECT, related_name="clausulas")  # fmt: skip
    texto = models.TextField(
        help_text="Texto plano. **Así** sale en negrita. Variables entre llaves, por ejemplo "
                  "{forma_pago}: se rellenan solas al enviar.",
    )  # fmt: skip
    seccion = models.ForeignKey("empresa.Seccion", verbose_name="sección", null=True, blank=True,
                                on_delete=models.PROTECT, related_name="+",
                                help_text="Vacía = general, para todas las secciones.")  # fmt: skip
    tipo_presupuesto = models.CharField("tipo de presupuesto", max_length=10, choices=TIPOS,
                                        default=TODOS, blank=True)  # fmt: skip
    por_defecto = models.BooleanField(
        "incluida por defecto", default=False,
        help_text="Se propone en los presupuestos nuevos de su sección y su tipo.",
    )  # fmt: skip
    orden = models.PositiveIntegerField(default=0, editable=False)
    activa = models.BooleanField(default=True, help_text="Las desactivadas no se proponen ni "
                                 "se pueden añadir; los presupuestos que ya la llevan, la "
                                 "conservan.")  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = PARTE_CLAUSULAS
    baja_si = {"activa": False}
    campos_internos = ("orden",)

    class Meta:
        verbose_name = "cláusula"
        verbose_name_plural = "cláusulas"
        ordering = ["categoria__orden", "categoria_id", "orden", "pk"]

    def __str__(self):
        texto = " ".join(self.texto.replace("**", "").split())
        return texto if len(texto) <= 80 else texto[:79] + "…"


class ClausulaPresupuesto(ModeloAuditado):
    """La copia de una cláusula en una versión del presupuesto (o una propia, sin biblioteca)."""

    version = models.ForeignKey("presupuestos.Version", on_delete=models.CASCADE,
                                related_name="clausulas")  # fmt: skip
    clausula = models.ForeignKey(Clausula, verbose_name="de la biblioteca", null=True,
                                 blank=True, on_delete=models.SET_NULL, related_name="+",
                                 editable=False)  # fmt: skip
    categoria = models.ForeignKey(CategoriaClausula, verbose_name="categoría",
                                  on_delete=models.PROTECT, related_name="+")  # fmt: skip
    texto = models.TextField(help_text="**Así** sale en negrita; variables entre llaves.")
    texto_resuelto = models.TextField("texto enviado", blank=True, editable=False)
    orden = models.PositiveIntegerField(default=0, editable=False)

    history = HistoricalRecords()
    parte_permisos = "presupuestos"
    campos_internos = ("orden", "texto_resuelto")

    class Meta:
        verbose_name = "cláusula del presupuesto"
        verbose_name_plural = "cláusulas del presupuesto"
        ordering = ["categoria__orden", "categoria_id", "orden", "pk"]

    def __str__(self):
        texto = " ".join(self.texto.replace("**", "").split())
        return texto if len(texto) <= 80 else texto[:79] + "…"
