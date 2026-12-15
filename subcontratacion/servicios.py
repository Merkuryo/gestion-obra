"""Contratos de subcontrata.

- `crear_contrato(obra, seccion, subcontrata, actor)`: en borrador, con la retención, el
  régimen de IVA y la forma de pago por defecto (`condiciones_por_defecto`).
- `guardar_lineas(contrato, {linea de contrato: (medición, precio)}, actor)`: las líneas
  asignadas (todas o algunas, toda la medición o parte); las que no vienen se quitan. Solo en
  borrador. Asignar más de lo contratado entre todos los contratos avisa, no bloquea.
- `aprobar_contrato` (borrador → aprobado, quien aprueba), `reabrir_contrato` (aprobado →
  borrador con motivo, para ampliarlo; se vuelve a aprobar) y `anular_contrato` (con motivo y
  sin valoradas).
- `resultado(contrato)`: por línea, precio de venta al cliente, coste con mis medios (el del
  presupuesto aceptado) y precio de la subcontrata, con el margen. Solo se enseña a quien ve
  márgenes.

Permisos (parte «subcontratas»): editar = preparar el contrato, aprobar = aprobarlo y
anularlo."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.permisos import puede

from .models import PARTE_CONTRATOS, ContratoSubcontrata, LineaSubcontrato

CERO = Decimal("0")
ESTADOS_OBRA_ABIERTA = ("preparacion", "produccion", "paralizada", "terminada")


def _exigir(condicion, mensaje):
    if not condicion:
        raise ValidationError(mensaje)


def r2(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.01"), ROUND_HALF_UP)


def guardar(objeto, actor, motivo):
    objeto.modificado_por = actor
    objeto._history_user, objeto._change_reason = actor, motivo[:100]
    objeto.save()


def edita(usuario, obra) -> bool:
    return puede(usuario, PARTE_CONTRATOS, "editar", obra)


def nivel_maximo() -> int:
    from empresa.models import Empresa

    empresa = Empresa.actual()
    return empresa.nivel_maximo_subcontratacion if empresa else 3


def aprueba(usuario, obra) -> bool:
    return puede(usuario, PARTE_CONTRATOS, "aprobar", obra)


def condiciones_por_defecto(obra, subcontrata) -> dict:
    """Retención, devolución, forma y plazo de pago: los de las condiciones del tercero «como
    subcontrata» si los tiene y, si no, los de la empresa (la retención y su devolución, las
    de la empresa para las subcontratas). IVA: ISP salvo obra sin ISP."""
    from empresa.models import Empresa

    empresa = Empresa.actual()
    pct = subcontrata.sub_pct_retencion_garantia
    meses = subcontrata.sub_meses_devolucion_retencion
    return {
        "pct_retencion": empresa.pct_retencion_subcontratas if pct is None else pct,
        "meses_devolucion": empresa.meses_devolucion_subcontratas if meses is None else meses,
        "regimen_iva": "general" if obra.sin_isp else "isp",
        "forma_pago": subcontrata.sub_forma_pago or empresa.forma_pago,
        "plazo_pago_dias": subcontrata.sub_plazo_pago_dias or empresa.plazo_pago_dias,
    }  # fmt: skip


@transaction.atomic
def crear_contrato(obra, seccion, subcontrata, actor) -> ContratoSubcontrata:
    if not edita(actor, obra):
        raise PermissionDenied
    _exigir(subcontrata.es_subcontrata and subcontrata.activo,
            "Elige un tercero con el papel de subcontrata (y sin archivar).")  # fmt: skip
    _exigir(obra.estado in ESTADOS_OBRA_ABIERTA,
            f"La obra está {obra.get_estado_display().lower()}: no se subcontrata.")  # fmt: skip
    _exigir(obra.lineas.filter(seccion=seccion).exists(),
            "La obra no tiene líneas de contrato en esa sección.")  # fmt: skip
    existe = ContratoSubcontrata.objects.filter(obra=obra, seccion=seccion,
                                                subcontrata=subcontrata).exclude(
        estado=ContratoSubcontrata.ANULADO)  # fmt: skip
    _exigir(not existe.exists(), "Esa subcontrata ya tiene contrato en esta obra y sección.")
    contrato = ContratoSubcontrata(obra=obra, seccion=seccion, subcontrata=subcontrata,
                                   creado_por=actor,
                                   **condiciones_por_defecto(obra, subcontrata))  # fmt: skip
    guardar(contrato, actor, "Contrato en borrador")
    return contrato


@transaction.atomic
def guardar_nivel_propio(obra, nivel, actor):
    """Nuestro nivel en la cadena de subcontratación de la obra (0 = contratista principal)."""
    from obras.models import Obra

    if not edita(actor, obra):
        raise PermissionDenied
    _exigir(str(nivel).isdigit() and int(nivel) <= 9, "Elige el nivel.")
    obra = Obra.objects.select_for_update().get(pk=obra.pk)
    obra.nivel_propio = int(nivel)
    obra._history_user = actor
    obra._change_reason = "Nivel en la cadena de subcontratación"
    obra.modificado_por = actor
    obra.save(update_fields=["nivel_propio", "modificado_en", "modificado_por"])
    return obra


@transaction.atomic
def guardar_condiciones(contrato, actor) -> ContratoSubcontrata:
    """Guarda los cambios de la cabecera (retención, IVA, pago, notas) hechos en el objeto."""
    actual = ContratoSubcontrata.objects.select_for_update().get(pk=contrato.pk)
    if not edita(actor, actual.obra):
        raise PermissionDenied
    _exigir(actual.editable, "Un contrato aprobado no se cambia.")
    _exigir(Decimal("0") <= contrato.pct_retencion <= 100,
            "La retención va de 0 a 100 %.")  # fmt: skip
    _exigir(contrato.comitente_id is None or (contrato.comitente.obra_id == contrato.obra_id
                                              and contrato.comitente_id != contrato.pk),
            "La subcontrata comitente tiene que ser de esta obra.")  # fmt: skip
    cadena, actual_comitente = {contrato.pk}, contrato.comitente
    while actual_comitente is not None:
        _exigir(actual_comitente.pk not in cadena, "Esa cadena de comitentes vuelve a sí misma.")
        cadena.add(actual_comitente.pk)
        actual_comitente = actual_comitente.comitente
    guardar(contrato, actor, "Condiciones del contrato")
    return contrato


@transaction.atomic
def guardar_datos_libro(contrato, actor) -> ContratoSubcontrata:
    """Guarda los datos del Libro de Subcontratación (objeto, responsable, representante y
    fechas de seguridad) hechos en el objeto: también con el contrato aprobado, no anulado."""
    from .models import CAMPOS_LIBRO

    actual = ContratoSubcontrata.objects.select_for_update().get(pk=contrato.pk)
    if not edita(actor, actual.obra):
        raise PermissionDenied
    _exigir(actual.estado != ContratoSubcontrata.ANULADO, "Un contrato anulado no se cambia.")
    for campo in CAMPOS_LIBRO:
        setattr(actual, campo, getattr(contrato, campo))
    guardar(actual, actor, "Datos del Libro de Subcontratación")
    return actual


@transaction.atomic
def guardar_lineas(contrato, asignadas: dict, actor) -> list[str]:
    """`asignadas`: {pk de LineaContrato: (medición, precio)}. Crea, cambia y quita líneas
    para dejar exactamente esas. Devuelve los avisos (más asignado que contratado)."""
    contrato = ContratoSubcontrata.objects.select_for_update().select_related("obra").get(
        pk=contrato.pk)  # fmt: skip
    if not edita(actor, contrato.obra):
        raise PermissionDenied
    _exigir(contrato.editable, "Un contrato aprobado no se cambia.")
    validas = {
        linea.pk: linea
        for linea in contrato.obra.lineas.filter(seccion=contrato.seccion, pk__in=asignadas)
    }
    _exigir(len(validas) == len(asignadas),
            "Hay líneas que no son de esta obra y sección.")  # fmt: skip
    for pk, (medicion, precio) in asignadas.items():
        _exigir(medicion > 0, f"{validas[pk]}: la medición asignada tiene que ser mayor que 0.")
        _exigir(precio >= 0, f"{validas[pk]}: el precio no puede ser negativo.")
    actuales = {ls.linea_id: ls for ls in contrato.lineas.all()}
    for pk, linea in actuales.items():
        if pk not in asignadas:
            _exigir(
                not linea.mediciones.exists(),
                f"{linea.linea}: ya tiene mediciones en una valorada; no se quita.",
            )
            linea._history_user, linea._change_reason = actor, "Quitada del contrato"
            linea.delete()
    for pk, (medicion, precio) in asignadas.items():
        medicion = Decimal(medicion).quantize(Decimal("0.001"))
        precio = Decimal(precio).quantize(Decimal("0.0001"))
        linea = actuales.get(pk)
        if linea is None:
            linea = LineaSubcontrato(contrato=contrato, linea=validas[pk], medicion=medicion,
                                     precio=precio, creado_por=actor)  # fmt: skip
            guardar(linea, actor, "Asignada a la subcontrata")
        elif (linea.medicion, linea.precio) != (medicion, precio):
            linea.medicion, linea.precio = medicion, precio
            guardar(linea, actor, "Medición o precio")
    return avisos_asignacion(contrato)


def avisos_asignacion(contrato) -> list[str]:
    """Líneas con más medición asignada (entre todos los contratos no anulados) que la
    contratada con el cliente."""
    avisos = []
    pks = list(contrato.lineas.values_list("linea_id", flat=True))
    totales = dict(LineaSubcontrato.objects.filter(linea_id__in=pks).exclude(
        contrato__estado=ContratoSubcontrata.ANULADO).values("linea_id").annotate(
        total=Sum("medicion")).values_list("linea_id", "total"))  # fmt: skip
    for ls in contrato.lineas.select_related("linea"):
        total = totales.get(ls.linea_id, CERO)
        if total > ls.linea.medicion_contratada:
            avisos.append(f"{ls.linea}: entre las subcontratas se asigna {total:f} y con el "
                          f"cliente hay contratado {ls.linea.medicion_contratada:f}.")  # fmt: skip
    return avisos


@transaction.atomic
def aprobar_contrato(contrato, actor) -> ContratoSubcontrata:
    contrato = ContratoSubcontrata.objects.select_for_update().select_related("obra").get(
        pk=contrato.pk)  # fmt: skip
    if not aprueba(actor, contrato.obra):
        raise PermissionDenied
    _exigir(contrato.estado == ContratoSubcontrata.BORRADOR,
            "Solo se aprueba un contrato en borrador.")  # fmt: skip
    _exigir(contrato.lineas.exists(), "Asigna al menos una línea antes de aprobar.")
    sin_precio = [str(ls.linea) for ls in contrato.lineas.select_related("linea")
                  if ls.precio <= 0]  # fmt: skip
    _exigir(not sin_precio, "Falta el precio de: " + "; ".join(sin_precio))
    maximo = nivel_maximo()
    _exigir(contrato.nivel <= maximo,
            f"Sería una subcontrata de nivel {contrato.nivel}: supera el nivel máximo de "
            f"subcontratación ({maximo}).")  # fmt: skip
    contrato.estado = ContratoSubcontrata.APROBADO
    contrato.aprobado_por, contrato.aprobado_en = actor, timezone.now()
    guardar(contrato, actor, "Aprobado")
    return contrato


@transaction.atomic
def anular_contrato(contrato, actor, motivo: str) -> ContratoSubcontrata:
    contrato = ContratoSubcontrata.objects.select_for_update().select_related("obra").get(
        pk=contrato.pk)  # fmt: skip
    if not aprueba(actor, contrato.obra):
        raise PermissionDenied
    _exigir(contrato.estado != ContratoSubcontrata.ANULADO, "El contrato ya está anulado.")
    _exigir(not contrato.valoradas.exists(),
            "El contrato tiene valoradas: no se anula.")  # fmt: skip
    _exigir((motivo or "").strip(), "Di por qué se anula.")
    contrato.estado = ContratoSubcontrata.ANULADO
    contrato.motivo_anulacion = motivo.strip()[:255]
    guardar(contrato, actor, f"Anulado: {motivo.strip()}")
    return contrato


@transaction.atomic
def reabrir_contrato(contrato, actor, motivo: str) -> ContratoSubcontrata:
    """Aprobado → borrador (quien aprueba, con motivo) para ampliarlo o corregirlo; después
    se vuelve a aprobar. No con una valorada abierta: antes se aprueba. Las líneas que ya
    tienen mediciones no se quitan."""
    contrato = ContratoSubcontrata.objects.select_for_update().select_related("obra").get(
        pk=contrato.pk)  # fmt: skip
    if not aprueba(actor, contrato.obra):
        raise PermissionDenied
    _exigir(contrato.estado == ContratoSubcontrata.APROBADO,
            "Solo se reabre un contrato aprobado.")  # fmt: skip
    _exigir(
        not contrato.valoradas.exclude(estado="aprobada").exists(),
        "Tiene una valorada sin aprobar: apruébala antes de reabrir el contrato.",
    )
    _exigir((motivo or "").strip(), "Di por qué se reabre.")
    contrato.estado = ContratoSubcontrata.BORRADOR
    contrato.aprobado_por = contrato.aprobado_en = None
    guardar(contrato, actor, f"Reabierto: {motivo.strip()}")
    return contrato


@transaction.atomic
def cerrar_contrato(contrato, actor) -> ContratoSubcontrata:
    """Aprobado → cerrado (quien aprueba) cuando la subcontrata ha terminado su parte: con su
    última valorada aprobada. Ya no se valora; sigue contando en el Libro, el resultado y las
    retenciones. Después se pide la evaluación."""
    contrato = ContratoSubcontrata.objects.select_for_update().select_related("obra").get(
        pk=contrato.pk)  # fmt: skip
    if not aprueba(actor, contrato.obra):
        raise PermissionDenied
    _exigir(contrato.estado == ContratoSubcontrata.APROBADO,
            "Solo se cierra un contrato aprobado.")  # fmt: skip
    _exigir(contrato.valoradas.exists(),
            "El contrato no tiene valoradas: se cierra cuando la subcontrata ha terminado y "
            "su última valorada está aprobada.")  # fmt: skip
    _exigir(
        not contrato.valoradas.exclude(estado="aprobada").exists(),
        "Tiene una valorada sin aprobar: apruébala antes de cerrar el contrato.",
    )
    contrato.estado = ContratoSubcontrata.CERRADO
    contrato.cerrado_por, contrato.cerrado_en = actor, timezone.now()
    guardar(contrato, actor, "Cerrado: la subcontrata ha terminado")
    return contrato


@transaction.atomic
def reabrir_cierre(contrato, actor, motivo: str) -> ContratoSubcontrata:
    """Cerrado → aprobado (quien aprueba, con motivo), para volver a valorar."""
    contrato = ContratoSubcontrata.objects.select_for_update().select_related("obra").get(
        pk=contrato.pk)  # fmt: skip
    if not aprueba(actor, contrato.obra):
        raise PermissionDenied
    _exigir(contrato.estado == ContratoSubcontrata.CERRADO,
            "Solo se reabre así un contrato cerrado.")  # fmt: skip
    _exigir((motivo or "").strip(), "Di por qué se reabre.")
    contrato.estado = ContratoSubcontrata.APROBADO
    contrato.cerrado_por = contrato.cerrado_en = None
    guardar(contrato, actor, f"Cierre deshecho: {motivo.strip()}")
    return contrato


# ── Resultado de la subcontratación ────────────────────────────────────────────


@dataclass
class FilaResultado:
    linea: LineaSubcontrato
    medicion: Decimal
    precio_venta: Decimal  # el contratado con el cliente
    coste_propio: Decimal | None  # coste por unidad con mis medios (presupuesto aceptado)
    precio_subcontrata: Decimal
    importe_venta: Decimal
    importe_subcontrata: Decimal
    margen: Decimal  # venta − subcontrata
    pct_margen: Decimal | None  # sobre la venta
    ahorro: Decimal | None  # coste con mis medios − subcontrata (por la medición asignada)


@dataclass
class Resultado:
    filas: list
    venta: Decimal
    subcontrata: Decimal
    margen: Decimal
    pct_margen: Decimal | None
    ahorro: Decimal | None


def resultado(contrato) -> Resultado:
    filas = []
    for ls in contrato.lineas.select_related("linea__partida_origen").order_by(
            "linea__presupuesto__numero", "linea__orden"):  # fmt: skip
        venta = r2(ls.medicion * ls.linea.precio)
        coste_sub = r2(ls.medicion * ls.precio)
        origen = ls.linea.partida_origen
        coste_propio = getattr(origen, "coste_total_ud", None) if origen else None
        margen = venta - coste_sub
        filas.append(FilaResultado(
            linea=ls, medicion=ls.medicion, precio_venta=ls.linea.precio,
            coste_propio=coste_propio, precio_subcontrata=ls.precio, importe_venta=venta,
            importe_subcontrata=coste_sub, margen=margen,
            pct_margen=r2(margen / venta * 100) if venta else None,
            ahorro=None if coste_propio is None else r2(ls.medicion * coste_propio) - coste_sub,
        ))  # fmt: skip
    venta = sum((f.importe_venta for f in filas), CERO)
    coste = sum((f.importe_subcontrata for f in filas), CERO)
    ahorros = [f.ahorro for f in filas if f.ahorro is not None]
    return Resultado(
        filas=filas, venta=venta, subcontrata=coste, margen=venta - coste,
        pct_margen=r2((venta - coste) / venta * 100) if venta else None,
        ahorro=sum(ahorros, CERO) if ahorros else None,
    )  # fmt: skip


def lineas_disponibles(contrato) -> list[dict]:
    """Para la pantalla de asignar: todas las líneas de contrato de la obra y sección, con lo
    que ya tiene este contrato y lo asignado a otras subcontratas."""
    propias = {ls.linea_id: ls for ls in contrato.lineas.all()}
    otras = dict(LineaSubcontrato.objects.filter(linea__obra=contrato.obra,
                                                 linea__seccion=contrato.seccion)
                 .exclude(contrato=contrato).exclude(contrato__estado=ContratoSubcontrata.ANULADO)
                 .values("linea_id").annotate(total=Sum("medicion"))
                 .values_list("linea_id", "total"))  # fmt: skip
    from obras.produccion import lineas_de

    return [{"linea": linea, "asignada": propias.get(linea.pk),
             "en_otras": otras.get(linea.pk, CERO)}
            for linea in lineas_de(contrato.obra, contrato.seccion)]  # fmt: skip


def contratos_de(obra):
    return (
        ContratoSubcontrata.objects.filter(obra=obra)
        .select_related("subcontrata", "seccion")
        .order_by("seccion__codigo", "subcontrata__codigo_subcontrata")
    )
