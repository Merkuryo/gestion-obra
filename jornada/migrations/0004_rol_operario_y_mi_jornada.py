"""Plantilla de rol «Operario» y parte «mi_jornada» (fichar desde el móvil, sus partes y su
calendario: solo lo de la persona enlazada con su usuario).
- Operario: solo «mi_jornada» (ver y fichar). Nada más.
- El resto de plantillas, también «mi_jornada» (si su usuario está enlazado con una persona de
  la plantilla, ficha como cualquiera).
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

OPERARIO = "Operario"
DESCRIPCION = "Ficha su entrada y salida desde el móvil y ve sus partes y su calendario."
MI_JORNADA = {"ver": True, "crear": True}
PLANTILLAS = ["Gerencia", "Administración", "Oficina técnica", "Jefe de obra", "Encargado",
              OPERARIO]  # fmt: skip


def adelante(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Rol = apps.get_model("core", "Rol")
    PermisoRol = apps.get_model("core", "PermisoRol")
    grupo, _ = Group.objects.get_or_create(name=OPERARIO)
    if not Rol.objects.filter(grupo=grupo).exists():
        Rol.objects.create(grupo=grupo, nombre=OPERARIO, descripcion=DESCRIPCION,
                           es_plantilla=True)  # fmt: skip
    for rol in Rol.objects.filter(es_plantilla=True, nombre__in=PLANTILLAS):
        if not PermisoRol.objects.filter(rol=rol, parte="mi_jornada").exists():
            PermisoRol.objects.create(rol=rol, parte="mi_jornada", **MI_JORNADA)


def atras(apps, schema_editor):
    apps.get_model("core", "PermisoRol").objects.filter(parte="mi_jornada").delete()
    Rol = apps.get_model("core", "Rol")
    Rol.objects.filter(nombre=OPERARIO, es_plantilla=True, grupo__user__isnull=True).delete()
    apps.get_model("auth", "Group").objects.filter(name=OPERARIO, user__isnull=True,
                                                   rol__isnull=True).delete()  # fmt: skip


class Migration(migrations.Migration):
    dependencies = [("jornada", "0003_fichaje_del_trabajador"),
                    ("core", "0012_historial_de_usuarios")]  # fmt: skip

    operations = [migrations.RunPython(adelante, atras)]
