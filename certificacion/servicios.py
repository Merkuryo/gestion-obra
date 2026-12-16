"""Precios contradictorios, certificación final y devolución de retenciones.

Precio contradictorio: propuesto → aprobado (Gerencia) → aceptado por el cliente (fecha y
referencia): al aceptarlo se crea su línea de contrato (sin presupuesto, capítulo «Precios
contradictorios»), que se mide en las valoradas como las demás; si hay una valorada abierta en
su sección, entra ya en ella. Rechazado (motivo) desde propuesto (Gerencia) o aprobado (el
cliente no lo acepta); anulado (motivo) mientras no esté aceptado.

Certificación final (una por obra y sección, con la obra terminada y sus valoradas aprobadas):
mediciones finales a origen frente a lo contratado, de más y de menos, contradictorios,
reconocido por el cliente (base de sus proformas), desviación a origen y su cierre (reconocida
por el cliente o asumida, con motivo), retenciones pendientes y su fecha de devolución (la de
la certificación + los meses de las condiciones o del contrato). Al aprobarla (Gerencia) se
congela todo; con todas las secciones certificadas la obra pasa a liquidada y empieza la
garantía. El cruce de las proformas de esa sección ya no cambia. Anular una aprobada (Gerencia,
con motivo y sin devoluciones registradas) devuelve la obra a terminada.

Devoluciones: la retención que nos devuelve el cliente (quien edita las proformas recibidas) y
la que devolvemos a cada subcontrata (quien edita las proformas emitidas). Con todo devuelto,
la obra en garantía se cierra sola.

Permisos (parte «certificacion»): crear/editar = proponer contradictorios, registrar su
aceptación por el cliente y preparar la certificación; aprobar = aprobar contradictorios y
certificaciones, y anularlas."""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max, Sum
from django.utils import timezone

from core.permisos import puede
from core.unidades import unidad as normalizar
from obras.models import LineaContrato, LineaValorada, Obra, Valorada
from obras.numeracion import referencia

from .models import PARTE, CertificacionFinal, DevolucionRetencion, PrecioContradictorio

CERO = Decimal("0")
MESES_DEVOLUCION = 12  # sin condición: un año
CAPITULO = "Precios contradictorios"
ESTADOS_CON_CONTRADICTORIOS = (Obra.EN_PREPARACION, Obra.EN_PRODUCCION, Obra.PARALIZADA)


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


def edita(usuario, obra) -> bool:
    return puede(usuario, PARTE, "editar", obra) or puede(usuario, PARTE, "crear", obra)


def aprueba(usuario, obra) -> bool:
    return puede(usuario, PARTE, "aprobar", obra)


# ── Precios contradictorios ────────────────────────────────────────────────────


@dataclass
class DatosContradictorio:
    seccion: object
    codigo: str
    unidad: str
    descripcion: str
    precio: Decimal
    medicion_estimada: Decimal = CERO
    justificacion: str = ""


def _validar_datos(datos: DatosContradictorio):
    _exigir((datos.descripcion or "").strip(), "Describe la partida nueva.")
    _exigir((datos.unidad or "").strip(), "Indica la unidad.")
    _exigir(datos.precio is not None and datos.precio > 0, "El precio tiene que ser mayor que 0.")
    _exigir(datos.medicion_estimada is not None and datos.medicion_estimada >= 0,
            "La medición estimada no puede ser negativa.")  # fmt: skip


def _poner_datos(pc, datos: DatosContradictorio):
    pc.seccion = datos.seccion
    pc.codigo = (datos.codigo or "").strip()[:40]
    pc.unidad = normalizar(datos.unidad.strip())[:20]
    pc.descripcion = datos.descripcion.strip()
    pc.precio = Decimal(datos.precio).quantize(Decimal("0.0001"))
    pc.medicion_estimada = Decimal(datos.medicion_estimada or 0).quantize(Decimal("0.001"))
    pc.justificacion = (datos.justificacion or "").strip()


