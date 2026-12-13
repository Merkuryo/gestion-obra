"""Permisos de las plantillas de rol para la documentación CAE:
- Gerencia: todo (tipos, máquinas, plantillas y documentos).
- Administración: ve, añade y cambia documentos y la configuración.
- Oficina técnica: ve.
- Jefe de obra y Encargado: ven la de las personas de sus obras.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PERMISOS = {
    "cae": {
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
    dependencies = [("cae", "0001_inicial"), ("core", "0012_historial_de_usuarios")]

    operations = [migrations.RunPython(adelante, atras)]
