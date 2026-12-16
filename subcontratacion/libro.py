"""Libro de Subcontratación de una obra: una fila por cada subcontrata con contrato aprobado, en
el orden en que se aprobó, con su nivel en la cadena (quién la contrata), las fechas en que
trabaja en la obra y cuántos trabajadores suyos han entrado; y la comprobación del nivel
máximo de subcontratación de la empresa.

- Nivel: el de la subcontrata comitente + 1 o, si la contratamos nosotros, nuestro nivel en la
  obra + 1 (ContratoSubcontrata.nivel).
- Entrada: la primera entrada en obra de uno de sus trabajadores o, sin entradas, el día en que
  se aprobó el contrato. Salida: la última salida, si ninguno sigue en la obra.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field

from django.db.models import Max, Min

from .models import ContratoSubcontrata


@dataclass
class FilaLibro:
    orden: int
    contrato: ContratoSubcontrata
    nivel: int
    comitente: str
    entrada: datetime.date | None
    salida: datetime.date | None
    trabajadores: int
    avisos: list = field(default_factory=list)


def filas(obra) -> list[FilaLibro]:
    from empresa.models import Empresa
    from personal.models import AsignacionTrabajadorSubcontrata

    from .servicios import nivel_maximo

    maximo = nivel_maximo()
    nosotros = str(Empresa.actual() or "Nosotros")
    contratos = (ContratoSubcontrata.objects.filter(obra=obra,
                                                     estado__in=ContratoSubcontrata.VIGENTES)
                 .select_related("subcontrata", "comitente__subcontrata", "obra", "seccion")
                 .order_by("aprobado_en", "pk"))  # fmt: skip
    resultado = []
    for orden, contrato in enumerate(contratos, start=1):
        entradas = AsignacionTrabajadorSubcontrata.objects.filter(
            obra=obra, trabajador__subcontrata=contrato.subcontrata)  # fmt: skip
        fechas = entradas.aggregate(primera=Min("desde"), ultima=Max("hasta"))
        sigue = entradas.filter(hasta__isnull=True).exists()
        entrada = fechas["primera"] or (contrato.aprobado_en.date() if contrato.aprobado_en
                                        else None)  # fmt: skip
        avisos = []
        if contrato.nivel > maximo:
            avisos.append(f"Supera el nivel máximo de subcontratación ({maximo}).")
        comitente = str(contrato.comitente.subcontrata) if contrato.comitente_id else nosotros
        resultado.append(FilaLibro(
            orden, contrato, contrato.nivel, comitente, entrada,
            None if sigue else fechas["ultima"],
            entradas.values("trabajador").distinct().count(), avisos))  # fmt: skip
    return resultado


def avisos_obra(obra) -> list[str]:
    from .servicios import nivel_maximo

    maximo = nivel_maximo()
    if obra.nivel_propio + 1 > maximo:
        return [f"Con nuestro nivel en la obra ({obra.nivel_propio}), cualquier subcontrata "
                f"superaría el nivel máximo ({maximo})."]  # fmt: skip
    return []
