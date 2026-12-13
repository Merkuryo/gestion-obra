"""Análisis del coste hora y simulador «¿qué pasa si…?».

Las fórmulas están en estructura/calculos.py (`analizar`, `simular`): el simulador llama a la
misma función que el coste hora vigente (`calculos.coste_hora`, con
`Calendario.horas_productivas_anio`), así que con los mismos datos da lo mismo. Aquí se leen los
datos, se guardan el precio hora de referencia y los escenarios con nombre (solo sus cambios:
nunca se tocan el personal, los gastos ni el calendario reales) y se recalcula la partida tipo.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.permisos import puede

from . import calculos
from .models import PARTE_ANALISIS, EscenarioCosteHora, PrecioHoraReferencia
from .servicios import Datos, _guardar

CERO = Decimal("0")


def _comprobar(usuario, accion="editar"):
    if not puede(usuario, PARTE_ANALISIS, accion):
        raise PermissionDenied("No tienes permiso para cambiar el análisis del coste hora.")


# ── Precio hora de referencia ──────────────────────────────────────────────────


def precio_referencia(fecha: datetime.date | None = None) -> PrecioHoraReferencia | None:
    """El último precio hora de referencia que ya ha empezado."""
    fecha = fecha or timezone.localdate()
    return PrecioHoraReferencia.objects.filter(vigente_desde__lte=fecha).first()


@transaction.atomic
def guardar_referencia(referencia: PrecioHoraReferencia, usuario) -> PrecioHoraReferencia:
    _comprobar(usuario, "crear" if referencia._state.adding else "editar")
    referencia._change_reason = "Alta" if referencia._state.adding else "Cambio"
    return _guardar(referencia, usuario)


# ── Análisis ───────────────────────────────────────────────────────────────────


def analisis(fecha: datetime.date | None = None, datos: Datos | None = None) -> calculos.Analisis:
    """Descomposición del coste hora a una fecha (hoy por defecto) y comparación con el precio
    hora de referencia vigente."""
    fecha = fecha or timezone.localdate()
    datos = datos or Datos()
    referencia = precio_referencia(fecha)
    return calculos.analizar(datos.coste_hora(fecha), referencia.importe if referencia else None)


def evolucion(meses: int = 12, hoy: datetime.date | None = None) -> list:
    """[(primer día del mes, Analisis)] de los últimos meses, del más antiguo a este."""
    hoy = hoy or timezone.localdate()
    datos = Datos()
    filas, anio, mes = [], hoy.year, hoy.month
    for _ in range(meses):
        dia = datetime.date(anio, mes, 1)
        filas.append((dia, calculos.analizar(datos.coste_hora(dia))))
        anio, mes = (anio, mes - 1) if mes > 1 else (anio - 1, 12)
    return list(reversed(filas))


# ── Simulador ──────────────────────────────────────────────────────────────────


def _decimal(valor, campo, defecto=None):
    if valor in (None, ""):
        return defecto
    try:
        return Decimal(str(valor))
    except InvalidOperation as error:
        raise ValidationError({campo: "No es un número."}) from error


def cambios_de(datos: dict) -> calculos.Cambios:
    """Los cambios guardados en un escenario (JSON) → calculos.Cambios."""
    datos = datos or {}
    gastos = [(g.get("concepto", ""), _decimal(g.get("importe"), "gastos_nuevos", CERO),
               g.get("periodicidad", "mensual")) for g in datos.get("gastos_nuevos", [])
              if g.get("importe") not in (None, "")]  # fmt: skip
    vacaciones = datos.get("dias_vacaciones")
    return calculos.Cambios(
        operarios_nuevos=int(datos.get("operarios_nuevos") or 0),
        coste_operario=_decimal(datos.get("coste_operario"), "coste_operario"),
        estructura_nuevos=int(datos.get("estructura_nuevos") or 0),
        coste_estructura=_decimal(datos.get("coste_estructura"), "coste_estructura"),
        quitar_personas=frozenset(int(p) for p in datos.get("quitar_personas", [])),
        pct_sueldos_productivos=_decimal(datos.get("pct_sueldos_productivos"),
                                         "pct_sueldos_productivos", CERO),
        pct_sueldos_estructura=_decimal(datos.get("pct_sueldos_estructura"),
                                        "pct_sueldos_estructura", CERO),
        gastos_nuevos=gastos,
        quitar_gastos=frozenset(int(g) for g in datos.get("quitar_gastos", [])),
        dias_vacaciones=None if vacaciones in (None, "") else int(vacaciones),
        jornada=_decimal(datos.get("jornada"), "jornada"),
    )  # fmt: skip


def cambios_a_json(cambios: calculos.Cambios) -> dict:
    """calculos.Cambios → JSON (solo lo que cambia; los números como texto)."""

    def texto(valor):
        return None if valor is None else str(valor)

    datos = {
        "operarios_nuevos": cambios.operarios_nuevos,
        "coste_operario": texto(cambios.coste_operario),
        "estructura_nuevos": cambios.estructura_nuevos,
        "coste_estructura": texto(cambios.coste_estructura),
        "quitar_personas": sorted(cambios.quitar_personas),
        "pct_sueldos_productivos": texto(cambios.pct_sueldos_productivos or None),
        "pct_sueldos_estructura": texto(cambios.pct_sueldos_estructura or None),
        "gastos_nuevos": [{"concepto": c, "importe": str(i), "periodicidad": p}
                          for c, i, p in cambios.gastos_nuevos],
        "quitar_gastos": sorted(cambios.quitar_gastos),
        "dias_vacaciones": cambios.dias_vacaciones,
        "jornada": texto(cambios.jornada),
    }  # fmt: skip
    return {k: v for k, v in datos.items() if v not in (None, 0, [], "")}


@dataclass
class Resultado:
    """Lo que enseña el simulador: el coste hora vigente y el simulado, su análisis y la
    partida tipo con cada uno (y con el precio hora de referencia)."""

    simulacion: calculos.Simulacion
    analisis_vigente: calculos.Analisis
    analisis_simulado: calculos.Analisis
    referencia: PrecioHoraReferencia | None = None
    partida: object = None
    partida_vigente: object = None  # presupuestos.calculos.Calculo
    partida_simulada: object = None
    partida_referencia: object = None
    aviso_partida: str = ""


def simular(cambios: calculos.Cambios, partida=None,
            fecha: datetime.date | None = None) -> Resultado:  # fmt: skip
    """Simula los cambios a una fecha (hoy por defecto). No guarda nada."""
    fecha = fecha or timezone.localdate()
    datos = Datos()
    simulacion = calculos.simular(fecha, datos.calendarios, datos.personas, datos.gastos,
                                  cambios)  # fmt: skip
    referencia = precio_referencia(fecha)
    importe = referencia.importe if referencia else None
    resultado = Resultado(
        simulacion=simulacion, referencia=referencia, partida=partida,
        analisis_vigente=calculos.analizar(simulacion.vigente, importe),
        analisis_simulado=calculos.analizar(simulacion.simulado, importe),
    )  # fmt: skip
    if partida is not None:
        from presupuestos.valoracion import calculo_partida_tipo

        resultado.partida_vigente = calculo_partida_tipo(partida, simulacion.vigente.coste_hora)
        resultado.partida_simulada = calculo_partida_tipo(partida, simulacion.simulado.coste_hora)
        if importe is not None:
            resultado.partida_referencia = calculo_partida_tipo(partida, importe)
        if not resultado.partida_vigente.horas_ud:
            resultado.aviso_partida = ("La partida no tiene mano de obra propia: el coste hora no "
                                       "cambia su precio.")  # fmt: skip
    return resultado


# ── Escenarios guardados ───────────────────────────────────────────────────────


@transaction.atomic
def guardar_escenario(escenario: EscenarioCosteHora, cambios: calculos.Cambios,
                      usuario) -> EscenarioCosteHora:  # fmt: skip
    """Guarda (o actualiza) un escenario con nombre: solo los cambios y la partida tipo."""
    _comprobar(usuario, "crear" if escenario._state.adding else "editar")
    escenario.cambios = cambios_a_json(cambios)
    escenario._change_reason = "Alta" if escenario._state.adding else "Cambio"
    return _guardar(escenario, usuario)


@transaction.atomic
def eliminar_escenario(escenario: EscenarioCosteHora, usuario):
    _comprobar(usuario)
    escenario._change_reason = "Eliminado"
    escenario.delete()