@transaction.atomic
def proponer(obra, datos: DatosContradictorio, actor) -> PrecioContradictorio:
    obra = Obra.objects.select_for_update().get(pk=obra.pk)
    if not edita(actor, obra):
        raise PermissionDenied
    _exigir(obra.estado in ESTADOS_CON_CONTRADICTORIOS,
            f"La obra está {obra.get_estado_display().lower()}: ya no admite precios "
            "contradictorios.")  # fmt: skip
    _validar_datos(datos)
    orden = (PrecioContradictorio.objects.filter(obra=obra).aggregate(m=Max("orden"))["m"]
             or 0) + 1  # fmt: skip
    pc = PrecioContradictorio(
        obra=obra, orden=orden, numero=referencia("PC", obra, datos.seccion, orden=orden)
    )
    _poner_datos(pc, datos)
    _guardar(pc, actor, "Propuesto")
    return pc


def _cargar(pc) -> PrecioContradictorio:
    return PrecioContradictorio.objects.select_for_update().select_related("obra").get(pk=pc.pk)


@transaction.atomic
def guardar_contradictorio(pc, datos: DatosContradictorio, actor) -> PrecioContradictorio:
    pc = _cargar(pc)
    if not edita(actor, pc.obra):
        raise PermissionDenied
    _exigir(pc.editable, "Solo se cambia un precio contradictorio propuesto.")
    _validar_datos(datos)
    _poner_datos(pc, datos)
    _guardar(pc, actor, "Cambiado")
    return pc


@transaction.atomic
def aprobar_contradictorio(pc, actor) -> PrecioContradictorio:
    pc = _cargar(pc)
    if not aprueba(actor, pc.obra):
        raise PermissionDenied
    _exigir(pc.estado == PrecioContradictorio.PROPUESTO, "Solo se aprueba uno propuesto.")
    pc.estado = PrecioContradictorio.APROBADO
    pc.aprobado_por, pc.aprobado_en = actor, timezone.now()
    _guardar(pc, actor, "Aprobado por Gerencia")
    return pc


def _linea_nueva(pc, actor) -> LineaContrato:
    obra = pc.obra
    orden = (obra.lineas.filter(presupuesto__isnull=True).aggregate(m=Max("orden"))["m"]
             or 0) + 1  # fmt: skip
    linea = LineaContrato(
        obra=obra, presupuesto=None, seccion=pc.seccion, orden=orden, capitulo=CAPITULO,
        codigo=pc.codigo or pc.numero, unidad=pc.unidad, descripcion=pc.descripcion,
        medicion_contratada=pc.medicion_estimada, precio=pc.precio,
        importe=_r2(pc.medicion_estimada * pc.precio), creado_por=actor, modificado_por=actor,
    )  # fmt: skip
    linea._history_user, linea._change_reason = actor, f"Precio contradictorio {pc.numero}"
    linea.save()
    abierta = (Valorada.objects.filter(obra=obra, seccion=pc.seccion)
               .exclude(estado=Valorada.APROBADA).first())  # fmt: skip
    if abierta is not None:
        LineaValorada(valorada=abierta, linea=linea, creado_por=actor,
                      modificado_por=actor).save()  # fmt: skip
    return linea


@transaction.atomic
def aceptar_cliente(pc, fecha: datetime.date, referencia_cliente: str, actor):
    """Aprobado → aceptado por el cliente: crea su línea de contrato."""
    pc = _cargar(pc)
    if not edita(actor, pc.obra):
        raise PermissionDenied
    _exigir(
        pc.estado == PrecioContradictorio.APROBADO,
        "Primero lo aprueba Gerencia; después se registra que el cliente lo acepta.",
    )
    _exigir(fecha is not None, "¿Qué día lo aceptó el cliente?")
    _exigir(fecha <= timezone.localdate(), "La fecha de aceptación no puede ser futura.")
    _exigir((referencia_cliente or "").strip(),
            "Indica con qué lo acepta el cliente (documento, correo o persona).")  # fmt: skip
    _exigir(pc.obra.estado in ESTADOS_CON_CONTRADICTORIOS,
            f"La obra está {pc.obra.get_estado_display().lower()}.")  # fmt: skip
    pc.estado = PrecioContradictorio.ACEPTADO
    pc.fecha_aceptacion = fecha
    pc.referencia_cliente = referencia_cliente.strip()[:150]
    pc.linea = _linea_nueva(pc, actor)
    _guardar(pc, actor, f"Aceptado por el cliente el {fecha:%d/%m/%Y}")
    return pc


