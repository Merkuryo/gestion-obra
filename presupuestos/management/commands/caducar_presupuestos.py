"""Pasa a «caducado» los presupuestos enviados cuya validez ha pasado (para una tarea diaria;
la ficha de cada presupuesto también lo hace al abrirse)."""

from django.core.management.base import BaseCommand

from presupuestos.estados import caducar_vencidos


class Command(BaseCommand):
    help = "Caduca los presupuestos enviados que han pasado su validez."

    def handle(self, *args, **opciones):
        n = caducar_vencidos()
        self.stdout.write(
            f"{n} presupuesto{'s' if n != 1 else ''} caducado{'s' if n != 1 else ''}."
        )
