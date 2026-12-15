"""Costes coherentes de las obras de la demostración, para que cada una cuente bien su
resultado: partes de trabajo con las horas del presupuesto de lo producido (un poco más),
materiales del descompuesto con su merma comprados al almacén y, para trabajar en fechas
pasadas, la documentación de los operarios que tenían entonces (ya renovada). Todo con los
servicios de la aplicación y datos inventados."""

from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import ROUND_UP, Decimal

from . import datos

D = Decimal
FACTOR = D(datos.FACTOR_HORAS)
PROVEEDOR = "almacen"
# Los materiales del descompuesto y el artículo del almacén que se compra para cada uno
RECURSO_ARTICULO = {"MT-PLACA": "PY-15", "MT-MONT48": "MT-48", "MT-CANAL48": "CN-48",
                    "MT-LANA45": "LM-45", "MT-JUNTAS": "PJ-01"}  # fmt: skip


def horas(linea, producido, horas_ud=None) -> Decimal:
    """Horas del presupuesto de lo producido × el factor, a la media hora."""
    por_ud = horas_ud if horas_ud is not None else linea.partida_origen.horas_ud
    return (D(producido) * por_ud * FACTOR * 2).to_integral_value() / 2


def materiales(producido: dict) -> dict:
    """{código del artículo: cantidad}: el consumo del descompuesto de cada partida (con su
    merma) por lo producido, redondeado hacia arriba a unidades enteras."""
    total = defaultdict(lambda: D("0"))
    for linea, cantidad in producido.items():
        if cantidad <= 0 or not linea.partida_origen_id:
            continue
        for fila in linea.partida_origen.descompuesto.filter(tipo="material"):
            codigo = RECURSO_ARTICULO.get(fila.codigo)
            if codigo:
                total[codigo] += D(cantidad) * fila.consumo * (1 + fila.merma_pct / 100)
    return {c: q.quantize(D("1"), rounding=ROUND_UP) for c, q in total.items() if q > 0}


def documentacion_en(carga, persona, desde, hasta):
    """Si en `desde` le falta algún documento que bloquea la entrada (los suyos de hoy son más
    recientes), el que tenía entonces: expedido un mes antes y que caducó al renovarlo."""
    from cae import servicios as cae
    from cae.models import DocumentoCAE

    actor = carga.por_usuario["administracion"]
    faltan = {t.pk for t in cae._requeridos(persona, con_obra=True) if t.bloquea_entrada}
    documentos = list(cae.documentos_de(persona))
    for tipo in cae._requeridos(persona, con_obra=True):
        if tipo.pk not in faltan or cae._vigente(documentos, tipo, desde) is not None:
            continue
        expedicion = desde - timedelta(days=30)
        caducidad = None
        if tipo.caduca:
            actual = min((d.fecha_expedicion for d in documentos
                          if d.tipo_id == tipo.pk and d.fecha_expedicion > hasta),
                         default=None)  # fmt: skip
            caducidad = (actual - timedelta(days=1) if actual
                         else cae.sumar_meses(expedicion, tipo.meses_validez or 12))  # fmt: skip
            caducidad = max(caducidad, hasta)
        cae.guardar_documento(DocumentoCAE(
            tipo=tipo, personal=persona, fecha_expedicion=expedicion, fecha_caducidad=caducidad,
            apto=True if tipo.solo_apto else None), actor)  # fmt: skip


def repartir(carga, hace, obra, quienes, desde, hasta, pendientes, hacia_atras=True):
    """Partes de trabajo de `obra` entre `desde` y `hasta` con las horas de `pendientes`
    ([[línea, horas]]), en jornadas de 8 h de los operarios que ese día están en la obra: del
    último día laborable hacia atrás o del primero hacia delante."""
    from jornada import servicios as jornada
    from personal.calendario import Calendarios

    if desde > hasta:
        return
    # El encargado, si está en la obra; si no, el jefe de obra
    encargado = carga.por_usuario["encargado"]
    if not obra.asignados.filter(pk=encargado.pk).exists():
        encargado = carga.por_usuario["jefe"]
    calendarios = Calendarios(desde, hasta)
    dias = {p.pk: {d.fecha: d for d in calendarios.de(p)} for p in quienes}
    fecha, paso = (hasta, -1) if hacia_atras else (desde, 1)
    while desde <= fecha <= hasta and any(h > 0 for _, h in pendientes):
        filas = []
        for p in quienes:
            dia = dias[p.pk].get(fecha)
            pendiente = next((x for x in pendientes if x[1] > 0), None)
            if pendiente is None or dia is None or not (dia.trabaja and dia.obra == obra):
                continue
            cuantas = min(D("8"), pendiente[1])
            pendiente[1] -= cuantas
            pausa = 0.5 if cuantas > 6 else 0
            fin = (datetime.combine(fecha, time(7, 30))
                   + timedelta(hours=float(cuantas) + pausa)).time()  # fmt: skip
            filas.append(jornada.FilaParte(p, cuantas, pendiente[0], entrada=time(7, 30),
                                           salida=fin))  # fmt: skip
        if filas:
            with hace((carga.hoy - fecha).days, hora=17):
                jornada.guardar_parte(obra, fecha, filas, encargado, hoy=fecha)
        fecha += timedelta(days=paso)


