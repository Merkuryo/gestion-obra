from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.urls import reverse

from .permisos import puede_ver

# Lanzador de módulos: nombre, icono de Bootstrap Icons, url y módulo de permisos
# (core/permisos.py; None = aún sin reglas). Un módulo sin url aún no está construido:
# se muestra en gris como «próximamente».
MODULOS = [
    ("Presupuestos", "bi-calculator", "presupuestos:lista", "presupuestos"),
    ("Banco de precios", "bi-journal-text", "catalogos:partidas", "banco"),
    ("Obras", "bi-building", None, None),
    ("Producción", "bi-rulers", None, None),
    ("Proformas", "bi-receipt", None, None),
    ("Terceros", "bi-people", "terceros:terceros", "terceros"),
    ("Costes", "bi-graph-up-arrow", "estructura:inicio", "cierre"),
    ("Informes", "bi-bar-chart-line", None, None),
    ("Ajustes", "bi-gear", "empresa:inicio", "ajustes"),
]


@login_required
def inicio(request):
    """Pantalla de inicio: lanzador con los módulos que permite el rol del usuario."""
    modulos = [
        (nombre, icono, reverse(url) if url else None)
        for nombre, icono, url, permiso in MODULOS
        if permiso is None or puede_ver(request.user, permiso)
    ]
    return render(request, "core/inicio.html", {"modulos": modulos})
