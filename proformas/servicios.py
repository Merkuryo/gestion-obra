"""Proformas emitidas a subcontratas y recibidas de clientes (con el cruce y los cobros).

Emitidas (parte «proformas_emitidas»: editar = preparar y marcar facturada o pagada;
aprobar = emitir y anular):
- `preparar_emitida(valorada, actor)`: borrador desde una valorada de subcontrata aprobada,
  con la base del periodo, la retención y el IVA o ISP del contrato.
- `emitir`: número `PF-…` definitivo (correlativo del contrato, nunca reutilizado), fecha,
  importes y datos de la empresa y de la subcontrata congelados, retención acumulada.
- `marcar_facturada(factura)`, `marcar_pagada(fecha)`, `anular(motivo)`.

Recibidas (parte «proformas_recibidas»: crear y editar = todo):
- `propuesta_recibida(obra, seccion)`: valores de partida (periodo y base de tu valorada
  propia, retención e IVA o ISP de las condiciones de la obra).
- `registrar_recibida(...)`: número interno `PR-…` (correlativo por obra y sección) y el del
  cliente; importes los del documento del cliente.
- `cruzar(proforma, valorada, estado, motivo, notas)`: con tu valorada propia del periodo;
  desviación del mes y a origen; el estado del cruce se puede cambiar después.
- `marcar_facturada`, `registrar_cobro` (parciales: cobrada parcialmente → cobrada).

Importes: retención sobre la base imponible; IVA general (el tipo de la obra: 21, 10 o 4 %) o
ISP (sin IVA, con leyenda);
total = base + IVA − retención."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max, Sum
from django.utils import timezone

from core.permisos import puede
from obras.models import Valorada
from obras.numeracion import referencia
from subcontratacion.models import ValoradaSubcontrata

from .models import (
    PARTE_EMITIDAS,
    PARTE_RECIBIDAS,
    Cobro,
    LineaProformaRecibida,
    ProformaEmitida,
    ProformaRecibida,
)

CERO = Decimal("0")


def _exigir(condicion, mensaje):
    if not condicion:
        raise ValidationError(mensaje)


def _r2(valor) -> Decimal:
    return Decimal(valor).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _guardar(objeto, actor, motivo):
    objeto.modificado_por = actor
    objeto._history_user, objeto._change_reason = actor, motivo[:100]
    objeto.save()


def calcular_importes(proforma) -> None:
    """Con la base, el % de retención y el régimen de IVA ya puestos: retención sobre la
    base, IVA (0 con ISP) y total."""
    proforma.base = _r2(proforma.base)
    proforma.retencion = _r2(proforma.base * proforma.pct_retencion / 100)
    if proforma.es_isp:
        proforma.pct_iva = CERO
    proforma.iva = _r2(proforma.base * proforma.pct_iva / 100)
    proforma.total = proforma.base + proforma.iva - proforma.retencion


def pct_iva(regimen: str, obra) -> Decimal:
    """0 con ISP; con IVA general, el tipo de la obra (21, 10 o 4 %)."""
    return CERO if regimen == "isp" else Decimal(obra.tipo_iva)


# ── Emitidas a subcontratas ────────────────────────────────────────────────────


def edita_emitidas(usuario, obra) -> bool:
    return puede(usuario, PARTE_EMITIDAS, "editar", obra)


def emite(usuario, obra) -> bool:
    return puede(usuario, PARTE_EMITIDAS, "aprobar", obra)


@transaction.atomic
def preparar_emitida(valorada, actor) -> ProformaEmitida:
    valorada = ValoradaSubcontrata.objects.select_for_update().select_related(
        "contrato__obra").get(pk=valorada.pk)  # fmt: skip
    contrato = valorada.contrato
    if not edita_emitidas(actor, contrato.obra):
        raise PermissionDenied
    _exigir(valorada.estado == ValoradaSubcontrata.APROBADA,
            "La proforma se hace solo desde una valorada de subcontrata aprobada.")  # fmt: skip
    _exigir(not valorada.proformas.exclude(estado=ProformaEmitida.ANULADA).exists(),
            "Esa valorada ya tiene proforma.")  # fmt: skip
    proforma = ProformaEmitida(
        contrato=contrato, valorada=valorada, base=valorada.importe_periodo or CERO,
        pct_retencion=contrato.pct_retencion, regimen_iva=contrato.regimen_iva,
        pct_iva=pct_iva(contrato.regimen_iva, contrato.obra), creado_por=actor,
    )  # fmt: skip
    calcular_importes(proforma)
    _guardar(proforma, actor, "Proforma en borrador")
    return proforma


def _datos_empresa() -> dict:
    from empresa.models import Empresa

    e = Empresa.actual()
    return {"razon_social": e.razon_social, "nombre": str(e), "cif": e.cif,
            "direccion": e.direccion, "cp": e.cp, "poblacion": e.poblacion,
            "provincia": e.provincia, "telefono": e.telefono, "email": e.email,
            "iban": e.iban, "pie_legal": e.pie_legal}  # fmt: skip


def _datos_tercero(t) -> dict:
    return {"razon_social": t.razon_social, "nif": t.nif, "codigo": t.codigo_subcontrata,
            "direccion": t.direccion, "cp": t.cp, "poblacion": t.poblacion,
            "provincia": t.provincia, "email": t.email, "telefono": t.telefono}  # fmt: skip


def _cargar_emitida(proforma) -> ProformaEmitida:
    return ProformaEmitida.objects.select_for_update(of=("self",)).select_related(
        "contrato__obra__cliente", "contrato__seccion", "contrato__subcontrata",
        "valorada").get(pk=proforma.pk)  # fmt: skip


@transaction.atomic
def emitir(proforma, actor, hoy: datetime.date | None = None) -> ProformaEmitida:
    proforma = _cargar_emitida(proforma)
    contrato = proforma.contrato
    if not emite(actor, contrato.obra):
        raise PermissionDenied
    _exigir(proforma.estado == ProformaEmitida.BORRADOR, "Solo se emite una proforma en borrador.")
    # El correlativo del contrato, bloqueando el contrato para que dos emisiones a la vez no
    # cojan el mismo número
    type(contrato).objects.select_for_update().get(pk=contrato.pk)
    ultimo = contrato.proformas.aggregate(n=Max("orden"))["n"] or 0
    proforma.orden = ultimo + 1
    proforma.numero = referencia("PF", contrato.obra, contrato.seccion, contrato.subcontrata,
                                 proforma.orden)  # fmt: skip
    proforma.fecha = hoy or timezone.localdate()
    proforma.base = proforma.valorada.importe_periodo or CERO
    proforma.pct_iva = pct_iva(proforma.regimen_iva, contrato.obra)
    calcular_importes(proforma)
    proforma.datos_empresa = _datos_empresa()
    proforma.datos_subcontrata = _datos_tercero(contrato.subcontrata)
    anteriores = (contrato.proformas.exclude(pk=proforma.pk)
                  .exclude(estado__in=[ProformaEmitida.BORRADOR, ProformaEmitida.ANULADA])
                  .aggregate(s=Sum("retencion"))["s"]) or CERO  # fmt: skip
    proforma.retencion_acumulada = anteriores + proforma.retencion
    proforma.estado = ProformaEmitida.EMITIDA
    proforma.emitida_por = actor
    _guardar(proforma, actor, f"Emitida con el número {proforma.numero}")
    return proforma


@transaction.atomic
def marcar_facturada_emitida(proforma, actor, factura: str = "") -> ProformaEmitida:
    proforma = _cargar_emitida(proforma)
    if not edita_emitidas(actor, proforma.contrato.obra):
        raise PermissionDenied
    _exigir(proforma.estado == ProformaEmitida.EMITIDA,
            "Solo se marca como facturada una proforma emitida.")  # fmt: skip
    proforma.factura_subcontrata = (factura or "").strip()[:60]
    proforma.estado = ProformaEmitida.FACTURADA
    _guardar(proforma, actor, "Facturada por la subcontrata")
    return proforma


@transaction.atomic
def marcar_pagada(proforma, actor, fecha: datetime.date | None = None) -> ProformaEmitida:
    proforma = _cargar_emitida(proforma)
    if not edita_emitidas(actor, proforma.contrato.obra):
        raise PermissionDenied
    _exigir(proforma.estado == ProformaEmitida.FACTURADA,
            "Solo se paga una proforma facturada por la subcontrata.")  # fmt: skip
    from tesoreria.servicios import bloqueo_pago

    faltan = bloqueo_pago(proforma)
    _exigir(
        not faltan,
        "Pago bloqueado: la documentación de la subcontrata está en rojo ("
        + "; ".join(faltan)
        + "). Solo Gerencia lo levanta, con motivo, en Tesorería.",
    )
    proforma.fecha_pago = fecha or timezone.localdate()
    proforma.estado = ProformaEmitida.PAGADA
    _guardar(proforma, actor, "Pagada")
    return proforma


@transaction.atomic
def anular_emitida(proforma, actor, motivo: str) -> ProformaEmitida:
    proforma = _cargar_emitida(proforma)
    if not emite(actor, proforma.contrato.obra):
        raise PermissionDenied
    _exigir(proforma.estado in (ProformaEmitida.BORRADOR, ProformaEmitida.EMITIDA),
            "Solo se anula una proforma en borrador o emitida (sin facturar).")  # fmt: skip
    _exigir((motivo or "").strip(), "Di por qué se anula.")
    proforma.estado = ProformaEmitida.ANULADA
    proforma.motivo_anulacion = motivo.strip()[:255]
    _guardar(proforma, actor, f"Anulada: {motivo.strip()}")
    return proforma


def emitidas_de(obra):
    return (ProformaEmitida.objects.filter(contrato__obra=obra)
            .select_related("contrato__subcontrata", "contrato__seccion", "valorada")
            .order_by("contrato__seccion__codigo", "contrato__subcontrata__codigo_subcontrata",
                      "-orden", "-pk"))  # fmt: skip


def coste_subcontratas(obra) -> Decimal:
    """Σ base de las proformas emitidas (no borrador ni anuladas): el coste de subcontratas."""
    return (ProformaEmitida.objects.filter(contrato__obra=obra).exclude(
        estado__in=[ProformaEmitida.BORRADOR, ProformaEmitida.ANULADA]).aggregate(
        s=Sum("base"))["s"]) or CERO  # fmt: skip


# ── Recibidas de clientes ──────────────────────────────────────────────────────


def edita_recibidas(usuario, obra) -> bool:
    return puede(usuario, PARTE_RECIBIDAS, "editar", obra)


def valoradas_para_cruce(obra, seccion):
    return (Valorada.objects.filter(obra=obra, seccion=seccion).select_related("periodo")
            .order_by("-numero"))  # fmt: skip


def propuesta_recibida(obra, seccion) -> dict:
    """Valores de partida del alta: la última valorada propia aprobada sin proforma recibida
    (periodo y base), la retención y el IVA o ISP de las condiciones de la obra."""
    from condiciones.servicios import resolver_condicion

    con_proforma = ProformaRecibida.objects.filter(obra=obra, seccion=seccion).values(
        "valorada_id")  # fmt: skip
    valorada = (valoradas_para_cruce(obra, seccion).filter(estado=Valorada.APROBADA)
                .exclude(pk__in=con_proforma).order_by("numero").first())  # fmt: skip
    pct, _ = resolver_condicion(obra, "pct_retencion_garantia")
    regimen, _ = resolver_condicion(obra, "regimen_iva")
    regimen = "general" if obra.sin_isp else (regimen or "isp")
    datos = {"pct_retencion": pct or CERO, "regimen_iva": regimen,
             "pct_iva": pct_iva(regimen, obra), "fecha": timezone.localdate(),
             "valorada": valorada}  # fmt: skip
    if valorada is not None:
        datos.update(desde=valorada.periodo.desde, hasta=valorada.periodo.hasta,
                     base=valorada.importe_periodo or CERO)  # fmt: skip
    return datos


@transaction.atomic
def registrar_recibida(proforma: ProformaRecibida, actor, lineas=()) -> ProformaRecibida:
    """Alta de la proforma del cliente con los datos ya puestos en `proforma` (obra, sección,
    número del cliente, fecha, periodo, base, % retención, régimen y % IVA, PDF). Si viene la
    valorada propia, queda enlazada (el cruce se marca después). `lineas`: detalle por partida
    [(concepto, importe, línea de contrato o None)]."""
    from obras.models import Obra

    obra = Obra.objects.select_for_update().get(pk=proforma.obra_id)
    if not puede(actor, PARTE_RECIBIDAS, "crear", obra):
        raise PermissionDenied
    _exigir(proforma.numero_cliente.strip(), "Escribe el número de la proforma del cliente.")
    _exigir(proforma.desde <= proforma.hasta, "El periodo acaba antes de empezar.")
    _exigir(proforma.base >= 0, "La base no puede ser negativa.")
    if proforma.valorada_id:
        _exigir(proforma.valorada.obra_id == obra.pk
                and proforma.valorada.seccion_id == proforma.seccion_id,
                "La valorada no es de esta obra y sección.")  # fmt: skip
    ultimo = (ProformaRecibida.objects.filter(obra=obra, seccion=proforma.seccion)
              .aggregate(n=Max("orden"))["n"]) or 0  # fmt: skip
    proforma.orden = ultimo + 1
    proforma.numero = referencia("PR", obra, proforma.seccion, orden=proforma.orden)
    calcular_importes(proforma)
    proforma.creado_por = actor
    _guardar(proforma, actor, f"Recibida del cliente ({proforma.numero_cliente})")
    for concepto, importe, linea in lineas:
        LineaProformaRecibida(proforma=proforma, concepto=concepto[:255], importe=_r2(importe),
                              linea=linea, creado_por=actor,
                              modificado_por=actor).save()  # fmt: skip
    return proforma


def _cargar_recibida(proforma) -> ProformaRecibida:
    return ProformaRecibida.objects.select_for_update(of=("self",)).select_related(
        "obra__cliente", "seccion", "valorada__periodo").get(pk=proforma.pk)  # fmt: skip


@transaction.atomic
def cruzar(
    proforma,
    valorada,
    estado: str,
    actor,
    motivo: str = "",
    notas: str = "",
    hoy: datetime.date | None = None,
) -> ProformaRecibida:
    """Enlaza con tu valorada propia del periodo y marca el estado del cruce. Recibida →
    cruzada; después se puede cambiar el estado del cruce (hasta la certificación final)."""
    proforma = _cargar_recibida(proforma)
    if not edita_recibidas(actor, proforma.obra):
        raise PermissionDenied
    _exigir(estado in dict(ProformaRecibida.ESTADOS_CRUCE), "Elige el estado del cruce.")
    from certificacion.servicios import certificada

    _exigir(not certificada(proforma.obra, proforma.seccion),
            "La certificación final de esta sección ya cerró la desviación: el cruce no "
            "cambia.")  # fmt: skip
    _exigir(valorada is not None, "Elige tu valorada del periodo para cruzar.")
    _exigir(valorada.obra_id == proforma.obra_id and valorada.seccion_id == proforma.seccion_id,
            "La valorada no es de esta obra y sección.")  # fmt: skip
    _exigir(valorada.estado == Valorada.APROBADA,
            "Se cruza con una valorada propia aprobada.")  # fmt: skip
    _exigir(estado == ProformaRecibida.CONFORME or (motivo or "").strip(),
            "Di el motivo si el cruce no es conforme.")  # fmt: skip
    proforma.valorada = valorada
    proforma.estado_cruce = estado
    proforma.motivo_cruce = (motivo or "").strip()[:255]
    proforma.notas_cruce = (notas or "").strip()
    if estado != ProformaRecibida.CONFORME:
        proforma.fecha_conformidad = None
    elif proforma.fecha_conformidad is None:
        proforma.fecha_conformidad = hoy or timezone.localdate()
    if proforma.estado == ProformaRecibida.RECIBIDA:
        proforma.estado = ProformaRecibida.CRUZADA
    _guardar(proforma, actor, f"Cruce: {dict(ProformaRecibida.ESTADOS_CRUCE)[estado]}")
    return proforma


@transaction.atomic
def marcar_facturada_recibida(
    proforma, actor, numero_factura: str = "", fecha: datetime.date | None = None
) -> ProformaRecibida:
    proforma = _cargar_recibida(proforma)
    if not edita_recibidas(actor, proforma.obra):
        raise PermissionDenied
    _exigir(proforma.estado == ProformaRecibida.CRUZADA,
            "Solo se factura una proforma ya cruzada con tu valorada.")  # fmt: skip
    proforma.numero_factura = (numero_factura or "").strip()[:60]
    proforma.fecha_factura = fecha or timezone.localdate()
    proforma.estado = ProformaRecibida.FACTURADA
    _guardar(proforma, actor, "Facturada")
    return proforma


def cobrado(proforma) -> Decimal:
    return proforma.cobros.aggregate(s=Sum("importe"))["s"] or CERO


@transaction.atomic
def registrar_cobro(
    proforma, importe, actor, fecha: datetime.date | None = None, nota: str = ""
) -> Cobro:
    proforma = _cargar_recibida(proforma)
    if not edita_recibidas(actor, proforma.obra):
        raise PermissionDenied
    _exigir(proforma.estado in (ProformaRecibida.FACTURADA, ProformaRecibida.COBRADA_PARCIAL),
            "Los cobros se apuntan en una proforma facturada.")  # fmt: skip
    importe = _r2(importe)
    _exigir(importe > 0, "El cobro tiene que ser mayor que 0.")
    pendiente = proforma.total - cobrado(proforma)
    _exigir(importe <= pendiente,
            f"El cobro supera lo pendiente ({pendiente:.2f} €).".replace(".", ","))  # fmt: skip
    cobro = Cobro(proforma=proforma, importe=importe, fecha=fecha or timezone.localdate(),
                  nota=(nota or "").strip()[:255], creado_por=actor)  # fmt: skip
    _guardar(cobro, actor, "Cobro")
    completo = importe == pendiente
    proforma.estado = (ProformaRecibida.COBRADA if completo
                       else ProformaRecibida.COBRADA_PARCIAL)  # fmt: skip
    _guardar(proforma, actor, "Cobrada" if completo else "Cobro parcial")
    return cobro


# ── Desviación ─────────────────────────────────────────────────────────────────


@dataclass
class Desviacion:
    valorado_mes: Decimal | None  # importe del periodo de tu valorada
    reconocido_mes: Decimal  # base de la proforma del cliente
    mes: Decimal | None  # valorado − reconocido (+ el cliente reconoce menos)
    valorado_origen: Decimal
    reconocido_origen: Decimal
    origen: Decimal


def desviacion(proforma) -> Desviacion:
    """Del mes: lo valorado en tu valorada del periodo frente a la base de la proforma. A
    origen (obra y sección, hasta el periodo de la proforma): lo aprobado a origen en tu
    última valorada aprobada frente a la suma de las proformas recibidas."""
    valorada = proforma.valorada
    valorado_mes = valorada.importe_periodo if valorada else None
    propias = Valorada.objects.filter(obra=proforma.obra, seccion=proforma.seccion,
                                      estado=Valorada.APROBADA,
                                      periodo__hasta__lte=proforma.hasta)  # fmt: skip
    ultima = propias.order_by("-numero").first()
    valorado_origen = (ultima.importe_origen or CERO) if ultima else CERO
    reconocido_origen = (ProformaRecibida.objects.filter(
        obra=proforma.obra, seccion=proforma.seccion, hasta__lte=proforma.hasta)
        .aggregate(s=Sum("base"))["s"]) or CERO  # fmt: skip
    return Desviacion(
        valorado_mes=valorado_mes, reconocido_mes=proforma.base,
        mes=None if valorado_mes is None else valorado_mes - proforma.base,
        valorado_origen=valorado_origen, reconocido_origen=reconocido_origen,
        origen=valorado_origen - reconocido_origen,
    )  # fmt: skip


def recibidas_de(obra):
    return (ProformaRecibida.objects.filter(obra=obra).select_related("seccion", "valorada")
            .order_by("seccion__codigo", "-orden"))  # fmt: skip


def facturado(obra) -> Decimal:
    """Σ base de las proformas recibidas: lo reconocido por el cliente."""
    return ProformaRecibida.objects.filter(obra=obra).aggregate(s=Sum("base"))["s"] or CERO
