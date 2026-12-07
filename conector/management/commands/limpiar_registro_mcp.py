from django.core.management.base import BaseCommand

from conector import registro


class Command(BaseCommand):
    help = f"Borra las llamadas por MCP de hace más de {registro.DIAS_REGISTRO} días."

    def add_arguments(self, parser):
        parser.add_argument("--dias", type=int, default=registro.DIAS_REGISTRO)

    def handle(self, *args, **opciones):
        borradas = registro.limpiar(opciones["dias"])
        self.stdout.write(f"Llamadas borradas: {borradas}.")
