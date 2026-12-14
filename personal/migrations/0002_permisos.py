"""Permisos de las plantillas de rol para la asignación de personal a obra (aprobar = asignar
sin la documentación CAE en regla):
- Gerencia: todo, y aprueba. Administración: asigna (sin aprobar).
- Oficina técnica: ve. Jefe de obra y Encargado: ven las de sus obras.
Las ausencias y las vacaciones van con la parte «personal» (la ficha de la persona).
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PERMISOS = {
    "asignaciones": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True},
        "Administración": {"ver": True, "crear": True, "editar": True},
        "Oficina técnica": {"ver": True},
        "Jefe de obra": {"ver": True, "ambito": "asignadas"},
        "Encargado": {"ver": True, "ambito": "asignadas"},
    },
}  # fmt: skip


def adelante(apps, schema_editor):
    Rol = apps.get_model("core", "Rol")
    PermisoRol = apps.get_model("core", "PermisoRol")
    for parte, por_rol in PERMISOS.items():
        for rol in Rol.objects.filter(es_plantilla=True, nombre__in=por_rol):
            if not PermisoRol.objects.filter(rol=rol, parte=parte).exists():
                PermisoRol.objects.create(rol=rol, parte=parte, **por_rol[rol.nombre])


def atras(apps, schema_editor):
    apps.get_model("core", "PermisoRol").objects.filter(parte__in=PERMISOS).delete()


class Migration(migrations.Migration):
    dependencies = [("personal", "0001_inicial"), ("core", "0012_historial_de_usuarios")]

    operations = [migrations.RunPython(adelante, atras)]
