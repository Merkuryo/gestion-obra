from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from .permisos import edita_presupuestos, puede_ver, ve_todos_los_presupuestos

# Lanzador de módulos: nombre, icono de Bootstrap Icons, url y módulo de permisos
# (core/permisos.py; None = aún sin reglas). Un módulo sin url aún no está construido:
# se muestra en gris como «próximamente».
MODULOS = [
    ("Presupuestos", "bi-calculator", "presupuestos:lista", "presupuestos"),
    ("Banco de precios", "bi-journal-text", "catalogos:partidas", "banco"),
    ("Obras", "bi-building", "obras:lista", "obras"),
    ("Personal en obra", "bi-person-badge", "personal:semana", "asignaciones"),
    ("Documentación CAE", "bi-shield-check", "cae:panel", "cae"),
    ("Compras", "bi-cart3", "compras:pedidos", "compras"),
    ("Tesorería", "bi-cash-stack", "tesoreria:inicio", "tesoreria"),
    ("Proformas", "bi-receipt", "proformas:lista", ("proformas_recibidas", "proformas_emitidas")),
    ("Terceros", "bi-people", "terceros:terceros", "terceros"),
    ("Costes", "bi-graph-up-arrow", "estructura:inicio", "cierre"),
    ("Informes", "bi-bar-chart-line", "informes:cuadro", "informes"),
    ("Ajustes", "bi-gear", "empresa:inicio", "ajustes"),
]


def _partes(permiso) -> tuple:
    return permiso if isinstance(permiso, tuple) else (permiso,)


@login_required
def inicio(request):
    """Pantalla de inicio: lanzador con los módulos que permite el rol del usuario."""
    modulos = [
        (nombre, icono, reverse(url) if url else None)
        for nombre, icono, url, permiso in MODULOS
        if permiso is None
        or (
            ve_todos_los_presupuestos(request.user)
            if permiso == "presupuestos"
            else any(puede_ver(request.user, p) for p in _partes(permiso))
        )
    ]
    # Quien tiene una persona de la plantilla enlazada: Mi jornada (fichar) el primero; si no ve
    # nada más (el operario), va directo
    from jornada.fichar import ve_mi_jornada

    if ve_mi_jornada(request.user):
        if not any(url for _, _, url in modulos):
            return redirect("jornada:mi_jornada")
        modulos.insert(0, ("Mi jornada", "bi-clock", reverse("jornada:mi_jornada")))
    # Oficina técnica y Gerencia (quien edita presupuestos): las llamadas de seguimiento de hoy
    llamadas = None
    if edita_presupuestos(request.user):
        from presupuestos.seguimiento import llamadas_del_dia

        llamadas = llamadas_del_dia(request.user)
    # Quien ve el coste hora (la parte del cierre): el vigente, en tiempo real
    coste_hora = None
    if puede_ver(request.user, "cierre"):
        from estructura.servicios import coste_hora_vigente

        coste_hora = coste_hora_vigente()
    return render(
        request,
        "core/inicio.html",
        {"modulos": modulos, "llamadas": llamadas, "hoy": timezone.localdate(),
         "coste_hora": coste_hora},
    )  # fmt: skip


def salud(request):
    """Comprobación de estado para el proveedor: la aplicación responde y llega a la base de
    datos. Sin sesión ni datos."""
    from django.db import connection
    from django.http import HttpResponse

    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")
