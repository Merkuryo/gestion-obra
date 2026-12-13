from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from simple_history.models import HistoricalRecords


class Usuario(AbstractUser):
    """Usuario de la app. Los roles son grupos de Django (ver core/roles.py)."""

    telefono = models.CharField("teléfono", max_length=20, blank=True)
    cargo = models.CharField(
        max_length=100, blank=True, help_text="Aparece en la firma de las ofertas."
    )
    # Selector de sección de la barra superior (core/secciones.py). Vacío = todas las secciones.
    seccion_elegida = models.ForeignKey(
        "empresa.Seccion",
        verbose_name="sección de trabajo",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Filtra las listas y es la sección por defecto al crear documentos.",
    )

    # Altas, bajas y cambios de datos (sin la contraseña ni el último acceso)
    history = HistoricalRecords(excluded_fields=["password", "last_login"])
    parte_permisos = "roles"  # su historial lo ve quien gestiona usuarios y roles
    campos_internos = ("seccion_elegida", "password", "last_login")
    baja_si = {"is_active": False}

    class Meta:
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"

    def _comprobar_que_queda_quien_gestione(self):
        """Salvaguarda también fuera de la app (panel de Django, superusuarios): no se puede
        desactivar ni quitar el superusuario al último usuario activo que gestiona usuarios y
        roles (superusuarios incluidos)."""
        from django.core.exceptions import ValidationError

        from .permisos import PARTE_ROLES, usuarios_que_pueden

        if self.pk is None:
            return
        antes = type(self).objects.filter(pk=self.pk).values("is_active", "is_superuser").first()
        if not antes:
            return
        pierde = (antes["is_active"] and not self.is_active) or (
            antes["is_superuser"] and not self.is_superuser)  # fmt: skip
        if not pierde:
            return
        gestores = usuarios_que_pueden(PARTE_ROLES, "editar")
        if not gestores.filter(pk=self.pk).exists():
            return  # no gestionaba: no cambia nada
        sigue = self.is_active and usuarios_que_pueden(
            PARTE_ROLES, "editar", superusuarios=False).filter(pk=self.pk).exists()  # fmt: skip
        if not sigue and not gestores.exclude(pk=self.pk).exists():
            raise ValidationError(
                "No se puede: es el último usuario activo que gestiona usuarios y roles. Da "
                "antes ese permiso a otra persona."
            )

    def clean(self):
        super().clean()
        self._comprobar_que_queda_quien_gestione()

    def save(self, *args, **kwargs):
        self._comprobar_que_queda_quien_gestione()
        # Entrar (último acceso) o cambiar la contraseña no deja entrada en el historial
        solo_acceso = set(kwargs.get("update_fields") or ()) <= {"last_login", "password"}
        if kwargs.get("update_fields") and solo_acceso:
            self.skip_history_when_saving = True
            try:
                super().save(*args, **kwargs)
            finally:
                del self.skip_history_when_saving
            return
        super().save(*args, **kwargs)


class ModeloAuditado(models.Model):
    """Campos comunes a todos los modelos: quién creó y modificó cada registro, y cuándo."""

    creado_en = models.DateTimeField(auto_now_add=True)
    modificado_en = models.DateTimeField(auto_now=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        editable=False,
    )
    modificado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        editable=False,
    )

    class Meta:
        abstract = True


TODAS = "todas"
ASIGNADAS = "asignadas"
AMBITOS = [(TODAS, "Todas las obras"), (ASIGNADAS, "Solo las asignadas")]


