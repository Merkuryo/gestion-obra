"""Preparado para producción: `check --deploy` sin avisos con los ajustes de producción, la
comprobación de estado, la demostración de solo lectura y las copias de seguridad."""

import datetime
import os
import secrets
import subprocess
import sys
import tarfile

import pytest
from django.conf import settings
from django.contrib.messages import get_messages

from core import copias

RAIZ = settings.BASE_DIR


def _entorno_prod(**extra):
    """El entorno de producción, aislado del de la máquina: sin leer su fichero de variables
    (DJANGO_ENV_FILE vacía) ni lo que ese fichero ha dejado en el entorno de las pruebas."""
    entorno = {k: v for k, v in os.environ.items()
               if k not in ("DATABASE_NAME", "DEBUG", "DJANGO_SECRET_KEY")}  # fmt: skip
    entorno.update({
        "DJANGO_ENV_FILE": "",
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(50),
        "ALLOWED_HOSTS": "obra.ejemplo.es",
        "CSRF_TRUSTED_ORIGINS": "https://obra.ejemplo.es",
        "DATABASE_URL": "postgres://usuario:clave@db.ejemplo.invalid:5432/gestion?sslmode=require",
        **extra,
    })  # fmt: skip
    return entorno


def test_check_deploy_sin_avisos():
    resultado = subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
        cwd=RAIZ, env=_entorno_prod(), capture_output=True, text=True,
    )  # fmt: skip
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "no issues" in resultado.stdout


def test_ajustes_de_produccion():
    codigo = ("from django.conf import settings as s; "
              "print(s.DEBUG, s.MIDDLEWARE[1], s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS, "
              "s.STORAGES['staticfiles']['BACKEND'], s.SECURE_SSL_REDIRECT, "
              "s.MEDIA_ROOT)")  # fmt: skip
    resultado = subprocess.run(
        [sys.executable, "manage.py", "shell", "--no-imports", "-c", codigo], cwd=RAIZ,
        env=_entorno_prod(MEDIA_ROOT="/datos/ficheros"), capture_output=True, text=True,
    )  # fmt: skip
    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout.split() == [
        "False", "whitenoise.middleware.WhiteNoiseMiddleware", "['obra.ejemplo.es']",
        "['https://obra.ejemplo.es']", "whitenoise.storage.CompressedManifestStaticFilesStorage",
        "True", "/datos/ficheros",
    ]  # fmt: skip


def test_sin_clave_secreta_no_arranca():
    entorno = _entorno_prod()
    del entorno["DJANGO_SECRET_KEY"]
    resultado = subprocess.run([sys.executable, "manage.py", "check"], cwd=RAIZ, env=entorno,
                               capture_output=True, text=True)  # fmt: skip
    assert resultado.returncode != 0 and "DJANGO_SECRET_KEY" in resultado.stderr


@pytest.mark.django_db
def test_comprobacion_de_estado_sin_sesion(client):
    respuesta = client.get("/salud/")
    assert respuesta.status_code == 200 and respuesta.content == b"ok"


# ── Demostración de solo lectura ───────────────────────────────────────────────


@pytest.fixture
def solo_lectura(settings):
    settings.DEMO_SOLO_LECTURA = True


@pytest.mark.django_db
def test_solo_lectura_se_navega_pero_no_se_guarda(solo_lectura, cliente_con_rol, empresa):
    from terceros.models import Tercero

    cliente = cliente_con_rol("Gerencia")
    html = cliente.get("/terceros/").content.decode()
    assert "Demostración de solo lectura" in html
    respuesta = cliente.post("/terceros/nuevo/", {"razon_social": "Constructora Demo SL",
                                                  "es_cliente": "on"},
                             HTTP_REFERER="http://testserver/terceros/nuevo/")  # fmt: skip
    assert (
        respuesta.status_code == 302
        and respuesta["Location"] == "http://testserver/terceros/nuevo/"
    )
    assert not Tercero.objects.exists()
    avisos = [str(m) for m in get_messages(respuesta.wsgi_request)]
    assert avisos == ["No se ha guardado: es una demostración de solo lectura."]
    # HTMX: recarga la página en vez de cambiar un trozo
    respuesta = cliente.post("/terceros/nuevo/", {}, HTTP_HX_REQUEST="true")
    assert respuesta.status_code == 204 and respuesta["HX-Redirect"] == "/"
    # una dirección de otro sitio no se sigue
    respuesta = cliente.post("/terceros/nuevo/", {}, HTTP_REFERER="https://otro.invalid/")
    assert respuesta["Location"] == "/"


