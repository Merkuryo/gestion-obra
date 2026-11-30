"""Da a las plantillas de rol sus permisos en terceros y contactos.

Gerencia y Administración editan; Oficina técnica y Jefe de obra ven y pueden crear contactos
(«crear» en esta parte es crear y corregir contactos; las altas y cambios de terceros piden
«editar»). El jefe de obra, solo en lo de sus obras cuando existan. Encargado, sin acceso.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

E = {"ver": True, "crear": True, "editar": True}
V_CREA = {"ver": True, "crear": True}
PARTE = "terceros"
PERMISOS = {
    "Gerencia": E,
    "Administración": E,
    "Oficina técnica": V_CREA,
    "Jefe de obra": V_CREA | {"ambito": "asignadas"},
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
        ("terceros", "0001_inicial"),
        ("core", "0005_seccion_elegida"),
    ]

    operations = [migrations.RunPython(adelante, atras)]
