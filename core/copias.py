"""Copias de seguridad: la base de datos con `pg_dump` en formato propio de PostgreSQL
(comprimido) y los ficheros subidos en un .tar.gz, con la fecha y la hora en el nombre.

Cifradas con la clave de la variable de entorno COPIAS_CLAVE (al menos 16 caracteres; nunca
en el repositorio ni en la base de datos): AES-256-GCM con una clave derivada por scrypt y una
sal y un nonce nuevos en cada fichero (extensión `.cifrado`). Sin la clave no se pueden leer;
si se pierde, las copias no sirven. Sin COPIAS_CLAVE solo se copia sin cifrar si se pide.

Retención: las 7 últimas copias diarias, la última de cada una de las 4 últimas semanas y la
última de cada uno de los 12 últimos meses. El resto se borra (solo ficheros con el nombre de
las copias, nunca otros).

Restaurar (borra lo que haya en la base de datos de destino): `manage.py restaurar_copia`,
que descifra en una carpeta temporal y hace
    pg_restore --clean --if-exists --no-owner --no-privileges -d <base> <copia>.dump
    tar -xzf <copia>-ficheros.tar.gz -C <carpeta de MEDIA_ROOT>
"""

import datetime
import os
import re
import secrets
import subprocess
import tarfile
import tempfile
from pathlib import Path

from django.conf import settings
from django.utils import timezone

PREFIJO = "gestion-obra-"
FORMATO = "%Y%m%d-%H%M%S"
CIFRADO = ".cifrado"
NOMBRE = re.compile(
    rf"^{PREFIJO}(\d{{8}}-\d{{6}})(\.dump|-ficheros\.tar\.gz)({re.escape(CIFRADO)})?$"
)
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


def hacer_copia(destino: Path, ficheros: bool = True, ahora=None, clave: str | None = None,
                sin_cifrar: bool = False) -> list[Path]:  # fmt: skip
    """Hace la copia en `destino` y devuelve los ficheros creados: cifrados con `clave` (por
    defecto, la de COPIAS_CLAVE); sin clave, solo con `sin_cifrar`."""
    clave = clave if clave is not None else getattr(settings, "COPIAS_CLAVE", "")
    if clave:
        _comprobar_clave(clave)
    elif not sin_cifrar:
        raise ErrorCopia("Falta la clave de las copias (variable COPIAS_CLAVE). Para copiar sin "
                         "cifrar, pídelo expresamente (--sin-cifrar).")  # fmt: skip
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
    if clave:
        cifrados = []
        for fichero in creados:
            destino_cifrado = fichero.with_name(fichero.name + CIFRADO)
            try:
                cifrar(fichero, destino_cifrado, clave)
            finally:
                fichero.unlink(missing_ok=True)
            cifrados.append(destino_cifrado)
        creados = cifrados
    return creados


# ── Cifrado ────────────────────────────────────────────────────────────────────

MAGIA = b"GOCOPIA1"
SAL, NONCE, ETIQUETA = 16, 12, 16
TROZO = 1024 * 1024
LONGITUD_MINIMA = 16


def _comprobar_clave(clave: str):
    if len(clave or "") < LONGITUD_MINIMA:
        raise ErrorCopia(f"La clave de las copias (COPIAS_CLAVE) tiene que tener al menos "
                         f"{LONGITUD_MINIMA} caracteres.")  # fmt: skip


