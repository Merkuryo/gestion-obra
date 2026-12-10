"""Fórmulas del coste hora, sin base de datos: reciben los datos ya leídos.

Coste hora vigente (el que se usa para presupuestar):

    personal_de_alta(f)   = alta ≤ f y (sin baja o f < baja)
    costes_mensuales(f)   = Σ nómina vigente en f del personal de alta
                            + Σ gastos fijos vigentes en f, prorrateados al mes
                            + Σ gastos puntuales ÷ su vida útil en meses (desde su mes)
    operarios(f)          = Σ dedicación a obra del personal de alta (productivo 1, mixto %;
                            el de estructura suma coste, no horas)
    horas_mes_operario    = días laborables del año × jornada ÷ 12 × coeficiente de productividad
    horas_productivas(f)  = horas_mes_operario × operarios(f)
    coste_hora(f)         = costes_mensuales(f) / horas_productivas(f)

Las subcontratas no entran: son coste directo de su partida.

Cierre del mes M (control, no alimenta los presupuestos): nóminas y gastos fijos por los días de
alta o de vigencia en M, gastos puntuales en su mes; horas reales = días laborables de M ×
jornada × operarios por días × coeficiente; coste hora real = costes reales ÷ horas reales,
frente al vigente usado en M (media del vigente de cada día).
"""

import calendar
import datetime
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

CERO, UNO, CIEN = Decimal("0"), Decimal("1"), Decimal("100")
D2, D4 = Decimal("0.01"), Decimal("0.0001")
MESES_PERIODO = {"mensual": 1, "trimestral": 3, "anual": 12}


def r2(valor: Decimal) -> Decimal:
    return valor.quantize(D2, ROUND_HALF_UP)


def r4(valor: Decimal) -> Decimal:
    return valor.quantize(D4, ROUND_HALF_UP)


# ── Datos de entrada ───────────────────────────────────────────────────────────


@dataclass
class Calendario:
    anio: int
    jornada: Decimal
    dias_vacaciones: int = 0
    no_laborables: frozenset = frozenset()  # fechas de festivos y cierres
    coef_productividad: Decimal = CIEN  # %

    def laborables(self, desde: datetime.date, hasta: datetime.date) -> int:
        """Días de lunes a viernes entre dos fechas (incluidas) que no son festivos."""
        dias, dia = 0, desde
        while dia <= hasta:
            if dia.weekday() < 5 and dia not in self.no_laborables:
                dias += 1
            dia += datetime.timedelta(days=1)
        return dias

    @property
    def dias_laborables_anio(self) -> int:
        """Días que trabaja un operario en el año: lunes a viernes − festivos − vacaciones."""
        total = self.laborables(datetime.date(self.anio, 1, 1), datetime.date(self.anio, 12, 31))
        return max(total - self.dias_vacaciones, 0)

    @property
    def horas_anio_operario(self) -> Decimal:
        return self.dias_laborables_anio * self.jornada

    @property
    def factor(self) -> Decimal:
        return self.coef_productividad / CIEN

    @property
    def horas_mes_operario(self) -> Decimal:
        """Horas productivas previstas al mes por operario (media del año)."""
        return self.horas_anio_operario / 12 * self.factor

    def laborables_mes(self, mes: int) -> int:
        ultimo = calendar.monthrange(self.anio, mes)[1]
        return self.laborables(datetime.date(self.anio, mes, 1),
                               datetime.date(self.anio, mes, ultimo))  # fmt: skip


@dataclass
class Persona:
    nombre: str
    dedicacion: Decimal  # productivo 1 · estructura 0 · mixto su % / 100
    alta: datetime.date
    baja: datetime.date | None = None
    nominas: list = field(default_factory=list)  # [(desde, coste mensual)], ordenadas
    seccion: int | None = None

    def de_alta(self, fecha: datetime.date) -> bool:
        return self.alta <= fecha and (self.baja is None or fecha < self.baja)

    def coste_en(self, fecha: datetime.date) -> Decimal:
        """Coste mensual vigente en la fecha (la última nómina que empieza antes o ese día)."""
        coste = CERO
        for desde, importe in self.nominas:
            if desde <= fecha:
                coste = importe
        return coste


@dataclass
class Gasto:
    importe: Decimal
    periodicidad: str  # mensual · trimestral · anual · puntual
    desde: datetime.date
    hasta: datetime.date | None = None
    prorrateo_meses: int = 1
    seccion: int | None = None

    @property
    def mensual(self) -> Decimal:
        """Lo que carga al mes: anual ÷ 12, trimestral ÷ 3; puntual ÷ los meses en que se
        reparte."""
        meses = self.prorrateo_meses if self.periodicidad == "puntual" else (
            MESES_PERIODO[self.periodicidad])  # fmt: skip
        return self.importe / Decimal(max(meses, 1))

    def _meses_puntual(self, fecha):
        transcurridos = (fecha.year - self.desde.year) * 12 + fecha.month - self.desde.month
        return 0 <= transcurridos < max(self.prorrateo_meses, 1)

    def vigente_en(self, fecha: datetime.date) -> bool:
        if self.periodicidad == "puntual":
            return self._meses_puntual(fecha)
        return self.desde <= fecha and (self.hasta is None or fecha <= self.hasta)


