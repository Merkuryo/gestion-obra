"""Biblioteca de cláusulas: altas, cambios, orden y activación. Las vistas no escriben en los
modelos: todo pasa por aquí, con historial."""

import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max

from .models import CategoriaClausula, Clausula

# Variables que se rellenan solas: nombre → de dónde sale (para la ayuda en pantalla)
VARIABLES = {
    "cliente": "Razón social del cliente del presupuesto",
    "obra": "Nombre de la obra prevista",
    "forma_pago": "Forma y plazo de pago de las condiciones efectivas (empresa → cliente → obra)",
    "jornada_horas": "Jornada de la empresa (Ajustes → Empresa)",
    "recargo_festivos": "Recargo de sábados y festivos de la empresa, con «%»",
    "precio_hora_administracion": "Precio hora de venta por administración del presupuesto",
    "mes_revision_precios": "Mes de revisión de precios de la empresa (Ajustes → Empresa)",
}
PATRON = re.compile(r"\{([^{}\s]*)\}")


def variables_de(texto: str) -> list[str]:
    """Las variables `{nombre}` del texto, en orden y sin repetir."""
    vistas = []
    for nombre in PATRON.findall(texto or ""):
        if nombre not in vistas:
            vistas.append(nombre)
    return vistas


def validar_texto(texto: str, categoria: CategoriaClausula | None) -> str:
    """Texto sin espacios sobrantes; variables conocidas; las coletillas, sin variables."""
    texto = (texto or "").strip()
    if not texto:
        raise ValidationError({"texto": "Escribe el texto de la cláusula."})
    nombres = variables_de(texto)
    if categoria is not None and categoria.es_coletilla and nombres:
        raise ValidationError(
            {
                "texto": "Las cláusulas adicionales son texto libre, sin "
                "variables: quita " + ", ".join(f"{{{n}}}" for n in nombres) + "."
            }
        )
    desconocidas = [n for n in nombres if n not in VARIABLES]
    if desconocidas:
        raise ValidationError({"texto": "Variable desconocida: " + ", ".join(
            f"{{{n}}}" for n in desconocidas) + ". Las que hay: " + ", ".join(
            f"{{{n}}}" for n in VARIABLES) + "."})  # fmt: skip
    if texto.count("**") % 2:
        raise ValidationError({"texto": "Falta cerrar una negrita: los «**» van por parejas."})
    return texto


def _guardar(objeto, usuario, motivo=None):
    if objeto._state.adding:
        objeto.creado_por = usuario
    objeto.modificado_por = usuario
    objeto._history_user = usuario
    if motivo:
        objeto._change_reason = motivo
    objeto.full_clean()
    objeto.save()
    return objeto


@transaction.atomic
def guardar_categoria(categoria: CategoriaClausula, usuario) -> CategoriaClausula:
    if categoria._state.adding and not categoria.orden:
        ultimo = CategoriaClausula.objects.aggregate(m=Max("orden"))["m"] or 0
        categoria.orden = ultimo + 1
    return _guardar(categoria, usuario)


@transaction.atomic
def guardar_clausula(clausula: Clausula, usuario) -> Clausula:
    """Alta o cambio. En el alta va al final de su categoría."""
    clausula.texto = validar_texto(clausula.texto, clausula.categoria)
    if clausula._state.adding or (
        Clausula.objects.filter(pk=clausula.pk).exclude(categoria=clausula.categoria).exists()
    ):
        ultimo = (Clausula.objects.filter(categoria=clausula.categoria)
                  .exclude(pk=clausula.pk).aggregate(m=Max("orden"))["m"])  # fmt: skip
        clausula.orden = (ultimo or 0) + 10
    return _guardar(clausula, usuario)


@transaction.atomic
def activar(clausula: Clausula, activa: bool, usuario) -> Clausula:
    clausula.activa = activa
    return _guardar(clausula, usuario, "Activada" if activa else "Desactivada")


def _hermanos(objeto):
    if isinstance(objeto, Clausula):
        return list(Clausula.objects.select_for_update().filter(categoria=objeto.categoria_id)
                    .order_by("orden", "pk"))  # fmt: skip
    return list(CategoriaClausula.objects.select_for_update().order_by("orden", "pk"))


@transaction.atomic
def mover(objeto, paso: int) -> bool:
    """Sube (−1) o baja (+1) una cláusula dentro de su categoría, o una categoría entre las
    demás. Renumera los hermanos con `update` (el orden no deja historial)."""
    hermanos = _hermanos(objeto)
    i = next(n for n, h in enumerate(hermanos) if h.pk == objeto.pk)
    j = i + paso
    if not 0 <= j < len(hermanos):
        return False
    hermanos[i], hermanos[j] = hermanos[j], hermanos[i]
    modelo = type(objeto)
    paso_orden = 10 if modelo is Clausula else 1
    for n, hermano in enumerate(hermanos, 1):
        if hermano.orden != n * paso_orden:
            modelo.objects.filter(pk=hermano.pk).update(orden=n * paso_orden)
    return True


def biblioteca(seccion=None, solo_activas=False):
    """[(categoría, [cláusulas])] en orden, para la pantalla de la biblioteca."""
    clausulas = Clausula.objects.select_related("categoria", "seccion")
    if solo_activas:
        clausulas = clausulas.filter(activa=True)
    if seccion is not None:
        clausulas = clausulas.filter(seccion__in=[seccion]) | clausulas.filter(seccion=None)
    por_categoria = {}
    for clausula in clausulas:
        por_categoria.setdefault(clausula.categoria_id, []).append(clausula)
    return [(c, por_categoria.get(c.pk, [])) for c in CategoriaClausula.objects.all()]
