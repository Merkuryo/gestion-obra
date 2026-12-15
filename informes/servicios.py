"""Informes y cuadro de mando. Cada informe devuelve una `tablas.Tabla` con los importes y los
márgenes ya quitados según los permisos del usuario (los de la parte de la que sale cada
número, con su ámbito: obras asignadas, márgenes); el módulo «informes» solo da la entrada.

- Resultado por obra: contratado, venta a origen (valoradas aprobadas), coste (subcontratas,
  mano de obra, maquinaria y compras; obras/resultado.py), margen y cartera.
- Por subcontrata: precio de venta de la partida frente al pactado con la subcontrata.
- Por cliente: sus obras sumadas y sus presupuestos.
- Horas propias por obra y partida: objetivo frente a las de los partes.
- Presupuestos por estado y motivo de rechazo.
- Compras por proveedor: pedido, recibido, facturado y facturas con diferencias.
"""

import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from core.permisos import obras_visibles, presupuestos_visibles, puede, puede_ver_margenes

from .tablas import (
    ENTERO,
    EUROS,
    HORAS,
    IMPORTE,
    MARGEN,
    NUMERO,
    PCT,
    Columna,
    Fila,
    Tabla,
    aplicar_permisos,
    pct,
)

PARTE = "informes"
CERO = Decimal("0")
R2 = Decimal("0.01")
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def entra(usuario) -> bool:
    return puede(usuario, PARTE, "ver")


@dataclass
class Filtros:
    desde: datetime.date | None = None
    hasta: datetime.date | None = None
    obra: object = None
    cliente: object = None
    tercero: object = None  # subcontrata o proveedor
    seccion: object = None
    estado: str = ""

    def texto(self) -> list:
        datos = [("Desde", self.desde and f"{self.desde:%d/%m/%Y}"),
                 ("Hasta", self.hasta and f"{self.hasta:%d/%m/%Y}"), ("Obra", self.obra),
                 ("Cliente", self.cliente), ("Tercero", self.tercero),
                 ("Sección", self.seccion), ("Estado", self.estado)]  # fmt: skip
        return [(n, str(v)) for n, v in datos if v]


# ── Obras ──────────────────────────────────────────────────────────────────────

EN_CURSO = ("preparacion", "produccion", "paralizada", "terminada")


def contratado(obra) -> Decimal:
    from django.db.models import Sum

    return obra.lineas.aggregate(s=Sum("importe"))["s"] or CERO


@dataclass
class DatosObra:
    obra: object
    contratado: Decimal
    venta: Decimal
    coste: Decimal
    margen: Decimal
    pct_margen: Decimal | None
    cartera: Decimal
    ve_importes: bool
    ve_margenes: bool


def datos_obra(obra, usuario) -> DatosObra:
    from obras.resultado import resultado

    r = resultado(obra)
    total = contratado(obra)
    return DatosObra(obra, total, r.venta, r.venta - r.margen, r.margen, r.pct_margen,
                     max(total - r.venta, CERO) if obra.estado in EN_CURSO else CERO,
                     puede(usuario, "obras", "ver_importes", obra),
                     puede_ver_margenes(usuario, "obras", obra))  # fmt: skip


def _obras(usuario, filtros: Filtros, estados=None):
    from obras.models import Obra

    consulta = obras_visibles(usuario, Obra.objects.select_related("cliente"))
    if estados:
        consulta = consulta.filter(estado__in=estados)
    if filtros.estado:
        consulta = consulta.filter(estado=filtros.estado)
    if filtros.obra:
        consulta = consulta.filter(pk=filtros.obra.pk)
    if filtros.cliente:
        consulta = consulta.filter(cliente=filtros.cliente)
    if filtros.seccion:
        consulta = consulta.filter(secciones=filtros.seccion)
    return consulta.distinct().order_by("codigo")