# ── Coste hora previsto (en tiempo real) ───────────────────────────────────────


@dataclass
class CosteHora:
    fecha: datetime.date
    coste_hora: Decimal | None
    nominas_productivas: Decimal = CERO
    nominas_estructura: Decimal = CERO
    gastos: Decimal = CERO
    operarios_productivos: Decimal = CERO
    personas_estructura: Decimal = CERO
    horas_anio_operario: Decimal = CERO
    horas_productivas: Decimal = CERO
    jornada: Decimal = CERO
    avisos: list = field(default_factory=list)
    origen: str = "calculado"  # «manual»: el provisional de Empresa, sin datos para calcularlo

    @property
    def costes(self) -> Decimal:
        return self.nominas_productivas + self.nominas_estructura + self.gastos

    @property
    def coste_dia(self) -> Decimal | None:
        return None if self.coste_hora is None else r2(self.coste_hora * self.jornada)

    def desglose(self) -> dict:
        """Para guardarlo en JSON (en el presupuesto, que copia el coste hora del día)."""
        texto = {"fecha": self.fecha.isoformat(), "avisos": list(self.avisos),
                 "origen": self.origen}  # fmt: skip
        for nombre in ("coste_hora", "nominas_productivas", "nominas_estructura", "gastos",
                       "operarios_productivos", "personas_estructura", "horas_anio_operario",
                       "horas_productivas", "jornada"):  # fmt: skip
            valor = getattr(self, nombre)
            texto[nombre] = None if valor is None else str(valor)
        texto["costes"] = str(self.costes)
        return texto


def _reparto(personas, fecha):
    """(nóminas productivas, nóminas de estructura, operarios, personas de estructura)."""
    productivas = estructura = operarios = personas_estructura = CERO
    for persona in personas:
        if not persona.de_alta(fecha):
            continue
        coste = persona.coste_en(fecha)
        productivas += coste * persona.dedicacion
        estructura += coste * (UNO - persona.dedicacion)
        operarios += persona.dedicacion
        personas_estructura += UNO - persona.dedicacion
    return productivas, estructura, operarios, personas_estructura


def coste_hora(fecha, calendarios: dict, personas, gastos) -> CosteHora:
    """Coste hora previsto a una fecha con lo registrado para esa fecha."""
    productivas, estructura, operarios, personas_estructura = _reparto(personas, fecha)
    total_gastos = sum((g.mensual for g in gastos if g.vigente_en(fecha)), CERO)
    resultado = CosteHora(
        fecha=fecha, coste_hora=None, nominas_productivas=r2(productivas),
        nominas_estructura=r2(estructura), gastos=r2(total_gastos),
        operarios_productivos=operarios, personas_estructura=personas_estructura,
    )  # fmt: skip
    cal = calendarios.get(fecha.year)
    if cal is None:
        resultado.avisos.append(f"Falta el calendario laboral de {fecha.year}.")
        return resultado
    resultado.jornada = cal.jornada
    resultado.horas_anio_operario = cal.horas_anio_operario
    resultado.horas_productivas = r2(cal.horas_mes_operario * operarios)
    if resultado.horas_productivas <= 0:
        resultado.avisos.append("No hay personal productivo de alta en esa fecha.")
        return resultado
    resultado.coste_hora = r4(resultado.costes / resultado.horas_productivas)
    return resultado


# ── Cierre mensual (real) ──────────────────────────────────────────────────────


@dataclass
class Cierre:
    anio: int
    mes: int
    dias_laborables: int = 0
    jornada: Decimal = CERO
    operarios_productivos: Decimal = CERO
    personas_estructura: Decimal = CERO
    nominas_productivas: Decimal = CERO
    nominas_estructura: Decimal = CERO
    gastos_estructura: Decimal = CERO
    horas_teoricas: Decimal = CERO
    horas_efectivas: Decimal = CERO
    pct_horas_efectivas: Decimal = CERO
    coste_hora_real: Decimal | None = None
    coste_hora_previsto: Decimal | None = None
    desviacion_pct: Decimal | None = None
    por_seccion: list = field(default_factory=list)
    avisos: list = field(default_factory=list)


def _dias(anio, mes):
    ultimo = calendar.monthrange(anio, mes)[1]
    return [datetime.date(anio, mes, d) for d in range(1, ultimo + 1)]