@pytest.mark.django_db
def test_solo_lectura_deja_entrar_salir_y_simular(solo_lectura, client, usuario_con_rol, empresa):
    usuario = usuario_con_rol("Gerencia")
    usuario.set_password("clave-de-prueba-1")
    usuario.save()
    respuesta = client.post("/cuentas/login/", {"username": usuario.username,
                                                "password": "clave-de-prueba-1"})  # fmt: skip
    assert respuesta.status_code == 302 and respuesta["Location"] == "/"
    assert client.post("/costes/simulador/", {"accion": "simular"}).status_code == 200
    respuesta = client.post("/costes/simulador/", {"accion": "guardar", "nombre": "X"})
    assert respuesta.status_code == 302
    from estructura.models import EscenarioCosteHora

    assert not EscenarioCosteHora.objects.exists()
    assert client.post("/cuentas/logout/").status_code == 302
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_sin_demo_no_hay_aviso(cliente_con_rol, empresa):
    assert "solo lectura" not in cliente_con_rol("Gerencia").get("/").content.decode()


# ── Copias de seguridad ────────────────────────────────────────────────────────


def _f(texto):
    return datetime.datetime.strptime(texto, "%Y-%m-%d")


def test_retencion_7_diarias_4_semanales_12_mensuales():
    hoy = datetime.date(2026, 12, 10)  # jueves
    diarias = [_f("2026-12-10") - datetime.timedelta(days=n) for n in range(60)]
    antiguas = [_f("2026-01-15"), _f("2025-12-31"), _f("2025-11-30")]
    conservar = copias.a_conservar(diarias + antiguas, hoy)
    # 7 diarias: del 4 al 10 de diciembre
    assert {f for f in conservar if f >= _f("2026-12-04")} == set(diarias[:7])
    # semanales: la última de cada semana, de las 4 últimas (desde el lunes 16 de noviembre)
    assert _f("2026-11-29") in conservar and _f("2026-11-22") in conservar
    # mensuales: la última de cada mes de los 12 últimos (de enero a diciembre de 2026)
    assert _f("2026-10-31") in conservar and _f("2026-01-15") in conservar
    assert _f("2025-12-31") not in conservar and _f("2025-11-30") not in conservar
    assert _f("2026-11-25") not in conservar  # ni diaria, ni la última de su semana o mes


def test_limpiar_solo_borra_copias(tmp_path):
    for dia in range(4, 10):  # con la del 10, siete diarias recientes: la de 2025 sobra
        (tmp_path / f"gestion-obra-202612{dia:02d}-020000.dump").write_text("x")
    antigua = "gestion-obra-20250101-020000"
    for nombre in (f"{antigua}.dump", f"{antigua}-ficheros.tar.gz",
                   "gestion-obra-20261210-020000.dump", "otra-cosa.dump", "notas.txt"):  # fmt: skip
        (tmp_path / nombre).write_text("x")
    borrados = copias.limpiar(tmp_path, datetime.date(2026, 12, 10))
    assert sorted(f.name for f in borrados) == ["gestion-obra-20250101-020000-ficheros.tar.gz",
                                                "gestion-obra-20250101-020000.dump"]  # fmt: skip
    assert sorted(f.name for f in tmp_path.iterdir()) == [
        *[f"gestion-obra-202612{dia:02d}-020000.dump" for dia in range(4, 10)],
        "gestion-obra-20261210-020000.dump",
        "notas.txt",
        "otra-cosa.dump",
    ]


@pytest.mark.django_db
def test_copia_de_la_base_de_datos_y_los_ficheros(tmp_path, settings, empresa):
    settings.MEDIA_ROOT = tmp_path / "media"
    (settings.MEDIA_ROOT / "documentos").mkdir(parents=True)
    (settings.MEDIA_ROOT / "documentos" / "uno.txt").write_text("hola")
    from django.core.management import call_command

    settings.COPIAS_CLAVE = ""
    call_command("copia_seguridad", destino=str(tmp_path / "copias"), sin_cifrar=True,
                 stdout=open(os.devnull, "w"))  # fmt: skip
    volcado, paquete = sorted((tmp_path / "copias").iterdir(), key=lambda f: f.suffix)
    assert volcado.name.startswith("gestion-obra-") and volcado.suffix == ".dump"
    listado = subprocess.run(["pg_restore", "--list", str(volcado)], capture_output=True,
                             text=True)  # fmt: skip
    assert listado.returncode == 0 and "empresa_empresa" in listado.stdout
    with tarfile.open(paquete) as tar:
        assert "./documentos/uno.txt" in tar.getnames()


# ── Copias cifradas y restauración ─────────────────────────────────────────────

CLAVE = "clave-de-prueba-de-las-copias"


