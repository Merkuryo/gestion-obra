"""Producción de la obra: periodos y valorada propia por sección.

- `abrir_valorada(obra, seccion, actor)`: abre el periodo siguiente (el que contiene hoy si es
  el primero; si no, el que sigue al último) y su valorada en borrador con todas las líneas de
  contrato de la sección; la medición anterior es la a origen de la aprobada anterior. La
  primera valorada pasa la obra de «en preparación» a «en producción».
- `medir(valorada, {linea: medición a origen}, actor)`: solo en borrador (quien mide) o
  revisada (quien revisa).
- `revisar`, `aprobar`, `devolver`: borrador → revisada → aprobada; aprobada no cambia y
  cierra el periodo. Devolver (revisada → borrador) es para que el jefe de obra corrija.
- Más medición que la contratada (por encima del % de aviso de la línea) o menos al terminar:
  avisos informativos, nunca bloquean.

Permisos (parte «valoradas»): crear = medir en borrador (jefe de obra, en sus obras), editar
= revisar (oficina técnica), aprobar = aprobar (Gerencia)."""

from __future__ import annotations

import calendar
import datetime
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.permisos import puede

from .models import PARTE_VALORADAS, LineaContrato, LineaValorada, Obra, Periodo, Valorada

CERO = Decimal("0")


def _exigir(condicion, mensaje):
    if not condicion:
        raise ValidationError(mensaje)


