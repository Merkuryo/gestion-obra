"""Comparativo de ofertas y adjudicación.

- `crear(obra, tipo, seccion, descripcion, actor, lineas_contrato)`: con las líneas de contrato
  elegidas de la sección. Para subcontratas, la cantidad propuesta es lo contratado que aún no
  está asignado a otra subcontrata y el coste estimado, el coste con mis medios de la partida
  del presupuesto; para proveedores se pueden añadir líneas sueltas o de un artículo (coste
  estimado: su tarifa vigente más barata).
- `guardar_oferta(comparativo, tercero, precios, actor)`: alta o cambio de la oferta de un
  tercero con su precio por línea (una línea sin precio = no la oferta).
- `comparar(comparativo)`: por oferta, precio e importe por línea, total, diferencia con el
  coste estimado y con la mejor oferta completa.
- `adjudicar(comparativo, oferta, actor, motivo)`: solo una oferta completa; si no es la más
  barata, con motivo. Subcontratas → contrato de subcontrata en borrador con las líneas, sus
  cantidades y los precios ofertados; proveedores → pedido de compra en borrador.
- `anular(comparativo, actor, motivo)`: mientras esté abierto.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max, Sum
from django.utils import timezone

from core.permisos import puede
from core.unidades import unidad as normalizar
from obras.models import Obra
from obras.numeracion import referencia

from .models import (
    PARTE_DEL_TIPO,
    SUBCONTRATA,
    TIPOS,
    Comparativo,
    LineaComparativo,
    Oferta,
    PrecioOferta,
)

CERO = Decimal("0")


def _exigir(condicion, mensaje):
    if not condicion:
        raise ValidationError(mensaje)


def _r2(valor) -> Decimal:
    return Decimal(valor).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _guardar(objeto, actor, motivo):
    if objeto._state.adding:
        objeto.creado_por = actor
    objeto.modificado_por = actor
    objeto._history_user, objeto._change_reason = actor, motivo[:100]
    objeto.save()
    return objeto


def edita(usuario, obra, tipo) -> bool:
    return puede(usuario, PARTE_DEL_TIPO[tipo], "editar", obra)


def ve(usuario, obra, tipo) -> bool:
    return puede(usuario, PARTE_DEL_TIPO[tipo], "ver", obra)


def ve_importes(usuario, obra, tipo) -> bool:
    return puede(usuario, PARTE_DEL_TIPO[tipo], "ver_importes", obra)


def _asignado_a_otras(linea) -> Decimal:
    from subcontratacion.models import ContratoSubcontrata, LineaSubcontrato

    return (
        (
            LineaSubcontrato.objects.filter(linea=linea)
            .exclude(contrato__estado=ContratoSubcontrata.ANULADO)
            .aggregate(s=Sum("medicion"))["s"]
        )
        or CERO
    )


@transaction.atomic
def crear(obra, tipo, seccion, descripcion, actor, lineas_contrato=()) -> Comparativo:
    obra = Obra.objects.select_for_update().get(pk=obra.pk)
    _exigir(tipo in dict(TIPOS), "Elige si es de subcontratas o de proveedores.")
    if not edita(actor, obra, tipo):
        raise PermissionDenied
    from subcontratacion.servicios import ESTADOS_OBRA_ABIERTA

    _exigir(obra.estado in ESTADOS_OBRA_ABIERTA,
            f"La obra está {obra.get_estado_display().lower()}: no se piden ofertas.")  # fmt: skip
    _exigir((descripcion or "").strip(), "Di qué se pide.")
    lineas = list(
        obra.lineas.filter(pk__in=[getattr(x, "pk", x) for x in lineas_contrato])
        .select_related("partida_origen")
        .order_by("presupuesto__numero", "orden")
    )
    _exigir(len(lineas) == len(set(lineas_contrato)), "Hay líneas que no son de esta obra.")
    _exigir(all(linea.seccion_id == (seccion.pk if seccion else None) for linea in lineas),
            "Todas las líneas tienen que ser de la sección elegida.")  # fmt: skip
    if tipo == SUBCONTRATA:
        _exigir(lineas, "Elige al menos una línea de contrato.")
    orden = (Comparativo.objects.filter(obra=obra).aggregate(m=Max("orden"))["m"] or 0) + 1
    comparativo = Comparativo(obra=obra, seccion=seccion, tipo=tipo, orden=orden,
                              numero=referencia("CO", obra, seccion, orden=orden),
                              descripcion=descripcion.strip()[:255])  # fmt: skip
    _guardar(comparativo, actor, "Abierto")
    for n, linea in enumerate(lineas, 1):
        cantidad = linea.medicion_contratada
        if tipo == SUBCONTRATA:
            cantidad = max(cantidad - _asignado_a_otras(linea), CERO)
        origen = linea.partida_origen
        coste = getattr(origen, "coste_total_ud", None) if tipo == SUBCONTRATA and origen else None
        _guardar(
            LineaComparativo(
                comparativo=comparativo,
                orden=n,
                linea_contrato=linea,
                descripcion=f"{linea.codigo} {linea.descripcion}".strip()[:255],
                unidad=linea.unidad,
                cantidad=cantidad,
                coste_estimado=coste,
            ),
            actor,
            "Línea",
        )
    return comparativo


def _cargar(comparativo) -> Comparativo:
    return Comparativo.objects.select_for_update(of=("self",)).select_related("obra").get(
        pk=comparativo.pk)  # fmt: skip


@transaction.atomic
def anadir_linea(comparativo, actor, descripcion="", unidad="", cantidad=None, articulo=None,
                 linea_contrato=None, coste_estimado=None) -> LineaComparativo:  # fmt: skip
    """Una línea suelta o de un artículo (comparativos de proveedores)."""
    from compras.servicios import comparar_tarifas

    comparativo = _cargar(comparativo)
    if not edita(actor, comparativo.obra, comparativo.tipo):
        raise PermissionDenied
    _exigir(comparativo.abierto, "El comparativo ya no está abierto.")
    _exigir(not comparativo.ofertas.exists(),
            "Ya hay ofertas: no se añaden líneas (abre otro comparativo).")  # fmt: skip
    if articulo is not None:
        descripcion = descripcion or articulo.descripcion
        unidad = unidad or articulo.unidad
        if coste_estimado is None:
            tarifas = comparar_tarifas(articulo)
            coste_estimado = tarifas[0].precio if tarifas else None
    _exigir((descripcion or "").strip(), "Describe la línea.")
    _exigir(cantidad is not None and cantidad > 0, "La cantidad tiene que ser mayor que 0.")
    _exigir(linea_contrato is None or linea_contrato.obra_id == comparativo.obra_id,
            "Esa línea de contrato no es de la obra.")  # fmt: skip
    orden = (comparativo.lineas.aggregate(m=Max("orden"))["m"] or 0) + 1
    return _guardar(LineaComparativo(
        comparativo=comparativo, orden=orden, articulo=articulo, linea_contrato=linea_contrato,
        descripcion=descripcion.strip()[:255], unidad=normalizar(unidad or "ud"),
        cantidad=Decimal(cantidad).quantize(Decimal("0.001")),
        coste_estimado=None if coste_estimado is None else Decimal(coste_estimado)),
        actor, "Línea añadida")  # fmt: skip


@transaction.atomic
def guardar_lineas(comparativo, valores: dict, actor):
    """Cantidad y coste estimado de cada línea ({pk: (cantidad, coste o None)}), mientras esté
    abierto."""
    comparativo = _cargar(comparativo)
    if not edita(actor, comparativo.obra, comparativo.tipo):
        raise PermissionDenied
    _exigir(comparativo.abierto, "El comparativo ya no está abierto.")
    for linea in comparativo.lineas.filter(pk__in=valores):
        cantidad, coste = valores[linea.pk]
        _exigir(cantidad is not None and cantidad > 0,
                f"{linea}: la cantidad tiene que ser mayor que 0.")  # fmt: skip
        _exigir(coste is None or coste >= 0, f"{linea}: el coste no puede ser negativo.")
        cantidad = Decimal(cantidad).quantize(Decimal("0.001"))
        if (linea.cantidad, linea.coste_estimado) != (cantidad, coste):
            linea.cantidad, linea.coste_estimado = cantidad, coste
            _guardar(linea, actor, "Cantidad o coste estimado")


@transaction.atomic
def guardar_oferta(comparativo, tercero, precios: dict, actor, fecha=None,
                   notas: str = "") -> Oferta:  # fmt: skip
    """`precios`: {pk de LineaComparativo: precio o None (no la oferta)}."""
    comparativo = _cargar(comparativo)
    if not edita(actor, comparativo.obra, comparativo.tipo):
        raise PermissionDenied
    _exigir(comparativo.abierto, "El comparativo ya no está abierto.")
    papel = tercero.es_subcontrata if comparativo.tipo == SUBCONTRATA else tercero.es_proveedor
    _exigir(papel and tercero.activo,
            f"Elige un tercero con el papel de {comparativo.tipo} (y sin archivar).")  # fmt: skip
    lineas = {linea.pk: linea for linea in comparativo.lineas.all()}
    _exigir(set(precios) <= set(lineas), "Hay precios de líneas que no son de este comparativo.")
    _exigir(any(p is not None for p in precios.values()), "Escribe al menos un precio.")
    for pk, precio in precios.items():
        _exigir(precio is None or precio >= 0, f"{lineas[pk]}: el precio no puede ser negativo.")
    oferta = Oferta.objects.filter(comparativo=comparativo, tercero=tercero).first()
    nueva = oferta is None
    if nueva:
        oferta = Oferta(comparativo=comparativo, tercero=tercero)
    oferta.fecha = fecha or oferta.fecha or timezone.localdate()
    oferta.notas = (notas or "").strip()[:255]
    _guardar(oferta, actor, "Oferta recibida" if nueva else "Oferta cambiada")
    actuales = {p.linea_id: p for p in oferta.precios.all()}
    for pk, precio in precios.items():
        actual = actuales.get(pk)
        if precio is None:
            if actual is not None:
                actual._history_user, actual._change_reason = actor, "Sin precio"
                actual.delete()
            continue
        precio = Decimal(precio).quantize(Decimal("0.0001"))
        if actual is None:
            _guardar(PrecioOferta(oferta=oferta, linea_id=pk, precio=precio), actor, "Precio")
        elif actual.precio != precio:
            actual.precio = precio
            _guardar(actual, actor, "Precio")
    return oferta


@transaction.atomic
def quitar_oferta(oferta, actor):
    comparativo = _cargar(oferta.comparativo)
    if not edita(actor, comparativo.obra, comparativo.tipo):
        raise PermissionDenied
    _exigir(comparativo.abierto, "El comparativo ya no está abierto.")
    oferta._history_user, oferta._change_reason = actor, "Oferta quitada"
    oferta.delete()


# ── Comparación ────────────────────────────────────────────────────────────────


@dataclass
class Celda:
    precio: Decimal | None
    importe: Decimal | None
    diferencia: Decimal | None  # frente al coste estimado (importe)
    mejor: bool = False  # el precio más bajo de la línea


@dataclass
class FilaOferta:
    oferta: Oferta
    celdas: list
    total: Decimal
    completa: bool
    diferencia_estimado: Decimal | None  # total − coste estimado de las líneas ofertadas
    pct_estimado: Decimal | None
    diferencia_mejor: Decimal | None = None  # frente a la mejor oferta completa
    mejor: bool = False
    avisos: list = field(default_factory=list)  # p. ej., evaluación por debajo del umbral


@dataclass
class Comparacion:
    lineas: list
    estimado_lineas: list  # importe estimado por línea (o None)
    estimado: Decimal | None  # total del coste estimado (de las líneas con coste)
    ofertas: list
    mejor: FilaOferta | None


def comparar(comparativo) -> Comparacion:
    lineas = list(comparativo.lineas.select_related("linea_contrato", "articulo"))
    estimados = [None if linea.coste_estimado is None else _r2(linea.cantidad
                 * linea.coste_estimado) for linea in lineas]  # fmt: skip
    con_estimado = [e for e in estimados if e is not None]
    filas = []
    for oferta in comparativo.ofertas.select_related("tercero").prefetch_related("precios"):
        precios = {p.linea_id: p.precio for p in oferta.precios.all()}
        celdas, total, estimado_ofertado = [], CERO, CERO
        for linea, estimado in zip(lineas, estimados, strict=True):
            precio = precios.get(linea.pk)
            importe = None if precio is None else _r2(linea.cantidad * precio)
            if importe is not None:
                total += importe
                if estimado is not None:
                    estimado_ofertado += estimado
            diferencia = None if importe is None or estimado is None else importe - estimado
            celdas.append(Celda(precio, importe, diferencia))
        completa = all(c.precio is not None for c in celdas)
        hay_estimado = any(c.importe is not None and e is not None
                           for c, e in zip(celdas, estimados, strict=True))  # fmt: skip
        diferencia = total - estimado_ofertado if hay_estimado else None
        pct = (_r2(diferencia / estimado_ofertado * 100)
               if diferencia is not None and estimado_ofertado else None)  # fmt: skip
        filas.append(FilaOferta(oferta, celdas, total, completa, diferencia, pct))
    for i in range(len(lineas)):
        precios = [f.celdas[i].precio for f in filas if f.celdas[i].precio is not None]
        if precios:
            minimo = min(precios)
            for f in filas:
                f.celdas[i].mejor = f.celdas[i].precio == minimo
    completas = [f for f in filas if f.completa]
    mejor = min(completas, key=lambda f: f.total) if completas else None
    if mejor is not None:
        mejor.mejor = True
        for f in completas:
            f.diferencia_mejor = f.total - mejor.total
    from . import avisos

    for f in filas:
        f.avisos = avisos.de_tercero(f.oferta.tercero)
    return Comparacion(lineas, estimados, sum(con_estimado, CERO) if con_estimado else None,
                       filas, mejor)  # fmt: skip


# ── Adjudicación ───────────────────────────────────────────────────────────────


@transaction.atomic
def adjudicar(comparativo, oferta, actor, motivo: str = "") -> Comparativo:
    comparativo = _cargar(comparativo)
    if not edita(actor, comparativo.obra, comparativo.tipo):
        raise PermissionDenied
    _exigir(comparativo.abierto, "El comparativo ya no está abierto.")
    _exigir(oferta.comparativo_id == comparativo.pk, "Esa oferta no es de este comparativo.")
    comparacion = comparar(comparativo)
    fila = next(f for f in comparacion.ofertas if f.oferta.pk == oferta.pk)
    _exigir(fila.completa, "Esa oferta no tiene precio en todas las líneas.")
    motivo = (motivo or "").strip()
    if not fila.mejor:
        _exigir(motivo, "No es la oferta más barata: di por qué se adjudica.")
    if fila.avisos:
        _exigir(motivo, f"{' '.join(fila.avisos)} Di por qué se adjudica igualmente.")
    precios = {linea.pk: celda.precio for linea, celda in zip(comparacion.lineas, fila.celdas,
                                                                strict=True)}  # fmt: skip
    if comparativo.tipo == SUBCONTRATA:
        comparativo.contrato = _contrato(comparativo, oferta, comparacion.lineas, precios, actor)
    else:
        comparativo.pedido = _pedido(comparativo, oferta, comparacion.lineas, precios, actor)
    comparativo.estado = Comparativo.ADJUDICADO
    comparativo.adjudicada = oferta
    comparativo.motivo = motivo[:255]
    _guardar(comparativo, actor, f"Adjudicado a {oferta.tercero}"
             + (f": {motivo}" if motivo else ""))  # fmt: skip
    return comparativo


def _contrato(comparativo, oferta, lineas, precios, actor):
    from subcontratacion import servicios as subcontratacion

    _exigir(
        all(linea.linea_contrato_id for linea in lineas),
        "Para un contrato de subcontrata todas las líneas tienen que ser de contrato.",
    )
    from subcontratacion.models import ContratoSubcontrata

    existente = (ContratoSubcontrata.objects.filter(
        obra=comparativo.obra, seccion=comparativo.seccion, subcontrata=oferta.tercero)
        .exclude(estado=ContratoSubcontrata.ANULADO).first())  # fmt: skip
    asignadas = {}
    if existente is not None:
        # Su contrato en esta obra y sección: en borrador se le añaden las líneas; aprobado,
        # hay que reabrirlo antes (no se cambia un contrato aprobado sin decirlo)
        _exigir(existente.editable, f"{oferta.tercero} ya tiene el contrato {existente} "
                f"{existente.get_estado_display().lower()} en esta obra y sección: reábrelo "
                "para añadirle estas líneas y adjudica después.")  # fmt: skip
        asignadas = {ls.linea_id: (ls.medicion, ls.precio) for ls in existente.lineas.all()}
        repetidas = [str(x.linea_contrato) for x in lineas if x.linea_contrato_id in asignadas]
        _exigir(not repetidas, f"El contrato {existente} ya tiene {', '.join(repetidas)}: "
                "cámbialo en el contrato.")  # fmt: skip
        contrato = existente
    else:
        contrato = subcontratacion.crear_contrato(comparativo.obra, comparativo.seccion,
                                                  oferta.tercero, actor)  # fmt: skip
    for linea in lineas:
        medicion, precio = asignadas.get(linea.linea_contrato_id, (CERO, precios[linea.pk]))
        asignadas[linea.linea_contrato_id] = (medicion + linea.cantidad, precio)
    subcontratacion.guardar_lineas(contrato, asignadas, actor)
    return contrato


def _pedido(comparativo, oferta, lineas, precios, actor):
    from compras import servicios as compras
    from compras.models import LineaPedido

    pedido = compras.crear_pedido(comparativo.obra, oferta.tercero, actor,
                                  notas=f"Del comparativo {comparativo.numero}")  # fmt: skip
    for linea in lineas:
        datos = {"articulo": linea.articulo, "descripcion": linea.descripcion,
                 "unidad": linea.unidad, "cantidad": linea.cantidad,
                 "precio": precios[linea.pk], "linea_contrato": linea.linea_contrato}  # fmt: skip
        if linea.articulo is not None:
            datos["tipo_coste"] = linea.articulo.tipo_coste
        compras.guardar_linea(pedido, LineaPedido(**datos), actor)
    return pedido


@transaction.atomic
def anular(comparativo, actor, motivo: str) -> Comparativo:
    comparativo = _cargar(comparativo)
    if not edita(actor, comparativo.obra, comparativo.tipo):
        raise PermissionDenied
    _exigir(comparativo.abierto, "Solo se anula un comparativo abierto.")
    motivo = (motivo or "").strip()
    _exigir(motivo, "Di por qué se anula.")
    comparativo.estado, comparativo.motivo = Comparativo.ANULADO, motivo[:255]
    return _guardar(comparativo, actor, f"Anulado: {motivo}")


def de_obra(obra, usuario):
    """Los comparativos de la obra que el usuario puede ver (según su tipo)."""
    tipos = [t for t, _ in TIPOS if ve(usuario, obra, t)]
    return Comparativo.objects.filter(obra=obra, tipo__in=tipos).select_related(
        "seccion", "adjudicada__tercero")  # fmt: skip
