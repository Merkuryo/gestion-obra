"""Permisos de las plantillas de rol para los informes y el cuadro de mando («informes»).
Solo dan la entrada: cada número sale si el usuario lo ve en su propia parte (obras,
presupuestos, compras…), con su ámbito.
- Gerencia, Administración y Oficina técnica: ven.
- Jefe de obra: ve, con lo de sus obras.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PERMISOS = {
    "informes": {
        "Gerencia": {"ver": True, "ver_importes": True},
        "Administración": {"ver": True, "ver_importes": True},
        "Oficina técnica": {"ver": True, "ver_importes": True},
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
    dependencies = [("core", "0012_historial_de_usuarios")]

    operations = [migrations.RunPython(adelante, atras)]
