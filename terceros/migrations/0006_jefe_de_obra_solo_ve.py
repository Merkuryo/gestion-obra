"""El Jefe de obra solo ve, en solo lectura, los terceros y contactos de sus obras: el cliente
y las personas de contacto de las obras que tiene asignadas. Ya no crea ni corrige contactos
ni clientes potenciales. Copiado aquí para que la migración no cambie si el código cambia.
Reversible.
"""

from django.db import migrations

ROL = "Jefe de obra"
PARTE = "terceros"


def _permiso(apps):
    return apps.get_model("core", "PermisoRol").objects.filter(
        rol__es_plantilla=True, rol__nombre=ROL, parte=PARTE
    )


def adelante(apps, schema_editor):
    _permiso(apps).update(ver=True, crear=False, editar=False, ambito="asignadas")


def atras(apps, schema_editor):
    _permiso(apps).update(crear=True)


class Migration(migrations.Migration):
    dependencies = [("terceros", "0005_condiciones"), ("core", "0009_importar_bc3_cliente")]

    operations = [migrations.RunPython(adelante, atras)]