def resultado_por_obra(usuario, filtros: Filtros) -> Tabla:
    tabla = Tabla("Resultado por obra", [
        Columna("obra", "Obra"), Columna("cliente", "Cliente"), Columna("estado", "Estado"),
        Columna("contratado", "Contratado", EUROS, IMPORTE),
        Columna("venta", "Venta a origen", EUROS, IMPORTE),
        Columna("coste", "Coste", EUROS, IMPORTE),
        Columna("margen", "Margen", EUROS, MARGEN),
        Columna("pct", "% margen", PCT, MARGEN, pct_de=("margen", "venta")),
        Columna("cartera", "Pendiente de ejecutar", EUROS, IMPORTE),
    ], filtros=filtros.texto())  # fmt: skip
    for obra in _obras(usuario, filtros):
        d = datos_obra(obra, usuario)
        tabla.filas.append(Fila({
            "obra": f"{obra.codigo} {obra.nombre}", "cliente": str(obra.cliente),
            "estado": obra.get_estado_display(), "contratado": d.contratado, "venta": d.venta,
            "coste": d.coste, "margen": d.margen, "pct": d.pct_margen, "cartera": d.cartera,
        }, obra, reverse("obras:obra", args=[obra.pk]), d.ve_importes, d.ve_margenes))  # fmt: skip
    return aplicar_permisos(tabla)


def por_cliente(usuario, filtros: Filtros) -> Tabla:
    """Sus obras (las visibles) sumadas y sus presupuestos (enviados en el periodo)."""
    from presupuestos.models import Presupuesto

    tabla = Tabla("Resultado por cliente", [
        Columna("cliente", "Cliente"), Columna("obras", "Obras", ENTERO),
        Columna("contratado", "Contratado", EUROS, IMPORTE),
        Columna("venta", "Venta a origen", EUROS, IMPORTE),
        Columna("margen", "Margen", EUROS, MARGEN),
        Columna("pct", "% margen", PCT, MARGEN, pct_de=("margen", "venta")),
        Columna("presupuestos", "Presupuestos", ENTERO),
        Columna("aceptados", "Aceptados", ENTERO),
    ], filtros=filtros.texto())  # fmt: skip
    clientes = {}
    for obra in _obras(usuario, filtros):
        clientes.setdefault(obra.cliente, []).append(datos_obra(obra, usuario))
    presupuestos = presupuestos_visibles(usuario, Presupuesto.objects.exclude(
        estado=Presupuesto.BORRADOR))  # fmt: skip
    presupuestos = _entre(presupuestos, "fecha", filtros)
    if filtros.cliente:
        presupuestos = presupuestos.filter(cliente=filtros.cliente)
    if filtros.seccion:
        presupuestos = presupuestos.filter(seccion=filtros.seccion)
    cuenta = {}
    for cliente_id, estado in presupuestos.values_list("cliente_id", "estado"):
        n = cuenta.setdefault(cliente_id, [0, 0])
        n[0] += 1
        n[1] += estado == Presupuesto.ACEPTADO
    from terceros.models import Tercero

    for tercero in Tercero.objects.filter(pk__in=cuenta):
        clientes.setdefault(tercero, [])
    ocultas = 0
    for cliente in sorted(clientes, key=lambda t: t.razon_social.lower()):
        datos = clientes[cliente]
        vistas = [d for d in datos if d.ve_importes]
        ocultas += len(datos) - len(vistas)
        margenes = all(d.ve_margenes for d in vistas)
        venta = sum((d.venta for d in vistas), CERO)
        margen = sum((d.margen for d in vistas), CERO)
        n = cuenta.get(cliente.pk, [0, 0])
        tabla.filas.append(Fila({
            "cliente": cliente.razon_social, "obras": len(datos),
            "contratado": sum((d.contratado for d in vistas), CERO), "venta": venta,
            "margen": margen, "pct": pct(margen, venta), "presupuestos": n[0], "aceptados": n[1],
        }, enlace=reverse("terceros:tercero", args=[cliente.pk]),
            ve_importes=bool(vistas) or not datos, ve_margenes=margenes))  # fmt: skip
    aplicar_permisos(tabla)
    if ocultas:
        from core.textos import contar

        tabla.avisos.append(f"No ves los importes de {contar(ocultas, 'obra', 'obras')}: no "
                            "cuentan en las cifras de su cliente.")  # fmt: skip
    return tabla


def _entre(consulta, campo, filtros: Filtros):
    if filtros.desde:
        consulta = consulta.filter(**{f"{campo}__gte": filtros.desde})
    if filtros.hasta:
        consulta = consulta.filter(**{f"{campo}__lte": filtros.hasta})
    return consulta


