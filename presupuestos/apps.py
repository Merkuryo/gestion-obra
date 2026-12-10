from django.apps import AppConfig


def obra_de_pagina(request, kwargs):
    """La obra del presupuesto de la página (las que van bajo presupuestos/<pk>/), para el
    ámbito «solo las asignadas»; None en las pantallas generales del módulo."""
    from .models import Presupuesto

    ruta = getattr(request.resolver_match, "route", "") or ""
    if not ruta.startswith("presupuestos/<int:pk>/") or "pk" not in kwargs:
        return None
    presupuesto = Presupuesto.objects.select_related("obra").filter(pk=kwargs["pk"]).first()
    return presupuesto.obra if presupuesto else None


class PresupuestosConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "presupuestos"
    verbose_name = "Presupuestos"

    def ready(self):
        from core.permisos import OBRA_DE_PAGINA

        OBRA_DE_PAGINA["presupuestos"] = obra_de_pagina
