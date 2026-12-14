"""Permisos de las plantillas de rol para los contratos y las valoradas de subcontrata.

Contratos («subcontratas»; aprobar = aprobar y anular):
- Gerencia: todo, y aprueba. Administración: ve. Oficina técnica: prepara (crear y editar).
- Jefe de obra: ve, solo en sus obras.
Valoradas de subcontrata (crear = medir, editar = revisar, aprobar = aprobar):
- Gerencia: todo. Administración: ve. Oficina técnica: mide y revisa.
- Jefe de obra: mide en borrador, solo en sus obras.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PERMISOS = {
    "subcontratas": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True,
                     "ver_importes": True},
        "Administración": {"ver": True, "ver_importes": True},
        "Oficina técnica": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
        "Jefe de obra": {"ver": True, "ver_importes": True, "ambito": "asignadas",
                         "ambito_importes": "asignadas"},
    },
    "valoradas_subcontrata": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True,
                     "ver_importes": True},
        "Administración": {"ver": True, "ver_importes": True},
        "Oficina técnica": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
        "Jefe de obra": {"ver": True, "crear": True, "ver_importes": True,
                         "ambito": "asignadas",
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
    dependencies = [("subcontratacion", "0001_inicial"), ("core", "0012_historial_de_usuarios")]

    operations = [migrations.RunPython(adelante, atras)]