# ── Subcontratas ───────────────────────────────────────────────────────────────


def por_subcontrata(usuario, filtros: Filtros) -> Tabla:
    """Por línea de los contratos aprobados: precio de venta de la partida (el del contrato con
    el cliente) frente al pactado con la subcontrata, y lo que queda por unidad y en total."""
    from subcontratacion.models import ContratoSubcontrata, LineaSubcontrato

    tabla = Tabla("Precio de venta frente a precio pactado, por subcontrata", [
        Columna("subcontrata", "Subcontrata"), Columna("obra", "Obra"),
        Columna("partida", "Partida"), Columna("unidad", "Ud"),
        Columna("medicion", "Medición", NUMERO),
        Columna("venta", "Precio de venta", EUROS, IMPORTE, sumar=False),
        Columna("pactado", "Precio pactado", EUROS, IMPORTE, sumar=False),
        Columna("diferencia", "Diferencia por ud", EUROS, MARGEN, sumar=False),
        Columna("importe_venta", "Importe de venta", EUROS, IMPORTE),
        Columna("importe_pactado", "Importe pactado", EUROS, IMPORTE),
        Columna("margen", "Margen", EUROS, MARGEN),
        Columna("pct", "% sobre venta", PCT, MARGEN, pct_de=("margen", "importe_venta")),
    ], filtros=filtros.texto())  # fmt: skip
    if not puede(usuario, "subcontratas", "ver"):
        return tabla
    lineas = LineaSubcontrato.objects.filter(contrato__estado__in=ContratoSubcontrata.VIGENTES)
    lineas = obras_visibles(usuario, lineas, "contrato__obra").select_related(
        "contrato__subcontrata", "contrato__obra", "linea")  # fmt: skip
    if filtros.tercero:
        lineas = lineas.filter(contrato__subcontrata=filtros.tercero)
    if filtros.obra:
        lineas = lineas.filter(contrato__obra=filtros.obra)
    if filtros.seccion:
        lineas = lineas.filter(contrato__seccion=filtros.seccion)
    lineas = lineas.order_by("contrato__subcontrata__razon_social", "contrato__obra__codigo",
                             "linea__orden")  # fmt: skip
    for ls in lineas:
        obra = ls.contrato.obra
        venta = (ls.medicion * ls.linea.precio).quantize(R2)
        pactado = (ls.medicion * ls.precio).quantize(R2)
        tabla.filas.append(Fila({
            "subcontrata": str(ls.contrato.subcontrata), "obra": f"{obra.codigo} {obra.nombre}",
            "partida": f"{ls.linea.codigo} {ls.linea.descripcion}".strip(),
            "unidad": ls.linea.unidad, "medicion": ls.medicion, "venta": ls.linea.precio,
            "pactado": ls.precio, "diferencia": ls.linea.precio - ls.precio,
            "importe_venta": venta, "importe_pactado": pactado, "margen": venta - pactado,
            "pct": pct(venta - pactado, venta),
        }, obra, reverse("subcontratacion:contrato", args=[ls.contrato_id]),
            puede(usuario, "subcontratas", "ver_importes", obra),
            puede_ver_margenes(usuario, "subcontratas", obra)))  # fmt: skip
    return aplicar_permisos(tabla)


# ── Horas ──────────────────────────────────────────────────────────────────────


