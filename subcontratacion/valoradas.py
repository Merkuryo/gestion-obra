"""Valoradas de subcontrata: como la valorada propia (obras/produccion.py), pero sobre lo
asignado en un contrato aprobado y a su precio.

- `abrir_valorada(contrato, actor)`: el periodo que contiene hoy (la primera) o el siguiente
  al de la anterior, con el día de corte de la obra; la medición anterior es la a origen de la
  aprobada anterior. Una sola abierta por contrato.
- `medir`, `revisar`, `devolver`, `aprobar`: borrador → revisada → aprobada (inmutable).
- Avisos (informativos): más medición que la asignada (por encima del % de aviso de la
  línea), medición negativa en el periodo y, sobre todo, **la subcontrata certifica más de lo
  que tú certificas al cliente**: su medición a origen frente a la de tu valorada propia del
  mismo periodo (o, si aún no hay, la última aprobada anterior).

Permisos (parte «valoradas_subcontrata»): crear = medir en borrador, editar = revisar,
aprobar = aprobar."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.permisos import puede
from obras import produccion
from obras.models import Valorada
from obras.numeracion import referencia

from .models import (
    PARTE_VALORADAS_SUB,
    ContratoSubcontrata,
    LineaValoradaSubcontrata,
    ValoradaSubcontrata,
)
from .servicios import _exigir, guardar, r2

CERO = Decimal("0")


def mide(usuario, obra) -> bool:
    return puede(usuario, PARTE_VALORADAS_SUB, "crear", obra)


def revisa(usuario, obra) -> bool:
    return puede(usuario, PARTE_VALORADAS_SUB, "editar", obra)


def aprueba(usuario, obra) -> bool:
    return puede(usuario, PARTE_VALORADAS_SUB, "aprobar", obra)


def numero_documento(valorada) -> str:
    contrato = valorada.contrato
    return referencia("VS", contrato.obra, contrato.seccion, contrato.subcontrata,
                      valorada.numero)  # fmt: skip


@transaction.atomic
def abrir_valorada(contrato, actor, hoy: datetime.date | None = None) -> ValoradaSubcontrata:
    contrato = ContratoSubcontrata.objects.select_for_update().select_related("obra").get(
        pk=contrato.pk)  # fmt: skip
    obra = contrato.obra
    if not mide(actor, obra):
        raise PermissionDenied
    _exigir(contrato.estado == ContratoSubcontrata.APROBADO,
            "Solo se valora un contrato aprobado.")  # fmt: skip
    _exigir(obra.estado in (obra.EN_PREPARACION, obra.EN_PRODUCCION),
            f"La obra está {obra.get_estado_display().lower()}: no se mide.")  # fmt: skip
    _exigir(
        not contrato.valoradas.exclude(estado=ValoradaSubcontrata.APROBADA).exists(),
        "Ya hay una valorada abierta en este contrato: apruébala antes de abrir otra.",
    )
    anterior = contrato.valoradas.order_by("-numero").first()
    corte = produccion.dia_corte(obra)
    if anterior is None:
        desde, hasta = produccion.periodo_que_contiene(hoy or timezone.localdate(), corte)
    else:
        desde, hasta = produccion.periodo_que_contiene(
            anterior.hasta + datetime.timedelta(days=1), corte)  # fmt: skip
    valorada = ValoradaSubcontrata(contrato=contrato, numero=(anterior.numero + 1)
                                   if anterior else 1, desde=desde, hasta=hasta,
                                   creado_por=actor)  # fmt: skip
    guardar(valorada, actor, "Valorada abierta en borrador")
    origen_anterior = {}
    if anterior is not None:
        origen_anterior = dict(anterior.lineas.values_list("linea_id", "medicion_origen"))
    for linea in contrato.lineas.all():
        previa = origen_anterior.get(linea.pk, CERO)
        LineaValoradaSubcontrata(valorada=valorada, linea=linea, medicion_anterior=previa,
                                 medicion_origen=previa, creado_por=actor,
                                 modificado_por=actor).save()  # fmt: skip
    return valorada


def _cargar(valorada):
    return ValoradaSubcontrata.objects.select_for_update().select_related(
        "contrato__obra").get(pk=valorada.pk)  # fmt: skip


def _puede_medir(valorada, actor):
    obra = valorada.contrato.obra
    if valorada.estado == ValoradaSubcontrata.BORRADOR:
        if not (mide(actor, obra) or revisa(actor, obra)):
            raise PermissionDenied
    elif valorada.estado == ValoradaSubcontrata.REVISADA:
        if not revisa(actor, obra):
            raise PermissionDenied
    else:
        raise ValidationError("Una valorada aprobada no se cambia: corrige la medición a origen "
                              "en la del periodo siguiente.")  # fmt: skip


@transaction.atomic
def medir(valorada, mediciones: dict, actor) -> list[str]:
    valorada = _cargar(valorada)
    _puede_medir(valorada, actor)
    for linea in valorada.lineas.select_related("linea__linea").filter(pk__in=mediciones):
        nueva = Decimal(mediciones[linea.pk]).quantize(Decimal("0.001"))
        _exigir(nueva >= 0, f"{linea.linea.linea}: la medición a origen no puede ser negativa.")
        if nueva != linea.medicion_origen:
            linea.medicion_origen = nueva
            guardar(linea, actor, "Medición a origen")
    return avisos(valorada)


@transaction.atomic
def revisar(valorada, actor):
    valorada = _cargar(valorada)
    if not revisa(actor, valorada.contrato.obra):
        raise PermissionDenied
    _exigir(valorada.estado == ValoradaSubcontrata.BORRADOR,
            "Solo se revisa una valorada en borrador.")  # fmt: skip
    valorada.estado = ValoradaSubcontrata.REVISADA
    valorada.revisada_por, valorada.revisada_en = actor, timezone.now()
    guardar(valorada, actor, "Revisada")
    return valorada


@transaction.atomic
def devolver(valorada, actor, motivo: str):
    valorada = _cargar(valorada)
    if not revisa(actor, valorada.contrato.obra):
        raise PermissionDenied
    _exigir(valorada.estado == ValoradaSubcontrata.REVISADA,
            "Solo se devuelve una valorada revisada.")  # fmt: skip
    _exigir((motivo or "").strip(), "Di qué hay que corregir.")
    valorada.estado = ValoradaSubcontrata.BORRADOR
    valorada.revisada_por = valorada.revisada_en = None
    guardar(valorada, actor, f"Devuelta a borrador: {motivo.strip()}")
    return valorada


@transaction.atomic
def aprobar(valorada, actor):
    valorada = _cargar(valorada)
    if not aprueba(actor, valorada.contrato.obra):
        raise PermissionDenied
    _exigir(valorada.estado == ValoradaSubcontrata.REVISADA,
            "Solo se aprueba una valorada revisada.")  # fmt: skip
    totales = calcular(valorada)
    valorada.importe_origen = totales.origen
    valorada.importe_anterior = totales.anterior
    valorada.importe_periodo = totales.periodo
    valorada.estado = ValoradaSubcontrata.APROBADA
    valorada.aprobada_por, valorada.aprobada_en = actor, timezone.now()
    guardar(valorada, actor, "Aprobada")
    return valorada


def importes_en_lista(valoradas):
    """Como en la valorada propia: importe provisional de las que no están aprobadas."""
    for valorada in valoradas:
        valorada.provisional = valorada.importe_origen is None
        if valorada.provisional:
            totales = calcular(valorada)
            valorada.importe_periodo, valorada.importe_origen = totales.periodo, totales.origen
    return valoradas


# ── Cálculo, comparación con la valorada propia y avisos ──────────────────────


def valorada_propia_del_periodo(valorada):
    """La valorada propia de la misma obra y sección cuyo periodo se solapa con el de la
    valorada de subcontrata; si no hay, la última aprobada anterior. None si no hay ninguna."""
    contrato = valorada.contrato
    propias = Valorada.objects.filter(obra=contrato.obra, seccion=contrato.seccion)
    misma = (propias.filter(periodo__desde__lte=valorada.hasta,
                            periodo__hasta__gte=valorada.desde)
             .select_related("periodo").order_by("-numero").first())  # fmt: skip
    if misma is not None:
        return misma
    return (propias.filter(Q(estado=Valorada.APROBADA), periodo__hasta__lt=valorada.desde)
            .select_related("periodo").order_by("-numero").first())  # fmt: skip


MAS_QUE_LA_PROPIA = "La subcontrata certifica más de lo que tú certificas al cliente"


@dataclass
class FilaSub:
    linea: LineaValoradaSubcontrata
    asignada: Decimal
    anterior: Decimal
    periodo: Decimal
    origen: Decimal
    precio: Decimal
    importe_anterior: Decimal
    importe_periodo: Decimal
    importe_origen: Decimal
    pct: Decimal | None
    propia: Decimal | None  # tu medición a origen de la línea en la valorada propia
    aviso: str = ""

    @property
    def mas_que_la_propia(self) -> bool:
        return self.propia is not None and self.origen > self.propia


@dataclass
class TotalesSub:
    filas: list
    asignado: Decimal
    anterior: Decimal
    periodo: Decimal
    origen: Decimal
    propia: Valorada | None
    lineas_de_mas: int

    @property
    def aviso_general(self) -> str:
        if not self.lineas_de_mas:
            return ""
        if self.propia is None:
            return ""
        n = self.lineas_de_mas
        return (
            f"{MAS_QUE_LA_PROPIA} en {n} línea{'s' if n != 1 else ''} (frente a tu "
            f"valorada {self.propia.numero}, {self.propia.periodo})."
        )


def calcular(valorada) -> TotalesSub:
    propia = valorada_propia_del_periodo(valorada)
    medido = {}
    if propia is not None:
        medido = dict(propia.lineas.values_list("linea_id", "medicion_origen"))
    filas = []
    for lv in valorada.lineas.select_related("linea__linea").order_by(
            "linea__linea__presupuesto__numero", "linea__linea__orden"):  # fmt: skip
        ls = lv.linea
        imp_origen = r2(lv.medicion_origen * ls.precio)
        imp_anterior = r2(lv.medicion_anterior * ls.precio)
        fila = FilaSub(
            linea=lv, asignada=ls.medicion, anterior=lv.medicion_anterior,
            periodo=lv.medicion_periodo, origen=lv.medicion_origen, precio=ls.precio,
            importe_anterior=imp_anterior, importe_periodo=imp_origen - imp_anterior,
            importe_origen=imp_origen,
            pct=r2(lv.medicion_origen / ls.medicion * 100) if ls.medicion else None,
            propia=medido.get(ls.linea_id) if propia is not None else None,
        )  # fmt: skip
        textos = []
        if fila.mas_que_la_propia:
            textos.append(f"{MAS_QUE_LA_PROPIA}: {fila.origen:f} a origen frente a "
                          f"{fila.propia:f} en tu valorada.")  # fmt: skip
        limite = ls.medicion * (1 + ls.linea.pct_aviso_exceso / 100)
        if ls.medicion and lv.medicion_origen > limite:
            pct = f"{ls.linea.pct_aviso_exceso.normalize():f}"
            textos.append(f"Supera lo asignado en más de un {pct} %.")
        if lv.medicion_periodo < 0:
            textos.append(produccion.MEDICION_NEGATIVA)
        fila.aviso = " ".join(textos)
        filas.append(fila)
    return TotalesSub(
        filas=filas, asignado=sum((r2(f.asignada * f.precio) for f in filas), CERO),
        anterior=sum((f.importe_anterior for f in filas), CERO),
        periodo=sum((f.importe_periodo for f in filas), CERO),
        origen=sum((f.importe_origen for f in filas), CERO), propia=propia,
        lineas_de_mas=sum(1 for f in filas if f.mas_que_la_propia),
    )  # fmt: skip


def avisos(valorada) -> list[str]:
    totales = calcular(valorada)
    lista = [f"{f.linea.linea.linea}: {f.aviso}" for f in totales.filas if f.aviso]
    if totales.propia is None:
        lista.append("Aún no hay valorada propia de este periodo con la que comparar.")
    return lista
