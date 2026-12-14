"""El contrato de trabajo de serie no se pide a los trabajadores de las subcontratas (es cosa
de su empresa). Solo el tipo de serie, por su nombre; reversible."""

from django.db import migrations

CONTRATO = "Contrato de trabajo"


def adelante(apps, schema_editor):
    apps.get_model("cae", "TipoDocumentoCAE").objects.filter(
        nombre=CONTRATO, aplica_a="trabajador").update(para_subcontratas=False)  # fmt: skip


def atras(apps, schema_editor):
    apps.get_model("cae", "TipoDocumentoCAE").objects.filter(
        nombre=CONTRATO, aplica_a="trabajador").update(para_subcontratas=True)  # fmt: skip


class Migration(migrations.Migration):
    dependencies = [("cae", "0008_tipos_para_subcontratas")]
    operations = [migrations.RunPython(adelante, atras)]