@transaction.atomic
def rechazar_contradictorio(pc, actor, motivo: str):
    """Propuesto → rechazado (Gerencia) o aprobado → rechazado (el cliente no lo acepta)."""
    pc = _cargar(pc)
    if pc.estado == PrecioContradictorio.PROPUESTO:
        permitido = aprueba(actor, pc.obra)
    else:
        _exigir(pc.estado == PrecioContradictorio.APROBADO,
                "Solo se rechaza uno propuesto o aprobado.")  # fmt: skip
        permitido = edita(actor, pc.obra) or aprueba(actor, pc.obra)
    if not permitido:
        raise PermissionDenied
    motivo = (motivo or "").strip()
    _exigir(motivo, "Di por qué se rechaza.")
    pc.estado, pc.motivo = PrecioContradictorio.RECHAZADO, motivo[:255]
    _guardar(pc, actor, f"Rechazado: {motivo}")
    return pc


@transaction.atomic
def anular_contradictorio(pc, actor, motivo: str):
    pc = _cargar(pc)
    if not (edita(actor, pc.obra) or aprueba(actor, pc.obra)):
        raise PermissionDenied
    _exigir(pc.estado in (PrecioContradictorio.PROPUESTO, PrecioContradictorio.APROBADO),
            "Uno aceptado por el cliente ya es una línea de contrato: no se anula.")  # fmt: skip
    motivo = (motivo or "").strip()
    _exigir(motivo, "Di por qué se anula.")
    pc.estado, pc.motivo = PrecioContradictorio.ANULADO, motivo[:255]
    _guardar(pc, actor, f"Anulado: {motivo}")
    return pc


def contradictorios_de(obra):
    return PrecioContradictorio.objects.filter(obra=obra).select_related("seccion", "linea")


# ── Certificación final ────────────────────────────────────────────────────────


@dataclass
class FilaFinal:
    linea: LineaContrato
    contratada: Decimal
    origen: Decimal
    diferencia: Decimal  # medición: + más, − menos
    precio: Decimal
    importe_contratado: Decimal
    importe_origen: Decimal
    importe_diferencia: Decimal
    contradictorio: bool


@dataclass
class RetencionSubcontrata:
    contrato: object
    importe: Decimal
    meses: int
    devolucion: datetime.date | None


@dataclass
class Liquidacion:
    filas: list
    contratado: Decimal  # lo contratado sin los contradictorios
    ejecutado: Decimal  # a origen, todo
    de_mas: Decimal
    de_menos: Decimal  # negativo
    contradictorios: Decimal
    reconocido: Decimal
    desviacion: Decimal
    retencion_cliente: Decimal
    meses_cliente: int
    devolucion_cliente: datetime.date | None
    subcontratas: list = field(default_factory=list)
    valorada: Valorada | None = None
    ultima_proforma: object = None
    avisos: list = field(default_factory=list)

    @property
    def retencion_subcontratas(self) -> Decimal:
        return sum((r.importe for r in self.subcontratas), CERO)


def _sumar_meses(dia, meses):
    from cae.servicios import sumar_meses

    return sumar_meses(dia, meses) if dia else None


def meses_cliente(obra) -> int:
    from condiciones.servicios import resolver_condicion

    meses, _ = resolver_condicion(obra, "meses_devolucion_retencion")
    return meses if meses is not None else MESES_DEVOLUCION


def ultima_aprobada(obra, seccion) -> Valorada | None:
    return (Valorada.objects.filter(obra=obra, seccion=seccion, estado=Valorada.APROBADA)
            .order_by("-numero").first())  # fmt: skip


