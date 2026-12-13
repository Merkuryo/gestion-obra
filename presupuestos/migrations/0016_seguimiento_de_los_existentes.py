"""Los presupuestos que ya había: responsable = quien lo creó y, los enviados, próximo
seguimiento = fecha de envío de la última versión + los días de su tipo."""

import datetime

from django.db import migrations
from django.utils import timezone


def rellenar(apps, schema_editor):
    Presupuesto = apps.get_model("presupuestos", "Presupuesto")
    Version = apps.get_model("presupuestos", "Version")
    Empresa = apps.get_model("empresa", "Empresa")
    empresa = Empresa.objects.first()
    dias = {
        "firme": empresa.dias_seguimiento_firme if empresa else 7,
        "estudio": empresa.dias_seguimiento_estudio if empresa else 15,
    }
    for p in Presupuesto.objects.filter(responsable__isnull=True, creado_por__isnull=False):
        Presupuesto.objects.filter(pk=p.pk).update(responsable_id=p.creado_por_id)
    for p in Presupuesto.objects.filter(estado="enviado", fecha_proximo_seguimiento__isnull=True):
        ultima = (Version.objects.filter(presupuesto=p, fecha_envio__isnull=False)
                  .order_by("-numero").first())  # fmt: skip
        if ultima is None:
            continue
        enviado = timezone.localdate(ultima.fecha_envio)
        Presupuesto.objects.filter(pk=p.pk).update(
            fecha_proximo_seguimiento=enviado + datetime.timedelta(days=dias.get(p.tipo, 15))
        )


class Migration(migrations.Migration):
    dependencies = [
        ("presupuestos", "0015_seguimiento_comercial"),
        ("empresa", "0008_dias_de_seguimiento"),
    ]

    operations = [migrations.RunPython(rellenar, migrations.RunPython.noop)]