def cierre(anio, mes, calendarios, personas, gastos, otros_costes=CERO) -> Cierre:
    """Costes reales del mes por días, horas teóricas (media anual) y efectivas, coste hora
    real y desviación frente al previsto del mes (media de los previstos diarios)."""
    dias = _dias(anio, mes)
    n = Decimal(len(dias))
    resultado = Cierre(anio=anio, mes=mes)
    seccion_horas = defaultdict(lambda: CERO)  # operarios por sección
    directa = defaultdict(lambda: CERO)  # estructura con sección (nóminas y gastos)
    productivas_sec = defaultdict(lambda: CERO)
    comun = CERO
    for persona in personas:
        for dia in dias:
            if not persona.de_alta(dia):
                continue
            coste = persona.coste_en(dia) / n
            parte_obra = coste * persona.dedicacion
            parte_estructura = coste - parte_obra
            resultado.nominas_productivas += parte_obra
            resultado.nominas_estructura += parte_estructura
            resultado.operarios_productivos += persona.dedicacion / n
            resultado.personas_estructura += (UNO - persona.dedicacion) / n
            seccion_horas[persona.seccion] += persona.dedicacion / n
            productivas_sec[persona.seccion] += parte_obra
            if persona.seccion is None:
                comun += parte_estructura
            else:
                directa[persona.seccion] += parte_estructura
    for gasto in gastos:
        if gasto.periodicidad == "puntual":
            importe = gasto.mensual if gasto.vigente_en(dias[0]) else CERO
        else:
            importe = gasto.mensual * sum(1 for d in dias if gasto.vigente_en(d)) / n
        resultado.gastos_estructura += importe
        if gasto.seccion is None:
            comun += importe
        else:
            directa[gasto.seccion] += importe
    comun += otros_costes
    for nombre in ("nominas_productivas", "nominas_estructura", "gastos_estructura"):
        setattr(resultado, nombre, r2(getattr(resultado, nombre)))
    resultado.operarios_productivos = r2(resultado.operarios_productivos)
    resultado.personas_estructura = r2(resultado.personas_estructura)

    cal = calendarios.get(anio)
    if cal is None:
        resultado.avisos.append(f"Falta el calendario laboral de {anio}.")
        return resultado
    resultado.dias_laborables = cal.laborables_mes(mes)
    resultado.jornada = cal.jornada
    media = cal.horas_mes_operario
    resultado.horas_teoricas = r2(media * resultado.operarios_productivos)
    # Horas reales del mes (control): sus días laborables, no la media del año
    horas_operario = resultado.dias_laborables * cal.jornada * cal.factor
    resultado.horas_efectivas = r2(horas_operario * resultado.operarios_productivos)
    costes = (resultado.nominas_productivas + resultado.nominas_estructura
              + resultado.gastos_estructura + otros_costes)  # fmt: skip
    if resultado.horas_efectivas > 0:
        resultado.pct_horas_efectivas = r2(resultado.horas_efectivas / resultado.horas_teoricas
                                           * CIEN)  # fmt: skip
        resultado.coste_hora_real = r4(costes / resultado.horas_efectivas)
    else:
        resultado.avisos.append("No hubo personal productivo de alta en el mes.")
    previstos = [coste_hora(d, calendarios, personas, gastos).coste_hora for d in dias]
    previstos = [p for p in previstos if p is not None]
    if previstos:
        resultado.coste_hora_previsto = r4(sum(previstos, CERO) / len(previstos))
    if resultado.coste_hora_real is not None and resultado.coste_hora_previsto:
        resultado.desviacion_pct = r2((resultado.coste_hora_real - resultado.coste_hora_previsto)
                                      / resultado.coste_hora_previsto * CIEN)  # fmt: skip
    resultado.por_seccion = _por_seccion(seccion_horas, productivas_sec, directa, comun,
                                         horas_operario)  # fmt: skip
    return resultado


def _por_seccion(operarios, productivas, directa, comun, media_horas):
    """Reparto de la estructura común entre secciones por sus horas productivas."""
    horas = {s: media_horas * o for s, o in operarios.items() if o > 0}
    total = sum(horas.values(), CERO)
    filas = []
    for seccion in set(horas) | set(directa):
        h = horas.get(seccion, CERO)
        estructura = directa.get(seccion, CERO) + (comun * h / total if total else CERO)
        coste = productivas.get(seccion, CERO) + estructura
        filas.append({
            "seccion": seccion, "horas": str(r2(h)), "estructura": str(r2(estructura)),
            "coste_hora": str(r4(coste / h)) if h else None,
        })  # fmt: skip
    return sorted(filas, key=lambda f: (f["seccion"] is None, f["seccion"] or 0))


def desviacion(actual: Decimal, referencia: Decimal) -> Decimal | None:
    """(actual − referencia) / referencia, en %."""
    if not referencia:
        return None
    return r2((actual - referencia) / referencia * CIEN)