def liquidar(obra, seccion, fecha: datetime.date | None = None) -> Liquidacion:
    """La liquidación a origen de la obra en la sección, calculada ahora (`fecha`: la de la
    certificación, para la devolución de las retenciones)."""
    from proformas.models import ProformaEmitida, ProformaRecibida
    from subcontratacion.models import ContratoSubcontrata

    valorada = ultima_aprobada(obra, seccion)
    origen = {}
    if valorada is not None:
        origen = dict(valorada.lineas.values_list("linea_id", "medicion_origen"))
    filas = []
    for linea in (LineaContrato.objects.filter(obra=obra, seccion=seccion)
                  .select_related("contradictorio")
                  .order_by("presupuesto__numero", "orden")):  # fmt: skip
        medido = origen.get(linea.pk, CERO)
        importe_origen = _r2(medido * linea.precio)
        es_pc = hasattr(linea, "contradictorio")
        filas.append(FilaFinal(
            linea=linea, contratada=linea.medicion_contratada, origen=medido,
            diferencia=medido - linea.medicion_contratada, precio=linea.precio,
            importe_contratado=linea.importe, importe_origen=importe_origen,
            importe_diferencia=importe_origen - linea.importe, contradictorio=es_pc))  # fmt: skip
    normales = [f for f in filas if not f.contradictorio]
    recibidas = ProformaRecibida.objects.filter(obra=obra, seccion=seccion)
    totales = recibidas.aggregate(base=Sum("base"), retencion=Sum("retencion"))
    ejecutado = sum((f.importe_origen for f in filas), CERO)
    reconocido = totales["base"] or CERO
    meses = meses_cliente(obra)
    subcontratas = []
    contratos = (
        ContratoSubcontrata.objects.filter(obra=obra, seccion=seccion)
        .exclude(estado=ContratoSubcontrata.ANULADO)
        .select_related("subcontrata")
    )
    fuera = (ProformaEmitida.BORRADOR, ProformaEmitida.ANULADA)
    for contrato in contratos:
        retenido = (contrato.proformas.exclude(estado__in=fuera)
                    .aggregate(s=Sum("retencion"))["s"]) or CERO  # fmt: skip
        if retenido:
            subcontratas.append(RetencionSubcontrata(
                contrato, retenido, contrato.meses_devolucion,
                _sumar_meses(fecha, contrato.meses_devolucion)))  # fmt: skip
    avisos = []
    pendientes = Valorada.objects.filter(obra=obra, seccion=seccion).exclude(
        estado=Valorada.APROBADA)  # fmt: skip
    if pendientes.exists():
        avisos.append("Hay valoradas sin aprobar en esta sección: la liquidación toma la última "
                      "aprobada.")  # fmt: skip
    pc_abiertos = PrecioContradictorio.objects.filter(
        obra=obra, seccion=seccion,
        estado__in=(PrecioContradictorio.PROPUESTO, PrecioContradictorio.APROBADO))  # fmt: skip
    if pc_abiertos.exists():
        avisos.append(f"{pc_abiertos.count()} precio(s) contradictorio(s) sin aceptar por el "
                      "cliente: no entran en la liquidación.")  # fmt: skip
    sin_cruce = recibidas.filter(estado_cruce="")
    if sin_cruce.exists():
        avisos.append(f"{sin_cruce.count()} proforma(s) del cliente sin cruzar.")
    return Liquidacion(
        filas=filas, contratado=sum((f.importe_contratado for f in normales), CERO),
        ejecutado=ejecutado,
        de_mas=sum((f.importe_diferencia for f in normales if f.importe_diferencia > 0), CERO),
        de_menos=sum((f.importe_diferencia for f in normales if f.importe_diferencia < 0), CERO),
        contradictorios=sum((f.importe_origen for f in filas if f.contradictorio), CERO),
        reconocido=reconocido, desviacion=ejecutado - reconocido,
        retencion_cliente=totales["retencion"] or CERO, meses_cliente=meses,
        devolucion_cliente=_sumar_meses(fecha, meses), subcontratas=subcontratas,
        valorada=valorada, ultima_proforma=recibidas.order_by("-hasta", "-orden").first(),
        avisos=avisos,
    )  # fmt: skip


