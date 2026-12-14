"""Ausencias, vacaciones y asignación a obra. Las vistas llaman aquí.

- `guardar_ausencia(ausencia, actor)` → avisos: sin solaparse con otra de la misma persona y
  dentro de su alta; si son vacaciones y pasan de las que tiene ese año, avisa (no bloquea).
- `vacaciones(persona, año)`: derecho, colectivas, disfrutadas, planificadas y pendientes.
- `asignar(persona, obra, desde, hasta, actor)`: una obra por persona y día. Si le falta un
  documento CAE que bloquea la entrada (cae/servicios.faltan_para_obra), lanza
  `FaltaDocumentacion`; con motivo, solo quien puede aprobar asignaciones la confirma y queda
  registrado quién, por qué y qué faltaba.
- `asignar_otro(titular, obra, …)`: la entrada en obra de un trabajador de una subcontrata o
  de una máquina, con la misma comprobación de la documentación (la de la subcontrata incluida)
  y la misma confirmación con motivo. Si su subcontrata no tiene contrato aprobado en la obra,
  también bloquea (y se confirma igual, con motivo).
- `semana_de_obra` y `semana_del_personal`: quién está en qué obra cada día de una semana.

Permisos: ausencias y vacaciones, los de la parte «personal» (ficha de la persona);
asignaciones, la parte «asignaciones» (aprobar = asignar sin la documentación en regla).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from core.permisos import puede

from .calendario import Calendarios
from .models import (
    PARTE_ASIGNACIONES,
    PARTE_PERSONAL,
    AsignacionMaquina,
    AsignacionObra,
    AsignacionTrabajadorSubcontrata,
    Ausencia,
)

ESTADOS_SIN_ASIGNAR = ("liquidada", "cerrada")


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


def _fecha(dia):
    return f"{dia:%d/%m/%Y}"


# ── Ausencias y vacaciones ─────────────────────────────────────────────────────


def edita_ausencias(usuario) -> bool:
    return puede(usuario, PARTE_PERSONAL, "editar")


def _dentro_del_alta(persona, desde, hasta):
    _exigir(desde >= persona.fecha_alta,
            f"{persona} se incorporó el {_fecha(persona.fecha_alta)}.")  # fmt: skip
    if persona.fecha_baja:
        _exigir(hasta < persona.fecha_baja,
                f"{persona} causa baja el {_fecha(persona.fecha_baja)}.")  # fmt: skip


@transaction.atomic
def guardar_ausencia(ausencia: Ausencia, actor) -> list[str]:
    """Alta o cambio de una ausencia. Devuelve los avisos (vacaciones de más)."""
    if not edita_ausencias(actor):
        raise PermissionDenied
    _exigir(ausencia.desde and ausencia.hasta and ausencia.desde <= ausencia.hasta,
            "Termina antes de empezar.")  # fmt: skip
    persona = ausencia.personal
    _dentro_del_alta(persona, ausencia.desde, ausencia.hasta)
    otra = (Ausencia.objects.filter(personal=persona, desde__lte=ausencia.hasta,
                                    hasta__gte=ausencia.desde)
            .exclude(pk=ausencia.pk).first())  # fmt: skip
    _exigir(otra is None, f"Se solapa con {otra}." if otra else "")
    _guardar(ausencia, actor)
    avisos = []
    if ausencia.tipo == Ausencia.VACACIONES:
        for anio in range(ausencia.desde.year, ausencia.hasta.year + 1):
            v = vacaciones(persona, anio)
            if v.pendientes < 0:
                avisos.append(f"{persona} tiene {v.derecho} días de vacaciones en {anio} y con "
                              f"esta lleva {v.total}: {-v.pendientes} de más.")  # fmt: skip
    return avisos


@transaction.atomic
def borrar_ausencia(ausencia: Ausencia, actor):
    if not edita_ausencias(actor):
        raise PermissionDenied
    ausencia._history_user = actor
    ausencia.delete()


@dataclass
class Vacaciones:
    anio: int
    derecho: int
    colectivas: int = 0  # días laborables de vacaciones colectivas
    disfrutadas: int = 0  # hasta hoy (colectivas y propias)
    planificadas: int = 0  # después de hoy
    origen: str = ""  # de dónde sale el derecho

    @property
    def total(self) -> int:
        return self.disfrutadas + self.planificadas

    @property
    def pendientes(self) -> int:
        return self.derecho - self.total


def derecho_vacaciones(persona, anio: int) -> tuple[int, str]:
    """Días de vacaciones del año: los de la persona o los del convenio (calendario laboral del
    año o Empresa), en proporción a los días de alta si entra o sale ese año."""
    from empresa.models import Empresa
    from estructura.models import CalendarioLaboral

    if persona.dias_vacaciones is not None:
        dias, origen = persona.dias_vacaciones, "los de la persona"
    else:
        calendario = CalendarioLaboral.objects.filter(anio=anio).first()
        if calendario is not None:
            dias, origen = calendario.dias_vacaciones, f"convenio (calendario {anio})"
        else:
            empresa = Empresa.actual()
            dias = empresa.dias_vacaciones_convenio if empresa else 0
            origen = "convenio (Empresa)"
    inicio, fin = datetime.date(anio, 1, 1), datetime.date(anio, 12, 31)
    desde = max(inicio, persona.fecha_alta)
    hasta = min(fin, persona.fecha_baja - datetime.timedelta(days=1)) if persona.fecha_baja \
        else fin  # fmt: skip
    if hasta < desde:
        return 0, origen
    alta = (hasta - desde).days + 1
    anio_dias = (fin - inicio).days + 1
    if alta < anio_dias:
        dias = int((Decimal(dias) * alta / anio_dias).quantize(Decimal("1"), ROUND_HALF_UP))
        origen += f", en proporción a {alta} días de alta"
    return dias, origen


def vacaciones(persona, anio: int, hoy: datetime.date | None = None) -> Vacaciones:
    """Contador del año: las colectivas y sus ausencias de vacaciones, en sus días laborables
    (con los festivos de su obra de cada día); hasta hoy, disfrutadas; después, planificadas."""
    from django.utils import timezone

    hoy = hoy or timezone.localdate()
    derecho, origen = derecho_vacaciones(persona, anio)
    resultado = Vacaciones(anio=anio, derecho=derecho, origen=origen)
    dias = Calendarios(datetime.date(anio, 1, 1), datetime.date(anio, 12, 31)).de(persona)
    for dia in dias:
        if not dia.laborable:
            continue
        propia = dia.ausencia is not None and dia.ausencia.tipo == Ausencia.VACACIONES
        if not (dia.colectivas or propia):
            continue
        resultado.colectivas += dia.colectivas
        if dia.fecha <= hoy:
            resultado.disfrutadas += 1
        else:
            resultado.planificadas += 1
    return resultado


# ── Asignación a obra ──────────────────────────────────────────────────────────


class FaltaDocumentacion(ValidationError):
    """Le falta documentación CAE que bloquea la entrada a la obra: `faltan` dice cuál."""

    def __init__(self, faltan: list[str]):
        self.faltan = faltan
        super().__init__("Le falta documentación que bloquea la entrada a la obra: "
                         + "; ".join(faltan) + ".")  # fmt: skip


def faltan_para_obra(persona, obra, dia) -> list[str]:
    """Documentación CAE que bloquea la entrada y le falta (o está caducada) ese día."""
    from cae.servicios import faltan_para_obra as faltan

    return faltan(persona, obra, dia)


def _solape(persona, desde, hasta, excluir=None):
    consulta = AsignacionObra.objects.filter(personal=persona).select_related("obra")
    if hasta is not None:
        consulta = consulta.filter(desde__lte=hasta)
    consulta = consulta.exclude(hasta__lt=desde)
    if excluir is not None:
        consulta = consulta.exclude(pk=excluir.pk)
    return consulta.first()


def _comprobar(persona, obra, desde, hasta, excluir=None):
    _exigir(hasta is None or desde <= hasta, "Termina antes de empezar.")
    _exigir(obra.estado not in ESTADOS_SIN_ASIGNAR,
            f"La obra {obra.codigo} está {obra.get_estado_display().lower()}.")  # fmt: skip
    _exigir(desde >= persona.fecha_alta,
            f"{persona} se incorporó el {_fecha(persona.fecha_alta)}.")  # fmt: skip
    if persona.fecha_baja:
        _exigir(desde < persona.fecha_baja, f"{persona} causa baja el "
                f"{_fecha(persona.fecha_baja)}.")  # fmt: skip
    otra = _solape(persona, desde, hasta, excluir)
    _exigir(otra is None, f"Esas fechas se solapan con su asignación a {otra.obra} "
            f"({otra})." if otra else "")  # fmt: skip


@transaction.atomic
def asignar(persona, obra, desde, hasta, actor, nota: str = "",
            motivo_sin_cae: str = "") -> AsignacionObra:  # fmt: skip
    if not puede(actor, PARTE_ASIGNACIONES, "crear", obra):
        raise PermissionDenied
    _comprobar(persona, obra, desde, hasta)
    asignacion = AsignacionObra(personal=persona, obra=obra, desde=desde, hasta=hasta,
                                nota=(nota or "").strip()[:255])  # fmt: skip
    faltan = faltan_para_obra(persona, obra, desde)
    motivo = (motivo_sin_cae or "").strip()
    if faltan and not motivo:
        raise FaltaDocumentacion(faltan)
    if faltan:
        if not puede(actor, PARTE_ASIGNACIONES, "aprobar", obra):
            raise PermissionDenied("Solo quien aprueba las asignaciones puede asignar sin la "
                                   "documentación en regla.")  # fmt: skip
        asignacion.sin_cae_motivo = motivo[:255]
        asignacion.sin_cae_confirmada_por = actor
        asignacion.sin_cae_faltaba = faltan
        return _guardar(asignacion, actor, f"Asignada sin documentación: {motivo}")
    return _guardar(asignacion, actor)


@transaction.atomic
def cambiar_asignacion(asignacion: AsignacionObra, desde, hasta, nota, actor) -> AsignacionObra:
    """Cambia las fechas o la nota (no la persona ni la obra: para eso, otra asignación). Si se
    adelanta el inicio, se vuelve a mirar la documentación."""
    if not puede(actor, PARTE_ASIGNACIONES, "editar", asignacion.obra):
        raise PermissionDenied
    _comprobar(asignacion.personal, asignacion.obra, desde, hasta, excluir=asignacion)
    if desde < asignacion.desde and not asignacion.sin_cae_motivo:
        faltan = faltan_para_obra(asignacion.personal, asignacion.obra, desde)
        _exigir(not faltan, FaltaDocumentacion(faltan).messages[0] if faltan else "")
    asignacion.desde, asignacion.hasta = desde, hasta
    asignacion.nota = (nota or "").strip()[:255]
    return _guardar(asignacion, actor)


@transaction.atomic
def quitar_asignacion(asignacion: AsignacionObra, actor):
    """Se borra la asignación (equivocada); para dejar de estar en la obra, fecha de fin. Si ya
    tiene horas en partes de trabajo de esa obra en sus fechas, no se borra."""
    if not puede(actor, PARTE_ASIGNACIONES, "editar", asignacion.obra):
        raise PermissionDenied
    from jornada.models import HorasParte

    horas = HorasParte.objects.filter(personal=asignacion.personal, parte__obra=asignacion.obra,
                                      parte__fecha__gte=asignacion.desde)  # fmt: skip
    if asignacion.hasta:
        horas = horas.filter(parte__fecha__lte=asignacion.hasta)
    mensaje = "Tiene horas en partes de trabajo: ponle fecha de fin en lugar de quitarla."
    _exigir(not horas.exists(), mensaje)
    asignacion._history_user = actor
    asignacion.delete()


# ── Trabajadores de subcontratas y máquinas en obra ───────────────────────────


def _modelo_y_campo(titular):
    from cae.models import Maquina

    if isinstance(titular, Maquina):
        return AsignacionMaquina, "maquina"
    return AsignacionTrabajadorSubcontrata, "trabajador"


def _comprobar_otro(titular, obra, desde, hasta, excluir=None):
    from cae.models import Maquina

    _exigir(hasta is None or desde <= hasta, "Termina antes de empezar.")
    _exigir(obra.estado not in ESTADOS_SIN_ASIGNAR,
            f"La obra {obra.codigo} está {obra.get_estado_display().lower()}.")  # fmt: skip
    activo = titular.activa if isinstance(titular, Maquina) else titular.activo
    _exigir(activo, f"{titular} está de baja.")
    modelo, campo = _modelo_y_campo(titular)
    otra = modelo.objects.filter(**{campo: titular}).select_related("obra")
    if hasta is not None:
        otra = otra.filter(desde__lte=hasta)
    otra = otra.exclude(hasta__lt=desde)
    if excluir is not None:
        otra = otra.exclude(pk=excluir.pk)
    otra = otra.first()
    _exigir(otra is None, f"Esas fechas se solapan con su entrada en {otra.obra} ({otra})."
            if otra else "")  # fmt: skip


def sin_contrato(titular, obra) -> list[str]:
    """Del trabajador de una subcontrata: bloquea si su empresa no tiene contrato aprobado en
    la obra (un borrador no basta)."""
    from cae.models import TrabajadorSubcontrata

    if not isinstance(titular, TrabajadorSubcontrata):
        return []
    if obra.contratos_subcontrata.filter(subcontrata=titular.subcontrata,
                                         estado="aprobado").exists():  # fmt: skip
        return []
    return [f"contrato de subcontrata aprobado de {titular.subcontrata} en {obra.codigo}"]


def faltan_para_entrar(titular, obra, dia) -> list[str]:
    """Lo que bloquea la entrada en obra de un trabajador de subcontrata o una máquina."""
    from cae.servicios import faltan_para_entrar as faltan

    return sin_contrato(titular, obra) + faltan(titular, dia)


@transaction.atomic
def asignar_otro(titular, obra, desde, hasta, actor, nota: str = "",
                 motivo_sin_cae: str = "") -> tuple:  # fmt: skip
    """Entrada en obra de un trabajador de subcontrata o de una máquina → (asignación, avisos).
    Si le falta documentación que bloquea o su subcontrata no tiene contrato en la obra, como
    con el personal propio."""
    if not puede(actor, PARTE_ASIGNACIONES, "crear", obra):
        raise PermissionDenied
    _comprobar_otro(titular, obra, desde, hasta)
    modelo, campo = _modelo_y_campo(titular)
    asignacion = modelo(**{campo: titular}, obra=obra, desde=desde, hasta=hasta,
                        nota=(nota or "").strip()[:255])  # fmt: skip
    if campo == "maquina":  # su coste, el de la máquina (se cambia en la entrada)
        asignacion.coste, asignacion.coste_por = titular.coste, titular.coste_por
    faltan = faltan_para_entrar(titular, obra, desde)
    motivo = (motivo_sin_cae or "").strip()
    if faltan and not motivo:
        raise FaltaDocumentacion(faltan)
    if faltan:
        if not puede(actor, PARTE_ASIGNACIONES, "aprobar", obra):
            raise PermissionDenied("Solo quien aprueba las asignaciones puede asignar sin la "
                                   "documentación en regla.")  # fmt: skip
        asignacion.sin_cae_motivo = motivo[:255]
        asignacion.sin_cae_confirmada_por = actor
        asignacion.sin_cae_faltaba = faltan
        _guardar(asignacion, actor, f"Asignada sin documentación: {motivo}")
    else:
        _guardar(asignacion, actor)
    return asignacion, []


@transaction.atomic
def cambiar_otra(asignacion, desde, hasta, nota, actor):
    """Cambia las fechas o la nota; si se adelanta el inicio, se vuelve a mirar la
    documentación."""
    if not puede(actor, PARTE_ASIGNACIONES, "editar", asignacion.obra):
        raise PermissionDenied
    _comprobar_otro(asignacion.titular, asignacion.obra, desde, hasta, excluir=asignacion)
    if desde < asignacion.desde and not asignacion.sin_cae_motivo:
        faltan = faltan_para_entrar(asignacion.titular, asignacion.obra, desde)
        _exigir(not faltan, FaltaDocumentacion(faltan).messages[0] if faltan else "")
    asignacion.desde, asignacion.hasta = desde, hasta
    asignacion.nota = (nota or "").strip()[:255]
    return _guardar(asignacion, actor)


@transaction.atomic
def quitar_otra(asignacion, actor):
    """Se borra (equivocada); para dejar de estar en la obra, fecha de fin."""
    if not puede(actor, PARTE_ASIGNACIONES, "editar", asignacion.obra):
        raise PermissionDenied
    asignacion._history_user = actor
    asignacion.delete()


def trabajadores_asignables():
    from cae.models import TrabajadorSubcontrata

    return (
        TrabajadorSubcontrata.objects.filter(activo=True, subcontrata__activo=True)
        .select_related("subcontrata")
        .order_by("subcontrata__razon_social", "nombre")
    )


def maquinas_asignables():
    from cae.models import Maquina

    return Maquina.objects.filter(activa=True).order_by("nombre")


def asignaciones_de(obra):
    return obra.asignaciones_personal.select_related("personal", "sin_cae_confirmada_por")


def personas_asignables():
    """Personal de alta que trabaja en obra (productivo o mixto)."""
    from django.db.models import Q
    from django.utils import timezone

    from estructura.models import Personal

    hoy = timezone.localdate()
    return (Personal.objects.exclude(tipo=Personal.ESTRUCTURA)
            .filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gt=hoy))
            .order_by("nombre"))  # fmt: skip


# ── Vistas semanales ───────────────────────────────────────────────────────────


@dataclass
class FilaSemana:
    persona: object
    dias: list = field(default_factory=list)  # [Dia] de lunes a domingo


def lunes_de(dia: datetime.date) -> datetime.date:
    return dia - datetime.timedelta(days=dia.weekday())


def _filas(personas, lunes):
    domingo = lunes + datetime.timedelta(days=6)
    calendarios = Calendarios(lunes, domingo)
    personas = list(personas)
    asignaciones, ausencias = {}, {}
    for a in (AsignacionObra.objects.filter(personal__in=personas, desde__lte=domingo)
              .exclude(hasta__lt=lunes).select_related("obra")):  # fmt: skip
        asignaciones.setdefault(a.personal_id, []).append(a)
    for a in Ausencia.objects.filter(personal__in=personas, desde__lte=domingo, hasta__gte=lunes):
        ausencias.setdefault(a.personal_id, []).append(a)
    return [FilaSemana(p, calendarios.de(p, asignaciones.get(p.pk, []), ausencias.get(p.pk, [])))
            for p in personas]  # fmt: skip


def semana_de_obra(obra, lunes: datetime.date) -> list[FilaSemana]:
    """Las personas asignadas a la obra algún día de la semana, con cada día."""
    from estructura.models import Personal

    domingo = lunes + datetime.timedelta(days=6)
    personas = Personal.objects.filter(pk__in=[
        a.personal_id for a in AsignacionObra.objects.filter(obra=obra, desde__lte=domingo)
        if a.hasta is None or a.hasta >= lunes]).order_by("nombre")  # fmt: skip
    return _filas(personas, lunes)


def semana_del_personal(lunes: datetime.date) -> list[FilaSemana]:
    """Todo el personal de obra de alta esa semana, con su obra o su ausencia de cada día."""
    from django.db.models import Q

    from estructura.models import Personal

    domingo = lunes + datetime.timedelta(days=6)
    personas = (Personal.objects.exclude(tipo=Personal.ESTRUCTURA)
                .filter(fecha_alta__lte=domingo)
                .filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gt=lunes))
                .order_by("nombre"))  # fmt: skip
    return _filas(personas, lunes)


# ── Coste de las máquinas en obra ─────────────────────────────────────────────


def guardar_coste_maquina(asignacion, coste, coste_por: str, horas_uso, actor):
    """El coste de una máquina en una obra (por día o por hora, con las horas de uso)."""
    if not (puede(actor, PARTE_ASIGNACIONES, "editar", asignacion.obra)
            and puede(actor, "obras", "ver_importes", asignacion.obra)):  # fmt: skip
        raise PermissionDenied
    _exigir(coste is None or coste >= 0, "El coste no puede ser negativo.")
    _exigir(horas_uso is None or horas_uso >= 0, "Las horas no pueden ser negativas.")
    _exigir(coste_por in ("dia", "hora"), "Elige si el coste es por día o por hora.")
    asignacion.coste, asignacion.coste_por, asignacion.horas_uso = coste, coste_por, horas_uso
    return _guardar(asignacion, actor, "Coste de la máquina en obra")


@dataclass
class CosteMaquina:
    asignacion: object
    unidades: Decimal  # días en obra hasta hoy u horas de uso
    importe: Decimal
    aviso: str = ""


def dias_en_obra(asignacion, hoy: datetime.date) -> int:
    """Días naturales en obra hasta hoy (incluidos el primero y el último)."""
    fin = min(asignacion.hasta or hoy, hoy)
    return max((fin - asignacion.desde).days + 1, 0)


def coste_maquinas(obra, hoy: datetime.date | None = None) -> list[CosteMaquina]:
    """El coste de cada máquina que ha estado en la obra hasta hoy: por día, los días
    naturales en obra (alquiler); por hora, las horas de uso escritas. Sin coste o sin horas,
    cuenta 0 y lo dice."""
    hoy = hoy or datetime.date.today()
    filas = []
    for a in obra.asignaciones_maquina.select_related("maquina").order_by("desde", "pk"):
        if a.desde > hoy:
            continue
        if a.coste_por == "hora":
            unidades = a.horas_uso or Decimal("0")
            aviso = "" if a.horas_uso is not None else "sin horas de uso"
        else:
            unidades = Decimal(dias_en_obra(a, hoy))
            aviso = ""
        if a.coste is None:
            aviso = "sin coste"
        importe = ((a.coste or Decimal("0")) * unidades).quantize(Decimal("0.01"))
        filas.append(CosteMaquina(a, unidades, importe, aviso))
    return filas
