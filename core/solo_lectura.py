"""Demostración pública de solo lectura (DEMO_SOLO_LECTURA=1): se puede entrar con cualquier
usuario y recorrer todas las pantallas, pero no se guarda nada.

Se bloquea toda petición que no sea de lectura (POST, PUT, PATCH, DELETE), salvo entrar y salir.
Una vista que use POST solo para calcular (sin guardar) lo dice con un método
`solo_lee(request) -> bool` en su clase, como el simulador del coste hora.
"""

from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme

AVISO = "Demostración de solo lectura: puedes verlo todo, pero no se guarda ningún cambio."
LECTURA = {"GET", "HEAD", "OPTIONS"}
SIEMPRE = {"login", "logout"}  # entrar y salir


def activa() -> bool:
    return bool(getattr(settings, "DEMO_SOLO_LECTURA", False))


class SoloLecturaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, vista, args, kwargs):
        if not activa() or request.method in LECTURA:
            return None
        try:
            nombre = resolve(request.path_info).url_name
        except Resolver404:
            nombre = None
        if nombre in SIEMPRE:
            return None
        clase = getattr(vista, "view_class", None)
        solo_lee = getattr(clase, "solo_lee", None)
        if solo_lee is not None and solo_lee(request):
            return None
        return bloquear(request)


def bloquear(request):
    """Vuelve a la página de la que venía con el aviso. En las peticiones HTMX, recarga la
    página (que enseña el aviso) en vez de cambiar un trozo."""
    messages.warning(request, "No se ha guardado: es una demostración de solo lectura.")
    volver = request.headers.get("referer", "")
    if not url_has_allowed_host_and_scheme(volver, {request.get_host()},
                                           require_https=request.is_secure()):  # fmt: skip
        volver = "/"
    if request.headers.get("HX-Request"):
        respuesta = HttpResponse(status=204)
        respuesta["HX-Redirect"] = volver
        return respuesta
    return redirect(volver)


def contexto(request):
    """Para la plantilla base: el aviso fijo de la demostración."""
    return {"demo_solo_lectura": AVISO} if activa() else {}