class Rol(ModeloAuditado):
    """Rol editable de la empresa. Va unido a un grupo de Django: los usuarios del grupo
    tienen el rol. Qué puede hacer en cada parte de la app está en PermisoRol.

    Los roles de serie (Gerencia, Administración, Oficina técnica, Jefe de obra y Encargado)
    son plantillas: se pueden editar y duplicar, pero no renombrar.
    """

    grupo = models.OneToOneField("auth.Group", on_delete=models.PROTECT, related_name="rol")
    nombre = models.CharField(max_length=150, unique=True)
    descripcion = models.CharField("descripción", max_length=255, blank=True)
    es_plantilla = models.BooleanField("plantilla de serie", default=False, editable=False)
    activo = models.BooleanField(default=True, help_text="Un rol inactivo no da ningún permiso.")
    ver_nominas = models.BooleanField(
        "ver nóminas individuales",
        default=False,
        help_text="Coste mensual de cada persona. El coste hora se ve sin este permiso.",
    )
    ver_margenes = models.BooleanField(
        "ver márgenes",
        default=False,
        help_text="Márgenes y beneficio de lo que el usuario puede ver.",
    )
    ambito_margenes = models.CharField(
        "ámbito de los márgenes",
        max_length=10,
        choices=AMBITOS,
        default=TODAS,
        help_text="«Solo las asignadas»: márgenes solo de las obras asignadas al usuario y de "
        "los presupuestos de esas obras.",
    )

    history = HistoricalRecords()
    parte_permisos = "roles"  # quién ve su historial (core/historial.py)
    campos_internos = ("grupo",)  # el grupo de Django repite el nombre: no sale en el historial
    baja_si = {"activo": False}

    class Meta:
        verbose_name = "rol"
        verbose_name_plural = "roles"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre

    def historial_relacionado(self):
        """Los cambios de permisos salen en el historial del rol, con la parte como título.
        Los usuarios que entran y salen quedan en el motivo de cada cambio del rol."""
        from .historial import Relacionado
        from .permisos import PARTES

        return [
            Relacionado(
                PermisoRol.history.filter(rol_id=self.pk),
                titulo=lambda r: f"Permisos · {PARTES.get(r.parte, r.parte)}",
                excluir=("rol", "parte"),
            )
        ]


class PermisoRol(ModeloAuditado):
    """Lo que un rol puede hacer en una parte de la app (las partes están en core/permisos.py)."""

    TODAS, ASIGNADAS, AMBITOS = TODAS, ASIGNADAS, AMBITOS

    rol = models.ForeignKey(Rol, on_delete=models.CASCADE, related_name="permisos")
    parte = models.CharField(max_length=50)
    ver = models.BooleanField(default=False)
    crear = models.BooleanField(default=False)
    editar = models.BooleanField(default=False)
    aprobar = models.BooleanField(default=False)
    ver_importes = models.BooleanField(default=False)
    ambito = models.CharField("ámbito", max_length=10, choices=AMBITOS, default=TODAS)
    ambito_importes = models.CharField(
        "ámbito de los importes", max_length=10, choices=AMBITOS, default=TODAS
    )

    history = HistoricalRecords()

    class Meta:
        verbose_name = "permiso de rol"
        verbose_name_plural = "permisos de rol"
        constraints = [
            models.UniqueConstraint(fields=["rol", "parte"], name="permiso_unico_por_parte"),
        ]

    def __str__(self):
        return f"{self.rol} · {self.parte}"

    def save(self, *args, **kwargs):
        # Cualquier otra acción exige poder ver la parte
        if self.crear or self.editar or self.aprobar or self.ver_importes:
            self.ver = True
        super().save(*args, **kwargs)


class PermisoUsuario(ModeloAuditado):
    """Permisos de un usuario concreto en una parte: sustituyen a los de sus roles en esa parte
    (también para quitarlos: una fila sin acciones es «sin acceso»)."""

    TODAS, ASIGNADAS, AMBITOS = TODAS, ASIGNADAS, AMBITOS

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="permisos_propios"
    )
    parte = models.CharField(max_length=50)
    ver = models.BooleanField(default=False)
    crear = models.BooleanField(default=False)
    editar = models.BooleanField(default=False)
    aprobar = models.BooleanField(default=False)
    ver_importes = models.BooleanField(default=False)
    ambito = models.CharField("ámbito", max_length=10, choices=AMBITOS, default=TODAS)
    ambito_importes = models.CharField(
        "ámbito de los importes", max_length=10, choices=AMBITOS, default=TODAS
    )

    history = HistoricalRecords()
    parte_permisos = "roles"

    class Meta:
        verbose_name = "permiso de usuario"
        verbose_name_plural = "permisos de usuario"
        constraints = [
            models.UniqueConstraint(fields=["usuario", "parte"], name="permiso_usuario_unico"),
        ]

    def __str__(self):
        return f"{self.usuario} · {self.parte}"

    def save(self, *args, **kwargs):
        if self.crear or self.editar or self.aprobar or self.ver_importes:
            self.ver = True
        super().save(*args, **kwargs)