def articulos(carga, hace) -> dict:
    """Los artículos del almacén con las tarifas de los dos proveedores (una vez)."""
    if getattr(carga, "articulos", None):
        return carga.articulos
    from compras import servicios as compras
    from compras.models import Articulo, TarifaProveedor

    from .compras import ARTICULOS, OTRO_PROVEEDOR

    actor = carga.actor
    desde = min(carga.hoy.replace(month=1, day=1), carga.hoy - timedelta(days=300))
    carga.articulos = {}
    with hace((carga.hoy - desde).days):
        for codigo, descripcion, unidad, precio, otro in ARTICULOS:
            articulo = compras.guardar_articulo(
                Articulo(codigo=codigo, descripcion=descripcion, unidad=unidad), actor
            )
            carga.articulos[codigo] = articulo
            for clave, valor in ((PROVEEDOR, precio), (OTRO_PROVEEDOR, otro)):
                if valor:
                    compras.guardar_tarifa(TarifaProveedor(
                        articulo=articulo, proveedor=carga.tercero[clave], precio=D(valor),
                        desde=desde), actor)  # fmt: skip
    return carga.articulos


def comprar(carga, hace, obra, dias, lineas, dias_albaran, dias_factura=None, dias_pago=None):
    """Pedido al almacén `dias` atrás con `lineas` ({código del artículo: cantidad} o
    [(descripción, cantidad, precio, tipo de coste)]), recibido entero en un albarán y, si se
    dice, facturado y pagado."""
    from compras import servicios as compras
    from compras.models import LineaPedido

    jefe, administracion = carga.por_usuario["jefe"], carga.por_usuario["administracion"]
    proveedor = carga.tercero[PROVEEDOR]
    tabla = articulos(carga, hace)
    with hace(dias, hora=11):
        pedido = compras.crear_pedido(obra, proveedor, jefe,
                                      fecha=carga.hoy - timedelta(days=dias))  # fmt: skip
        filas = lineas.items() if isinstance(lineas, dict) else lineas
        for fila in filas:
            if isinstance(lineas, dict):
                articulo = tabla[fila[0]]
                linea = LineaPedido(articulo=articulo, cantidad=D(fila[1]),
                                    tipo_coste=articulo.tipo_coste)  # fmt: skip
            else:
                descripcion, cantidad, precio, tipo = fila
                linea = LineaPedido(descripcion=descripcion, unidad="ud", cantidad=D(cantidad),
                                    precio=D(precio), tipo_coste=tipo)  # fmt: skip
            compras.guardar_linea(pedido, linea, jefe)
        pedido = compras.enviar(pedido, jefe)
    with hace(dias_albaran, hora=8):
        albaran, _ = compras.registrar_albaran(
            pedido, f"ALB-{pedido.numero[3:]}", carga.hoy - timedelta(days=dias_albaran),
            {linea.pk: linea.cantidad for linea in pedido.lineas.all()}, jefe)  # fmt: skip
    if dias_factura is None:
        return pedido
    with hace(dias_factura, hora=12):
        factura = compras.registrar_factura(
            proveedor, f"FA-{pedido.numero[3:]}", carga.hoy - timedelta(days=dias_factura),
            [albaran], administracion)  # fmt: skip
    if dias_pago is not None:
        with hace(dias_pago, hora=10):
            compras.marcar_pagada(factura, administracion,
                                  carga.hoy - timedelta(days=dias_pago))  # fmt: skip
    return pedido
