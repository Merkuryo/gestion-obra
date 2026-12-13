"""Calendario de cada operario, día a día.

Un día es de trabajo si es de lunes a viernes, la persona está de alta y no es festivo. Los
festivos que le aplican cada día:

- los nacionales;
- los autonómicos de la comunidad de la **obra donde está asignada ese día** (por la provincia
  de la obra; sin asignación, o en una obra sin provincia, los de la comunidad de la empresa);
- los cierres de la empresa y los festivos escritos a mano en su calendario laboral;
- los locales del municipio de la **obra donde está asignada ese día** (sin asignación, o en
  una obra sin población, los del municipio de la empresa). Los festivos locales escritos a mano
  en el calendario de la empresa solo cuentan en el municipio de la empresa, y los autonómicos,
  en su comunidad.

Encima, las vacaciones colectivas del calendario de la empresa y sus ausencias. Para el coste
hora y el cierre mensual sigue mandando el calendario de la empresa (estructura/calculos.py).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass

from estructura.calendario import dias_de, normalizar


@dataclass
class Dia:
    fecha: datetime.date
    de_alta: bool
    festivo: str = ""  # descripción del festivo o del cierre ("" = no es festivo)
    colectivas: bool = False  # vacaciones colectivas de la empresa
    obra: object = None  # la obra donde está asignada ese día
    ausencia: object = None  # su ausencia de ese día

    @property
    def fin_de_semana(self) -> bool:
        return self.fecha.weekday() >= 5

    @property
    def laborable(self) -> bool:
        """Día de trabajo según su calendario (sin contar vacaciones ni ausencias)."""
        return self.de_alta and not self.fin_de_semana and not self.festivo

    @property
    def trabaja(self) -> bool:
        """Laborable, sin vacaciones colectivas y sin ausencia: se le espera en su obra."""
        return self.laborable and not self.colectivas and self.ausencia is None

    def texto(self, ve_tipo: bool = True) -> str:
        """Qué es ese día, en pocas palabras (el tipo de ausencia, solo a quien puede verlo)."""
        if not self.de_alta:
            return "Sin alta"
        if self.fin_de_semana:
            return ""
        if self.festivo:
            return self.festivo
        if self.ausencia is not None:
            return self.ausencia.get_tipo_display() if ve_tipo else "Ausente"
        if self.colectivas:
            return "Vacaciones colectivas"
        return self.obra.codigo if self.obra is not None else "Sin obra"


def _dias(desde, hasta):
    dia = desde
    while dia <= hasta:
        yield dia
        dia += datetime.timedelta(days=1)


class Calendarios:
    """Lo común a todos los operarios entre dos fechas, leído una vez: festivos oficiales,
    cierres y festivos de la empresa y vacaciones colectivas."""

    def __init__(self, desde: datetime.date, hasta: datetime.date):
        from empresa.models import Empresa
        from estructura.models import DiaNoLaborable, FestivoOficial, PeriodoVacaciones

        self.desde, self.hasta = desde, hasta
        empresa = Empresa.actual()
        self.comunidad = empresa.comunidad_autonoma if empresa else ""
        self.municipio = normalizar(empresa.poblacion) if empresa else ""
        anios = range(desde.year, hasta.year + 1)
        self.generales, self.locales_empresa, self.locales = {}, {}, {}
        self.autonomicos = {}  # comunidad → {fecha: nombre}
        self.autonomicos_empresa = {}  # los escritos a mano en el calendario de la empresa
        for f in FestivoOficial.objects.filter(fecha__range=(desde, hasta)):
            nombre = f.descripcion or f.get_ambito_display()
            if f.ambito == FestivoOficial.NACIONAL:
                self.generales[f.fecha] = nombre
            elif f.ambito == FestivoOficial.AUTONOMICO and f.comunidad:
                self.autonomicos.setdefault(f.comunidad, {})[f.fecha] = nombre
            elif f.ambito == FestivoOficial.LOCAL:
                self.locales.setdefault(normalizar(f.municipio), {})[f.fecha] = nombre
        for d in DiaNoLaborable.objects.filter(calendario__anio__in=anios,
                                               fecha__range=(desde, hasta)):  # fmt: skip
            nombre = d.descripcion or d.get_tipo_display()
            if d.tipo == DiaNoLaborable.LOCAL:
                self.locales_empresa[d.fecha] = nombre
            elif d.tipo == DiaNoLaborable.AUTONOMICO:
                self.autonomicos_empresa[d.fecha] = nombre
            else:
                self.generales.setdefault(d.fecha, nombre)
        periodos = PeriodoVacaciones.objects.filter(calendario__anio__in=anios).values_list(
            "desde", "hasta")  # fmt: skip
        self.colectivas = dias_de(periodos)

    def festivo(self, dia, obra) -> str:
        if dia in self.generales:
            return self.generales[dia]
        comunidad = (obra.comunidad_autonoma if obra is not None else "") or self.comunidad
        if comunidad == self.comunidad and dia in self.autonomicos_empresa:
            return self.autonomicos_empresa[dia]
        if dia in self.autonomicos.get(comunidad, {}):
            return self.autonomicos[comunidad][dia]
        municipio = normalizar(obra.poblacion) if obra is not None and obra.poblacion else ""
        municipio = municipio or self.municipio
        if municipio == self.municipio and dia in self.locales_empresa:
            return self.locales_empresa[dia]
        return self.locales.get(municipio, {}).get(dia, "")

    def de(self, persona, asignaciones=None, ausencias=None) -> list[Dia]:
        """Los días de una persona. Sin `asignaciones` ni `ausencias`, se leen."""
        if asignaciones is None:
            asignaciones = list(persona.asignaciones.select_related("obra").filter(
                desde__lte=self.hasta).exclude(hasta__lt=self.desde))  # fmt: skip
        if ausencias is None:
            ausencias = list(persona.ausencias.filter(desde__lte=self.hasta,
                                                      hasta__gte=self.desde))  # fmt: skip
        dias = []
        for dia in _dias(self.desde, self.hasta):
            obra = next((a.obra for a in asignaciones if a.cubre(dia)), None)
            ausencia = next((a for a in ausencias if a.desde <= dia <= a.hasta), None)
            de_alta = persona.fecha_alta <= dia and (persona.fecha_baja is None
                                                     or dia < persona.fecha_baja)  # fmt: skip
            dias.append(Dia(fecha=dia, de_alta=de_alta, festivo=self.festivo(dia, obra),
                            colectivas=dia in self.colectivas, obra=obra,
                            ausencia=ausencia))  # fmt: skip
        return dias
