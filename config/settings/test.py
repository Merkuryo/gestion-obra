import atexit
import shutil
import tempfile
from pathlib import Path

from .base import *  # noqa: F401,F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Modelos de prueba para los componentes comunes (selector de sección)
INSTALLED_APPS = [*INSTALLED_APPS, "core.tests.app_pruebas"]  # noqa: F405

# El PDF del cliente se lee en el momento (sin hilo) y los ficheros subidos van a una carpeta
# temporal
PDF_EN_SEGUNDO_PLANO = False
MEDIA_ROOT = Path(tempfile.mkdtemp(prefix="gestion-obra-media-"))
atexit.register(shutil.rmtree, MEDIA_ROOT, ignore_errors=True)
