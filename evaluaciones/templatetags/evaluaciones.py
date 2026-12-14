"""{% evaluacion contrato_o_pedido %} en sus fichas y {% evaluaciones_tercero tercero %} en la
del tercero."""

from django import template

from .. import servicios

register = template.Library()


@register.inclusion_tag("evaluaciones/_evaluacion.html", takes_context=True)
def evaluacion(context, objeto):
    usuario = context["request"].user
    es_contrato = servicios._es_contrato(objeto)
    return {
        "evaluacion": servicios.evaluacion_de(objeto),
        "evaluable": servicios.evaluable(objeto),
        "puede": servicios.puede_evaluar(usuario, objeto),
        "url": f"/{'subcontratas' if es_contrato else 'compras/pedidos'}/{objeto.pk}/evaluar/",
    }


@register.inclusion_tag("evaluaciones/_tercero.html")
def evaluaciones_tercero(tercero):
    if tercero is None or not (tercero.es_subcontrata or tercero.es_proveedor):
        return {"resumen": None}
    resumen = servicios.resumen(tercero)
    return {
        "resumen": resumen, "aviso": servicios.aviso(tercero),
        "evaluaciones": tercero.evaluaciones.select_related("obra", "contrato", "pedido")[:20],
    }  # fmt: skip
