from .secciones import secciones_del_selector


def selector_seccion(request):
    """Selector de sección de la barra superior: las secciones activas y la elegida.

    Solo se muestra si la empresa tiene secciones activas y el usuario ve alguna parte en la
    que cuente la sección (no al que solo ficha). Una sección elegida que ya no está
    activa cuenta como «Todas».
    """
    from .permisos import usa_secciones

    usuario = getattr(request, "user", None)
    if usuario is None or not usuario.is_authenticated or not usa_secciones(usuario):
        return {}
    secciones = secciones_del_selector()
    elegida = next((s for s in secciones if s.pk == usuario.seccion_elegida_id), None)
    return {"selector_seccion": {"secciones": secciones, "elegida": elegida}}
