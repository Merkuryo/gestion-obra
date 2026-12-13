"""La tarjeta profesional del sector pasa a ser obligatoria y a bloquear la entrada a obra del
personal de obra (no se pide al de estructura). Solo cambia el tipo de serie si sigue como
estaba. Reversible."""

from django.db import migrations

NOMBRE = "Tarjeta profesional del sector"


def _cambiar(apps, antes, despues):
    Tipo = apps.get_model("cae", "TipoDocumentoCAE")
    Tipo.objects.filter(nombre=NOMBRE, aplica_a="trabajador", obligatorio=antes,
                        bloquea_entrada=antes).update(obligatorio=despues,
                                                      bloquea_entrada=despues)  # fmt: skip


def adelante(apps, schema_editor):
    _cambiar(apps, False, True)


def atras(apps, schema_editor):
    _cambiar(apps, True, False)


class Migration(migrations.Migration):
    dependencies = [("cae", "0004_trabajadores_de_subcontratas_e_importacion")]

    operations = [migrations.RunPython(adelante, atras)]