def certificacion_de(obra, seccion) -> CertificacionFinal | None:
    return (CertificacionFinal.objects.filter(obra=obra, seccion=seccion)
            .exclude(estado=CertificacionFinal.ANULADA).first())  # fmt: skip


def certificada(obra, seccion) -> bool:
    """¿La sección tiene la certificación final aprobada? (el cruce ya no cambia)."""
    return CertificacionFinal.objects.filter(
        obra=obra, seccion=seccion, estado=CertificacionFinal.APROBADA).exists()  # fmt: skip


def por_seccion(obra) -> list[dict]:
    """Para la pestaña: cada sección con líneas de contrato y su certificación (o None)."""
    from obras.produccion import secciones_de

    return [{"seccion": s, "certificacion": certificacion_de(obra, s)} for s in secciones_de(obra)]


@transaction.atomic
def preparar(obra, seccion, actor) -> CertificacionFinal:
    obra = Obra.objects.select_for_update().get(pk=obra.pk)
    if not edita(actor, obra):
        raise PermissionDenied
    _exigir(obra.estado == Obra.TERMINADA,
            "La certificación final se prepara con la obra terminada.")  # fmt: skip
    _exigir(LineaContrato.objects.filter(obra=obra, seccion=seccion).exists(),
            "La obra no tiene líneas de contrato en esa sección.")  # fmt: skip
    _exigir(certificacion_de(obra, seccion) is None,
            "Esta sección ya tiene su certificación final.")  # fmt: skip
    orden = (CertificacionFinal.objects.filter(obra=obra).aggregate(m=Max("orden"))["m"]
             or 0) + 1  # fmt: skip
    anteriores = CertificacionFinal.objects.filter(obra=obra, seccion=seccion).count()
    numero = referencia("CF", obra, seccion, orden=anteriores + 1 if anteriores else None)
    cf = CertificacionFinal(obra=obra, seccion=seccion, orden=orden, numero=numero)
    _guardar(cf, actor, "Preparada en borrador")
    return cf


def _cargar_cf(cf) -> CertificacionFinal:
    return CertificacionFinal.objects.select_for_update(of=("self",)).select_related(
        "obra", "seccion").get(pk=cf.pk)  # fmt: skip


@transaction.atomic
def guardar_cierre(cf, cierre: str, motivo: str, notas: str, actor) -> CertificacionFinal:
    cf = _cargar_cf(cf)
    if not edita(actor, cf.obra):
        raise PermissionDenied
    _exigir(cf.editable, "Una certificación aprobada no se cambia.")
    _exigir(cierre in ("", *dict(CertificacionFinal.CIERRES)), "Cierre desconocido.")
    cf.cierre_desviacion = cierre
    cf.motivo_desviacion = (motivo or "").strip()[:255]
    cf.notas = (notas or "").strip()
    _guardar(cf, actor, "Cierre de la desviación")
    return cf


def _detalle(liq: Liquidacion) -> dict:
    def t(valor):
        return str(valor)

    return {
        "filas": [{
            "codigo": f.linea.codigo, "descripcion": f.linea.descripcion,
            "unidad": f.linea.unidad, "capitulo": f.linea.capitulo,
            "contratada": t(f.contratada), "origen": t(f.origen),
            "diferencia": t(f.diferencia), "precio": t(f.precio),
            "importe_contratado": t(f.importe_contratado),
            "importe_origen": t(f.importe_origen),
            "importe_diferencia": t(f.importe_diferencia),
            "contradictorio": f.contradictorio} for f in liq.filas],
        "subcontratas": [{
            "contrato": str(r.contrato), "subcontrata": str(r.contrato.subcontrata),
            "importe": t(r.importe), "meses": r.meses,
            "devolucion": r.devolucion.isoformat() if r.devolucion else ""}
            for r in liq.subcontratas],
        "meses_cliente": liq.meses_cliente,
    }  # fmt: skip