def horas(usuario, filtros: Filtros) -> Tabla:
    """Horas propias por obra y partida: objetivo del presupuesto (lo asignado a subcontratas
    descontado) frente a las de los partes. Sin obra elegida, las obras en curso."""
    from jornada.servicios import horas_objetivo

    tabla = Tabla("Horas propias por obra y partida", [
        Columna("obra", "Obra"), Columna("partida", "Partida"),
        Columna("objetivo", "Objetivo (contrato)", HORAS),
        Columna("producido", "Objetivo de lo producido", HORAS),
        Columna("reales", "Reales (partes)", HORAS),
        Columna("diferencia", "Diferencia", HORAS),
        Columna("subcontratado", "% subcontratado", PCT),
    ], filtros=filtros.texto())  # fmt: skip
    obras = _obras(usuario, filtros, None if filtros.obra or filtros.estado else EN_CURSO)
    for obra in obras:
        if not puede(usuario, "partes", "ver", obra):
            continue
        for h in horas_objetivo(obra):
            partida = (f"{h.linea.codigo} {h.linea.descripcion}".strip() if h.linea
                       else "Sin partida")  # fmt: skip
            tabla.filas.append(Fila({
                "obra": f"{obra.codigo} {obra.nombre}", "partida": partida,
                "objetivo": h.objetivo, "producido": h.objetivo_producido, "reales": h.reales,
                "diferencia": h.diferencia, "subcontratado": h.pct_subcontratado or None,
            }, obra, reverse("obras:obra", args=[obra.pk]) + "?pestana=personal"))  # fmt: skip
    return aplicar_permisos(tabla)


# ── Presupuestos ───────────────────────────────────────────────────────────────


def importe_presupuesto(presupuesto) -> Decimal | None:
    """Lo ofertado: el importe congelado de la última versión enviada."""
    for version in presupuesto.versiones.all():
        importe = (version.snapshot_totales or {}).get("importe")
        if importe:
            return Decimal(importe)
    return None


def _presupuestos(usuario, filtros: Filtros):
    from django.db.models import Prefetch

    from presupuestos.models import Presupuesto, Version

    consulta = presupuestos_visibles(usuario, Presupuesto.objects.exclude(
        estado=Presupuesto.BORRADOR))  # fmt: skip
    consulta = _entre(consulta, "fecha", filtros)
    if filtros.cliente:
        consulta = consulta.filter(cliente=filtros.cliente)
    if filtros.seccion:
        consulta = consulta.filter(seccion=filtros.seccion)
    if filtros.estado:
        consulta = consulta.filter(estado=filtros.estado)
    return consulta.prefetch_related(Prefetch("versiones", Version.objects.exclude(
        fecha_envio=None).order_by("-numero")))  # fmt: skip


def presupuestos_por_estado(usuario, filtros: Filtros) -> Tabla:
    from presupuestos.models import Presupuesto

    tabla = Tabla("Presupuestos por estado y motivo de rechazo", [
        Columna("estado", "Estado"), Columna("motivo", "Motivo del rechazo"),
        Columna("numero", "Presupuestos", ENTERO),
        Columna("pct", "% del total", PCT, sumar=False),
        Columna("importe", "Importe ofertado", EUROS, IMPORTE),
    ], filtros=filtros.texto())  # fmt: skip
    grupos = {}
    for p in _presupuestos(usuario, filtros):
        clave = (p.estado, p.motivo_rechazo if p.estado == Presupuesto.RECHAZADO else "")
        grupo = grupos.setdefault(clave, [0, CERO])
        grupo[0] += 1
        grupo[1] += importe_presupuesto(p) or CERO
    total = sum(n for n, _ in grupos.values())
    estados = dict(Presupuesto.ESTADOS)
    motivos = dict(Presupuesto.MOTIVOS_RECHAZO)
    orden = [e for e, _ in Presupuesto.ESTADOS]
    ve = puede(usuario, "presupuestos", "ver_importes")
    for (estado, motivo), (n, importe) in sorted(grupos.items(), key=lambda x: (
            orden.index(x[0][0]), x[0][1])):  # fmt: skip
        tabla.filas.append(Fila({
            "estado": estados[estado],
            "motivo": motivos.get(motivo, "Sin motivo" if estado == Presupuesto.RECHAZADO
                                  else ""),
            "numero": n, "pct": pct(n, total), "importe": importe,
        }, enlace=reverse("presupuestos:lista") + f"?estado={estado}", ve_importes=ve))  # fmt: skip
    aplicar_permisos(tabla)
    if tabla.totales is not None and total:
        tabla.totales["pct"] = Decimal("100.00")
    return tabla


