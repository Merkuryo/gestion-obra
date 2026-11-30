"""Da a las plantillas de rol sus permisos en presupuestos.

Gerencia y Oficina técnica crean y editan; Administración ve; el jefe de obra ve los de sus
obras (ámbito «solo asignadas»: hasta que existan las obras y sus asignaciones, ve todos).
Todos ven los importes (el precio del proyectista, de momento).
Encargado, sin acceso. Copiado aquí para que la migración no cambie si el código cambia.
Reversible.
"""

from django.db import migrations

E = {"ver": True, "crear": True, "editar": True, "ver_importes": True}
V = {"ver": True, "ver_importes": True}
PARTE = "presupuestos"
PERMISOS = {
    "Gerencia": E,
    "Oficina técnica": E,
    "Administración": V,
    "Jefe de obra": V | {"ambito": "asignadas"},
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
        ("presupuestos", "0001_inicial"),
        ("core", "0006_importaciones"),
    ]

    operations = [migrations.RunPython(adelante, atras)]
