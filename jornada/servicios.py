"""Partes de trabajo, mano de obra de la obra y registro de jornada. Las vistas llaman aquí.

Partes (parte «partes»):
- `guardar_parte(obra, fecha, filas, actor)` → (parte, avisos): uno por obra y día con varias
  personas; cada fila, horas y, si se quiere, la partida (línea de contrato), una nota y la
  entrada y salida (que van al registro de jornada). No bloquea, avisa: persona no asignada a la
  obra ese día, con una ausencia, o con más de 12 h en el día entre todas las obras.
- `mano_obra(obra)`: horas × coste hora de cada día. Con el mes cerrado, el coste hora real de su
  cierre; si no, el vigente de ese día (provisional), como dice el diseño.
- `horas_objetivo(obra)`: por partida, las horas del presupuesto (horas por unidad × medición
  contratada y × lo producido a origen) frente a las de los partes.

Registro de jornada (parte «jornada»): `guardar_fichaje`, `borrar_fichaje`, `registro_mes`
(días con sus tramos y totales por semana y mes) y `csv_registro`.
"""

from __future__ import annotations

import calendar
import csv
import datetime
import io
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.permisos import puede, solo_asignadas

from .models import PARTE_JORNADA, PARTE_PARTES, Fichaje, HorasParte, ParteTrabajo

CERO = Decimal("0")
MAX_HORAS_DIA = Decimal("12")
ESTADOS_SIN_PARTES = ("liquidada", "cerrada")


def _exigir(condicion, mensaje):
    if not condicion:
        raise ValidationError(mensaje)


