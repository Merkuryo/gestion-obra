"""Tareas de cada día, para programarlas una vez al día (de madrugada) en el cron del servidor:

- caduca los presupuestos enviados que han pasado su validez;
- manda a cada responsable un correo con los presupuestos que hoy toca llamar (seguimiento de
  hoy o vencido);
- avisa por correo de la documentación CAE que caduca dentro de los días de aviso de Empresa
  (30, 15 y 7 por defecto) o hoy, a quien la ve.
Con --sin-correo solo cuenta los avisos.

URL_APLICACION (variable de entorno, p. ej. «https://obra.ejemplo.es») pone en el correo el
enlace a cada presupuesto.
"""

from django.conf import settings
from django.core.management.base import BaseCommand

from cae import servicios as cae
from presupuestos import seguimiento
from presupuestos.estados import caducar_vencidos


class Command(BaseCommand):
    help = "Caduca los presupuestos vencidos y avisa por correo de los seguimientos de hoy."

    def add_arguments(self, parser):
        parser.add_argument("--sin-correo", action="store_true",
                            help="No manda los avisos; solo dice cuántos habría.")  # fmt: skip

    def handle(self, *args, sin_correo=False, **opciones):
        caducados = caducar_vencidos()
        self.stdout.write(f"Caducados: {caducados} presupuesto{'s' if caducados != 1 else ''}.")
        if sin_correo:
            avisos = seguimiento.avisos_por_responsable()
            self.stdout.write(f"Avisos de seguimiento sin mandar: {len(avisos)} "
                              f"responsable{'s' if len(avisos) != 1 else ''}.")  # fmt: skip
            avisos = cae.avisos_por_usuario()
            self.stdout.write(f"Avisos de documentación CAE sin mandar: {len(avisos)} "
                              f"usuario{'s' if len(avisos) != 1 else ''}.")  # fmt: skip
            return
        enviados = seguimiento.enviar_avisos(url_base=getattr(settings, "URL_APLICACION", ""))
        self.stdout.write(
            f"Avisos de seguimiento: {enviados} correo{'s' if enviados != 1 else ''}."
        )
        enviados = cae.enviar_avisos(url_base=getattr(settings, "URL_APLICACION", ""))
        self.stdout.write(f"Avisos de documentación CAE: {enviados} correo"
                          f"{'s' if enviados != 1 else ''}.")  # fmt: skip
