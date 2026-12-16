"""Ajustes comunes. Los valores sensibles salen de variables de entorno (.env)."""

from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent
env = environ.Env(DEBUG=(bool, False))
# El fichero de variables: .env junto al proyecto, otro con DJANGO_ENV_FILE o ninguno si está
# vacía (lo que no esté ya en el entorno sale de él)
FICHERO_ENV = env.str("DJANGO_ENV_FILE", default=str(BASE_DIR / ".env"))
if FICHERO_ENV and Path(FICHERO_ENV).exists():
    environ.Env.read_env(FICHERO_ENV)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django.contrib.postgres",  # búsqueda de texto completo, trigramas y unaccent
    "django.forms",  # plantillas de widgets propias en templates/componentes (FORM_RENDERER)
    "django_htmx",
    "simple_history",
    # Apps propias: primero las básicas, después las que dependen de ellas
    "core",
    "empresa",
    "estructura",
    "clausulas",
    "obras",
    "subcontratacion",
    "proformas",
    "compras",
    "tesoreria",
    "certificacion",
    "comparativos",
    "informes",
    "evaluaciones",
    "personal",
    "jornada",
    "cae",
    "importadores",
    "catalogos",
    "terceros",
    "condiciones",
    "presupuestos",
    "conector",
    "demo",  # solo los comandos de los datos de demostración
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "simple_history.middleware.HistoryRequestMiddleware",
    "core.solo_lectura.SoloLecturaMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "empresa.context_processors.empresa",
                "core.context_processors.selector_seccion",
                "core.solo_lectura.contexto",
            ],
        },
    },
]
# Los widgets se pintan con las mismas plantillas que el resto (templates/componentes)
FORM_RENDERER = "django.forms.renderers.TemplatesSetting"

# En Docker siempre es PostgreSQL (.env). SQLite solo como último recurso fuera de Docker.
DATABASES = {"default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")}
# Otra base de datos en el mismo servidor (la de demostración: make demo, make run-demo)
if env("DATABASE_NAME", default=""):
    DATABASES["default"]["NAME"] = env("DATABASE_NAME")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "core.Usuario"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Toda la aplicación en español de España, sea cual sea el idioma del navegador (sin
# LocaleMiddleware ni otros idiomas)
LANGUAGE_CODE = "es-es"
LANGUAGES = [("es-es", "Español")]
FORMAT_MODULE_PATH = ["config.formatos"]
TIME_ZONE = "Europe/Madrid"
USE_I18N = True
USE_TZ = True
USE_THOUSAND_SEPARATOR = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / env("MEDIA_ROOT", default="media")  # relativa a la del proyecto

# Demostración pública: se navega con todos los usuarios, pero no se guarda nada
DEMO_SOLO_LECTURA = env.bool("DEMO_SOLO_LECTURA", default=False)

# Carpeta de las copias de seguridad (manage.py copia_seguridad); mejor fuera del servidor
COPIAS_DIR = env("COPIAS_DIR", default="")
# Clave para cifrar las copias (al menos 16 caracteres): solo en el entorno, nunca en el código.
# Si se pierde, las copias no se pueden restaurar: guárdala aparte.
COPIAS_CLAVE = env("COPIAS_CLAVE", default="")

# Dirección pública de la aplicación, para los enlaces de los correos (p. ej. tareas_diarias)
URL_APLICACION = env("URL_APLICACION", default="")

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "inicio"
LOGOUT_REDIRECT_URL = "login"

EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST", default="mailpit")
EMAIL_PORT = env.int("EMAIL_PORT", default=1025)
# Sin correo, los enlaces para poner la contraseña se enseñan una vez en pantalla
CORREO_CONFIGURADO = env.bool("CORREO_CONFIGURADO", default=True)
PASSWORD_RESET_TIMEOUT = 3 * 24 * 3600  # 3 días