def _r2(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.01"), ROUND_HALF_UP)


def _guardar(objeto, actor, motivo):
    objeto.modificado_por = actor
    objeto._history_user, objeto._change_reason = actor, motivo[:100]
    objeto.save()


def mide(usuario, obra) -> bool:
    return puede(usuario, PARTE_VALORADAS, "crear", obra)


def revisa(usuario, obra) -> bool:
    return puede(usuario, PARTE_VALORADAS, "editar", obra)


def aprueba(usuario, obra) -> bool:
    return puede(usuario, PARTE_VALORADAS, "aprobar", obra)


# ── Periodos ───────────────────────────────────────────────────────────────────


def _corte(anio: int, mes: int, dia: int | None) -> datetime.date:
    ultimo = calendar.monthrange(anio, mes)[1]
    return datetime.date(anio, mes, min(dia or ultimo, ultimo))


def _mes_siguiente(anio: int, mes: int) -> tuple[int, int]:
    return (anio + 1, 1) if mes == 12 else (anio, mes + 1)


def periodo_que_contiene(fecha: datetime.date, dia_corte: int | None):
    """(desde, hasta) del periodo de producción que contiene `fecha`: acaba el día de corte
    (o el último del mes si el mes es más corto, o sin día de corte) y empieza el día después
    del corte anterior."""
    hasta = _corte(fecha.year, fecha.month, dia_corte)
    if fecha > hasta:
        hasta = _corte(*_mes_siguiente(fecha.year, fecha.month), dia_corte)
    anio, mes = (hasta.year - 1, 12) if hasta.month == 1 else (hasta.year, hasta.month - 1)
    desde = _corte(anio, mes, dia_corte) + datetime.timedelta(days=1)
    return desde, hasta


def dia_corte(obra) -> int | None:
    from condiciones.servicios import resolver_condicion

    valor, _ = resolver_condicion(obra, "dia_corte_certificacion")
    return valor


# ── Valoradas ──────────────────────────────────────────────────────────────────


def lineas_de(obra, seccion):
    return LineaContrato.objects.filter(obra=obra, seccion=seccion).order_by(
        "presupuesto__numero", "orden")  # fmt: skip


def secciones_de(obra) -> list:
    """Las secciones con líneas de contrato (None = sin sección)."""
    from empresa.models import Seccion

    pks = set(obra.lineas.values_list("seccion_id", flat=True))
    secciones = list(Seccion.objects.filter(pk__in=pks - {None}).order_by("codigo"))
    return secciones + ([None] if None in pks else [])


@transaction.atomic
def abrir_valorada(obra, seccion, actor, hoy: datetime.date | None = None) -> Valorada:
    obra = Obra.objects.select_for_update().get(pk=obra.pk)
    if not mide(actor, obra):
        raise PermissionDenied
    _exigir(obra.estado in (Obra.EN_PREPARACION, Obra.EN_PRODUCCION),
            f"La obra está {obra.get_estado_display().lower()}: no se mide.")  # fmt: skip
    lineas = list(lineas_de(obra, seccion))
    _exigir(lineas, "La obra no tiene líneas de contrato en esa sección.")
    abierto = Periodo.objects.filter(obra=obra, seccion=seccion, estado=Periodo.ABIERTO)
    _exigir(
        not abierto.exists(),
        "Ya hay una valorada abierta en esta sección: apruébala antes de abrir otra.",
    )
    anterior = (Valorada.objects.filter(obra=obra, seccion=seccion)
                .select_related("periodo").order_by("-numero").first())  # fmt: skip
    corte = dia_corte(obra)
    if anterior is None:
        desde, hasta = periodo_que_contiene(hoy or timezone.localdate(), corte)
    else:
        desde, hasta = periodo_que_contiene(
            anterior.periodo.hasta + datetime.timedelta(days=1), corte)  # fmt: skip
    periodo = Periodo(obra=obra, seccion=seccion, desde=desde, hasta=hasta, creado_por=actor)
    _guardar(periodo, actor, "Periodo abierto")
    numero = (anterior.numero + 1) if anterior else 1
    valorada = Valorada(obra=obra, seccion=seccion, periodo=periodo, numero=numero,
                        creado_por=actor)  # fmt: skip
    _guardar(valorada, actor, "Valorada abierta en borrador")
    origen_anterior = {}
    if anterior is not None:
        origen_anterior = dict(anterior.lineas.values_list("linea_id", "medicion_origen"))
    for linea in lineas:
        previa = origen_anterior.get(linea.pk, CERO)
        LineaValorada(valorada=valorada, linea=linea, medicion_anterior=previa,
                      medicion_origen=previa, creado_por=actor,
                      modificado_por=actor).save()  # fmt: skip
    if obra.estado == Obra.EN_PREPARACION:
        obra.estado = Obra.EN_PRODUCCION
        _guardar(obra, actor, f"En producción: primera valorada ({periodo})")
    return valorada


def _puede_medir(valorada, actor):
    if valorada.estado == Valorada.BORRADOR:
        if not (mide(actor, valorada.obra) or revisa(actor, valorada.obra)):
            raise PermissionDenied
    elif valorada.estado == Valorada.REVISADA:
        if not revisa(actor, valorada.obra):
            raise PermissionDenied
    else:
        raise ValidationError("Una valorada aprobada no se cambia: corrige la medición a origen "
                              "en la del periodo siguiente.")  # fmt: skip


@transaction.atomic
def medir(valorada, mediciones: dict, actor) -> list[str]:
    """Guarda la medición a origen de las líneas ({pk de LineaValorada: Decimal}). Devuelve
    los avisos (exceso o medición negativa en el periodo; informativos)."""
    valorada = Valorada.objects.select_for_update().select_related("obra").get(pk=valorada.pk)
    _puede_medir(valorada, actor)
    for linea in valorada.lineas.select_related("linea").filter(pk__in=mediciones):
        nueva = Decimal(mediciones[linea.pk]).quantize(Decimal("0.001"))
        _exigir(nueva >= 0, f"{linea.linea}: la medición a origen no puede ser negativa.")
        if nueva != linea.medicion_origen:
            linea.medicion_origen = nueva
            _guardar(linea, actor, "Medición a origen")
    return avisos(valorada)


@transaction.atomic
def revisar(valorada, actor) -> Valorada:
    valorada = Valorada.objects.select_for_update().select_related("obra").get(pk=valorada.pk)
    if not revisa(actor, valorada.obra):
        raise PermissionDenied
    _exigir(valorada.estado == Valorada.BORRADOR, "Solo se revisa una valorada en borrador.")
    valorada.estado = Valorada.REVISADA
    valorada.revisada_por, valorada.revisada_en = actor, timezone.now()
    _guardar(valorada, actor, "Revisada")
    return valorada


@transaction.atomic
def devolver(valorada, actor, motivo: str) -> Valorada:
    """Revisada → borrador, con motivo, para que quien mide corrija."""
    valorada = Valorada.objects.select_for_update().select_related("obra").get(pk=valorada.pk)
    if not revisa(actor, valorada.obra):
        raise PermissionDenied
    _exigir(valorada.estado == Valorada.REVISADA, "Solo se devuelve una valorada revisada.")
    _exigir((motivo or "").strip(), "Di qué hay que corregir.")
    valorada.estado = Valorada.BORRADOR
    valorada.revisada_por = valorada.revisada_en = None
    _guardar(valorada, actor, f"Devuelta a borrador: {motivo.strip()}")
    return valorada


def importes_en_lista(valoradas):
    """Para las listas: a las valoradas sin aprobar (sin importes congelados) les pone el
    importe provisional calculado ahora (sin guardarlo) y `provisional = True`."""
    for valorada in valoradas:
        valorada.provisional = valorada.importe_origen is None
        if valorada.provisional:
            totales = calcular(valorada)
            valorada.importe_periodo, valorada.importe_origen = totales.periodo, totales.origen
    return valoradas


@transaction.atomic
def aprobar(valorada, actor) -> Valorada:
    """Revisada → aprobada: los importes se congelan y el periodo se cierra."""
    valorada = Valorada.objects.select_for_update().select_related("obra", "periodo").get(
        pk=valorada.pk)  # fmt: skip
    if not aprueba(actor, valorada.obra):
        raise PermissionDenied
    _exigir(valorada.estado == Valorada.REVISADA, "Solo se aprueba una valorada revisada.")
    totales = calcular(valorada)
    valorada.importe_origen = totales.origen
    valorada.importe_anterior = totales.anterior
    valorada.importe_periodo = totales.periodo
    valorada.estado = Valorada.APROBADA
    valorada.aprobada_por, valorada.aprobada_en = actor, timezone.now()
    _guardar(valorada, actor, "Aprobada")  # el importe va en sus campos (con su permiso)
    periodo = valorada.periodo
    periodo.estado = Periodo.CERRADO
    _guardar(periodo, actor, f"Cerrado al aprobar la valorada {valorada.numero}")
    return valorada


# ── Cálculo y avisos ───────────────────────────────────────────────────────────


MEDICION_NEGATIVA = "Medición negativa en el periodo: corrige un exceso anterior."


@dataclass
class FilaValorada:
    linea: LineaValorada
    contratada: Decimal
    anterior: Decimal
    periodo: Decimal
    origen: Decimal
    precio: Decimal
    importe_anterior: Decimal
    importe_periodo: Decimal
    importe_origen: Decimal
    pct: Decimal | None  # ejecutado a origen sobre lo contratado
    diferencia: Decimal  # origen − contratada (+ más, − menos)
    aviso: str = ""


@dataclass
class Totales:
    filas: list
    contratado: Decimal
    anterior: Decimal
    periodo: Decimal
    origen: Decimal


def calcular(valorada) -> Totales:
    """Por línea: contratado, anterior, periodo y a origen (medición e importe), % y diferencia.
    El importe de cada línea es medición × precio contratado redondeado a céntimos."""
    filas = []
    for lv in valorada.lineas.select_related("linea").order_by("linea__presupuesto__numero",
                                                               "linea__orden"):  # fmt: skip
        linea = lv.linea
        imp_origen = _r2(lv.medicion_origen * linea.precio)
        imp_anterior = _r2(lv.medicion_anterior * linea.precio)
        contratada = linea.medicion_contratada
        pct = _r2(lv.medicion_origen / contratada * 100) if contratada else None
        fila = FilaValorada(
            linea=lv, contratada=contratada, anterior=lv.medicion_anterior,
            periodo=lv.medicion_periodo, origen=lv.medicion_origen, precio=linea.precio,
            importe_anterior=imp_anterior, importe_periodo=imp_origen - imp_anterior,
            importe_origen=imp_origen, pct=pct, diferencia=lv.medicion_origen - contratada,
        )  # fmt: skip
        limite = contratada * (1 + linea.pct_aviso_exceso / 100)
        avisos_fila = []
        if contratada and lv.medicion_origen > limite:
            pct = f"{linea.pct_aviso_exceso.normalize():f}"
            avisos_fila.append(
                f"Supera lo contratado en más de un {pct} %: se certifica igual al "
                "precio contratado; revisa o tramita un precio contradictorio."
            )
        if lv.medicion_periodo < 0:
            avisos_fila.append(MEDICION_NEGATIVA)
        fila.aviso = " ".join(avisos_fila)
        filas.append(fila)
    return Totales(
        filas=filas, contratado=sum((f.linea.linea.importe for f in filas), CERO),
        anterior=sum((f.importe_anterior for f in filas), CERO),
        periodo=sum((f.importe_periodo for f in filas), CERO),
        origen=sum((f.importe_origen for f in filas), CERO),
    )  # fmt: skip


def avisos(valorada) -> list[str]:
    return [f"{f.linea.linea}: {f.aviso}" for f in calcular(valorada).filas if f.aviso]


def resumen_obra(obra) -> dict:
    """Contadores para la ficha: valoradas (y en borrador o revisadas), periodos abiertos e
    importe aprobado a origen por sección."""
    valoradas = Valorada.objects.filter(obra=obra)
    aprobadas = {}
    for v in valoradas.filter(estado=Valorada.APROBADA).order_by("seccion_id", "numero"):
        aprobadas[v.seccion_id] = v.importe_origen or CERO
    return {
        "valoradas": valoradas.count(),
        "pendientes": valoradas.exclude(estado=Valorada.APROBADA).count(),
        "aprobado_origen": sum(aprobadas.values(), CERO),
    }


def produccion_por_linea(obra) -> list[dict]:
    """Por línea de contrato: contratado, ejecutado a origen (la última valorada aprobada; y la
    que está en curso, si la hay), % y diferencia (+ más, − menos)."""
    aprobada, en_curso = {}, {}
    for lv in (LineaValorada.objects.filter(valorada__obra=obra)
               .select_related("valorada").order_by("valorada__numero")):  # fmt: skip
        destino = aprobada if lv.valorada.estado == Valorada.APROBADA else en_curso
        destino[lv.linea_id] = lv.medicion_origen
    filas = []
    for linea in obra.lineas.select_related("presupuesto", "seccion").order_by(
            "seccion__codigo", "presupuesto__numero", "orden"):  # fmt: skip
        origen = aprobada.get(linea.pk, CERO)
        contratada = linea.medicion_contratada
        filas.append({
            "linea": linea, "contratada": contratada, "origen": origen,
            "en_curso": en_curso.get(linea.pk),
            "pct": _r2(origen / contratada * 100) if contratada else None,
            "diferencia": origen - contratada,
            "importe_origen": _r2(origen * linea.precio),
            "exceso": contratada and origen > contratada * (1 + linea.pct_aviso_exceso / 100),
        })  # fmt: skip
    return filas
