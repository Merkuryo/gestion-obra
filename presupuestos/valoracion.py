"""Valoración del presupuesto: cada línea con su cálculo (presupuestos/calculos.py).

- Los porcentajes heredan: línea → capítulo (y los de arriba) → presupuesto → sección (el
  beneficio) o empresa. Vacío = hereda.
- Cada valoración usa el **coste hora vigente** (estructura/servicios.coste_hora_vigente) y lo
  guarda con su fecha; el resultado se congela en la línea (precio, importe, costes, horas y el
  desglose en `calculo`). Lo enviado no cambia: solo se valora con la versión abierta.
- Si en un borrador el coste hora vigente ya no es el que se usó, `aviso_coste_hora` lo dice y
  `revalorar` lo aplica a todas las líneas valoradas.
- Una partida del banco se **copia** a la línea (`copiar_del_banco`): su descompuesto pasa a ser
  de la línea, independiente del banco. La mano de obra se convierte en rendimiento y se precia
  con el coste hora vigente; los materiales conservan su precio, fuente y fecha.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core import unidades
from empresa.models import Empresa

from . import calculos
from .models import Capitulo, Linea, Presupuesto, RecursoLinea

CERO = Decimal("0")
CLASES_CON_PRECIO = (Linea.INCLUIDA, Linea.ALZADA, Linea.OPCIONAL)
CLASES_EN_TOTAL = (Linea.INCLUIDA, Linea.ALZADA)


def coste_hora_vigente() -> tuple[Decimal | None, str]:
    """(coste hora vigente, origen: «calculado» o «manual», el provisional de Empresa)."""
    from estructura.servicios import coste_hora_vigente as vigente

    coste = vigente()
    return coste.coste_hora, coste.origen


def medicion(linea) -> Decimal | None:
    """Se oferta la medición del cliente; si no la hay (línea propia), la revisada."""
    if linea.medicion_cliente is not None:
        return linea.medicion_cliente
    return linea.medicion_revisada


def cuenta_en_total(linea) -> bool:
    return linea.clase in CLASES_EN_TOTAL and not linea.eliminada_cliente


def tiene_valoracion(linea) -> bool:
    """¿Hay algo que valorar? (mano de obra, recursos o precio fijado)."""
    if linea.clase == Linea.ALZADA:
        return True
    return bool(linea.precio_mo_ud or linea.rendimiento or linea.precio_fijado is not None
                or getattr(linea, "_recursos", None) or linea.descompuesto.exists())  # fmt: skip


# ── Parámetros y herencias ─────────────────────────────────────────────────────


def beneficio_presupuesto(presupuesto) -> Decimal:
    if presupuesto.pct_beneficio is not None:
        return presupuesto.pct_beneficio
    if presupuesto.seccion_id:
        return presupuesto.seccion.pct_beneficio_defecto
    return CERO


@dataclass
class PrecioHora:
    """Precio hora de venta por administración y de dónde sale."""

    precio: Decimal | None
    coste_hora: Decimal | None = None
    origen_coste: str = ""
    pct_desvio: Decimal = CERO
    pct_beneficio: Decimal = CERO
    escrito: bool = False  # escrito a mano en el presupuesto
    recargo_festivos: Decimal = CERO

    @property
    def precio_festivos(self) -> Decimal | None:
        if self.precio is None:
            return None
        return (self.precio * (1 + self.recargo_festivos / 100)).quantize(
            Decimal("0.01"), ROUND_HALF_UP)  # fmt: skip

    @property
    def aviso(self) -> str | None:
        """Por debajo del coste hora, se pierde dinero en cada hora."""
        if self.precio is not None and self.coste_hora is not None and (
                self.precio < self.coste_hora):  # fmt: skip
            return "El precio hora de administración no cubre el coste hora."
        return None


def precio_hora_administracion(presupuesto, coste_hora=None) -> PrecioHora:
    """Escrito en el presupuesto o calculado: coste hora vigente × (1 + desvío) × (1 +
    beneficio objetivo), redondeado a céntimos."""
    empresa = Empresa.actual()
    origen = "calculado"
    if coste_hora is None:
        coste_hora, origen = coste_hora_vigente()
    resultado = PrecioHora(
        precio=None, coste_hora=coste_hora, origen_coste=origen if coste_hora else "",
        pct_desvio=presupuesto.pct_desvio or CERO,
        pct_beneficio=beneficio_presupuesto(presupuesto),
        recargo_festivos=empresa.recargo_festivos if empresa else CERO,
    )  # fmt: skip
    if presupuesto.precio_hora_administracion is not None:
        resultado.precio, resultado.escrito = presupuesto.precio_hora_administracion, True
    elif coste_hora is not None:
        resultado.precio = (coste_hora * (1 + resultado.pct_desvio / 100)
                            * (1 + resultado.pct_beneficio / 100)).quantize(
            Decimal("0.01"), ROUND_HALF_UP)  # fmt: skip
    return resultado


def importe_km(presupuesto) -> Decimal:
    if presupuesto.modo_desplazamiento == Presupuesto.COMBUSTIBLE:
        consumo = presupuesto.consumo_l_100km or CERO
        return consumo / Decimal("100") * (presupuesto.precio_combustible or CERO)
    return presupuesto.importe_km or CERO


@dataclass
class Contexto:
    """Lo común a todas las líneas de una versión, leído una vez."""

    presupuesto: Presupuesto
    coste_hora: Decimal | None
    jornada: Decimal
    pct_estructura_subcontrata: Decimal
    capitulos: dict  # pk → Capitulo
    origen_coste: str = "calculado"

    @classmethod
    def de(cls, version, coste_hora=None, leer_coste=True):
        empresa = Empresa.actual()
        origen = "calculado"
        if leer_coste and coste_hora is None:
            coste_hora, origen = coste_hora_vigente()
        return cls(
            origen_coste=origen,
            presupuesto=Presupuesto.objects.select_related("seccion").get(
                pk=version.presupuesto_id),
            coste_hora=coste_hora,
            jornada=empresa.jornada_horas if empresa else Decimal("8"),
            pct_estructura_subcontrata=(empresa.pct_estructura_subcontrata if empresa
                                        else CERO),
            capitulos={c.pk: c for c in Capitulo.objects.filter(version=version)},
        )  # fmt: skip

    def beneficio_capitulo(self, capitulo_id) -> Decimal | None:
        while capitulo_id:
            capitulo = self.capitulos.get(capitulo_id)
            if capitulo is None:
                break
            if capitulo.pct_beneficio is not None:
                return capitulo.pct_beneficio
            capitulo_id = capitulo.padre_id
        return None

    def parametros(self, linea, coste_hora=None) -> calculos.Parametros:
        p = self.presupuesto

        def hereda(valor, defecto):
            return defecto if valor is None else valor

        beneficio = linea.pct_beneficio
        if beneficio is None:
            beneficio = self.beneficio_capitulo(linea.capitulo_id)
        return calculos.Parametros(
            coste_hora=self.coste_hora if coste_hora is None else coste_hora,
            jornada=self.jornada, km=p.km_obra, importe_km=importe_km(p),
            operarios_desplazados=p.operarios_desplazados, horas_viaje=p.horas_viaje,
            peajes_dia=p.peajes_dia,
            pct_financiero=hereda(linea.pct_financiero, p.pct_financiero),
            pct_desvio=hereda(linea.pct_desvio, p.pct_desvio),
            pct_beneficio=hereda(beneficio, beneficio_presupuesto(p)),
            pct_comercial=hereda(linea.pct_comercial, p.pct_comercial),
            pct_departamento=hereda(linea.pct_departamento, CERO),
            pct_estructura_subcontrata=self.pct_estructura_subcontrata,
        )  # fmt: skip


def entrada(linea, recursos=None) -> calculos.Partida:
    recursos = list(linea.descompuesto.all()) if recursos is None else recursos
    return calculos.Partida(
        medicion=medicion(linea), modo_mo=linea.modo_mo, precio_mo_ud=linea.precio_mo_ud,
        rendimiento=linea.rendimiento, fijaciones=linea.fijaciones_ud or CERO,
        transportes=linea.transportes_ud or CERO, precio_fijado=linea.precio_fijado,
        recursos=[calculos.Recurso(tipo=r.tipo, consumo=r.consumo or CERO, precio=r.precio,
                                   merma_pct=r.merma_pct or CERO, dto_pct=r.dto_pct or CERO)
                  for r in recursos],
    )  # fmt: skip


def calcular(linea, contexto: Contexto, recursos=None) -> calculos.Calculo:
    """El cálculo de la línea, sin guardar."""
    calculo = calculos.calcular_partida(entrada(linea, recursos), contexto.parametros(linea))
    if linea.clase == Linea.ALZADA and linea.precio_fijado is None:
        calculo.avisos.insert(0, calculos.Aviso("naranja", "Partida alzada: escribe su precio "
                                                "cerrado."))  # fmt: skip
    return calculo


# ── Guardar (congelar) ─────────────────────────────────────────────────────────


def huella(parametros: calculos.Parametros) -> str:
    """Huella de los parámetros de una valoración sin el coste hora (que tiene su propio aviso):
    desplazamiento, márgenes, gastos y jornada, ya heredados para la línea."""
    import hashlib
    import json
    from dataclasses import asdict

    datos = {k: str(Decimal(v).normalize()) if isinstance(v, Decimal | int) else v
             for k, v in asdict(parametros).items() if k != "coste_hora"}  # fmt: skip
    return hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()[:16]


def _congelar(linea, calculo, contexto):
    linea.coste_hora_usado = contexto.coste_hora
    linea.coste_hora_origen = contexto.origen_coste if contexto.coste_hora is not None else ""
    linea.valorada_en = timezone.now()
    linea.horas_ud = calculo.horas_ud
    linea.coste_directo_ud = calculo.coste_directo
    linea.coste_total_ud = calculo.coste_total
    linea.precio_ud = calculo.precio
    linea.importe = calculo.importe if linea.clase in CLASES_CON_PRECIO else None
    linea.calculo = calculo.resumen()
    linea.huella_parametros = huella(contexto.parametros(linea))


def _sin_valorar(linea):
    linea.coste_hora_usado = linea.valorada_en = None
    linea.coste_hora_origen = ""
    linea.horas_ud = CERO
    linea.coste_directo_ud = linea.coste_total_ud = linea.precio_ud = linea.importe = None
    linea.calculo = {}
    linea.huella_parametros = ""


def _bloquear(version):
    from .servicios import _bloquear as bloquear

    return bloquear(version)


def _guardar(linea, actor, motivo):
    from .servicios import _guardar as guardar

    return guardar(linea, actor, motivo)


def aplicar(linea, contexto, actor, motivo="Valorada", recursos=None):
    """Calcula la línea y congela el resultado (sin bloquear: lo hace quien llama)."""
    if linea.clase in (Linea.EXCLUIDA, Linea.IN_SITU):
        _sin_valorar(linea)
        if linea.clase == Linea.EXCLUIDA:
            linea.precio_ud, linea.importe = CERO, CERO
    elif tiene_valoracion(linea):
        _congelar(linea, calcular(linea, contexto, recursos), contexto)
    else:
        _sin_valorar(linea)
    return _guardar(linea, actor, motivo)


@dataclass
class DatosRecurso:
    tipo: str
    descripcion: str
    consumo: Decimal
    codigo: str = ""
    unidad: str = ""
    merma_pct: Decimal = CERO
    precio: Decimal | None = None
    dto_pct: Decimal = CERO
    precio_origen: str = ""
    precio_fecha: object = None
    recurso_id: int | None = None


@transaction.atomic
def guardar_valoracion(linea, actor, recursos: list[DatosRecurso] | None = None) -> Linea:
    """Guarda lo que el usuario ha escrito en la línea (mano de obra, márgenes, precio fijado)
    y, si se dan, sus recursos (sustituyen a los que tenía), y la valora."""
    version = _bloquear(linea.version)
    if linea.pct_desvio is not None:
        from empresa.servicios import validar_pct_desvio

        try:
            validar_pct_desvio(linea.pct_desvio)
        except ValidationError as error:
            raise ValidationError({"pct_desvio": error.messages}) from error
    if recursos is not None:
        _sustituir_recursos(linea, recursos, actor)
    return aplicar(linea, Contexto.de(version), actor)


def _sustituir_recursos(linea, recursos, actor):
    actuales = list(linea.descompuesto.all())
    for i, datos in enumerate(recursos):
        objeto = actuales[i] if i < len(actuales) else RecursoLinea(linea=linea)
        cambios = dict(tipo=datos.tipo, descripcion=datos.descripcion[:255],
                       consumo=datos.consumo, codigo=datos.codigo[:40],
                       unidad=unidades.unidad(datos.unidad), merma_pct=datos.merma_pct,
                       precio=datos.precio, dto_pct=datos.dto_pct,
                       precio_origen=datos.precio_origen[:255], precio_fecha=datos.precio_fecha,
                       recurso_id=datos.recurso_id, orden=i)  # fmt: skip
        if objeto.pk and all(getattr(objeto, k) == v for k, v in cambios.items()):
            continue
        for campo, valor in cambios.items():
            setattr(objeto, campo, valor)
        objeto.modificado_por = actor
        if objeto.pk is None:
            objeto.creado_por = actor
        objeto.save()
    for sobrante in actuales[len(recursos) :]:
        sobrante._history_user = actor
        sobrante.delete()


@transaction.atomic
def revalorar(version, actor) -> int:
    """Vuelve a valorar todas las líneas de la versión abierta con el coste hora vigente y
    los parámetros actuales. Devuelve cuántas ha valorado."""
    version = _bloquear(version)
    contexto = Contexto.de(version)
    motivo = "Revalorada"
    if contexto.coste_hora is not None:
        motivo = f"Revalorada con el coste hora {_num(contexto.coste_hora)} €/h"
    n = 0
    lineas = Linea.objects.filter(version=version).prefetch_related("descompuesto")
    for linea in lineas:
        linea._recursos = list(linea.descompuesto.all())
        if tiene_valoracion(linea) or linea.valorada_en:
            aplicar(linea, contexto, actor, motivo[:100], recursos=linea._recursos)
            n += 1
    return n


def lineas_desactualizadas(version) -> list:
    """Las líneas valoradas de una versión abierta cuyos parámetros (los del presupuesto, los
    márgenes del capítulo o los suyos) ya no son los que se usaron al valorarlas."""
    if not version.editable:
        return []
    valoradas = list(Linea.objects.filter(version=version, valorada_en__isnull=False))
    if not valoradas:
        return []
    contexto = Contexto.de(version, leer_coste=False)
    return [ln for ln in valoradas if ln.huella_parametros != huella(contexto.parametros(ln))]


def aviso_parametros(version, valoradas=None) -> str | None:
    """`valoradas`: cuántas hay valoradas, si ya se sabe (con 0 no consulta nada)."""
    if valoradas == 0:
        return None
    n = len(lineas_desactualizadas(version))
    if not n:
        return None
    from core.textos import contar

    return (f"La valoración no está al día: {contar(n, 'línea valorada', 'líneas valoradas')} "
            "con parámetros antiguos.")  # fmt: skip


def aviso_coste_hora(version, vigente=None) -> str | None:
    """En un borrador (versión abierta), si alguna línea se valoró con otro coste hora que el
    vigente: «El coste hora ha cambiado desde que valoraste: X → Y»."""
    if not version.editable:
        return None
    usados = set(
        Linea.objects.filter(version=version, valorada_en__isnull=False)
        .exclude(coste_hora_usado=None)
        .values_list("coste_hora_usado", flat=True)
    )
    if not usados:
        return None
    if vigente is None:
        vigente, _ = coste_hora_vigente()
    if vigente is None or usados == {vigente}:
        return None
    antes = " / ".join(f"{_num(u)} €/h" for u in sorted(usados))
    return f"El coste hora ha cambiado desde que valoraste: {antes} → {_num(vigente)} €/h"


def _num(valor):
    from django.utils.formats import number_format

    return number_format(Decimal(valor).quantize(Decimal("0.01"), ROUND_HALF_UP), 2,
                         use_l10n=True, force_grouping=True)  # fmt: skip


# ── Copiar una partida del banco ───────────────────────────────────────────────


def _aplanar(partida, factor=Decimal("1"), profundidad=0):
    """Las líneas del descompuesto con las auxiliares desplegadas: [(LineaDescompuesto,
    cantidad por unidad)]."""
    if profundidad > 10:
        raise ValidationError("El descompuesto tiene partidas auxiliares en bucle.")
    filas = []
    for linea in partida.lineas.select_related("recurso", "auxiliar"):
        cantidad = factor * linea.factor * linea.rendimiento
        if linea.auxiliar_id:
            filas += _aplanar(linea.auxiliar, cantidad, profundidad + 1)
        else:
            filas.append((linea, cantidad))
    return filas


# La mano de obra a precio fijo (un autónomo por horas) no entra en el coste hora: es un coste
# directo de la partida, como una subcontrata.
TIPO_RECURSO = {"material": RecursoLinea.MATERIAL, "maquinaria": RecursoLinea.MAQUINARIA,
                "mano_obra": RecursoLinea.SUBCONTRATA, "otro": RecursoLinea.OTRO}  # fmt: skip


def descompuesto_del_banco(partida) -> tuple[Decimal, dict, list]:
    """(horas de mano de obra propia por unidad, horas por categoría, [DatosRecurso] del
    resto) de una partida del banco, con las auxiliares desplegadas."""
    from catalogos.models import Recurso

    horas, categorias, recursos = CERO, {}, []
    for fila, cantidad in _aplanar(partida):
        recurso = fila.recurso
        if recurso.tipo == Recurso.MANO_OBRA and recurso.usa_coste_hora:
            horas += cantidad * (1 + (fila.merma_pct or CERO) / 100)
            categorias[recurso.resumen] = categorias.get(recurso.resumen, CERO) + cantidad
            continue
        origen = recurso.fuente_precio or f"{recurso.banco}: {recurso.codigo}"
        recursos.append(DatosRecurso(
            tipo=TIPO_RECURSO.get(recurso.tipo, RecursoLinea.OTRO), descripcion=recurso.resumen,
            consumo=cantidad.quantize(Decimal("0.0001"), ROUND_HALF_UP), codigo=recurso.codigo,
            unidad=recurso.unidad, merma_pct=fila.merma_pct or CERO, precio=recurso.precio,
            precio_origen=origen, precio_fecha=recurso.fecha_precio, recurso_id=recurso.pk,
        ))  # fmt: skip
    return horas, categorias, recursos


def calculo_partida_tipo(partida, coste_hora: Decimal | None) -> calculos.Calculo:
    """El precio por unidad de una partida del banco con un coste hora dado y los porcentajes
    por defecto de la empresa y el beneficio de la sección de la partida (sin desplazamiento):
    para ver cómo le afecta un cambio del coste hora (simulador y precio hora de referencia).
    No guarda nada."""
    empresa = Empresa.actual()
    seccion = getattr(partida, "seccion", None)
    horas, _, recursos = descompuesto_del_banco(partida)
    jornada = empresa.jornada_horas if empresa else Decimal("8")
    entrada = calculos.Partida(
        medicion=Decimal("1"), modo_mo=Linea.RENDIMIENTO,
        rendimiento=(jornada / horas) if horas else None,
        recursos=[calculos.Recurso(tipo=r.tipo, consumo=r.consumo, precio=r.precio,
                                   merma_pct=r.merma_pct) for r in recursos],
    )  # fmt: skip
    return calculos.calcular_partida(entrada, calculos.Parametros(
        coste_hora=coste_hora, jornada=jornada,
        pct_financiero=empresa.pct_financiero_defecto if empresa else CERO,
        pct_desvio=empresa.pct_desvio_defecto if empresa else CERO,
        pct_beneficio=seccion.pct_beneficio_defecto if seccion else CERO,
        pct_estructura_subcontrata=empresa.pct_estructura_subcontrata if empresa else CERO,
    ))  # fmt: skip


@transaction.atomic
def copiar_del_banco(linea, partida, actor) -> str:
    """Copia la partida del banco a la línea (independiente del banco): resumen y texto si la
    línea no los tiene, la mano de obra como rendimiento y el resto como recursos de la línea,
    y la valora. Devuelve el aviso de unidades distintas, si lo hay."""
    version = _bloquear(linea.version)
    horas, categorias, recursos = descompuesto_del_banco(partida)
    contexto = Contexto.de(version)
    linea.partida_banco, linea.origen = partida, Linea.BANCO
    if not linea.resumen or linea.resumen == "Línea nueva":
        linea.resumen = partida.resumen
    if not linea.unidad:
        linea.unidad = unidades.unidad(partida.unidad)
    if not linea.descripcion_trabajo:
        linea.descripcion_trabajo = partida.texto
    if horas:
        linea.modo_mo = Linea.RENDIMIENTO
        linea.rendimiento = (contexto.jornada / horas).quantize(Decimal("0.0001"), ROUND_HALF_UP)
        linea.precio_mo_ud = None
        linea.categoria_mo = max(categorias, key=categorias.get)[:60]
    else:
        linea.precio_mo_ud = linea.rendimiento = None
    _sustituir_recursos(linea, recursos, actor)
    aplicar(linea, contexto, actor, f"Copiada del banco: {partida.codigo}"[:100])
    if not unidades.misma_unidad(linea.unidad, partida.unidad):
        return (f"La partida del banco va en {partida.unidad or 'sin unidad'} y la línea en "
                f"{linea.unidad or 'sin unidad'}: ajusta rendimientos y consumos a la unidad de "
                "la línea.")  # fmt: skip
    return ""


@transaction.atomic
def valorar_enlazadas(version, actor) -> tuple[int, list[str]]:
    """Copia y valora las líneas enlazadas a una partida del banco que aún no tienen
    valoración. Devuelve cuántas y los avisos."""
    _bloquear(version)
    n, avisos = 0, []
    pendientes = (Linea.objects.filter(version=version, partida_banco__isnull=False,
                                       valorada_en__isnull=True)
                  .select_related("partida_banco"))  # fmt: skip
    for linea in pendientes:
        aviso = copiar_del_banco(linea, linea.partida_banco, actor)
        n += 1
        if aviso:
            avisos.append(f"{linea.codigo or linea.resumen}: {aviso}")
    return n, avisos


def resumen(version) -> dict:
    """Para la ficha: total de la versión (solo lo que cuenta: incluidas y alzadas, sin las
    eliminadas por el cliente), líneas por valorar y enlazadas al banco sin valorar."""
    from django.db.models import Count, Q, Sum

    cuentan = Q(clase__in=CLASES_EN_TOTAL, eliminada_cliente=False)
    datos = Linea.objects.filter(version=version).aggregate(
        total=Sum("importe", filter=cuentan),
        por_valorar=Count("pk", filter=cuentan & Q(precio_ud__isnull=True)),
        enlazadas=Count("pk", filter=Q(partida_banco__isnull=False, valorada_en__isnull=True,
                                       eliminada_cliente=False)),
        valoradas=Count("pk", filter=Q(valorada_en__isnull=False)),
    )  # fmt: skip
    datos["total"] = datos["total"] or CERO
    return datos
