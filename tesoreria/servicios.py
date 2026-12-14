"""Pagos y tesorería, calculados al vuelo:

- Cobros: lo pendiente de cobrar de cada proforma recibida del cliente (total − cobrado), que
  vence a la fecha de la que cuenta el plazo (la proforma, nuestra factura o la conformidad,
  según las condiciones de la obra, el cliente o la empresa) + el plazo de pago y, con días de
  pago fijos, el siguiente de ellos. Sin esa fecha todavía, provisional desde la proforma.
- Pagos: las proformas emitidas a subcontratas sin pagar (emitidas o ya facturadas), que vencen
  a su fecha + plazo del contrato (o el de la subcontrata, o el de la empresa); y las facturas de
  proveedor sin pagar, a su vencimiento.
- Bloqueos: no se paga a una subcontrata con su documentación en rojo (la de la empresa en la
  CAE) salvo que Gerencia lo levante con motivo para esa proforma; ni una factura de proveedor
  con diferencias sin aceptar.
- Retenciones de garantía pendientes de devolver: las que nos retiene el cliente (a cobrar) y
  las que retenemos a las subcontratas (a pagar), con la fecha de devolución: el final de la
  obra (real o, si no, previsto) + los meses de devolución.
- Tesorería prevista: cobros, pagos y saldo por semanas o por meses; lo vencido sin cobrar ni
  pagar va aparte, al principio.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.permisos import puede

from .models import PARTE_TESORERIA, LevantamientoBloqueo

CERO = Decimal("0")
COBRO, PAGO = "cobro", "pago"
MESES_DEVOLUCION = 12  # sin condición: un año desde el final de la obra


@dataclass
class Vencimiento:
    tipo: str  # cobro o pago
    fecha: datetime.date
    importe: Decimal
    concepto: str
    tercero: object
    obra: object = None
    url: str = ""
    bloqueo: list = field(default_factory=list)  # [texto] por qué no se puede pagar
    levantado: str = ""  # motivo, si Gerencia levantó el bloqueo
    proforma_emitida: object = None
    nota: str = ""  # aclaración del vencimiento (p. ej., provisional)

    @property
    def vencido(self) -> bool:
        return self.fecha < timezone.localdate()


def _sin_fijos(dias) -> str:
    from condiciones.models import SIN_DIAS_FIJOS

    return "" if dias in (None, SIN_DIAS_FIJOS) else dias


def _empresa():
    from empresa.models import Empresa

    return Empresa.actual()


@dataclass
class CobroPrevisto:
    fecha: datetime.date
    provisional: bool  # aún no hay la fecha de la que cuenta el plazo
    nota: str


def cobro_previsto(proforma) -> CobroPrevisto:
    """Cuándo vence el cobro de una proforma recibida: la fecha que digan las condiciones de
    la obra («el plazo cuenta desde»: la proforma, nuestra factura o la conformidad del cruce;
    heredadas de la obra, el cliente o la empresa) + el plazo de pago y, después, el siguiente
    día de pago fijo. Si esa fecha aún no existe (sin facturar o sin cruce conforme), se cuenta
    desde la de la proforma y el vencimiento es provisional."""
    from condiciones.models import BASES_COMPUTO
    from condiciones.servicios import cadena, fecha_vencimiento, resolver_condicion

    niveles = cadena(proforma.obra)
    plazo, _ = resolver_condicion(proforma.obra, "plazo_pago_dias", niveles)
    dias, _ = resolver_condicion(proforma.obra, "dias_pago_fijos", niveles)
    base, _ = resolver_condicion(proforma.obra, "base_computo", niveles)
    base = base or "proforma"
    desde = {"factura": proforma.fecha_factura,
             "conformidad": proforma.fecha_conformidad}.get(base, proforma.fecha)  # fmt: skip
    nombre = dict(BASES_COMPUTO).get(base, "Fecha de la proforma").lower()
    provisional = desde is None
    if provisional:
        desde = proforma.fecha
        nota = (
            f"Cuenta desde la {nombre.removeprefix('fecha de la ')}, que aún no hay: "
            "provisional, contado desde la fecha de la proforma."
        )
    else:
        nota = f"Cuenta desde la {nombre.removeprefix('fecha de la ')}."
    return CobroPrevisto(fecha_vencimiento(desde, plazo, _sin_fijos(dias)), provisional, nota)


def vence_cobro(proforma) -> datetime.date:
    return cobro_previsto(proforma).fecha


def vence_pago(proforma) -> datetime.date:
    from condiciones.servicios import fecha_vencimiento

    contrato, empresa = proforma.contrato, _empresa()
    subcontrata = contrato.subcontrata
    plazo = next((p for p in (contrato.plazo_pago_dias, subcontrata.sub_plazo_pago_dias,
                              empresa.plazo_pago_dias if empresa else None)
                  if p is not None), None)  # fmt: skip
    dias = subcontrata.sub_dias_pago_fijos or (empresa.dias_pago_fijos if empresa else "")
    return fecha_vencimiento(proforma.fecha or timezone.localdate(), plazo, _sin_fijos(dias))


def bloqueo_documentacion(subcontrata, dia: datetime.date | None = None) -> list[str]:
    """Lo que tiene en rojo la documentación de la subcontrata (vacío: se le puede pagar)."""
    from cae import servicios as cae

    semaforo = cae.semaforo(subcontrata, dia)
    return list(semaforo.faltan) if semaforo.color == cae.ROJO else []


def bloqueo_pago(proforma, dia: datetime.date | None = None) -> list[str]:
    """Por qué no se puede pagar esta proforma a la subcontrata (vacío: se puede): su
    documentación en rojo, salvo que Gerencia lo haya levantado para ella."""
    if LevantamientoBloqueo.objects.filter(proforma=proforma).exists():
        return []
    return bloqueo_documentacion(proforma.contrato.subcontrata, dia)


def puede_levantar(usuario) -> bool:
    return puede(usuario, PARTE_TESORERIA, "aprobar")


@transaction.atomic
def levantar_bloqueo(proforma, actor, motivo: str) -> LevantamientoBloqueo:
    if not puede_levantar(actor):
        raise PermissionDenied
    motivo = (motivo or "").strip()
    if not motivo:
        raise ValidationError("Di por qué se paga con la documentación en rojo.")
    faltan = bloqueo_pago(proforma)
    if not faltan:
        raise ValidationError("El pago de esa proforma no está bloqueado.")
    levantamiento = LevantamientoBloqueo(proforma=proforma, motivo=motivo[:255], faltaba=faltan,
                                         levantado_por=actor, creado_por=actor,
                                         modificado_por=actor)  # fmt: skip
    levantamiento._history_user = actor
    levantamiento._change_reason = f"Bloqueo levantado: {motivo}"[:100]
    levantamiento.save()
    return levantamiento


# ── Vencimientos ───────────────────────────────────────────────────────────────


def cobros() -> list[Vencimiento]:
    from django.urls import reverse

    from proformas.models import ProformaRecibida
    from proformas.servicios import cobrado

    resultado = []
    pendientes = (ProformaRecibida.objects.exclude(estado=ProformaRecibida.COBRADA)
                  .select_related("obra__cliente").prefetch_related("cobros"))  # fmt: skip
    for proforma in pendientes:
        importe = proforma.total - cobrado(proforma)
        if importe <= 0:
            continue
        previsto = cobro_previsto(proforma)
        resultado.append(Vencimiento(
            COBRO, previsto.fecha, importe,
            f"Proforma {proforma.numero} (del cliente {proforma.numero_cliente})",
            proforma.obra.cliente, proforma.obra,
            reverse("proformas:recibida", args=[proforma.pk]),
            nota="Provisional: " + previsto.nota if previsto.provisional else ""))  # fmt: skip
    return resultado


def pagos(dia: datetime.date | None = None) -> list[Vencimiento]:
    from django.urls import reverse

    from compras.models import FacturaProveedor
    from proformas.models import ProformaEmitida

    resultado = []
    sin_pagar = (ProformaEmitida.EMITIDA, ProformaEmitida.FACTURADA)
    emitidas = ProformaEmitida.objects.filter(estado__in=sin_pagar).select_related(
        "contrato__obra", "contrato__subcontrata", "levantamiento")  # fmt: skip
    documentacion = {}
    for proforma in emitidas:
        subcontrata = proforma.contrato.subcontrata
        if subcontrata.pk not in documentacion:
            documentacion[subcontrata.pk] = bloqueo_documentacion(subcontrata, dia)
        levantado = getattr(proforma, "levantamiento", None)
        url = reverse("proformas:emitida", args=[proforma.pk])
        resultado.append(Vencimiento(
            PAGO, vence_pago(proforma), proforma.total, f"Proforma {proforma.numero}",
            subcontrata, proforma.contrato.obra, url,
            bloqueo=[] if levantado else documentacion[subcontrata.pk],
            levantado=levantado.motivo if levantado else "",
            proforma_emitida=proforma))  # fmt: skip
    facturas = (FacturaProveedor.objects.exclude(estado=FacturaProveedor.PAGADA)
                .select_related("proveedor"))  # fmt: skip
    for factura in facturas:
        bloqueo = (["Diferencias con pedidos o albaranes sin aceptar"]
                   if factura.estado == FacturaProveedor.DIFERENCIAS else [])  # fmt: skip
        resultado.append(Vencimiento(
            PAGO, factura.vencimiento or factura.fecha, factura.total,
            f"Factura {factura.numero}", factura.proveedor, None,
            reverse("compras:factura", args=[factura.pk]), bloqueo=bloqueo))  # fmt: skip
    return resultado


def vencimientos(usuario, dia: datetime.date | None = None) -> list[Vencimiento]:
    """Cobros y pagos pendientes por fecha (los que el usuario puede ver)."""
    lista = []
    if puede(usuario, "proformas_recibidas", "ver_importes"):
        lista += cobros()
    lista += [v for v in pagos(dia)
              if puede(usuario, "facturas_proveedor" if v.obra is None else "proformas_emitidas",
                       "ver_importes")]  # fmt: skip
    return sorted(lista, key=lambda v: (v.fecha, v.tipo, v.concepto))


# ── Retenciones ────────────────────────────────────────────────────────────────


@dataclass
class Retencion:
    tipo: str  # cobro (nos la retiene el cliente) o pago (la retenemos a la subcontrata)
    obra: object
    tercero: object
    importe: Decimal  # lo que falta por devolver
    devolucion: datetime.date | None  # None: hasta que la obra tenga fecha de final
    seccion: object = None
    contrato: object = None
    provisional: bool = True  # sin certificación final: cuenta desde el final de la obra
    retenido: Decimal = CERO
    devuelto: Decimal = CERO


def _mas_meses(dia, meses):
    from cae.servicios import sumar_meses

    return sumar_meses(dia, meses) if dia else None


def retenciones(obra=None, con_devueltas: bool = False) -> list[Retencion]:
    """Retenciones de garantía pendientes de devolver (con `con_devueltas`, también las ya
    devueltas del todo), por obra y sección (las del cliente) y por contrato (las de las
    subcontratas). La devolución cuenta desde la certificación final de la sección o, mientras
    no la haya, desde el final de la obra (provisional)."""
    from django.db.models import Sum

    from certificacion import servicios as cf
    from condiciones.servicios import resolver_condicion
    from empresa.models import Seccion
    from obras.models import Obra
    from proformas.models import ProformaEmitida, ProformaRecibida
    from subcontratacion.models import ContratoSubcontrata

    lista = []
    recibidas = ProformaRecibida.objects.all()
    if obra is not None:
        recibidas = recibidas.filter(obra=obra)
    por_obra = (recibidas.values("obra", "seccion").annotate(total=Sum("retencion"))
                .filter(total__gt=0))  # fmt: skip
    obras = Obra.objects.select_related("cliente").in_bulk([f["obra"] for f in por_obra])
    secciones = Seccion.objects.in_bulk([f["seccion"] for f in por_obra if f["seccion"]])
    for fila in por_obra:
        la_obra, seccion = obras[fila["obra"]], secciones.get(fila["seccion"])
        devuelto = cf.devuelto_cliente(la_obra, seccion)
        falta = fila["total"] - devuelto
        if falta <= 0 and not con_devueltas:
            continue
        meses, _ = resolver_condicion(la_obra, "meses_devolucion_retencion")
        base, provisional = cf.fecha_base(la_obra, seccion)
        lista.append(Retencion(COBRO, la_obra, la_obra.cliente, falta,
                               _mas_meses(base, MESES_DEVOLUCION if meses is None else meses),
                               seccion=seccion, provisional=provisional,
                               retenido=fila["total"], devuelto=devuelto))  # fmt: skip
    fuera = (ProformaEmitida.BORRADOR, ProformaEmitida.ANULADA)
    emitidas = ProformaEmitida.objects.exclude(estado__in=fuera)
    if obra is not None:
        emitidas = emitidas.filter(contrato__obra=obra)
    por_contrato = (emitidas.values("contrato").annotate(total=Sum("retencion"))
                    .filter(total__gt=0))  # fmt: skip
    contratos = ContratoSubcontrata.objects.select_related(
        "obra", "subcontrata", "seccion"
    ).in_bulk([f["contrato"] for f in por_contrato])
    for fila in por_contrato:
        contrato = contratos[fila["contrato"]]
        devuelto = cf.devuelto_contrato(contrato)
        falta = fila["total"] - devuelto
        if falta <= 0 and not con_devueltas:
            continue
        base, provisional = cf.fecha_base(contrato.obra, contrato.seccion)
        lista.append(Retencion(PAGO, contrato.obra, contrato.subcontrata, falta,
                               _mas_meses(base, contrato.meses_devolucion),
                               seccion=contrato.seccion, contrato=contrato,
                               provisional=provisional, retenido=fila["total"],
                               devuelto=devuelto))  # fmt: skip
    return sorted(lista, key=lambda r: (r.devolucion or datetime.date.max, r.tipo))


# ── Tesorería prevista ─────────────────────────────────────────────────────────


@dataclass
class Periodo:
    nombre: str
    desde: datetime.date | None
    hasta: datetime.date | None
    cobros: Decimal = CERO
    pagos: Decimal = CERO
    acumulado: Decimal = CERO

    @property
    def saldo(self) -> Decimal:
        return self.cobros - self.pagos


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]  # fmt: skip


def _periodos(hoy, por, cuantos) -> list[Periodo]:
    periodos = [Periodo("Vencido", None, hoy - datetime.timedelta(days=1))]
    if por == "mes":
        inicio = hoy
        for _ in range(cuantos):
            siguiente = (inicio.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
            periodos.append(Periodo(f"{MESES[inicio.month - 1]} {inicio.year}", inicio,
                                    siguiente - datetime.timedelta(days=1)))  # fmt: skip
            inicio = siguiente
    else:
        lunes = hoy - datetime.timedelta(days=hoy.weekday())
        for n in range(cuantos):
            desde = max(hoy, lunes + datetime.timedelta(weeks=n))
            hasta = lunes + datetime.timedelta(weeks=n, days=6)
            periodos.append(Periodo(f"Semana del {lunes + datetime.timedelta(weeks=n):%d/%m}",
                                    desde, hasta))  # fmt: skip
    periodos.append(Periodo("Después", periodos[-1].hasta + datetime.timedelta(days=1), None))
    return periodos


def prevision(lista: list[Vencimiento], hoy: datetime.date | None = None, por: str = "semana",
              cuantos: int = 8) -> list[Periodo]:  # fmt: skip
    """Cobros, pagos, saldo y acumulado de cada periodo desde hoy."""
    hoy = hoy or timezone.localdate()
    periodos = _periodos(hoy, por, cuantos)
    for v in lista:
        for periodo in periodos:
            if ((periodo.desde is None or v.fecha >= periodo.desde)
                    and (periodo.hasta is None or v.fecha <= periodo.hasta)):  # fmt: skip
                if v.tipo == COBRO:
                    periodo.cobros += v.importe
                else:
                    periodo.pagos += v.importe
                break
    acumulado = CERO
    for periodo in periodos:
        acumulado += periodo.saldo
        periodo.acumulado = acumulado
    return periodos
