"""Compras: artículos y tarifas, pedidos por obra, albaranes contra pedido, facturas del
proveedor contra albaranes y el cuadre a tres bandas. Las vistas llaman aquí.

Cuadre a tres bandas, por línea del pedido: lo pedido (cantidad y precio), lo recibido (suma de
los albaranes) y lo facturado (cantidad y precio de las facturas). Diferencias que se marcan:
- en cantidad: lo facturado de un albarán no es lo recibido en él;
- en precio: el precio facturado no es el del pedido.
Una factura sin diferencias queda conforme sola; con diferencias, «con diferencias» hasta que
quien aprueba las facturas las acepta con motivo (y, mientras, no se paga).

Coste de compras de una obra (entra en su resultado): cada línea de albarán, por lo facturado
si ya está en una factura y, si no, por su cantidad al precio del pedido; por tipo de coste.

Permisos: artículos y tarifas, la parte «banco»; pedidos y albaranes, «compras» (por obra;
pedir y cambiar pedidos = «editar», registrar albaranes = «crear»);
facturas, «facturas_proveedor» (aprobar = aceptar diferencias).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.permisos import puede
from core.unidades import unidad as normalizar

from .models import (
    CERO,
    MAQUINARIA,
    MATERIAL,
    OTROS,
    PARTE_BANCO,
    PARTE_COMPRAS,
    PARTE_FACTURAS,
    Albaran,
    Articulo,
    Contador,
    FacturaProveedor,
    LineaAlbaran,
    LineaFactura,
    LineaPedido,
    PedidoCompra,
    TarifaProveedor,
)

ESTADOS_OBRA_ABIERTA = ("preparacion", "produccion", "paralizada", "terminada")
R2, R3, R4 = Decimal("0.01"), Decimal("0.001"), Decimal("0.0001")


def _exigir(condicion, mensaje):
    if not condicion:
        raise ValidationError(mensaje)


def _guardar(objeto, actor, motivo=""):
    objeto.modificado_por = actor
    if objeto._state.adding:
        objeto.creado_por = actor
    objeto._history_user = actor
    if motivo:
        objeto._change_reason = motivo[:100]
    objeto.full_clean()
    objeto.save()
    return objeto


def _permiso(actor, parte, accion, obra=None):
    if not puede(actor, parte, accion, obra):
        raise PermissionDenied


# ── Artículos y tarifas ────────────────────────────────────────────────────────


@transaction.atomic
def guardar_articulo(articulo: Articulo, actor) -> Articulo:
    _permiso(actor, PARTE_BANCO, "editar")
    articulo.unidad = normalizar(articulo.unidad)
    if articulo.unidad_compra:
        articulo.unidad_compra = normalizar(articulo.unidad_compra)
    _exigir(not articulo.unidad_compra or articulo.factor_compra,
            "Con unidad de compra, di cuántas unidades trae cada una.")  # fmt: skip
    return _guardar(articulo, actor)


@transaction.atomic
def guardar_tarifa(tarifa: TarifaProveedor, actor) -> TarifaProveedor:
    """Una tarifa nueva cierra la anterior del mismo artículo y proveedor (sin fin) el día
    antes de empezar."""
    _permiso(actor, PARTE_BANCO, "editar")
    _exigir(tarifa.proveedor.es_proveedor, "Ese tercero no es proveedor.")
    _exigir(tarifa.precio >= 0, "El precio no puede ser negativo.")
    _exigir(tarifa.hasta is None or tarifa.hasta >= tarifa.desde, "Termina antes de empezar.")
    otras = TarifaProveedor.objects.filter(articulo=tarifa.articulo, proveedor=tarifa.proveedor)
    if tarifa.pk:
        otras = otras.exclude(pk=tarifa.pk)
    for otra in otras.filter(desde__lt=tarifa.desde, hasta__isnull=True):
        otra.hasta = tarifa.desde - datetime.timedelta(days=1)
        _guardar(otra, actor, "Cerrada por una tarifa nueva")
    solape = otras.filter(desde__lte=tarifa.hasta or datetime.date.max).filter(
        Q(hasta__isnull=True) | Q(hasta__gte=tarifa.desde))  # fmt: skip
    _exigir(not solape.exists(), "Se solapa con otra tarifa de ese proveedor para el artículo.")
    tarifa.precio = Decimal(tarifa.precio).quantize(R4)
    return _guardar(tarifa, actor)


def precio_tarifa(articulo, proveedor, dia: datetime.date | None = None) -> Decimal | None:
    """El precio vigente del artículo con ese proveedor ese día (o None)."""
    dia = dia or timezone.localdate()
    vigentes = TarifaProveedor.objects.filter(articulo=articulo, proveedor=proveedor,
                                              desde__lte=dia)  # fmt: skip
    tarifa = vigentes.filter(Q(hasta__isnull=True) | Q(hasta__gte=dia)).order_by("-desde").first()
    return tarifa.precio if tarifa else None


def comparar_tarifas(articulo, dia: datetime.date | None = None) -> list:
    """Las tarifas vigentes del artículo, de la más barata a la más cara (comparativo)."""
    dia = dia or timezone.localdate()
    vigentes = (TarifaProveedor.objects.filter(articulo=articulo, desde__lte=dia)
                .filter(Q(hasta__isnull=True) | Q(hasta__gte=dia))
                .select_related("proveedor").order_by("precio"))  # fmt: skip
    return list(vigentes)


# ── Condiciones del proveedor ──────────────────────────────────────────────────


def condiciones_proveedor(proveedor) -> dict:
    """Forma, plazo y días de pago: las del tercero como proveedor y, si no tiene, las de la
    empresa."""
    from condiciones.models import SIN_DIAS_FIJOS
    from empresa.models import Empresa

    empresa = Empresa.actual()
    dias = proveedor.prov_dias_pago_fijos or (empresa.dias_pago_fijos if empresa else "")
    return {
        "forma_pago": proveedor.prov_forma_pago or (empresa.forma_pago if empresa else ""),
        "plazo_pago_dias": proveedor.prov_plazo_pago_dias
        if proveedor.prov_plazo_pago_dias is not None
        else (empresa.plazo_pago_dias if empresa else None),
        "dias_pago_fijos": "" if dias in (None, SIN_DIAS_FIJOS) else dias,
    }  # fmt: skip


# ── Pedidos ────────────────────────────────────────────────────────────────────


def _numerar(fecha: datetime.date) -> str:
    serie = f"PC-{fecha.year}"
    contador, _ = Contador.objects.select_for_update().get_or_create(serie=serie)
    contador.ultimo += 1
    contador.save(update_fields=["ultimo"])
    return f"{serie}-{contador.ultimo:04d}"


@transaction.atomic
def crear_pedido(obra, proveedor, actor, fecha: datetime.date | None = None,
                 notas: str = "") -> PedidoCompra:  # fmt: skip
    _permiso(actor, PARTE_COMPRAS, "editar", obra)
    _exigir(proveedor.es_proveedor and proveedor.activo,
            "Elige un tercero con el papel de proveedor (y sin archivar).")  # fmt: skip
    estado = obra.get_estado_display().lower()
    _exigir(obra.estado in ESTADOS_OBRA_ABIERTA, f"La obra está {estado}: no se compra para ella.")
    pedido = PedidoCompra(obra=obra, proveedor=proveedor, fecha=fecha or timezone.localdate(),
                          notas=(notas or "").strip())  # fmt: skip
    return _guardar(pedido, actor, "Pedido en borrador")


def _cargar(pedido) -> PedidoCompra:
    return PedidoCompra.objects.select_for_update().select_related("obra", "proveedor").get(
        pk=pedido.pk)  # fmt: skip


@transaction.atomic
def guardar_linea(pedido, linea: LineaPedido, actor) -> LineaPedido:
    """Alta o cambio de una línea de un pedido en borrador. Con artículo y sin precio, el de su
    tarifa vigente con ese proveedor."""
    pedido = _cargar(pedido)
    _permiso(actor, PARTE_COMPRAS, "editar", pedido.obra)
    _exigir(pedido.editable, "Solo se cambian las líneas de un pedido en borrador.")
    linea.pedido = pedido
    if linea.articulo is not None:
        linea.descripcion = linea.descripcion or linea.articulo.descripcion
        linea.unidad = linea.unidad or linea.articulo.unidad
        if linea.precio is None:
            linea.precio = precio_tarifa(linea.articulo, pedido.proveedor, pedido.fecha)
    _exigir((linea.descripcion or "").strip(), "Escribe qué se pide.")
    _exigir(linea.cantidad is not None and linea.cantidad > 0, "La cantidad tiene que ser > 0.")
    _exigir(linea.precio is not None and linea.precio >= 0,
            "Escribe el precio (o elige un artículo con tarifa de este proveedor).")  # fmt: skip
    _exigir(linea.linea_contrato is None or linea.linea_contrato.obra_id == pedido.obra_id,
            "Esa partida no es de la obra del pedido.")  # fmt: skip
    linea.unidad = normalizar(linea.unidad or "ud")
    linea.cantidad = Decimal(linea.cantidad).quantize(R3)
    linea.precio = Decimal(linea.precio).quantize(R4)
    return _guardar(linea, actor)


@transaction.atomic
def quitar_linea(linea: LineaPedido, actor):
    pedido = _cargar(linea.pedido)
    _permiso(actor, PARTE_COMPRAS, "editar", pedido.obra)
    _exigir(pedido.editable, "Solo se quitan líneas de un pedido en borrador.")
    linea._history_user = actor
    linea.delete()


@transaction.atomic
def enviar(pedido, actor, hoy: datetime.date | None = None) -> PedidoCompra:
    """Le da número y copia las condiciones de pago del proveedor."""
    pedido = _cargar(pedido)
    _permiso(actor, PARTE_COMPRAS, "editar", pedido.obra)
    _exigir(pedido.estado == PedidoCompra.BORRADOR, "Solo se envía un pedido en borrador.")
    _exigir(pedido.lineas.exists(), "El pedido no tiene líneas.")
    pedido.numero = _numerar(pedido.fecha)
    for campo, valor in condiciones_proveedor(pedido.proveedor).items():
        setattr(pedido, campo, valor or ("" if campo != "plazo_pago_dias" else None))
    pedido.estado = PedidoCompra.ENVIADO
    return _guardar(pedido, actor, "Pedido enviado")


@transaction.atomic
def anular(pedido, actor, motivo: str) -> PedidoCompra:
    pedido = _cargar(pedido)
    _permiso(actor, PARTE_COMPRAS, "editar", pedido.obra)
    _exigir(pedido.estado in (PedidoCompra.BORRADOR, PedidoCompra.ENVIADO),
            "Solo se anula un pedido sin albaranes.")  # fmt: skip
    _exigir(not pedido.albaranes.exists(), "Tiene albaranes: ciérralo en vez de anularlo.")
    _exigir((motivo or "").strip(), "Di por qué se anula.")
    pedido.estado, pedido.motivo_anulacion = PedidoCompra.ANULADO, motivo.strip()[:255]
    return _guardar(pedido, actor, f"Anulado: {motivo.strip()}")


@transaction.atomic
def cerrar(pedido, actor) -> PedidoCompra:
    """No se espera recibir más (lo pendiente se da por no servido)."""
    pedido = _cargar(pedido)
    _permiso(actor, PARTE_COMPRAS, "editar", pedido.obra)
    _exigir(pedido.estado in (PedidoCompra.ENVIADO, PedidoCompra.PARCIAL),
            "Solo se cierra un pedido enviado o recibido en parte.")  # fmt: skip
    pedido.estado = PedidoCompra.CERRADO
    return _guardar(pedido, actor, "Cerrado: no se espera más")


def _recibido(linea) -> Decimal:
    return sum((r.cantidad for r in linea.recibidas.all()), CERO)


def _estado_recepcion(pedido):
    lineas = list(pedido.lineas.prefetch_related("recibidas"))
    if all(_recibido(linea) >= linea.cantidad for linea in lineas):
        return PedidoCompra.RECIBIDO
    if any(_recibido(linea) > 0 for linea in lineas):
        return PedidoCompra.PARCIAL
    return PedidoCompra.ENVIADO


@transaction.atomic
def registrar_albaran(pedido, numero: str, fecha, cantidades: dict, actor, notas: str = "",
                      archivo=None) -> tuple[Albaran, list[str]]:  # fmt: skip
    """`cantidades`: {pk de la línea del pedido: cantidad recibida}. Devuelve el albarán y los
    avisos (más recibido que pedido)."""
    pedido = _cargar(pedido)
    _permiso(actor, PARTE_COMPRAS, "crear", pedido.obra)
    _exigir(pedido.estado in (PedidoCompra.ENVIADO, PedidoCompra.PARCIAL),
            "Los albaranes van contra un pedido enviado y sin recibir del todo.")  # fmt: skip
    _exigir((numero or "").strip(), "Escribe el número del albarán.")
    lineas = {linea.pk: linea for linea in pedido.lineas.prefetch_related("recibidas")}
    cantidades = {int(pk): Decimal(c).quantize(R3) for pk, c in cantidades.items()
                  if c is not None and Decimal(c) != 0}  # fmt: skip
    _exigir(cantidades, "Escribe la cantidad recibida de al menos una línea.")
    _exigir(set(cantidades) <= set(lineas), "Hay líneas que no son de este pedido.")
    _exigir(all(c > 0 for c in cantidades.values()), "Las cantidades tienen que ser > 0.")
    albaran = Albaran(pedido=pedido, numero=numero.strip()[:60], fecha=fecha,
                      notas=(notas or "").strip()[:255])  # fmt: skip
    if archivo:
        albaran.archivo = archivo
    _guardar(albaran, actor, "Albarán recibido")
    avisos = []
    for pk, cantidad in cantidades.items():
        linea = lineas[pk]
        _guardar(LineaAlbaran(albaran=albaran, linea_pedido=linea, cantidad=cantidad), actor)
        total = _recibido(linea) + cantidad
        if total > linea.cantidad:
            avisos.append(f"{linea.descripcion}: recibido {total:.3f} de {linea.cantidad:.3f} "
                          "pedidos.")  # fmt: skip
    pedido.estado = _estado_recepcion(pedido)
    _guardar(pedido, actor, "Albarán recibido")
    return albaran, avisos


@transaction.atomic
def borrar_albaran(albaran: Albaran, actor):
    """Equivocado y sin facturar."""
    pedido = _cargar(albaran.pedido)
    _permiso(actor, PARTE_COMPRAS, "editar", pedido.obra)
    _exigir(not LineaFactura.objects.filter(linea_albaran__albaran=albaran).exists(),
            "Ya está en una factura: no se borra.")  # fmt: skip
    for linea in albaran.lineas.all():
        linea._history_user = actor
        linea.delete()
    albaran._history_user = actor
    albaran.delete()
    if pedido.estado in (PedidoCompra.PARCIAL, PedidoCompra.RECIBIDO, PedidoCompra.ENVIADO):
        pedido.estado = _estado_recepcion(pedido)
        _guardar(pedido, actor, "Albarán borrado")


# ── Cuadre a tres bandas ───────────────────────────────────────────────────────


@dataclass
class FilaCuadre:
    linea: LineaPedido
    pedida: Decimal
    precio_pedido: Decimal
    recibida: Decimal
    facturada: Decimal
    importe_facturado: Decimal
    diferencias: list = field(default_factory=list)

    @property
    def pendiente(self) -> Decimal:
        return max(self.pedida - self.recibida, CERO)

    @property
    def precio_facturado(self) -> Decimal | None:
        if not self.facturada:
            return None
        return (self.importe_facturado / self.facturada).quantize(R4)


def _diferencias_linea_factura(lf: LineaFactura) -> list[str]:
    la = lf.linea_albaran
    lp = la.linea_pedido
    textos = []
    if lf.cantidad != la.cantidad:
        textos.append(f"{lp.descripcion}: facturado {lf.cantidad:.3f} y recibido "
                      f"{la.cantidad:.3f} en el albarán {la.albaran.numero}")  # fmt: skip
    if lf.precio != lp.precio:
        textos.append(f"{lp.descripcion}: precio facturado {lf.precio:.4f} y pedido "
                      f"{lp.precio:.4f}")  # fmt: skip
    return textos


def cuadre(pedido) -> list[FilaCuadre]:
    filas = []
    for linea in pedido.lineas.prefetch_related("recibidas__facturadas", "recibidas__albaran"):
        recibida = facturada = importe = CERO
        diferencias = []
        for la in linea.recibidas.all():
            recibida += la.cantidad
            for lf in la.facturadas.all():
                lf.linea_albaran, la.linea_pedido = la, linea
                facturada += lf.cantidad
                importe += lf.importe
                diferencias += _diferencias_linea_factura(lf)
        if recibida > linea.cantidad:
            diferencias.append(f"{linea.descripcion}: recibido más de lo pedido")
        filas.append(FilaCuadre(linea, linea.cantidad, linea.precio, recibida, facturada,
                                importe, diferencias))  # fmt: skip
    return filas


# ── Facturas del proveedor ─────────────────────────────────────────────────────


def albaranes_sin_facturar(proveedor):
    """Albaranes del proveedor con alguna línea sin facturar."""
    return (Albaran.objects.filter(pedido__proveedor=proveedor, lineas__facturadas__isnull=True)
            .exclude(pedido__estado=PedidoCompra.ANULADO)
            .select_related("pedido__obra").distinct().order_by("fecha", "pk"))  # fmt: skip


def _recalcular(factura: FacturaProveedor):
    from condiciones.servicios import fecha_vencimiento

    lineas = list(factura.lineas.select_related("linea_albaran__albaran",
                                                "linea_albaran__linea_pedido"))  # fmt: skip
    factura.base = sum((lf.importe for lf in lineas), CERO)
    factura.iva = (factura.base * factura.pct_iva / 100).quantize(R2)
    factura.total = factura.base + factura.iva
    diferencias = []
    for lf in lineas:
        diferencias += _diferencias_linea_factura(lf)
    factura.diferencias = diferencias
    if factura.editable:
        factura.estado = (FacturaProveedor.DIFERENCIAS if diferencias
                          else FacturaProveedor.CONFORME)  # fmt: skip
    pedido = lineas[0].linea_albaran.albaran.pedido if lineas else None
    if pedido is not None and pedido.numero:
        plazo, dias = pedido.plazo_pago_dias, pedido.dias_pago_fijos
    else:
        condiciones = condiciones_proveedor(factura.proveedor)
        plazo, dias = condiciones["plazo_pago_dias"], condiciones["dias_pago_fijos"]
    factura.vencimiento = fecha_vencimiento(factura.fecha, plazo, dias)


@transaction.atomic
def registrar_factura(proveedor, numero: str, fecha, albaranes, actor, pct_iva=Decimal("21"),
                      notas: str = "", archivo=None) -> FacturaProveedor:  # fmt: skip
    """La factura contra los albaranes elegidos: una línea por cada línea de albarán sin
    facturar, con lo recibido al precio del pedido (se corrige con lo que dice la factura)."""
    _permiso(actor, PARTE_FACTURAS, "crear")
    _exigir((numero or "").strip(), "Escribe el número de la factura.")
    albaranes = list(albaranes)
    _exigir(albaranes, "Elige al menos un albarán.")
    _exigir(all(a.pedido.proveedor_id == proveedor.pk for a in albaranes),
            "Todos los albaranes tienen que ser de ese proveedor.")  # fmt: skip
    factura = FacturaProveedor(proveedor=proveedor, numero=numero.strip()[:60], fecha=fecha,
                               pct_iva=pct_iva, notas=(notas or "").strip())  # fmt: skip
    if archivo:
        factura.archivo = archivo
    _guardar(factura, actor, "Factura registrada")
    factura.albaranes.set(albaranes)
    nuevas = 0
    for albaran in albaranes:
        for la in albaran.lineas.select_related("linea_pedido").filter(facturadas__isnull=True):
            _guardar(LineaFactura(factura=factura, linea_albaran=la, cantidad=la.cantidad,
                                  precio=la.linea_pedido.precio), actor)  # fmt: skip
            nuevas += 1
    _exigir(nuevas, "Esos albaranes ya están facturados.")
    _recalcular(factura)
    return _guardar(factura, actor, "Factura registrada")


def _cargar_factura(factura) -> FacturaProveedor:
    return FacturaProveedor.objects.select_for_update().select_related("proveedor").get(
        pk=factura.pk)  # fmt: skip


@transaction.atomic
def guardar_lineas_factura(factura, valores: dict, actor, pct_iva=None) -> FacturaProveedor:
    """`valores`: {pk de la línea de la factura: (cantidad, precio)} como dice la factura."""
    factura = _cargar_factura(factura)
    _permiso(actor, PARTE_FACTURAS, "editar")
    _exigir(factura.editable, "Una factura pagada o con las diferencias aceptadas no se cambia.")
    lineas = {lf.pk: lf for lf in factura.lineas.all()}
    _exigir(set(valores) <= set(lineas), "Hay líneas que no son de esta factura.")
    for pk, (cantidad, precio) in valores.items():
        _exigir(cantidad is not None and cantidad >= 0 and precio is not None and precio >= 0,
                "Cantidades y precios, de 0 en adelante.")  # fmt: skip
        lf = lineas[pk]
        cantidad, precio = Decimal(cantidad).quantize(R3), Decimal(precio).quantize(R4)
        if (lf.cantidad, lf.precio) != (cantidad, precio):
            lf.cantidad, lf.precio = cantidad, precio
            _guardar(lf, actor, "Como dice la factura")
    if pct_iva is not None:
        _exigir(0 <= pct_iva <= 100, "El IVA va de 0 a 100 %.")
        factura.pct_iva = pct_iva
    _recalcular(factura)
    return _guardar(factura, actor, "Líneas como dice la factura")


@transaction.atomic
def aceptar_diferencias(factura, actor, motivo: str) -> FacturaProveedor:
    factura = _cargar_factura(factura)
    _permiso(actor, PARTE_FACTURAS, "aprobar")
    _exigir(factura.estado == FacturaProveedor.DIFERENCIAS, "La factura no tiene diferencias.")
    _exigir((motivo or "").strip(), "Di por qué se aceptan las diferencias.")
    factura.estado = FacturaProveedor.CONFORME
    factura.motivo_conformidad, factura.conforme_por = motivo.strip()[:255], actor
    return _guardar(factura, actor, f"Diferencias aceptadas: {motivo.strip()}")


@transaction.atomic
def marcar_pagada(factura, actor, fecha: datetime.date | None = None) -> FacturaProveedor:
    """Solo una factura conforme (sin diferencias pendientes) se paga. La app no paga: lo
    anota."""
    factura = _cargar_factura(factura)
    _permiso(actor, PARTE_FACTURAS, "editar")
    _exigir(factura.estado == FacturaProveedor.CONFORME,
            "Solo se paga una factura conforme (acepta antes sus diferencias).")  # fmt: skip
    factura.estado, factura.fecha_pago = FacturaProveedor.PAGADA, fecha or timezone.localdate()
    return _guardar(factura, actor, "Pagada")


# ── Coste de compras de la obra ────────────────────────────────────────────────


def coste_compras(obra) -> dict:
    """{tipo de coste: importe} de lo recibido en la obra (lo facturado si ya está en una
    factura; si no, la cantidad del albarán al precio del pedido)."""
    costes = {MATERIAL: CERO, MAQUINARIA: CERO, OTROS: CERO}
    recibidas = (LineaAlbaran.objects.filter(albaran__pedido__obra=obra)
                 .exclude(albaran__pedido__estado=PedidoCompra.ANULADO)
                 .select_related("linea_pedido").prefetch_related("facturadas"))  # fmt: skip
    for la in recibidas:
        facturadas = list(la.facturadas.all())
        if facturadas:
            importe = sum((lf.importe for lf in facturadas), CERO)
        else:
            importe = (la.cantidad * la.linea_pedido.precio).quantize(R2)
        costes[la.linea_pedido.tipo_coste] += importe
    return costes


def pedidos_de(obra):
    return obra.pedidos.select_related("proveedor").order_by("-fecha", "-pk")
