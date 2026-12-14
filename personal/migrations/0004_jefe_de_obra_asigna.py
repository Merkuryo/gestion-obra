"""El Jefe de obra asigna personas a sus obras (plantilla de rol): ver, crear y editar las
asignaciones de sus obras. Asignar sin la documentación en regla (aprobar) sigue siendo solo de
Gerencia. Solo cambia la plantilla si aún tiene el permiso de serie (solo ver). Reversible."""

from django.db import migrations

ANTES = {"ver": True, "crear": False, "editar": False}
DESPUES = {"ver": True, "crear": True, "editar": True}


def _cambiar(apps, de, a):
    PermisoRol = apps.get_model("core", "PermisoRol")
    PermisoRol.objects.filter(rol__es_plantilla=True, rol__nombre="Jefe de obra",
                              parte="asignaciones", aprobar=False, **de).update(**a)  # fmt: skip


def adelante(apps, schema_editor):
    _cambiar(apps, ANTES, DESPUES)


def atras(apps, schema_editor):
    _cambiar(apps, DESPUES, ANTES)


class Migration(migrations.Migration):
    dependencies = [("personal", "0003_subcontratas_y_maquinas_en_obra")]

    operations = [migrations.RunPython(adelante, atras)]
