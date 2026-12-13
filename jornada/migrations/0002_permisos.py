"""Permisos de las plantillas de rol para los partes de trabajo y el registro de jornada.

Partes de trabajo (horas por operario y obra; ver importes = su coste):
- Gerencia y Administración: todo. Oficina técnica: ve.
- Jefe de obra: rellena los de sus obras y ve su coste. Encargado: rellena los de sus obras,
  sin importes.
Registro de jornada (entradas y salidas):
- Gerencia y Administración: todo. Jefe de obra y Encargado: el de las personas de sus obras.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PERMISOS = {
    "partes": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True,
                     "ver_importes": True},
        "Administración": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
        "Oficina técnica": {"ver": True, "ver_importes": True},
        "Jefe de obra": {"ver": True, "crear": True, "editar": True, "ver_importes": True,
                         "ambito": "asignadas", "ambito_importes": "asignadas"},
        "Encargado": {"ver": True, "crear": True, "editar": True, "ambito": "asignadas"},
    },
    "jornada": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True},
        "Administración": {"ver": True, "crear": True, "editar": True},
        "Jefe de obra": {"ver": True, "crear": True, "editar": True, "ambito": "asignadas"},
        "Encargado": {"ver": True, "crear": True, "editar": True, "ambito": "asignadas"},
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
    dependencies = [("jornada", "0001_inicial"), ("core", "0012_historial_de_usuarios")]

    operations = [migrations.RunPython(adelante, atras)]