def r2(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.01"), ROUND_HALF_UP)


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


def _de_alta(persona, dia) -> bool:
    return persona.fecha_alta <= dia and (persona.fecha_baja is None or dia < persona.fecha_baja)


def _h(valor) -> str:
    return f"{valor:.2f}".rstrip("0").rstrip(".").replace(".", ",")


# ── Partes de trabajo ──────────────────────────────────────────────────────────


def rellena(usuario, obra) -> bool:
    return puede(usuario, PARTE_PARTES, "crear", obra)


@dataclass
class FilaParte:
    personal: object
    horas: Decimal | None = None
    linea: object = None
    nota: str = ""
    entrada: datetime.time | None = None
    salida: datetime.time | None = None


def filas_propuestas(obra, fecha) -> list[FilaParte]:
    """Para rellenar el parte: lo que ya tiene y, sin horas aún, las personas asignadas a la
    obra ese día (con la entrada y la salida que tengan registradas en la obra)."""
    from personal.models import AsignacionObra

    fichajes = {f.personal_id: f for f in Fichaje.objects.filter(obra=obra, fecha=fecha)}
    filas, con_horas = [], set()
    parte = ParteTrabajo.objects.filter(obra=obra, fecha=fecha).first()
    if parte is not None:
        for h in parte.horas.select_related("personal", "linea"):
            f = fichajes.get(h.personal_id)
            filas.append(FilaParte(h.personal, h.horas, h.linea, h.nota,
                                   f.entrada if f else None, f.salida if f else None))  # fmt: skip
            con_horas.add(h.personal_id)
    asignadas = (AsignacionObra.objects.filter(obra=obra, desde__lte=fecha)
                 .exclude(hasta__lt=fecha).select_related("personal")
                 .order_by("personal__nombre"))  # fmt: skip
    for a in asignadas:
        if a.personal_id not in con_horas:
            f = fichajes.get(a.personal_id)
            filas.append(FilaParte(a.personal, entrada=f.entrada if f else None,
                                   salida=f.salida if f else None))  # fmt: skip
    return filas


def _avisos_persona(persona, obra, fecha, horas_aqui) -> list[str]:
    from personal.models import AsignacionObra, Ausencia

    avisos = []
    asignacion = (AsignacionObra.objects.filter(personal=persona, desde__lte=fecha)
                  .exclude(hasta__lt=fecha).select_related("obra").first())  # fmt: skip
    if asignacion is None:
        avisos.append(f"{persona} no está asignado a ninguna obra el {fecha:%d/%m/%Y}.")
    elif asignacion.obra_id != obra.pk:
        avisos.append(f"{persona} está asignado a {asignacion.obra.codigo} el {fecha:%d/%m/%Y}, "
                      f"no a esta obra.")  # fmt: skip
    if Ausencia.objects.filter(personal=persona, desde__lte=fecha, hasta__gte=fecha).exists():
        avisos.append(f"{persona} tiene una ausencia registrada el {fecha:%d/%m/%Y}.")
    otras = (HorasParte.objects.filter(personal=persona, parte__fecha=fecha)
             .exclude(parte__obra=obra).values_list("horas", flat=True))  # fmt: skip
    total = horas_aqui + sum(otras, CERO)
    if total > MAX_HORAS_DIA:
        avisos.append(f"{persona} suma {_h(total)} h el {fecha:%d/%m/%Y} entre todas las obras.")
    return avisos


@transaction.atomic
def mes_cerrado(fecha: datetime.date) -> bool:
    """¿Tiene el mes de esa fecha el cierre mensual cerrado?"""
    from estructura.models import CierreMensual

    return CierreMensual.objects.filter(anio=fecha.year, mes=fecha.month,
                                        estado=CierreMensual.CERRADO).exists()  # fmt: skip


def guardar_parte(obra, fecha, filas: list[FilaParte], actor, nota: str = "",
                  hoy: datetime.date | None = None,
                  motivo: str = "") -> tuple[ParteTrabajo, list[str]]:  # fmt: skip
    """Deja el parte de la obra y el día como dicen las filas (las que no tienen horas se
    quitan). Las filas con entrada pasan al registro de jornada de esa persona en la obra.
    Con el cierre del mes cerrado se puede corregir, con motivo, que queda en el historial."""
    if not rellena(actor, obra):
        raise PermissionDenied
    hoy = hoy or timezone.localdate()
    motivo = (motivo or "").strip()
    if mes_cerrado(fecha):
        _exigir(motivo, f"El cierre de {fecha:%m/%Y} está cerrado: escribe el motivo de la "
                        "corrección.")  # fmt: skip
        razon = f"Corrección con el mes cerrado: {motivo}"
    else:
        razon = ""
    _exigir(fecha <= hoy, "No se hace el parte de un día que aún no ha llegado.")
    _exigir(obra.estado not in ESTADOS_SIN_PARTES,
            f"La obra {obra.codigo} está {obra.get_estado_display().lower()}.")  # fmt: skip
    con_horas = [f for f in filas if f.horas]
    errores = []
    vistas = set()
    for f in con_horas:
        if not _de_alta(f.personal, fecha):
            errores.append(f"{f.personal} no está de alta el {fecha:%d/%m/%Y}.")
        if f.horas <= 0 or f.horas > 24:
            errores.append(f"{f.personal}: las horas van de 0 a 24.")
        if f.linea is not None and f.linea.obra_id != obra.pk:
            errores.append(f"{f.personal}: esa partida no es de esta obra.")
        clave = (f.personal.pk, f.linea.pk if f.linea else None)
        if clave in vistas:
            errores.append(f"{f.personal} está dos veces con la misma partida: júntalas.")
        vistas.add(clave)
    _exigir(not errores, errores)
    parte = ParteTrabajo.objects.select_for_update().filter(obra=obra, fecha=fecha).first()
    if parte is None:
        _exigir(con_horas, "Escribe las horas de al menos una persona.")
        parte = ParteTrabajo(obra=obra, fecha=fecha)
    parte.nota = (nota or "").strip()
    _guardar(parte, actor, razon)
    existentes = {(h.personal_id, h.linea_id): h for h in parte.horas.all()}
    for f in con_horas:
        h = existentes.pop((f.personal.pk, f.linea.pk if f.linea else None), None)
        h = h or HorasParte(parte=parte, personal=f.personal, linea=f.linea)
        if h.pk is None or (h.horas, h.nota) != (f.horas, f.nota):
            h.horas, h.nota = f.horas, (f.nota or "").strip()[:255]
            _guardar(h, actor, razon)
    for h in existentes.values():
        h._history_user = actor
        if razon:
            h._change_reason = razon[:100]
        h.delete()
    _fichajes_del_parte(obra, fecha, filas, actor)
    avisos = []
    por_persona = defaultdict(lambda: CERO)
    for f in con_horas:
        por_persona[f.personal] += f.horas
    for persona, horas in por_persona.items():
        avisos += _avisos_persona(persona, obra, fecha, horas)
    return parte, avisos


def _fichajes_del_parte(obra, fecha, filas, actor):
    """La entrada y la salida de cada fila: su tramo en esta obra ese día (se sustituye)."""
    escritas = {f.personal.pk: f for f in filas if f.entrada}
    if not escritas:
        return
    if not puede(actor, PARTE_JORNADA, "crear", obra):
        raise PermissionDenied("No puedes escribir en el registro de jornada.")
    for pk, f in escritas.items():
        tramos = list(Fichaje.objects.filter(personal_id=pk, fecha=fecha, obra=obra))
        fichaje = tramos[0] if tramos else Fichaje(personal=f.personal, fecha=fecha, obra=obra)
        for sobra in tramos[1:]:
            sobra._history_user = actor
            sobra.delete()
        if fichaje.pk is None or (fichaje.entrada, fichaje.salida) != (f.entrada, f.salida):
            fichaje.entrada, fichaje.salida = f.entrada, f.salida
            _comprobar_fichaje(fichaje)
            _guardar(fichaje, actor, "Desde el parte de trabajo")


def partes_de(obra):
    """Los partes de la obra con sus personas y horas (los últimos primero)."""
    from django.db.models import Count, Sum

    return obra.partes.annotate(personas=Count("horas__personal", distinct=True),
                                total=Sum("horas__horas")).order_by("-fecha")  # fmt: skip


# ── Mano de obra de la obra ────────────────────────────────────────────────────


def costes_hora(fechas) -> dict:
    """{fecha: (coste hora, origen)}: el real del cierre si el mes está cerrado; si no, el
    vigente ese día (provisional). None si no se puede calcular."""
    from estructura import servicios as estructura
    from estructura.models import CierreMensual

    cerrados = {(c.anio, c.mes): c.coste_hora_real
                for c in CierreMensual.objects.filter(estado=CierreMensual.CERRADO)}  # fmt: skip
    datos, resultado = None, {}
    for fecha in sorted(set(fechas)):
        real = cerrados.get((fecha.year, fecha.month))
        if real is not None:
            resultado[fecha] = (real, "real")
            continue
        datos = datos or estructura.Datos()
        coste = estructura.con_manual(datos.coste_hora(fecha))
        resultado[fecha] = (coste.coste_hora, "provisional")
    return resultado


@dataclass
class ManoObra:
    horas: Decimal = CERO
    coste: Decimal = CERO
    horas_sin_coste: Decimal = CERO  # días sin coste hora (sin calendario ni manual)
    provisional: bool = False  # alguna parte con el coste hora vigente (mes sin cerrar)
    por_mes: list = field(default_factory=list)  # [(mes, horas, coste, origen)]


def mano_obra(obra) -> ManoObra | None:
    """Horas de los partes × coste hora de cada día. None si la obra no tiene partes."""
    por_dia = defaultdict(lambda: CERO)
    consulta = HorasParte.objects.filter(parte__obra=obra)
    for fecha, horas in consulta.values_list("parte__fecha", "horas"):
        por_dia[fecha] += horas
    if not por_dia:
        return None
    costes = costes_hora(por_dia)
    resultado = ManoObra()
    meses = defaultdict(lambda: [CERO, CERO, set()])
    for fecha, horas in por_dia.items():
        coste, origen = costes[fecha]
        resultado.horas += horas
        mes = meses[fecha.replace(day=1)]
        mes[0] += horas
        mes[2].add(origen)
        if coste is None:
            resultado.horas_sin_coste += horas
            continue
        importe = horas * coste
        resultado.coste += importe
        mes[1] += importe
        resultado.provisional |= origen == "provisional"
    resultado.coste = r2(resultado.coste)
    resultado.por_mes = [(mes, h, r2(c), "real" if o == {"real"} else "provisional")
                         for mes, (h, c, o) in sorted(meses.items())]  # fmt: skip
    return resultado


@dataclass
class HorasLinea:
    linea: object  # None = horas sin partida
    objetivo: Decimal | None = None  # horas por unidad × medición contratada
    objetivo_producido: Decimal | None = None  # horas por unidad × producido a origen
    reales: Decimal = CERO
    pct_subcontratado: Decimal = CERO  # % de la medición asignado a subcontratas (aprobados)

    @property
    def subcontratada(self) -> bool:
        """Entera en contratos aprobados: sin horas propias previstas."""
        return self.pct_subcontratado >= 100

    @property
    def diferencia(self) -> Decimal | None:
        """Reales − objetivo de lo producido (+ más horas de las previstas)."""
        return None if self.objetivo_producido is None else self.reales - self.objetivo_producido


def horas_objetivo(obra) -> list[HorasLinea]:
    """Por línea de contrato: horas del presupuesto frente a las de los partes (las que llevan
    partida). Lo asignado a subcontratas con contrato aprobado no son horas propias: el objetivo
    se prorratea, horas del presupuesto × (1 − parte asignada); entera, sale como subcontratada
    sin objetivo. Al final, las horas sin partida."""
    from django.db.models import Sum

    from obras import produccion
    from subcontratacion.models import ContratoSubcontrata, LineaSubcontrato

    reales = dict(HorasParte.objects.filter(parte__obra=obra).values("linea")
                  .annotate(total=Sum("horas")).values_list("linea", "total"))  # fmt: skip
    asignado = dict(LineaSubcontrato.objects.filter(
        linea__obra=obra, contrato__estado__in=ContratoSubcontrata.VIGENTES).values("linea")
        .annotate(total=Sum("medicion")).values_list("linea", "total"))  # fmt: skip
    filas = []
    for p in produccion.produccion_por_linea(obra):
        linea = p["linea"]
        origen = linea.partida_origen
        horas_ud = origen.horas_ud if origen is not None else None
        fila = HorasLinea(linea=linea, reales=reales.get(linea.pk) or CERO)
        contratada = linea.medicion_contratada
        parte = min((asignado.get(linea.pk) or CERO) / contratada, 1) if contratada > 0 else CERO
        fila.pct_subcontratado = r2(parte * 100)
        if fila.subcontratada:
            filas.append(fila)
            continue
        if horas_ud:
            fila.objetivo = r2(horas_ud * contratada * (1 - parte))
            fila.objetivo_producido = r2(horas_ud * p["origen"] * (1 - parte))
        if fila.objetivo or fila.reales:
            filas.append(fila)
    if reales.get(None):
        filas.append(HorasLinea(linea=None, reales=reales[None]))
    return filas


# ── Registro de jornada ────────────────────────────────────────────────────────


def _comprobar_fichaje(fichaje: Fichaje):
    _exigir(_de_alta(fichaje.personal, fichaje.fecha),
            f"{fichaje.personal} no está de alta el {fichaje.fecha:%d/%m/%Y}.")  # fmt: skip
    _exigir(fichaje.salida is None or fichaje.salida > fichaje.entrada,
            "La salida ha de ser después de la entrada.")  # fmt: skip
    fin = fichaje.salida or datetime.time(23, 59)
    for otro in Fichaje.objects.filter(personal=fichaje.personal, fecha=fichaje.fecha).exclude(
            pk=fichaje.pk):  # fmt: skip
        otro_fin = otro.salida or datetime.time(23, 59)
        if fichaje.entrada < otro_fin and otro.entrada < fin:
            hasta = f"{otro.salida:%H:%M}" if otro.salida else "…"
            raise ValidationError(f"Se solapa con otro tramo de ese día ({otro.entrada:%H:%M}-"
                                  f"{hasta}).")  # fmt: skip


def registra(usuario, obra=None) -> bool:
    return puede(usuario, PARTE_JORNADA, "crear", obra)


@transaction.atomic
def guardar_fichaje(fichaje: Fichaje, actor) -> Fichaje:
    """Un tramo de entrada y salida. Quien solo lleva sus obras, solo en ellas."""
    _exigir(fichaje.obra is not None or not solo_asignadas(actor, PARTE_JORNADA, "crear"),
            "Elige la obra.")  # fmt: skip
    if not registra(actor, fichaje.obra):
        raise PermissionDenied
    _exigir(fichaje.fecha <= timezone.localdate(), "Ese día aún no ha llegado.")
    _comprobar_fichaje(fichaje)
    return _guardar(fichaje, actor)


@transaction.atomic
def borrar_fichaje(fichaje: Fichaje, actor):
    if not puede(actor, PARTE_JORNADA, "editar", fichaje.obra):
        raise PermissionDenied
    fichaje._history_user = actor
    fichaje.delete()


def personas_del_registro(usuario, anio: int, mes: int):
    """Las personas cuyo registro ve el usuario ese mes: todas las de alta o, con «solo las
    asignadas», las asignadas a sus obras algún día del mes."""
    from django.db.models import Q

    from estructura.models import Personal
    from personal.models import AsignacionObra

    primero = datetime.date(anio, mes, 1)
    ultimo = primero.replace(day=calendar.monthrange(anio, mes)[1])
    personas = Personal.objects.filter(fecha_alta__lte=ultimo).filter(
        Q(fecha_baja__isnull=True) | Q(fecha_baja__gt=primero))  # fmt: skip
    if solo_asignadas(usuario, PARTE_JORNADA):
        suyas = AsignacionObra.objects.filter(obra__asignados=usuario, desde__lte=ultimo).exclude(
            hasta__lt=primero).values("personal")  # fmt: skip
        personas = personas.filter(pk__in=suyas)
    return personas.order_by("nombre")


@dataclass
class DiaRegistro:
    fecha: datetime.date
    tramos: list
    total: Decimal


@dataclass
class RegistroPersona:
    persona: object
    dias: list  # [DiaRegistro] de cada día del mes con tramos
    semanas: list  # [(lunes, total)]
    total: Decimal


def registro_mes(personas, anio: int, mes: int, obras=None) -> list[RegistroPersona]:
    """Por persona: sus tramos de cada día del mes, el total del día, de cada semana (de lunes
    a domingo, la parte que cae en el mes) y del mes. Con `obras`, solo los tramos en ellas."""
    primero = datetime.date(anio, mes, 1)
    ultimo = primero.replace(day=calendar.monthrange(anio, mes)[1])
    personas = list(personas)
    tramos = defaultdict(lambda: defaultdict(list))
    consulta = Fichaje.objects.filter(personal__in=personas, fecha__range=(primero, ultimo))
    if obras is not None:
        consulta = consulta.filter(obra__in=obras)
    for f in consulta.select_related("obra").order_by("fecha", "entrada"):
        tramos[f.personal_id][f.fecha].append(f)
    registros = []
    for persona in personas:
        dias, semanas = [], defaultdict(lambda: CERO)
        for fecha, lista in sorted(tramos[persona.pk].items()):
            total = sum((t.horas for t in lista), CERO)
            dias.append(DiaRegistro(fecha, lista, total))
            semanas[fecha - datetime.timedelta(days=fecha.weekday())] += total
        registros.append(RegistroPersona(persona, dias, sorted(semanas.items()),
                                         sum((d.total for d in dias), CERO)))  # fmt: skip
    return registros


def csv_registro(registros, anio: int, mes: int) -> str:
    """El registro del mes en CSV (punto y coma, como lo abre una hoja de cálculo en español)."""
    salida = io.StringIO()
    escritor = csv.writer(salida, delimiter=";")
    escritor.writerow(["Nombre", "Primer apellido", "Segundo apellido", "NIF", "Fecha",
                       "Entrada", "Salida", "Horas", "Obra", "Nota"])  # fmt: skip
    for r in registros:
        p = r.persona
        quien = [p.nombre, p.primer_apellido, p.segundo_apellido, p.nif]
        for d in r.dias:
            for t in d.tramos:
                salida_t = f"{t.salida:%H:%M}" if t.salida else ""
                escritor.writerow([*quien, f"{t.fecha:%d/%m/%Y}", f"{t.entrada:%H:%M}", salida_t,
                                   _h(t.horas), t.obra.codigo if t.obra else "",
                                   t.nota])  # fmt: skip
        for lunes, total in r.semanas:
            escritor.writerow([*quien, f"Semana del {lunes:%d/%m/%Y}", "", "", _h(total), "",
                               ""])  # fmt: skip
        escritor.writerow([*quien, f"Total {mes:02d}/{anio}", "", "", _h(r.total), "", ""])
    return salida.getvalue()
