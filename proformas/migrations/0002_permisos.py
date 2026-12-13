"""Permisos de las plantillas de rol para las proformas.

Emitidas a subcontratas («proformas_emitidas»; aprobar = emitir y anular):
- Gerencia: todo, y emite. Administración: prepara, marca facturada y pagada. Oficina
  técnica: ve. Jefe de obra: nada.
Recibidas de clientes, cruce y cobros («proformas_recibidas»):
- Gerencia: ve. Administración: todo. Oficina técnica: ve. Jefe de obra: nada.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PERMISOS = {
    "proformas_emitidas": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True,
                     "ver_importes": True},
        "Administración": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
        "Oficina técnica": {"ver": True, "ver_importes": True},
    },
    "proformas_recibidas": {
        "Gerencia": {"ver": True, "ver_importes": True},
        "Administración": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
        "Oficina técnica": {"ver": True, "ver_importes": True},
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
    dependencies = [("proformas", "0001_inicial"), ("core", "0012_historial_de_usuarios")]

    operations = [migrations.RunPython(adelante, atras)]