def _datos_empresa() -> dict:
    from empresa.models import Empresa

    empresa = Empresa.actual()
    if empresa is None:
        return {}
    return {"razon_social": empresa.razon_social, "cif": empresa.cif,
            "direccion": empresa.direccion, "poblacion": empresa.poblacion}  # fmt: skip


def _todas_certificadas(obra) -> bool:
    from obras.produccion import secciones_de

    return all(certificada(obra, s) for s in secciones_de(obra))


def _cambiar_obra(obra, estado, actor, motivo):
    obra.estado = estado
    _guardar(obra, actor, motivo)


@transaction.atomic
def aprobar(cf, actor, hoy: datetime.date | None = None) -> CertificacionFinal:
    cf = _cargar_cf(cf)
    obra = Obra.objects.select_for_update().get(pk=cf.obra_id)
    if not aprueba(actor, obra):
        raise PermissionDenied
    _exigir(cf.estado == CertificacionFinal.BORRADOR, "Solo se aprueba una en borrador.")
    _exigir(obra.estado == Obra.TERMINADA, "La obra tiene que estar terminada.")
    _exigir(not Valorada.objects.filter(obra=obra, seccion=cf.seccion).exclude(
        estado=Valorada.APROBADA).exists(),
        "Hay valoradas sin aprobar en esta sección: apruébalas antes.")  # fmt: skip
    hoy = hoy or timezone.localdate()
    liq = liquidar(obra, cf.seccion, hoy)
    if liq.desviacion:
        _exigir(
            cf.cierre_desviacion,
            "Hay desviación a origen: di si la reconoce el cliente o la asume la empresa.",
        )
        _exigir(cf.motivo_desviacion, "Di el motivo del cierre de la desviación.")
    else:
        cf.cierre_desviacion = ""
    for campo in ("contratado", "ejecutado", "de_mas", "de_menos", "contradictorios",
                  "reconocido", "desviacion", "retencion_cliente"):  # fmt: skip
        setattr(cf, campo, getattr(liq, campo))
    cf.retencion_subcontratas = liq.retencion_subcontratas
    cf.devolucion_cliente = liq.devolucion_cliente
    cf.valorada, cf.ultima_proforma = liq.valorada, liq.ultima_proforma
    cf.detalle, cf.datos_empresa = _detalle(liq), _datos_empresa()
    cf.fecha = hoy
    cf.estado = CertificacionFinal.APROBADA
    cf.aprobada_por, cf.aprobada_en = actor, timezone.now()
    _guardar(cf, actor, "Aprobada")
    if _todas_certificadas(obra):
        if obra.fecha_fin_real is None:
            obra.fecha_fin_real = hoy
        _cambiar_obra(obra, Obra.LIQUIDADA, actor, f"Liquidada: certificación final {cf.numero}")
        _cambiar_obra(obra, Obra.EN_GARANTIA, actor, "En garantía desde la liquidación")
    return cf


@transaction.atomic
def anular(cf, actor, motivo: str) -> CertificacionFinal:
    """Borrador (quien la prepara) o aprobada (Gerencia, sin devoluciones de retenciones
    registradas en la obra): anulada con motivo; si la obra estaba liquidada o en garantía,
    vuelve a terminada."""
    cf = _cargar_cf(cf)
    obra = Obra.objects.select_for_update().get(pk=cf.obra_id)
    motivo = (motivo or "").strip()
    _exigir(cf.estado != CertificacionFinal.ANULADA, "Ya está anulada.")
    if cf.estado == CertificacionFinal.APROBADA:
        if not aprueba(actor, obra):
            raise PermissionDenied
        _exigir(not DevolucionRetencion.objects.filter(obra=obra).exists(),
                "Ya hay retenciones devueltas en esta obra: no se anula.")  # fmt: skip
        _exigir(obra.estado in (Obra.LIQUIDADA, Obra.EN_GARANTIA, Obra.TERMINADA),
                f"La obra está {obra.get_estado_display().lower()}.")  # fmt: skip
    elif not (edita(actor, obra) or aprueba(actor, obra)):
        raise PermissionDenied
    _exigir(motivo, "Di por qué se anula.")
    aprobada = cf.estado == CertificacionFinal.APROBADA
    cf.estado, cf.motivo_anulacion = CertificacionFinal.ANULADA, motivo[:255]
    _guardar(cf, actor, f"Anulada: {motivo}")
    if aprobada and obra.estado != Obra.TERMINADA:
        _cambiar_obra(obra, Obra.TERMINADA, actor,
                      f"De vuelta a terminada: certificación {cf.numero} anulada")  # fmt: skip
    return cf


