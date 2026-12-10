"""Gerencia acepta los presupuestos (y deshace la aceptación): permiso «aprobar» en
presupuestos. Copiado aquí para que la migración no cambie si el código cambia. Reversible."""

from django.db import migrations

PARTE = "presupuestos"


def adelante(apps, schema_editor):
    PermisoRol = apps.get_model("core", "PermisoRol")
    PermisoRol.objects.filter(rol__es_plantilla=True, rol__nombre="Gerencia",
                              parte=PARTE).update(aprobar=True)  # fmt: skip


def atras(apps, schema_editor):
    PermisoRol = apps.get_model("core", "PermisoRol")
    PermisoRol.objects.filter(rol__es_plantilla=True, rol__nombre="Gerencia",
                              parte=PARTE).update(aprobar=False)  # fmt: skip


class Migration(migrations.Migration):
    dependencies = [("presupuestos", "0009_estados")]

    operations = [migrations.RunPython(adelante, atras)]