@dataclass
class Mes:
    inicio: datetime.date
    enviados: int = 0
    aceptados: int = 0
    rechazados: int = 0  # rechazados y caducados
    pendientes: int = 0  # enviados que siguen sin respuesta
    importe_enviado: Decimal = CERO

    @property
    def nombre(self) -> str:
        return f"{MESES[self.inicio.month - 1]} {self.inicio:%y}"

    @property
    def tasa(self) -> Decimal | None:
        """Aceptados entre los decididos (aceptados, rechazados y caducados)."""
        return pct(self.aceptados, self.aceptados + self.rechazados)


def total_meses(meses: list[Mes]) -> Mes | None:
    """Los meses sumados: la tasa de todo el periodo y cuántos siguen sin respuesta."""
    if not meses:
        return None
    total = Mes(meses[0].inicio)
    for m in meses:
        total.enviados += m.enviados
        total.aceptados += m.aceptados
        total.rechazados += m.rechazados
        total.pendientes += m.pendientes
        total.importe_enviado += m.importe_enviado
    return total


def _meses(hoy, cuantos):
    anio, mes, lista = hoy.year, hoy.month, []
    for _ in range(cuantos):
        lista.append(datetime.date(anio, mes, 1))
        anio, mes = (anio, mes - 1) if mes > 1 else (anio - 1, 12)
    return list(reversed(lista))


def presupuestos_por_mes(usuario, hoy=None, meses: int = 12) -> list[Mes]:
    """Por mes del primer envío: enviados, cuántos se aceptaron, rechazaron (o caducaron) y
    siguen pendientes, y la tasa de aceptación."""
    from django.db.models import Min

    from presupuestos.models import Presupuesto

    hoy = hoy or timezone.localdate()
    filas = {m: Mes(m) for m in _meses(hoy, meses)}
    desde = min(filas)
    consulta = (_presupuestos(usuario, Filtros())
                .annotate(primer_envio=Min("versiones__fecha_envio"))
                .filter(primer_envio__date__gte=desde))  # fmt: skip
    for p in consulta:
        dia = timezone.localtime(p.primer_envio).date()
        mes = filas.get(dia.replace(day=1))
        if mes is None:
            continue
        mes.enviados += 1
        mes.importe_enviado += importe_presupuesto(p) or CERO
        if p.estado == Presupuesto.ACEPTADO:
            mes.aceptados += 1
        elif p.estado in (Presupuesto.RECHAZADO, Presupuesto.CADUCADO):
            mes.rechazados += 1
        else:
            mes.pendientes += 1
    return list(filas.values())


# ── Compras ────────────────────────────────────────────────────────────────────