def liquidacion_de(cf) -> Liquidacion:
    """La de la pantalla: congelada si está aprobada (de su detalle), si no al vuelo."""
    if cf.estado != CertificacionFinal.APROBADA:
        return liquidar(cf.obra, cf.seccion)
    d = cf.detalle or {}

    class _Linea:
        def __init__(self, fila):
            self.codigo, self.descripcion = fila["codigo"], fila["descripcion"]
            self.unidad, self.capitulo = fila["unidad"], fila.get("capitulo", "")

    filas = [FilaFinal(
        linea=_Linea(f), contratada=Decimal(f["contratada"]), origen=Decimal(f["origen"]),
        diferencia=Decimal(f["diferencia"]), precio=Decimal(f["precio"]),
        importe_contratado=Decimal(f["importe_contratado"]),
        importe_origen=Decimal(f["importe_origen"]),
        importe_diferencia=Decimal(f["importe_diferencia"]),
        contradictorio=f["contradictorio"]) for f in d.get("filas", [])]  # fmt: skip

    class _Contrato:
        def __init__(self, fila):
            self.texto, self.subcontrata = fila["contrato"], fila["subcontrata"]

        def __str__(self):
            return self.texto

    subcontratas = [RetencionSubcontrata(
        _Contrato(r), Decimal(r["importe"]), r["meses"],
        datetime.date.fromisoformat(r["devolucion"]) if r["devolucion"] else None)
        for r in d.get("subcontratas", [])]  # fmt: skip
    return Liquidacion(
        filas=filas, contratado=cf.contratado, ejecutado=cf.ejecutado, de_mas=cf.de_mas,
        de_menos=cf.de_menos, contradictorios=cf.contradictorios, reconocido=cf.reconocido,
        desviacion=cf.desviacion, retencion_cliente=cf.retencion_cliente,
        meses_cliente=d.get("meses_cliente", MESES_DEVOLUCION),
        devolucion_cliente=cf.devolucion_cliente, subcontratas=subcontratas,
        valorada=cf.valorada, ultima_proforma=cf.ultima_proforma,
    )  # fmt: skip


# ── Retenciones y su devolución ────────────────────────────────────────────────


def fecha_base(obra, seccion) -> tuple[datetime.date | None, bool]:
    """De qué fecha cuenta la devolución de las retenciones de la obra en la sección: la de su
    certificación final aprobada o, mientras no la haya, el final de la obra (real o previsto;
    provisional). → (fecha, provisional)."""
    cf = (CertificacionFinal.objects.filter(obra=obra, seccion=seccion,
                                            estado=CertificacionFinal.APROBADA)
          .values_list("fecha", flat=True).first())  # fmt: skip
    if cf:
        return cf, False
    return obra.fecha_fin_real or obra.fecha_fin_prevista, True


def devuelto_cliente(obra, seccion) -> Decimal:
    return (DevolucionRetencion.objects.filter(
        tipo=DevolucionRetencion.COBRO, obra=obra, seccion=seccion)
        .aggregate(s=Sum("importe"))["s"]) or CERO  # fmt: skip


def devuelto_contrato(contrato) -> Decimal:
    return (DevolucionRetencion.objects.filter(tipo=DevolucionRetencion.PAGO, contrato=contrato)
            .aggregate(s=Sum("importe"))["s"]) or CERO  # fmt: skip