class PermisosPropiosUsuario(ModeloAuditado):
    """Márgenes y nóminas de un usuario concreto. Vacío = lo que digan sus roles."""

    SEGUN_ROLES, SI, NO = "", "si", "no"
    OPCIONES = [(SEGUN_ROLES, "Según sus roles"), (SI, "Sí"), (NO, "No")]

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="permisos_usuario"
    )
    ver_margenes = models.CharField(
        "ver márgenes", max_length=2, choices=OPCIONES, blank=True, default=SEGUN_ROLES
    )
    ambito_margenes = models.CharField(
        "ámbito de los márgenes", max_length=10, choices=AMBITOS, default=TODAS
    )
    ver_nominas = models.CharField(
        "ver nóminas individuales", max_length=2, choices=OPCIONES, blank=True,
        default=SEGUN_ROLES,
    )  # fmt: skip

    history = HistoricalRecords()
    parte_permisos = "roles"

    class Meta:
        verbose_name = "permisos propios de usuario"
        verbose_name_plural = "permisos propios de usuarios"

    def __str__(self):
        return f"Permisos de {self.usuario}"

    def historial_relacionado(self):
        """Los cambios de las partes personalizadas salen en el historial del usuario."""
        from .historial import Relacionado
        from .permisos import PARTES

        return [
            Relacionado(
                PermisoUsuario.history.filter(usuario_id=self.usuario_id),
                titulo=lambda r: f"Permisos · {PARTES.get(r.parte, r.parte)}",
                excluir=("usuario", "parte"),
            )
        ]


class Importacion(ModeloAuditado):
    """Registro de una importación (quién, cuándo, qué fichero) con lo que creó o cambió
    (`ElementoImportado`), para poder deshacerla durante unos días (core/importaciones.py).
    `creado_por` es quien la hizo."""

    CONTACTOS, PDF_CLIENTE, EXCEL_CLIENTE, BC3_CLIENTE = (
        "contactos", "pdf_cliente", "excel_cliente", "bc3_cliente")  # fmt: skip
    # la plantilla de cálculo y el BC3 aún no se registran
    TIPOS = [(CONTACTOS, "Contactos"), (PDF_CLIENTE, "PDF del cliente"),
             (EXCEL_CLIENTE, "Excel del cliente"), (BC3_CLIENTE, "BC3 del cliente")]  # fmt: skip

    tipo = models.CharField(max_length=20, choices=TIPOS)
    fichero = models.CharField(max_length=255)
    resumen = models.CharField(max_length=255, blank=True)
    deshecha_en = models.DateTimeField(null=True, blank=True)
    deshecha_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+")  # fmt: skip
    resumen_deshecha = models.CharField(max_length=255, blank=True)

    class Meta:
        verbose_name = "importación"
        verbose_name_plural = "importaciones"
        ordering = ["-creado_en", "-pk"]

    def __str__(self):
        return f"{self.get_tipo_display()} de {self.fichero}"


class ElementoImportado(ModeloAuditado):
    """Algo que creó o cambió una importación. `historial` es el último registro de su
    historial justo después de importar: si después hay otro, se ha tocado. `antes`, en lo
    cambiado, los valores que tenía."""

    CREADO, UNIDO = "creado", "unido"
    ACCIONES = [(CREADO, "Creado"), (UNIDO, "Unido")]

    importacion = models.ForeignKey(Importacion, on_delete=models.CASCADE,
                                    related_name="elementos")  # fmt: skip
    accion = models.CharField(max_length=10, choices=ACCIONES)
    tipo_objeto = models.ForeignKey("contenttypes.ContentType", on_delete=models.PROTECT,
                                    related_name="+")  # fmt: skip
    objeto_id = models.PositiveBigIntegerField()
    texto = models.CharField(max_length=255)  # cómo se llamaba (aunque ya no exista)
    antes = models.JSONField(default=dict, blank=True)
    historial = models.PositiveBigIntegerField(null=True, blank=True)
    deshecho = models.BooleanField(default=False)

    class Meta:
        verbose_name = "elemento importado"
        verbose_name_plural = "elementos importados"
        ordering = ["pk"]

    def __str__(self):
        return f"{self.get_accion_display()}: {self.texto}"