def compras_por_proveedor(usuario, filtros: Filtros) -> Tabla:
    from compras.models import FacturaProveedor, LineaAlbaran, LineaPedido, PedidoCompra

    tabla = Tabla("Compras por proveedor", [
        Columna("proveedor", "Proveedor"), Columna("pedidos", "Pedidos", ENTERO),
        Columna("pedido", "Importe pedido", EUROS, IMPORTE),
        Columna("recibido", "Recibido", EUROS, IMPORTE),
        Columna("facturado", "Facturado (base)", EUROS, IMPORTE),
        Columna("diferencias", "Facturas con diferencias", ENTERO),
    ], filtros=filtros.texto())  # fmt: skip
    if not puede(usuario, "compras", "ver"):
        return tabla
    pedidos = obras_visibles(usuario, PedidoCompra.objects.exclude(
        estado=PedidoCompra.ANULADO), "obra").select_related("proveedor", "obra")  # fmt: skip
    pedidos = _entre(pedidos, "fecha", filtros)
    if filtros.obra:
        pedidos = pedidos.filter(obra=filtros.obra)
    if filtros.tercero:
        pedidos = pedidos.filter(proveedor=filtros.tercero)
    datos, ocultos = {}, 0
    ve_obra = {}
    for pedido in pedidos:
        if pedido.obra_id not in ve_obra:
            ve_obra[pedido.obra_id] = puede(usuario, "compras", "ver_importes", pedido.obra)
        d = datos.setdefault(pedido.proveedor, {"pedidos": 0, "pedido": CERO,
                                                "recibido": CERO, "ids": []})  # fmt: skip
        d["pedidos"] += 1
        if ve_obra[pedido.obra_id]:
            d["ids"].append(pedido.pk)
        else:
            ocultos += 1
    ids = [i for d in datos.values() for i in d["ids"]]
    por_pedido = {}
    for lp in LineaPedido.objects.filter(pedido__in=ids):
        por_pedido[lp.pedido_id] = por_pedido.get(lp.pedido_id, CERO) + (
            lp.cantidad * lp.precio).quantize(R2)  # fmt: skip
    recibido = {}
    for la in LineaAlbaran.objects.filter(linea_pedido__pedido__in=ids).select_related(
            "linea_pedido"):  # fmt: skip
        pk = la.linea_pedido.pedido_id
        recibido[pk] = recibido.get(pk, CERO) + (la.cantidad * la.linea_pedido.precio).quantize(R2)
    ve_facturas = puede(usuario, "facturas_proveedor", "ver")
    ve_facturas_importes = puede(usuario, "facturas_proveedor", "ver_importes")
    facturas = _entre(FacturaProveedor.objects.filter(proveedor__in=list(datos)), "fecha", filtros)
    for proveedor in sorted(datos, key=lambda t: t.razon_social.lower()):
        d = datos[proveedor]
        suyas = [f for f in facturas if f.proveedor_id == proveedor.pk] if ve_facturas else []
        tabla.filas.append(Fila({
            "proveedor": proveedor.razon_social, "pedidos": d["pedidos"],
            "pedido": sum((por_pedido.get(i, CERO) for i in d["ids"]), CERO),
            "recibido": sum((recibido.get(i, CERO) for i in d["ids"]), CERO),
            "facturado": sum((f.base for f in suyas), CERO) if ve_facturas_importes else None,
            "diferencias": (sum(f.estado == FacturaProveedor.DIFERENCIAS for f in suyas)
                            if ve_facturas else None),
        }, enlace=reverse("terceros:tercero", args=[proveedor.pk]),
            ve_importes=bool(d["ids"]) or not d["pedidos"]))  # fmt: skip
    if not ve_facturas_importes:
        tabla.columnas = [c for c in tabla.columnas if c.clave != "facturado"]
    if not ve_facturas:
        tabla.columnas = [c for c in tabla.columnas if c.clave != "diferencias"]
    aplicar_permisos(tabla)
    if ocultos:
        from core.textos import contar

        tabla.avisos.append(f"No ves los importes de {contar(ocultos, 'pedido', 'pedidos')} "
                            "(obras de las que no ves importes): no cuentan.")  # fmt: skip
    return tabla


# ── Catálogo de informes ───────────────────────────────────────────────────────


@dataclass
class Informe:
    clave: str
    titulo: str
    descripcion: str
    funcion: object
    filtros: tuple  # nombres de los filtros que usa
    partes: tuple  # basta con ver una de ellas
    icono: str = "bi-table"


INFORMES = [
    Informe("obras", "Resultado por obra", "Contratado, venta, coste, margen y pendiente de "
            "ejecutar de cada obra.", resultado_por_obra, ("estado", "cliente", "seccion"),
            ("obras",), "bi-building"),
    Informe("subcontratas", "Por subcontrata", "Precio de venta de cada partida frente al "
            "pactado con la subcontrata.", por_subcontrata, ("tercero", "obra", "seccion"),
            ("subcontratas",), "bi-people"),
    Informe("clientes", "Por cliente", "Sus obras sumadas y los presupuestos enviados y "
            "aceptados.", por_cliente, ("desde", "hasta", "cliente", "seccion"),
            ("obras", "presupuestos"), "bi-person-vcard"),
    Informe("horas", "Horas propias por obra y partida", "Horas objetivo del presupuesto "
            "frente a las de los partes.", horas, ("obra", "estado", "seccion"), ("partes",),
            "bi-clock-history"),
    Informe("presupuestos", "Presupuestos por estado", "Cuántos y por cuánto en cada estado, "
            "y por qué se rechazaron.", presupuestos_por_estado,
            ("desde", "hasta", "cliente", "seccion"), ("presupuestos",), "bi-calculator"),
    Informe("compras", "Compras por proveedor", "Pedido, recibido, facturado y facturas con "
            "diferencias.", compras_por_proveedor, ("desde", "hasta", "obra", "tercero"),
            ("compras",), "bi-cart3"),
]  # fmt: skip
POR_CLAVE = {i.clave: i for i in INFORMES}


