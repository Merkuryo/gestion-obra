"""Permisos de las plantillas de rol para las valoradas propias: «crear» es medir (en
borrador), «editar» es revisar y «aprobar» es aprobar.

- Gerencia: todo, y aprueba.
- Administración: ve.
- Oficina técnica: mide y revisa.
- Jefe de obra: mide en borrador, solo en sus obras.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PARTE = "valoradas"
PERMISOS = {
    "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True,
                 "ver_importes": True},
    "Administración": {"ver": True, "ver_importes": True},
    "Oficina técnica": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
    "Jefe de obra": {"ver": True, "crear": True, "ver_importes": True, "ambito": "asignadas"},
}  # fmt: skip


def adelante(apps, schema_editor):
    Rol = apps.get_model("core", "Rol")
    PermisoRol = apps.get_model("core", "PermisoRol")
    for rol in Rol.objects.filter(es_plantilla=True, nombre__in=PERMISOS):
        if not PermisoRol.objects.filter(rol=rol, parte=PARTE).exists():
            PermisoRol.objects.create(rol=rol, parte=PARTE, **PERMISOS[rol.nombre])


def atras(apps, schema_editor):
    apps.get_model("core", "PermisoRol").objects.filter(parte=PARTE).delete()


class Migration(migrations.Migration):
    dependencies = [("obras", "0003_valoradas")]

    operations = [migrations.RunPython(adelante, atras)]
