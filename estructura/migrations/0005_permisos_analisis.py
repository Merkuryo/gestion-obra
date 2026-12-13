"""Da a las plantillas de rol sus permisos en el análisis del coste hora y el simulador:
Gerencia edita (precio hora de referencia y escenarios guardados); Administración solo ve; el
resto, sin acceso. Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PARTE = "analisis"
PERMISOS = {
    "Gerencia": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
    "Administración": {"ver": True, "ver_importes": True},
}


def adelante(apps, schema_editor):
    Rol = apps.get_model("core", "Rol")
    PermisoRol = apps.get_model("core", "PermisoRol")
    for rol in Rol.objects.filter(es_plantilla=True, nombre__in=PERMISOS):
        if not PermisoRol.objects.filter(rol=rol, parte=PARTE).exists():
            PermisoRol.objects.create(rol=rol, parte=PARTE, **PERMISOS[rol.nombre])


def atras(apps, schema_editor):
    apps.get_model("core", "PermisoRol").objects.filter(parte=PARTE).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("estructura", "0004_analisis_y_simulador"),
        ("core", "0009_importar_bc3_cliente"),
    ]

    operations = [migrations.RunPython(adelante, atras)]