def _derivar(clave: str, sal: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    return Scrypt(salt=sal, length=32, n=2**15, r=8, p=1).derive(clave.encode())


def cifrar(origen: Path, destino: Path, clave: str):
    """`origen` → `destino`: cabecera, sal, nonce, datos cifrados y etiqueta (AES-256-GCM)."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    _comprobar_clave(clave)
    sal, nonce = secrets.token_bytes(SAL), secrets.token_bytes(NONCE)
    cifrador = Cipher(algorithms.AES(_derivar(clave, sal)), modes.GCM(nonce)).encryptor()
    cifrador.authenticate_additional_data(MAGIA)
    with open(origen, "rb") as entrada, open(destino, "wb") as salida:
        salida.write(MAGIA + sal + nonce)
        while trozo := entrada.read(TROZO):
            salida.write(cifrador.update(trozo))
        salida.write(cifrador.finalize() + cifrador.tag)


def descifrar(origen: Path, destino: Path, clave: str):
    """Lo contrario de `cifrar`. Si la clave no es la buena o el fichero está dañado, no deja
    nada en `destino` y lo dice."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    origen, destino = Path(origen), Path(destino)
    tamano = origen.stat().st_size
    with open(origen, "rb") as entrada:
        cabecera = entrada.read(len(MAGIA) + SAL + NONCE)
        if len(cabecera) < len(MAGIA) + SAL + NONCE or not cabecera.startswith(MAGIA) or (
                tamano < len(cabecera) + ETIQUETA):  # fmt: skip
            raise ErrorCopia(f"{origen.name} no es una copia cifrada de la aplicación.")
        sal = cabecera[len(MAGIA) : len(MAGIA) + SAL]
        nonce = cabecera[len(MAGIA) + SAL :]
        entrada.seek(tamano - ETIQUETA)
        etiqueta = entrada.read(ETIQUETA)
        entrada.seek(len(cabecera))
        descifrador = Cipher(algorithms.AES(_derivar(clave, sal)),
                             modes.GCM(nonce, etiqueta)).decryptor()  # fmt: skip
        descifrador.authenticate_additional_data(MAGIA)
        pendiente = tamano - len(cabecera) - ETIQUETA
        try:
            with open(destino, "wb") as salida:
                while pendiente > 0:
                    trozo = entrada.read(min(TROZO, pendiente))
                    pendiente -= len(trozo)
                    salida.write(descifrador.update(trozo))
                salida.write(descifrador.finalize())
        except InvalidTag:
            destino.unlink(missing_ok=True)
            raise ErrorCopia(f"La clave no es la de {origen.name} o el fichero está "
                             "dañado.") from None  # fmt: skip


# ── Restaurar ──────────────────────────────────────────────────────────────────


def _en_claro(fichero: Path, carpeta: Path, clave: str) -> Path:
    fichero = Path(fichero)
    if not fichero.name.endswith(CIFRADO):
        return fichero
    if not clave:
        raise ErrorCopia("La copia está cifrada: hace falta la clave (COPIAS_CLAVE).")
    claro = carpeta / fichero.name[: -len(CIFRADO)]
    descifrar(fichero, claro, clave)
    return claro


# Ajustes de sesión que escribe un pg_dump más nuevo que el servidor de destino: el servidor no
# los conoce, pg_restore los ignora y lo dice; no afectan a los datos.
AJUSTES_NUEVOS = ("transaction_timeout",)


def _solo_ajustes_nuevos(errores: str) -> bool:
    lineas = [x for x in errores.splitlines() if "ERROR:" in x]
    return bool(lineas) and all(
        "unrecognized configuration parameter" in x and any(a in x for a in AJUSTES_NUEVOS)
        for x in lineas
    )


def restaurar(volcado: Path, base: dict, clave: str | None = None, paquete: Path | None = None,
              media: Path | None = None):  # fmt: skip
    """Restaura la base de datos `base` (settings de Django: borra lo que tenga) desde
    `volcado` y, si se da, los ficheros de `paquete` en `media`. Descifra en una carpeta
    temporal que se borra al terminar."""
    clave = clave if clave is not None else getattr(settings, "COPIAS_CLAVE", "")
    with tempfile.TemporaryDirectory(prefix="restaurar-") as temporal:
        temporal = Path(temporal)
        claro = _en_claro(volcado, temporal, clave)
        resultado = subprocess.run(
            ["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges",
             f"--dbname={base['NAME']}", str(claro)],
            env=entorno_pg(base), capture_output=True, text=True,
        )  # fmt: skip
        if resultado.returncode != 0 and not _solo_ajustes_nuevos(resultado.stderr):
            raise ErrorCopia(f"pg_restore ha fallado: {resultado.stderr.strip()[:2000]}")
        if paquete is not None:
            destino = Path(media or settings.MEDIA_ROOT)
            destino.mkdir(parents=True, exist_ok=True)
            with tarfile.open(_en_claro(paquete, temporal, clave)) as tar:
                tar.extractall(destino, filter="data")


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
