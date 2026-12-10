"""Las cláusulas de cada versión del presupuesto: copia de la biblioteca (o propias), que se
editan, quitan y reordenan sin tocar la biblioteca. Solo con la versión abierta."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, Q
from simple_history.utils import bulk_create_with_history

from .models import CategoriaClausula, Clausula, ClausulaPresupuesto
from .servicios import validar_texto


def por_defecto(presupuesto):
    """Las de la biblioteca que se proponen: activas, por defecto, generales o de su sección,
    para todos los presupuestos o para su tipo. Las coletillas por defecto, siempre."""
    seccion = Q(seccion=None) | Q(seccion_id=presupuesto.seccion_id)
    tipo = Q(tipo_presupuesto="") | Q(tipo_presupuesto=presupuesto.tipo)
    return (Clausula.objects.filter(activa=True, por_defecto=True, categoria__activa=True)
            .filter(seccion, tipo).select_related("categoria"))  # fmt: skip


def _bloquear(version):
    from presupuestos.servicios import _bloquear as bloquear

    return bloquear(version)


def _guardar(objeto, actor, motivo=None):
    if objeto._state.adding:
        objeto.creado_por = actor
    objeto.modificado_por = actor
    objeto._history_user = actor
    if motivo:
        objeto._change_reason = motivo[:100]
    objeto.full_clean()
    objeto.save()
    return objeto


def _siguiente_orden(version, categoria_id):
    ultimo = (ClausulaPresupuesto.objects.filter(version=version, categoria_id=categoria_id)
              .aggregate(m=Max("orden"))["m"])  # fmt: skip
    return (ultimo or 0) + 10


@transaction.atomic
def proponer(version, actor) -> int:
    """Añade las cláusulas por defecto que la versión aún no lleva. Devuelve cuántas."""
    version = _bloquear(version)
    ya = set(ClausulaPresupuesto.objects.filter(version=version)
             .exclude(clausula=None).values_list("clausula_id", flat=True))  # fmt: skip
    n = 0
    for clausula in por_defecto(version.presupuesto):
        if clausula.pk in ya:
            continue
        _guardar(ClausulaPresupuesto(version=version, clausula=clausula,
                                     categoria=clausula.categoria, texto=clausula.texto,
                                     orden=_siguiente_orden(version, clausula.categoria_id)),
                 actor, "Por defecto de la biblioteca")  # fmt: skip
        n += 1
    return n


@transaction.atomic
def anadir(
    version,
    actor,
    *,
    clausula: Clausula | None = None,
    categoria: CategoriaClausula | None = None,
    texto: str = "",
) -> ClausulaPresupuesto:
    """Añade una de la biblioteca (activa) o una propia de esta versión."""
    version = _bloquear(version)
    if clausula is not None:
        if not clausula.activa:
            raise ValidationError("Esa cláusula está desactivada en la biblioteca.")
        categoria, texto, motivo = clausula.categoria, clausula.texto, "De la biblioteca"
    else:
        if categoria is None:
            raise ValidationError({"categoria": "Elige la categoría."})
        motivo = "Propia del presupuesto"
    texto = validar_texto(texto, categoria)
    return _guardar(ClausulaPresupuesto(version=version, clausula=clausula, categoria=categoria,
                                        texto=texto,
                                        orden=_siguiente_orden(version, categoria.pk)),
                    actor, motivo)  # fmt: skip


@transaction.atomic
def guardar(cp: ClausulaPresupuesto, actor) -> ClausulaPresupuesto:
    """Cambia el texto en el presupuesto (la biblioteca no cambia)."""
    _bloquear(cp.version)
    cp.texto = validar_texto(cp.texto, cp.categoria)
    return _guardar(cp, actor, "Editada en el presupuesto")


@transaction.atomic
def quitar(cp: ClausulaPresupuesto, actor):
    _bloquear(cp.version)
    cp._history_user, cp._change_reason = actor, "Quitada del presupuesto"
    cp.delete()


@transaction.atomic
def mover(cp: ClausulaPresupuesto, paso: int) -> bool:
    """Sube (−1) o baja (+1) dentro de su categoría. El orden no deja historial."""
    _bloquear(cp.version)
    hermanos = list(ClausulaPresupuesto.objects.select_for_update()
                    .filter(version=cp.version_id, categoria=cp.categoria_id)
                    .order_by("orden", "pk"))  # fmt: skip
    i = next(n for n, h in enumerate(hermanos) if h.pk == cp.pk)
    j = i + paso
    if not 0 <= j < len(hermanos):
        return False
    hermanos[i], hermanos[j] = hermanos[j], hermanos[i]
    for n, hermano in enumerate(hermanos, 1):
        if hermano.orden != n * 10:
            ClausulaPresupuesto.objects.filter(pk=hermano.pk).update(orden=n * 10)
    return True


def copiar(origen, destino, actor, motivo: str):
    """Las cláusulas de una versión a otra (versión nueva, duplicado): el texto que se editaba,
    sin el resuelto al enviar (la versión nueva no se ha enviado)."""
    copias = [ClausulaPresupuesto(version=destino, clausula_id=c.clausula_id,
                                  categoria_id=c.categoria_id, texto=c.texto, orden=c.orden,
                                  creado_por=actor, modificado_por=actor)
              for c in ClausulaPresupuesto.objects.filter(version=origen)]  # fmt: skip
    bulk_create_with_history(copias, ClausulaPresupuesto, default_user=actor,
                             default_change_reason=motivo[:100])  # fmt: skip
    return len(copias)


def de_la_version(version):
    """[(categoría, [cláusulas de la versión])] en el orden de las categorías, sin las vacías."""
    por_categoria = {}
    for cp in ClausulaPresupuesto.objects.filter(version=version).select_related(
        "categoria", "clausula"
    ):
        por_categoria.setdefault(cp.categoria_id, (cp.categoria, []))[1].append(cp)
    return [por_categoria[c.pk] for c in CategoriaClausula.objects.all() if c.pk in por_categoria]


def para_la_oferta(version):
    """[(categoría, [texto])] para el anexo de la oferta: el texto guardado al enviar o, si no
    se ha enviado, resuelto con los datos de ahora (lo que falta queda entre llaves)."""
    from .resolver import resolver, valores

    grupos = de_la_version(version)
    tabla = None
    salida = []
    for categoria, clausulas in grupos:
        textos = []
        for cp in clausulas:
            if version.fecha_envio and cp.texto_resuelto:
                textos.append(cp.texto_resuelto)
                continue
            if tabla is None:
                tabla = valores(version.presupuesto)
            textos.append(resolver(cp.texto, tabla)[0])
        salida.append((categoria, textos))
    return salida
