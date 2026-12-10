"""Copias de seguridad: la base de datos con `pg_dump` en formato propio de PostgreSQL
(comprimido) y los ficheros subidos en un .tar.gz, con la fecha y la hora en el nombre.

Retención: las 7 últimas copias diarias, la última de cada una de las 4 últimas semanas y la
última de cada uno de los 12 últimos meses. El resto se borra (solo ficheros con el nombre de
las copias, nunca otros).

Restaurar (borra lo que haya en la base de datos de destino):
    pg_restore --clean --if-exists --no-owner --no-privileges -d "$DATABASE_URL" <copia>.dump
    tar -xzf <copia>-ficheros.tar.gz -C <carpeta de MEDIA_ROOT>
"""

import datetime
import os
import re
import subprocess
import tarfile
from pathlib import Path

from django.conf import settings
from django.utils import timezone

PREFIJO = "gestion-obra-"
FORMATO = "%Y%m%d-%H%M%S"
NOMBRE = re.compile(rf"^{PREFIJO}(\d{{8}}-\d{{6}})(\.dump|-ficheros\.tar\.gz)$")
DIARIAS, SEMANALES, MENSUALES = 7, 4, 12


class ErrorCopia(Exception):
    pass


def entorno_pg(base=None) -> dict:
    """Variables de entorno de libpq para la base de datos de Django (la contraseña no va en la
    línea de órdenes)."""
    from django.db import connection

    base = base or connection.settings_dict
    entorno = dict(os.environ)
    valores = {"PGHOST": base.get("HOST"), "PGPORT": base.get("PORT"),
               "PGUSER": base.get("USER"), "PGPASSWORD": base.get("PASSWORD"),
               "PGDATABASE": base.get("NAME"),
               "PGSSLMODE": (base.get("OPTIONS") or {}).get("sslmode")}  # fmt: skip
    entorno.update({k: str(v) for k, v in valores.items() if v})
    return entorno


def hacer_copia(destino: Path, ficheros: bool = True, ahora=None) -> list[Path]:
    """Hace la copia en `destino` y devuelve los ficheros creados."""
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    sello = timezone.localtime(ahora or timezone.now()).strftime(FORMATO)
    volcado = destino / f"{PREFIJO}{sello}.dump"
    resultado = subprocess.run(
        ["pg_dump", "--format=custom", "--no-owner", "--no-privileges", f"--file={volcado}"],
        env=entorno_pg(), capture_output=True, text=True,
    )  # fmt: skip
    if resultado.returncode != 0:
        volcado.unlink(missing_ok=True)
        raise ErrorCopia(f"pg_dump ha fallado: {resultado.stderr.strip()}")
    creados = [volcado]
    media = Path(settings.MEDIA_ROOT)
    if ficheros and media.is_dir():
        paquete = destino / f"{PREFIJO}{sello}-ficheros.tar.gz"
        with tarfile.open(paquete, "w:gz") as tar:
            tar.add(media, arcname=".")
        creados.append(paquete)
    return creados


def a_conservar(fechas, hoy: datetime.date) -> set:
    """De las fechas y horas de las copias, las que se conservan: las 7 más recientes de días
    distintos, la más reciente de cada una de las 4 últimas semanas y la de cada uno de los 12
    últimos meses (contando la semana y el mes de hoy)."""
    ordenadas = sorted(fechas, reverse=True)
    conservar = set()

    def ultima_de(clave, cuantas, desde):
        vistas = []
        for fecha in ordenadas:
            grupo = clave(fecha)
            if grupo in vistas or grupo < desde:
                continue
            vistas.append(grupo)
            conservar.add(fecha)
            if len(vistas) == cuantas:
                return

    ultima_de(lambda f: f.date(), DIARIAS, datetime.date.min)
    lunes = hoy - datetime.timedelta(days=hoy.weekday())
    ultima_de(lambda f: f.date() - datetime.timedelta(days=f.weekday()), SEMANALES,
              lunes - datetime.timedelta(weeks=SEMANALES - 1))  # fmt: skip
    mes = hoy.year * 12 + hoy.month - 1
    ultima_de(lambda f: f.year * 12 + f.month - 1, MENSUALES, mes - (MENSUALES - 1))
    return conservar


def limpiar(destino: Path, hoy: datetime.date | None = None) -> list[Path]:
    """Borra las copias que ya no se conservan y devuelve las borradas."""
    hoy = hoy or timezone.localdate()
    por_fecha = {}
    for fichero in Path(destino).iterdir():
        coincide = NOMBRE.match(fichero.name)
        if coincide and fichero.is_file():
            fecha = datetime.datetime.strptime(coincide.group(1), FORMATO)
            por_fecha.setdefault(fecha, []).append(fichero)
    conservar = a_conservar(por_fecha, hoy)
    borrados = []
    for fecha, lista in por_fecha.items():
        if fecha not in conservar:
            for fichero in lista:
                fichero.unlink()
                borrados.append(fichero)
    return borrados
