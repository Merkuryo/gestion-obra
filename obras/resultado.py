"""Resultado de la obra a origen (ficha de la obra):

    margen = venta certificada − coste de subcontratas − mano de obra propia

- Venta certificada: lo aprobado a origen en las valoradas propias (por sección, la última
  aprobada). Se enseña también lo reconocido por el cliente (Σ proformas recibidas) y la
  desviación entre los dos.
- Coste de subcontratas: Σ proformas emitidas a subcontratas (sin borradores ni anuladas);
  no se registran como gasto aparte, para no contarlas dos veces.
- Mano de obra propia: horas de los partes de trabajo × coste hora de cada día (el real del
  cierre si el mes está cerrado; si no, el vigente ese día, provisional). Sin partes, no se
  resta y se dice.
- Maquinaria: las máquinas en obra (coste por día × días en obra hasta hoy, o por hora × horas
  de uso; personal/servicios.coste_maquinas)."""

from dataclasses import dataclass
from decimal import Decimal

from . import produccion

CERO = Decimal("0")


@dataclass
class ResultadoObra:
    venta: Decimal
    reconocido: Decimal
    desviacion: Decimal
    subcontratas: Decimal
    mano_obra: Decimal | None  # None: sin partes de horas
    maquinaria: Decimal
    margen: Decimal
    pct_margen: Decimal | None
    detalle_mano_obra: object = None  # jornada.servicios.ManoObra
    detalle_maquinaria: list = None  # [personal.servicios.CosteMaquina]


def horas_por_coste(obra):
    """Horas de los partes × coste hora (jornada.servicios.ManoObra), o None sin partes."""
    from jornada import servicios as jornada

    return jornada.mano_obra(obra)


def resultado(obra, hoy=None) -> ResultadoObra:
    from personal.servicios import coste_maquinas
    from proformas import servicios as proformas

    venta = produccion.resumen_obra(obra)["aprobado_origen"]
    reconocido = proformas.facturado(obra)
    subcontratas = proformas.coste_subcontratas(obra)
    detalle = horas_por_coste(obra)
    mano_obra = detalle.coste if detalle is not None else None
    maquinas = coste_maquinas(obra, hoy)
    maquinaria = sum((m.importe for m in maquinas), CERO)
    margen = venta - subcontratas - (mano_obra or CERO) - maquinaria
    pct = (margen / venta * 100).quantize(Decimal("0.01")) if venta else None
    return ResultadoObra(venta=venta, reconocido=reconocido, desviacion=venta - reconocido,
                         subcontratas=subcontratas, mano_obra=mano_obra,
                         maquinaria=maquinaria, margen=margen, pct_margen=pct,
                         detalle_mano_obra=detalle, detalle_maquinaria=maquinas)  # fmt: skip
