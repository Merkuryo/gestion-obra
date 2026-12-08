"""Carga los datos de demostración en una base de datos vacía (demo/cargar.py).

La contraseña de los usuarios de demostración llega en la variable de entorno DEMO_CONTRASENA
o con --contrasena; nunca está en el código. Con datos en la base, avisa y sale sin tocar nada.
Con --forzar, vacía la base y la carga de nuevo, pero solo si es una base de demostración
(«demo» en su nombre): nunca borra otra.
"""

import os
import shutil
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from core.textos import enumerar
from demo import cargar


def es_base_de_demo() -> bool:
    return "demo" in str(connection.settings_dict["NAME"]).lower()


def vaciar():
    """Borra todas las tablas de la base de demostración, la migra de nuevo y vacía su carpeta
    de ficheros (si es la de la demo)."""
    with connection.cursor() as cursor:
        cursor.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    call_command("migrate", verbosity=0, interactive=False)
    media = Path(settings.MEDIA_ROOT)
    if "demo" in media.name.lower() and media.is_dir():
        shutil.rmtree(media)


class Command(BaseCommand):
    help = (
        "Carga en una base de datos vacía una empresa ficticia completa: usuarios por rol, "
        "terceros, banco de precios y tres presupuestos importados de PDF, Excel y BC3."
    )

    def add_arguments(self, parser):
        parser.add_argument("--contrasena", help="Contraseña de los usuarios de demostración "
                            "(si no, la variable de entorno DEMO_CONTRASENA).")  # fmt: skip
        parser.add_argument("--forzar", action="store_true",
                            help="Vacía la base de datos antes de cargar (solo en una base con "
                                 "«demo» en el nombre).")  # fmt: skip

    def handle(self, *args, contrasena=None, forzar=False, **opciones):
        contrasena = contrasena or os.environ.get("DEMO_CONTRASENA", "")
        if not contrasena:
            raise CommandError(
                "Falta la contraseña de los usuarios de demostración: ponla en "
                "la variable de entorno DEMO_CONTRASENA o usa --contrasena."
            )
        nombre = connection.settings_dict["NAME"]
        lo_que_hay = cargar.ocupada()
        if lo_que_hay and not forzar:
            raise CommandError(f"La base de datos «{nombre}» no está vacía "
                               f"({enumerar(lo_que_hay)}): no se ha tocado nada. Los datos de "
                               "demostración se cargan en una base vacía (make demo).")  # fmt: skip
        if lo_que_hay:
            if not es_base_de_demo():
                raise CommandError(f"--forzar solo vacía una base de demostración (con «demo» "
                                   f"en el nombre); «{nombre}» no lo es: no se ha tocado "
                                   "nada.")  # fmt: skip
            self.stdout.write(f"Vaciando «{nombre}»…")
            vaciar()
        try:
            resumen = cargar.cargar(contrasena)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error
        usuarios = ", ".join(f"{u} ({rol})" for u, rol in resumen.usuarios)
        presupuestos = ", ".join(p.numero for p in resumen.presupuestos)
        self.stdout.write(self.style.SUCCESS(
            f"Datos de demostración cargados en «{nombre}».\n"
            f"Usuarios: {usuarios}, con la contraseña indicada.\n"
            f"Presupuestos: {presupuestos}; {resumen.propuestas} propuestas del asistente "
            "pendientes."
        ))  # fmt: skip
