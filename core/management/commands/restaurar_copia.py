"""Restaura una copia de seguridad (manage.py copia_seguridad) en la base de datos de la
aplicación: BORRA lo que haya. Descifra con COPIAS_CLAVE en una carpeta temporal.

    manage.py restaurar_copia <copia>.dump.cifrado [--ficheros <copia>-ficheros.tar.gz.cifrado]
        --confirmar <nombre de la base de datos>
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from core import copias


class Command(BaseCommand):
    help = "Restaura una copia de seguridad (borra lo que haya en la base de datos)."

    def add_arguments(self, parser):
        parser.add_argument("copia", help="El volcado (.dump o .dump.cifrado).")
        parser.add_argument(
            "--ficheros", default="", help="El paquete de ficheros (-ficheros.tar.gz[.cifrado])."
        )
        parser.add_argument("--confirmar", default="",
                            help="El nombre de la base de datos de destino, para confirmar que "
                            "se borra lo que tenga.")  # fmt: skip

    def handle(self, *args, copia="", ficheros="", confirmar="", **opciones):
        base = connection.settings_dict
        if confirmar != base["NAME"]:
            raise CommandError(f"Esto borra la base de datos «{base['NAME']}». Para seguir, "
                               f"añade --confirmar {base['NAME']}.")  # fmt: skip
        for fichero in filter(None, (copia, ficheros)):
            if not Path(fichero).is_file():
                raise CommandError(f"No existe {fichero}.")
        connection.close()
        try:
            copias.restaurar(Path(copia), base, paquete=Path(ficheros) if ficheros else None)
        except copias.ErrorCopia as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"Restaurada la copia {Path(copia).name} en «{base['NAME']}»"
                          + (" con los ficheros." if ficheros else "."))  # fmt: skip