def test_cifrar_y_descifrar(tmp_path):
    claro = tmp_path / "datos.dump"
    claro.write_bytes(b"PGDMP datos de prueba " * 100_000)  # varios trozos
    cifrado = tmp_path / "datos.dump.cifrado"
    copias.cifrar(claro, cifrado, CLAVE)
    contenido = cifrado.read_bytes()
    assert contenido.startswith(copias.MAGIA) and b"PGDMP" not in contenido
    vuelta = tmp_path / "vuelta.dump"
    copias.descifrar(cifrado, vuelta, CLAVE)
    assert vuelta.read_bytes() == claro.read_bytes()
    with pytest.raises(copias.ErrorCopia, match="La clave no es"):
        copias.descifrar(cifrado, tmp_path / "mal.dump", "otra-clave-de-dieciseis")
    assert not (tmp_path / "mal.dump").exists()
    dañado = bytearray(contenido)
    dañado[100] ^= 1
    (tmp_path / "dañado.cifrado").write_bytes(bytes(dañado))
    with pytest.raises(copias.ErrorCopia, match="dañado"):
        copias.descifrar(tmp_path / "dañado.cifrado", tmp_path / "d.dump", CLAVE)
    with pytest.raises(copias.ErrorCopia, match="no es una copia cifrada"):
        copias.descifrar(claro, tmp_path / "x.dump", CLAVE)
    with pytest.raises(copias.ErrorCopia, match="al menos 16"):
        copias.cifrar(claro, tmp_path / "y", "corta")


@pytest.mark.django_db
def test_sin_clave_no_copia_salvo_que_se_pida(tmp_path, settings):
    from django.core.management import CommandError, call_command

    settings.COPIAS_CLAVE = ""
    with pytest.raises(CommandError, match="COPIAS_CLAVE"):
        call_command("copia_seguridad", destino=str(tmp_path), stdout=open(os.devnull, "w"))
    assert list(tmp_path.iterdir()) == []


def _base_aparte(nombre, crear=True):
    import psycopg
    from django.db import connection

    datos = connection.settings_dict
    with psycopg.connect(host=datos["HOST"], port=datos["PORT"] or None, user=datos["USER"],
                         password=datos["PASSWORD"], dbname=datos["NAME"],
                         autocommit=True) as conexion:  # fmt: skip
        conexion.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
        if crear:
            conexion.execute(f'CREATE DATABASE "{nombre}"')
    return {**datos, "NAME": nombre}


@pytest.mark.django_db
def test_copia_cifrada_se_restaura(tmp_path, settings):
    """De ida y vuelta: copia cifrada de la base de datos y los ficheros, restaurada en una base
    aparte y en otra carpeta."""
    import psycopg
    from django.core.management import call_command
    from django.db import connection

    settings.COPIAS_CLAVE = CLAVE
    settings.MEDIA_ROOT = tmp_path / "media"
    (settings.MEDIA_ROOT / "documentos").mkdir(parents=True)
    (settings.MEDIA_ROOT / "documentos" / "uno.txt").write_text("hola")
    call_command("copia_seguridad", destino=str(tmp_path / "copias"), stdout=open(os.devnull, "w"))
    nombres = sorted(f.name for f in (tmp_path / "copias").iterdir())
    assert len(nombres) == 2 and all(n.endswith(".cifrado") for n in nombres)
    volcado, paquete = sorted((tmp_path / "copias").iterdir(), key=lambda f: "ficheros" in f.name)
    assert not volcado.read_bytes()[:200].count(b"PGDMP")
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM django_migrations")
        migraciones = cursor.fetchone()[0]
    base = _base_aparte(connection.settings_dict["NAME"] + "_restaurada")
    try:
        with pytest.raises(copias.ErrorCopia, match="La clave no es"):
            copias.restaurar(volcado, base, clave="otra-clave-de-dieciseis")
        copias.restaurar(volcado, base, paquete=paquete, media=tmp_path / "media2")
        with psycopg.connect(
            host=base["HOST"],
            port=base["PORT"] or None,
            user=base["USER"],
            password=base["PASSWORD"],
            dbname=base["NAME"],
        ) as conexion:
            assert conexion.execute("SELECT count(*) FROM django_migrations").fetchone()[0] == (
                migraciones)  # fmt: skip
            conexion.execute("SELECT count(*) FROM empresa_empresa").fetchone()
    finally:
        _base_aparte(base["NAME"], crear=False)
    assert (tmp_path / "media2" / "documentos" / "uno.txt").read_text() == "hola"


@pytest.mark.django_db
def test_restaurar_pide_confirmar_la_base(tmp_path):
    from django.core.management import CommandError, call_command

    with pytest.raises(CommandError, match="--confirmar"):
        call_command("restaurar_copia", str(tmp_path / "x.dump.cifrado"))
