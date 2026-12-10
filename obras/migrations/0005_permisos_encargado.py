"""El Encargado ve sus obras asignadas y sus valoradas, en solo lectura: sin medir, revisar ni
aprobar, sin importes (y sin márgenes, que son un permiso del rol que no tiene).
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

ROL = "Encargado"
PERMISOS = {
    "obras": {"ver": True, "ambito": "asignadas"},
    "valoradas": {"ver": True, "ambito": "asignadas"},
}


def adelante(apps, schema_editor):
    Rol = apps.get_model("core", "Rol")
    PermisoRol = apps.get_model("core", "PermisoRol")
    for rol in Rol.objects.filter(es_plantilla=True, nombre=ROL):
        for parte, permisos in PERMISOS.items():
            if not PermisoRol.objects.filter(rol=rol, parte=parte).exists():
                PermisoRol.objects.create(rol=rol, parte=parte, **permisos)


def atras(apps, schema_editor):
    apps.get_model("core", "PermisoRol").objects.filter(
        rol__es_plantilla=True, rol__nombre=ROL, parte__in=PERMISOS
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("obras", "0004_permisos_valoradas")]

    operations = [migrations.RunPython(adelante, atras)]
