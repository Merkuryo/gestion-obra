"""Permisos de las plantillas de rol para la certificación final y los precios contradictorios
(«certificacion»; aprobar = aprobar contradictorios y certificaciones, y anular estas):
- Gerencia: todo, y aprueba.
- Administración y Oficina técnica: proponen contradictorios, registran su aceptación por el
  cliente y preparan la certificación (crear y editar).
- Jefe de obra: ve, solo en sus obras.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PERMISOS = {
    "certificacion": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True,
                     "ver_importes": True},
        "Administración": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
        "Oficina técnica": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
        "Jefe de obra": {"ver": True, "ver_importes": True, "ambito": "asignadas",
                         "ambito_importes": "asignadas"},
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
    dependencies = [("certificacion", "0001_inicial"), ("core", "0012_historial_de_usuarios")]

    operations = [migrations.RunPython(adelante, atras)]