def informes_de(usuario) -> list[Informe]:
    if not entra(usuario):
        return []
    return [i for i in INFORMES if any(puede(usuario, p, "ver") for p in i.partes)]


# ── Cuadro de mando ────────────────────────────────────────────────────────────


@dataclass
class Cuadro:
    obras: Tabla | None = None
    cartera: Decimal | None = None
    presupuestos: list | None = None  # [Mes]
    presupuestos_total: Mes | None = None
    ve_importes_presupuestos: bool = False
    coste_hora: list | None = None  # [(mes, vigente, real o None)]
    coste_hora_vigente: object = None
    tesoreria: list | None = None  # [tesoreria.servicios.Periodo]
    cae_rojo: list | None = None  # [cae.servicios.FilaPanel]
    facturas_diferencias: list | None = None
    ve_importes_facturas: bool = False
    avisos: list = field(default_factory=list)


def cuadro(usuario, hoy=None) -> Cuadro:
    """Lo que el usuario puede ver de cada bloque; None en lo que no."""
    hoy = hoy or timezone.localdate()
    c = Cuadro()
    if puede(usuario, "obras", "ver"):
        c.obras = resultado_por_obra(usuario, Filtros())
        c.obras.titulo = "Obras en curso"
        c.obras.filas = [f for f in c.obras.filas if f.obra.estado in EN_CURSO]
        if c.obras.filas:
            from .tablas import totales

            c.obras.totales = totales(c.obras)
        if any(col.clave == "cartera" for col in c.obras.columnas):
            c.cartera = (c.obras.totales or {}).get("cartera", CERO)
    if puede(usuario, "presupuestos", "ver"):
        c.presupuestos = presupuestos_por_mes(usuario, hoy)
        c.presupuestos_total = total_meses(c.presupuestos)
        c.ve_importes_presupuestos = puede(usuario, "presupuestos", "ver_importes")
    if puede(usuario, "cierre", "ver"):
        from estructura.servicios import coste_hora_vigente, evolucion

        c.coste_hora = [
            (dia, vigente, cierre.coste_hora_real if cierre and cierre.estado == cierre.CERRADO
             else None)
            for dia, vigente, cierre in evolucion(12, hoy)
        ]  # fmt: skip
        c.coste_hora_vigente = coste_hora_vigente()
    if puede(usuario, "tesoreria", "ver"):
        from tesoreria.servicios import prevision, vencimientos

        c.tesoreria = prevision(vencimientos(usuario, hoy), hoy, "semana", 8)
    if puede(usuario, "cae", "ver"):
        from cae.servicios import ROJO, panel

        c.cae_rojo = [f for f in panel(usuario, hoy) if f.semaforo.color == ROJO]
    if puede(usuario, "facturas_proveedor", "ver"):
        from compras.models import FacturaProveedor

        c.facturas_diferencias = list(FacturaProveedor.objects.filter(
            estado=FacturaProveedor.DIFERENCIAS).select_related("proveedor"))  # fmt: skip
        c.ve_importes_facturas = puede(usuario, "facturas_proveedor", "ver_importes")
    return c


def leer_filtros(datos, usuario) -> Filtros:
    """Los filtros de la petición (GET), solo con lo que el usuario puede ver."""
    from empresa.models import Seccion
    from obras.models import Obra
    from terceros.models import Tercero

    def fecha(nombre):
        try:
            return datetime.date.fromisoformat(datos.get(nombre, ""))
        except ValueError:
            return None

    def de(modelo, nombre, consulta=None):
        valor = datos.get(nombre, "")
        if not valor.isdigit():
            return None
        return (consulta if consulta is not None else modelo.objects).filter(pk=valor).first()

    return Filtros(
        desde=fecha("desde"), hasta=fecha("hasta"),
        obra=de(Obra, "obra", obras_visibles(usuario, Obra.objects.all())),
        cliente=de(Tercero, "cliente", Tercero.objects.filter(Q(es_cliente=True))),
        tercero=de(Tercero, "tercero"), seccion=de(Seccion, "seccion"),
        estado=datos.get("estado", "")[:12],
    )  # fmt: skip
