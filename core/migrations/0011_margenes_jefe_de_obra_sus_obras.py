"""La plantilla Jefe de obra ve márgenes y beneficio solo de sus obras asignadas (y de los
presupuestos de esas obras). Los demás roles quedan como estaban (todas las obras)."""

from django.db import migrations


def solo_asignadas(apps, schema_editor):
    Rol = apps.get_model("core", "Rol")
    Rol.objects.filter(nombre="Jefe de obra", es_plantilla=True).update(ambito_margenes="asignadas")


def todas(apps, schema_editor):
    Rol = apps.get_model("core", "Rol")
    Rol.objects.filter(nombre="Jefe de obra", es_plantilla=True).update(ambito_margenes="todas")


class Migration(migrations.Migration):
    dependencies = [("core", "0010_permisos_por_usuario")]

    operations = [migrations.RunPython(solo_asignadas, todas)]
