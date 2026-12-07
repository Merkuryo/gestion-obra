"""Crea de cero una base de datos de demostración en el mismo servidor que la de la aplicación
(la borra antes si ya existe). Solo con «demo» en el nombre y nunca la base en uso: así no hay
forma de borrar la base de trabajo por error. La migración y la carga van después (make demo).
"""

import re

import psycopg
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from psycopg import sql


class Command(BaseCommand):
    help = "Crea de cero (borrándola si existe) la base de datos de demostración."

    def add_arguments(self, parser):
        parser.add_argument("nombre", help="Nombre de la base de datos; tiene que llevar «demo».")

    def handle(self, *args, nombre, **opciones):
        if connection.vendor != "postgresql":
            raise CommandError("La base de datos de demostración necesita PostgreSQL.")
        if not re.fullmatch(r"[a-z0-9_]+", nombre) or "demo" not in nombre:
            raise CommandError("El nombre solo puede llevar minúsculas, cifras y «_», y tiene "
                               "que contener «demo».")  # fmt: skip
        if nombre == connection.settings_dict["NAME"]:
            raise CommandError(f"«{nombre}» es la base de datos en uso: no se borra.")
        parametros = {**connection.get_connection_params(), "dbname": "postgres",
                      "autocommit": True}  # fmt: skip
        parametros.pop("cursor_factory", None)
        with psycopg.connect(**parametros) as conexion:
            base = sql.Identifier(nombre)
            conexion.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(base))
            conexion.execute(sql.SQL("CREATE DATABASE {}").format(base))
        self.stdout.write(self.style.SUCCESS(f"Base de datos «{nombre}» creada de cero."))
