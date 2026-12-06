"""Pantallas de la conexión con el asistente de IA: «Mi perfil» (los tokens de cada usuario) y, en
Ajustes, las conexiones de todos con el registro de llamadas (quien gestiona usuarios y roles).
"""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from core.models import Usuario
from core.permisos import ConGestionRoles, gestiona_roles

from . import tokens
from .formularios import TokenForm
from .models import LlamadaMCP, TokenPersonal

POR_PAGINA = 50


class Perfil(LoginRequiredMixin, View):
    """Mis datos y mis tokens personales: crear (se enseña una sola vez) y revocar."""

    def _pintar(self, request, form, nuevo=None, texto=None, status=200):
        return render(request, "conector/perfil.html", {
            "form": form, "nuevo": nuevo, "texto_token": texto,
            "tokens": TokenPersonal.objects.filter(usuario=request.user),
            "migas": [("Mi perfil", "")],
        }, status=status)  # fmt: skip

    def get(self, request):
        return self._pintar(request, TokenForm())

    def post(self, request):
        form = TokenForm(request.POST)
        if not form.is_valid():
            return self._pintar(request, form, status=422)
        try:
            nuevo, texto = tokens.crear(request.user, form.cleaned_data["nombre"],
                                        form.cleaned_data["dias"], request.user)  # fmt: skip
        except ValidationError as error:
            form.add_error(None, error)
            return self._pintar(request, form, status=422)
        # El token se enseña en esta respuesta y no se guarda en ningún otro sitio
        return self._pintar(request, TokenForm(), nuevo, texto)


class RevocarToken(LoginRequiredMixin, View):
    """Revocar un token: el suyo, cada usuario; cualquiera, quien gestiona usuarios y roles."""

    http_method_names = ["post"]

    def post(self, request, pk):
        token = get_object_or_404(TokenPersonal, pk=pk)
        propio = token.usuario_id == request.user.pk
        if not propio and not gestiona_roles(request.user):
            raise PermissionDenied
        tokens.revocar(token, request.user)
        messages.success(request, f"Token «{token.nombre}» revocado: deja de valer ya.")
        return redirect("conector:perfil" if propio and request.POST.get("desde") != "ajustes"
                        else "conector:conexiones")  # fmt: skip


class Conexiones(ConGestionRoles, View):
    """Los tokens activos de todos y el registro de llamadas, con filtros y por páginas."""

    def get(self, request):
        llamadas = LlamadaMCP.objects.select_related("usuario", "token")
        filtros = {"usuario": request.GET.get("usuario", ""),
                   "herramienta": request.GET.get("herramienta", ""),
                   "resultado": request.GET.get("resultado", "")}  # fmt: skip
        if filtros["usuario"].isdigit():
            llamadas = llamadas.filter(usuario_id=int(filtros["usuario"]))
        if filtros["herramienta"]:
            llamadas = llamadas.filter(herramienta=filtros["herramienta"])
        if filtros["resultado"] in dict(LlamadaMCP.RESULTADOS):
            llamadas = llamadas.filter(resultado=filtros["resultado"])
        pagina = Paginator(llamadas, POR_PAGINA).get_page(request.GET.get("pagina"))
        activos = [t for t in TokenPersonal.objects.select_related("usuario")
                   .filter(revocado_en__isnull=True) if t.activo]  # fmt: skip
        consulta = request.GET.copy()
        consulta.pop("pagina", None)
        return render(request, "conector/conexiones.html", {
            "pagina": pagina, "filtros": filtros, "tokens": activos,
            "consulta": consulta.urlencode(),
            "usuarios": Usuario.objects.filter(pk__in=LlamadaMCP.objects.values("usuario"))
            .order_by("username"),
            "herramientas": LlamadaMCP.objects.order_by("herramienta")
            .values_list("herramienta", flat=True).distinct(),
            "resultados": LlamadaMCP.RESULTADOS,
            "migas": [("Ajustes", "/ajustes/"), ("Conexiones del asistente", "")],
        })  # fmt: skip
