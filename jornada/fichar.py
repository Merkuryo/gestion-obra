"""Mi jornada: el trabajador ficha desde el móvil su entrada y su salida y ve sus partes y su
calendario. Solo lo de la persona de la plantilla enlazada con su usuario
(`estructura.Personal.usuario`), con la parte de permisos «mi_jornada».

- `fichar_entrada(usuario)`: un tramo nuevo hoy, a la hora de ahora (al minuto), en su obra del
  día (la de su asignación); sin obra asignada ficha igual (es el registro de jornada) y avisa.
  No si ya tiene un tramo abierto hoy.
- `fichar_salida(usuario)`: cierra el tramo abierto de hoy.
- Un tramo que quedó abierto otro día no lo cierra él: se avisa para que lo corrija quien lleva
  el registro de jornada.
- Sin geolocalización.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.permisos import puede

from .models import Fichaje, HorasParte
from .servicios import _comprobar_fichaje, _de_alta, _guardar

PARTE_MI_JORNADA = "mi_jornada"
MOTIVO = "Fichado desde el móvil"


def persona_de(usuario):
    """La persona de la plantilla enlazada con el usuario, o None."""
    from estructura.models import Personal

    if not usuario.is_authenticated:
        return None
    return Personal.objects.filter(usuario=usuario).first()


def ve_mi_jornada(usuario) -> bool:
    return puede(usuario, PARTE_MI_JORNADA, "ver") and persona_de(usuario) is not None


def _ahora(ahora=None) -> datetime.datetime:
    return timezone.localtime(ahora or timezone.now()).replace(second=0, microsecond=0)


@dataclass
class Dia:
    persona: object
    fecha: datetime.date
    obra: object = None  # la de su asignación hoy
    tramos: list = field(default_factory=list)
    abierto: Fichaje | None = None  # el de hoy sin salida
    abierto_otro_dia: Fichaje | None = None
    ausencia: object = None
    falta_documentacion: bool = False

    @property
    def total(self) -> Decimal:
        return sum((t.horas for t in self.tramos), Decimal("0"))


def dia(persona, ahora=None) -> Dia:
    from personal.models import AsignacionObra, Ausencia

    fecha = _ahora(ahora).date()
    asignacion = (AsignacionObra.objects.filter(personal=persona, desde__lte=fecha)
                  .exclude(hasta__lt=fecha).select_related("obra").first())  # fmt: skip
    tramos = list(Fichaje.objects.filter(personal=persona, fecha=fecha).select_related("obra")
                  .order_by("entrada"))  # fmt: skip
    resultado = Dia(persona=persona, fecha=fecha, tramos=tramos,
                    obra=asignacion.obra if asignacion else None)  # fmt: skip
    resultado.abierto = next((t for t in tramos if t.salida is None), None)
    resultado.abierto_otro_dia = (Fichaje.objects.filter(personal=persona, salida__isnull=True,
                                                         fecha__lt=fecha)
                                  .order_by("-fecha").first())  # fmt: skip
    resultado.ausencia = Ausencia.objects.filter(personal=persona, desde__lte=fecha,
                                                 hasta__gte=fecha).first()  # fmt: skip
    if asignacion is not None:
        from cae.servicios import faltan_para_entrar

        resultado.falta_documentacion = bool(faltan_para_entrar(persona, fecha))
    return resultado


def _exigir_persona(usuario):
    if not puede(usuario, PARTE_MI_JORNADA, "crear"):
        raise PermissionDenied
    persona = persona_de(usuario)
    if persona is None:
        raise PermissionDenied("Tu usuario no está enlazado con ninguna persona de la plantilla.")
    return persona


@transaction.atomic
def fichar_entrada(usuario, ahora=None) -> tuple[Fichaje, list[str]]:
    """El tramo nuevo y los avisos (sin obra hoy, con una ausencia, documentación)."""
    persona = _exigir_persona(usuario)
    momento = _ahora(ahora)
    hoy = dia(persona, momento)
    if not _de_alta(persona, hoy.fecha):
        raise ValidationError("Hoy no estás de alta en la empresa.")
    if hoy.abierto is not None:
        raise ValidationError(f"Ya fichaste la entrada a las {hoy.abierto.entrada:%H:%M}: ficha "
                              "la salida.")  # fmt: skip
    fichaje = Fichaje(personal=persona, fecha=hoy.fecha, entrada=momento.time(), obra=hoy.obra,
                      por_el_trabajador=True)  # fmt: skip
    _comprobar_fichaje(fichaje)
    _guardar(fichaje, usuario, MOTIVO)
    avisos = []
    if hoy.obra is None:
        avisos.append("Hoy no tienes obra asignada: queda la entrada sin obra. Díselo a tu "
                      "encargado.")  # fmt: skip
    if hoy.ausencia is not None:
        avisos.append("Hoy tienes una ausencia registrada: díselo a tu encargado.")
    if hoy.falta_documentacion:
        avisos.append("Te falta documentación para entrar en obra: habla con tu encargado.")
    return fichaje, avisos


@transaction.atomic
def fichar_salida(usuario, ahora=None) -> Fichaje:
    persona = _exigir_persona(usuario)
    momento = _ahora(ahora)
    abierto = (
        Fichaje.objects.select_for_update()
        .filter(personal=persona, fecha=momento.date(), salida__isnull=True)
        .first()
    )
    if abierto is None:
        raise ValidationError("No tienes ninguna entrada abierta hoy.")
    if momento.time() <= abierto.entrada:
        raise ValidationError("Has fichado la entrada hace menos de un minuto.")
    abierto.salida = momento.time()
    _comprobar_fichaje(abierto)
    return _guardar(abierto, usuario, MOTIVO)


def mis_partes(persona, anio: int, mes: int) -> tuple[list, Decimal]:
    """Sus horas en los partes del mes (las de cada obra, día y partida) y el total."""
    primero = datetime.date(anio, mes, 1)
    siguiente = (primero + datetime.timedelta(days=32)).replace(day=1)
    horas = list(HorasParte.objects.filter(personal=persona, parte__fecha__gte=primero,
                                           parte__fecha__lt=siguiente)
                 .select_related("parte__obra", "linea")
                 .order_by("parte__fecha", "parte__obra__codigo"))  # fmt: skip
    return horas, sum((h.horas for h in horas), Decimal("0"))
