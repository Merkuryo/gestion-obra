"""Ajustes de producción. Todo lo que cambia de un servidor a otro sale de variables de entorno:

- DJANGO_SECRET_KEY (obligatoria, larga y aleatoria) y DATABASE_URL (obligatoria; con un
  PostgreSQL gestionado, con «?sslmode=require»);
- ALLOWED_HOSTS y CSRF_TRUSTED_ORIGINS, separados por comas (p. ej. «obra.ejemplo.es» y
  «https://obra.ejemplo.es»);
- MEDIA_ROOT: carpeta de los ficheros subidos (en un disco que no se borre al desplegar);
- correo: EMAIL_HOST, EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, EMAIL_USE_TLS y
  DEFAULT_FROM_EMAIL (sin EMAIL_HOST, los enlaces para poner la contraseña se enseñan en
  pantalla);
- DEMO_SOLO_LECTURA=1 para una demostración pública en la que no se guarda nada.

`python manage.py check --deploy` no debe dar avisos con estos ajustes.
"""

from .base import *  # noqa: F401,F403
from .base import MIDDLEWARE, env

DEBUG = False
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# Conexiones a la base de datos reutilizadas entre peticiones y comprobadas antes de usarlas
# (un PostgreSQL gestionado puede cerrarlas al estar en reposo)
CONN_MAX_AGE = env.int("CONN_MAX_AGE", default=60)
CONN_HEALTH_CHECKS = True

# Ficheros estáticos servidos por la propia aplicación (sin otro servidor delante), comprimidos y
# con el nombre cambiado a cada versión para que el navegador pueda guardarlos sin caducar
MIDDLEWARE = [
    MIDDLEWARE[0],  # SecurityMiddleware
    "whitenoise.middleware.WhiteNoiseMiddleware",
    *MIDDLEWARE[1:],
]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# HTTPS: el proveedor termina el TLS y avisa con la cabecera X-Forwarded-Proto
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_REDIRECT_EXEMPT = [r"^salud/$"]  # la comprobación de estado del proveedor va por HTTP
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=60 * 60 * 24 * 365)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", default=True)
SECURE_HSTS_PRELOAD = env.bool("SECURE_HSTS_PRELOAD", default=False)
# Entrar en la lista de precarga de los navegadores es difícil de deshacer: se decide aparte
# (SECURE_HSTS_PRELOAD=1) y, mientras tanto, no se avisa de que falta
SILENCED_SYSTEM_CHECKS = [] if SECURE_HSTS_PRELOAD else ["security.W021"]

EMAIL_HOST = env("EMAIL_HOST", default="localhost")
CORREO_CONFIGURADO = env.bool("CORREO_CONFIGURADO", default=bool(env("EMAIL_HOST", default="")))
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="webmaster@localhost")
SERVER_EMAIL = DEFAULT_FROM_EMAIL

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"consola": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["consola"], "level": env("LOG_LEVEL", default="WARNING")},
}
