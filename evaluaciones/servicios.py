"""Evaluar una subcontrata o un proveedor al terminar su trabajo en la obra:
- un contrato de subcontrata cerrado (ha terminado su parte), o aprobado con la obra terminada
  o después (liquidada, en garantía, cerrada): ya no queda trabajo por hacer;
- un pedido recibido o cerrado.
Una por contrato o pedido, que se puede corregir (queda en el historial). Evalúa quien edita
los contratos (subcontratas) o los pedidos (compras) en esa obra."""

from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Avg, Count
from django.utils import timezone

from core.permisos import puede

from .models import CRITERIOS, Evaluacion

OBRA_TERMINADA = ("terminada", "liquidada", "garantia", "cerrada")


def _es_contrato(objeto) -> bool:
    from subcontratacion.models import ContratoSubcontrata

    return isinstance(objeto, ContratoSubcontrata)


def tercero_de(objeto):
    return objeto.subcontrata if _es_contrato(objeto) else objeto.proveedor


def evaluable(objeto) -> bool:
    if _es_contrato(objeto):
        return objeto.estado == objeto.CERRADO or (
            objeto.estado == objeto.APROBADO and objeto.obra.estado in OBRA_TERMINADA
        )
    return objeto.estado in (objeto.RECIBIDO, objeto.CERRADO)


def puede_evaluar(usuario, objeto) -> bool:
    parte = "subcontratas" if _es_contrato(objeto) else "compras"
    return puede(usuario, parte, "editar", objeto.obra)


def evaluacion_de(objeto) -> Evaluacion | None:
    campo = "contrato" if _es_contrato(objeto) else "pedido"
    return Evaluacion.objects.filter(**{campo: objeto}).first()


@transaction.atomic
def evaluar(objeto, notas: dict, actor, comentario: str = "", fecha=None) -> Evaluacion:
    """`notas`: {calidad, plazo, documentacion, precio}: enteros de 1 a 5."""
    if not puede_evaluar(actor, objeto):
        raise PermissionDenied
    if not evaluable(objeto):
        raise ValidationError(
            "Se evalúa al terminar: el contrato cerrado (o aprobado con la obra terminada), o "
            "el pedido recibido."
        )
    faltan = [nombre for clave, nombre in CRITERIOS if notas.get(clave) not in range(1, 6)]
    if faltan:
        raise ValidationError(f"Puntúa de 1 a 5: {', '.join(faltan).lower()}.")
    evaluacion = evaluacion_de(objeto)
    nueva = evaluacion is None
    if nueva:
        campo = "contrato" if _es_contrato(objeto) else "pedido"
        evaluacion = Evaluacion(tercero=tercero_de(objeto), obra=objeto.obra, **{campo: objeto})
    for clave, _ in CRITERIOS:
        setattr(evaluacion, clave, notas[clave])
    evaluacion.nota = (comentario or "").strip()[:255]
    evaluacion.fecha = fecha or evaluacion.fecha or timezone.localdate()
    evaluacion.full_clean()
    evaluacion._history_user = actor
    evaluacion._change_reason = "Evaluada" if nueva else "Evaluación corregida"
    evaluacion.save()
    return evaluacion


@dataclass
class Resumen:
    numero: int
    media: Decimal | None
    criterios: list  # [(nombre, media)]


def _r2(valor) -> Decimal | None:
    return None if valor is None else Decimal(valor).quantize(Decimal("0.01"))


def resumen(tercero) -> Resumen:
    datos = Evaluacion.objects.filter(tercero=tercero).aggregate(
        n=Count("pk"), **{c: Avg(c) for c, _ in CRITERIOS})  # fmt: skip
    criterios = [(nombre, _r2(datos[c])) for c, nombre in CRITERIOS]
    media = _r2(sum(v for _, v in criterios) / len(CRITERIOS)) if datos["n"] else None
    return Resumen(datos["n"], media, criterios)


def umbral() -> Decimal:
    from empresa.models import Empresa

    empresa = Empresa.actual()
    return empresa.umbral_evaluacion if empresa else Decimal("3.00")


def aviso(tercero) -> str | None:
    """Texto del aviso si su media está por debajo del umbral de la empresa."""
    r = resumen(tercero)
    limite = umbral()
    if r.media is None or r.media >= limite:
        return None
    from django.utils.formats import number_format

    return (f"{tercero}: evaluación media {number_format(r.media, 2)} sobre 5 en "
            f"{r.numero} {'obra' if r.numero == 1 else 'obras'}, por debajo de "
            f"{number_format(limite, 2)}.")  # fmt: skip


def pendientes(obra) -> list:
    """Contratos y pedidos de la obra que ya se pueden evaluar y no se han evaluado."""
    from compras.models import PedidoCompra
    from subcontratacion.models import ContratoSubcontrata

    estados = [ContratoSubcontrata.CERRADO]
    if obra.estado in OBRA_TERMINADA:
        estados.append(ContratoSubcontrata.APROBADO)
    lista = list(
        ContratoSubcontrata.objects.filter(
            obra=obra, estado__in=estados, evaluacion__isnull=True
        ).select_related("subcontrata")
    )
    lista += list(PedidoCompra.objects.filter(
        obra=obra, estado__in=[PedidoCompra.RECIBIDO, PedidoCompra.CERRADO],
        evaluacion__isnull=True).select_related("proveedor"))  # fmt: skip
    return lista
