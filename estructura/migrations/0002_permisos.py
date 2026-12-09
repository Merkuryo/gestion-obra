"""Da a las plantillas de rol sus permisos en la estructura de costes, el personal y el cierre.

- Estructura de costes y gastos, y personal: Gerencia y Administración editan.
- Cierre mensual y coste hora: Gerencia cierra y reabre (aprobar); Administración lo prepara;
  Oficina técnica y Jefe de obra ven el coste hora.
- Encargado, sin acceso.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

E = {"ver": True, "crear": True, "editar": True, "ver_importes": True}
V = {"ver": True, "ver_importes": True}
PERMISOS = {
    "estructura": {"Gerencia": E, "Administración": E},
    "personal": {"Gerencia": E, "Administración": E},
    "cierre": {"Gerencia": E | {"aprobar": True}, "Administración": E, "Oficina técnica": V,
               "Jefe de obra": V},
}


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
    dependencies = [
        ("estructura", "0001_inicial"),
        ("core", "0009_importar_bc3_cliente"),
    ]

    operations = [migrations.RunPython(adelante, atras)]