def pendiente(tipo, obra, seccion=None, contrato=None) -> Decimal:
    from proformas.models import ProformaEmitida, ProformaRecibida

    if tipo == DevolucionRetencion.COBRO:
        retenido = (ProformaRecibida.objects.filter(obra=obra, seccion=seccion)
                    .aggregate(s=Sum("retencion"))["s"]) or CERO  # fmt: skip
        return retenido - devuelto_cliente(obra, seccion)
    fuera = (ProformaEmitida.BORRADOR, ProformaEmitida.ANULADA)
    retenido = (contrato.proformas.exclude(estado__in=fuera)
                .aggregate(s=Sum("retencion"))["s"]) or CERO  # fmt: skip
    return retenido - devuelto_contrato(contrato)


def puede_devolver(usuario, tipo, obra) -> bool:
    parte = "proformas_recibidas" if tipo == DevolucionRetencion.COBRO else "proformas_emitidas"
    return puede(usuario, parte, "editar", obra)


def retenciones_pendientes_de(obra) -> Decimal:
    """Lo que falta por devolver en la obra (a cobrar y a pagar)."""
    from proformas.models import ProformaRecibida
    from subcontratacion.models import ContratoSubcontrata

    total = CERO
    secciones = set(ProformaRecibida.objects.filter(obra=obra).values_list("seccion", flat=True))
    from empresa.models import Seccion

    for pk in secciones:
        seccion = Seccion.objects.filter(pk=pk).first() if pk else None
        total += max(pendiente(DevolucionRetencion.COBRO, obra, seccion), CERO)
    for contrato in ContratoSubcontrata.objects.filter(obra=obra).exclude(
            estado=ContratoSubcontrata.ANULADO):  # fmt: skip
        total += max(pendiente(DevolucionRetencion.PAGO, obra, contrato=contrato), CERO)
    return total


@transaction.atomic
def registrar_devolucion(tipo, obra, actor, fecha, importe, seccion=None, contrato=None,
                         nota: str = "") -> DevolucionRetencion:  # fmt: skip
    obra = Obra.objects.select_for_update().get(pk=obra.pk)
    _exigir(tipo in dict(DevolucionRetencion.TIPOS), "Tipo de devolución desconocido.")
    if not puede_devolver(actor, tipo, obra):
        raise PermissionDenied
    if tipo == DevolucionRetencion.PAGO:
        _exigir(contrato is not None and contrato.obra_id == obra.pk,
                "Elige el contrato de la subcontrata de esta obra.")  # fmt: skip
        seccion = contrato.seccion
    _exigir(fecha is not None, "Indica la fecha de la devolución.")
    _exigir(fecha <= timezone.localdate(), "La fecha no puede ser futura.")
    importe = _r2(importe or 0)
    _exigir(importe > 0, "El importe tiene que ser mayor que 0.")
    falta = pendiente(tipo, obra, seccion, contrato)
    _exigir(importe <= falta,
            f"Solo quedan {falta:.2f} € por devolver.".replace(".", ","))  # fmt: skip
    devolucion = DevolucionRetencion(tipo=tipo, obra=obra, seccion=seccion, contrato=contrato,
                                     fecha=fecha, importe=importe,
                                     nota=(nota or "").strip()[:255])  # fmt: skip
    _guardar(devolucion, actor, "Retención devuelta")
    if obra.estado == Obra.EN_GARANTIA and retenciones_pendientes_de(obra) <= 0:
        _cambiar_obra(obra, Obra.CERRADA, actor, "Cerrada: retenciones devueltas")
    return devolucion


def devoluciones_de(obra):
    return DevolucionRetencion.objects.filter(obra=obra).select_related(
        "seccion", "contrato__subcontrata")  # fmt: skip


def hay_cf_aprobada(obra) -> bool:
    return CertificacionFinal.objects.filter(obra=obra, estado=CertificacionFinal.APROBADA).exists()
