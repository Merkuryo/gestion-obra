"""Copia de seguridad de la base de datos (pg_dump comprimido) y de los ficheros subidos, con la
fecha en el nombre, cifrada con COPIAS_CLAVE, y limpieza de las antiguas (7 diarias, 4
semanales, 12 mensuales). Para el cron del servidor, una vez al día. Restaurar:
manage.py restaurar_copia (core/copias.py)."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core import copias


class Command(BaseCommand):
    help = "Copia de seguridad de la base de datos y de los ficheros subidos."

    def add_arguments(self, parser):
        parser.add_argument("--destino", default=getattr(settings, "COPIAS_DIR", ""),
                            help="Carpeta de las copias (por defecto, COPIAS_DIR).")  # fmt: skip
        parser.add_argument("--sin-ficheros", action="store_true",
                            help="Solo la base de datos.")  # fmt: skip
        parser.add_argument("--sin-limpiar", action="store_true",
                            help="No borra las copias antiguas.")  # fmt: skip
        parser.add_argument(
            "--sin-cifrar",
            action="store_true",
            help="Sin COPIAS_CLAVE, copia sin cifrar (solo si se pide).",
        )

    def handle(self, *args, destino="", sin_ficheros=False, sin_limpiar=False, sin_cifrar=False,
               **opciones):  # fmt: skip
        if not destino:
            raise CommandError("Indica la carpeta con --destino o la variable COPIAS_DIR.")
        try:
            creados = copias.hacer_copia(Path(destino), ficheros=not sin_ficheros,
                                         sin_cifrar=sin_cifrar)  # fmt: skip
        except copias.ErrorCopia as error:
            raise CommandError(str(error)) from error
        for fichero in creados:
            self.stdout.write(
                f"Copia: {fichero} ({fichero.stat().st_size:,} bytes)".replace(",", ".")
            )
        if not sin_limpiar:
            borrados = copias.limpiar(Path(destino))
            self.stdout.write(f"Copias antiguas borradas: {len(borrados)}.")
