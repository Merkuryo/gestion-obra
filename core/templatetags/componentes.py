"""Etiquetas auxiliares de los componentes de templates/componentes."""

from django import template

from core.historial import historial as _historial
from core.permisos import puede_ver_historial

register = template.Library()


@register.filter
def precio_unitario(valor):
    """Precio unitario con los decimales guardados (mínimo 2, máximo 4): 0,0120 → «0,012»."""
    from django.template.defaultfilters import floatformat

    from core.cifras import decimales_precio

    if valor is None or valor == "":
        return ""
    return floatformat(valor, f"{decimales_precio(valor)}g")


@register.simple_tag
def etapas_estado(etapas, actual):
    """Marca cada etapa como 'hecha', 'actual' o 'pendiente' según la etapa actual."""
    claves = [clave for clave, _ in etapas]
    posicion = claves.index(actual) if actual in claves else -1
    resultado = []
    for i, (clave, texto) in enumerate(etapas):
        if i == posicion:
            estado = "actual"
        elif posicion != -1 and i < posicion:
            estado = "hecha"
        else:
            estado = "pendiente"
        resultado.append({"clave": clave, "texto": texto, "estado": estado})
    return resultado


@register.inclusion_tag("componentes/_historial.html", takes_context=True)
def historial(context, objeto):
    """Historial al pie de una ficha: `{% historial objeto %}`. No pinta nada si el objeto
    aún no existe o el usuario no puede ver su parte."""
    usuario = context["request"].user
    if objeto is None or objeto.pk is None or not puede_ver_historial(usuario, objeto):
        return {"pagina": None}
    return {"pagina": _historial(objeto, usuario)}


class _MenuModulo(template.Node):
    def __init__(self, titulo, nodelist):
        self.titulo, self.nodelist = titulo, nodelist

    def render(self, context):
        from django.template.loader import render_to_string
        from django.utils.safestring import mark_safe

        from core.menu_modulo import Barra, ancho_logo, repartir

        titulo = str(self.titulo.resolve(context))
        empresa = context.get("empresa")
        selector = context.get("selector_seccion") or {}
        seccion = None
        if selector.get("secciones"):
            elegida = selector.get("elegida")
            seccion = f"{elegida.codigo} · {elegida.nombre}" if elegida else "Todas las secciones"
        usuario = context.get("user")
        nombre = (usuario.get_full_name() or usuario.username) if usuario is not None else ""
        logo = getattr(empresa, "logo", None)
        barra = Barra(empresa=str(empresa or "Gestión de obra"),
                      logo=ancho_logo(getattr(logo, "path", "")) if logo else 0, seccion=seccion,
                      usuario=nombre)  # fmt: skip
        en_barra, desplegables = repartir(self.nodelist.render(context), titulo, barra)
        return render_to_string("componentes/_menu_modulo.html", {
            "titulo": titulo,
            "opciones": [mark_safe(li) for li in en_barra],
            "desplegables": [dict(d, opciones=[mark_safe(li) for li in d["opciones"]])
                             for d in desplegables],
        })  # fmt: skip


@register.simple_tag
def estilos_menu_modulo():
    """Reglas CSS de las anchuras del menú del módulo (en el <style> de base.html)."""
    from django.utils.safestring import mark_safe

    from core.menu_modulo import estilos

    return mark_safe(estilos())


@register.tag
def menu_modulo(parser, token):
    """Menú del módulo en la barra común, con las opciones que no caben en un desplegable «Más»
    (core/menu_modulo.py):

        {% menu_modulo "Presupuestos" %}<li class="nav-item">…</li>…{% endmenu_modulo %}
    """
    partes = token.split_contents()
    if len(partes) != 2:
        raise template.TemplateSyntaxError('Uso: {% menu_modulo "Título" %}…{% endmenu_modulo %}')
    nodelist = parser.parse(("endmenu_modulo",))
    parser.delete_first_token()
    return _MenuModulo(parser.compile_filter(partes[1]), nodelist)
