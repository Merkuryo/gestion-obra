"""Fórmulas del coste hora, sin base de datos: reciben los datos ya leídos.

Todo se prorratea al año, como las pagas extra y los gastos anuales. Una sola función da las
horas productivas del año por operario (`Calendario.horas_productivas_anio`): la usan el coste
hora vigente, el cierre mensual y, cuando llegue, el simulador.

    horas_productivas_anio = (lunes a viernes del año − festivos y cierres − vacaciones)
                             × jornada × coeficiente de productividad

Las vacaciones del año son las del convenio (`dias_vacaciones`) o, si son más, los días de
vacaciones marcados en el calendario.

Coste hora vigente (el que se usa para presupuestar):

    personal_de_alta(f)   = alta ≤ f y (sin baja o f < baja)
    costes_mensuales(f)   = Σ nómina vigente en f del personal de alta
                            + Σ gastos fijos vigentes en f, prorrateados al mes
                            + Σ gastos puntuales ÷ su vida útil en meses (desde su mes)
    operarios(f)          = Σ dedicación a obra del personal de alta (productivo 1, mixto %;
                            el de estructura suma coste, no horas)
    horas_productivas(f)  = horas_productivas_anio ÷ 12 × operarios(f)
    coste_hora(f)         = costes_mensuales(f) / horas_productivas(f)
                          = coste anual ÷ horas productivas anuales

Las subcontratas no entran: son coste directo de su partida.

Cierre del mes M (control, no alimenta los presupuestos): nóminas y gastos fijos por los días de
alta o de vigencia en M, gastos puntuales en su mes. El coste hora real del mes se calcula con
la parte del año de las horas (horas_productivas_anio ÷ 12 × operarios por días), igual que el
vigente, y se compara con el vigente usado en M (media del de cada día): sin cambios de personal
ni de gastos, la desviación es 0. Aparte, las horas de trabajo del mes según el calendario
(días laborables de M sin festivos ni vacaciones colectivas, menos su parte de las demás
vacaciones del año repartidas en proporción a esos días, × jornada × coeficiente × operarios)
frente a esa parte del año dicen si el mes rinde más o menos horas que la media; los 12 meses
suman las horas del año. Si hay ausencias registradas en el mes (vacaciones, bajas, permisos de
cada persona), las horas del mes se cuentan con ellas, persona a persona, en lugar del reparto
de las vacaciones.
"""

import calendar
import dataclasses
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
    dias_vacaciones: int = 0  # del convenio, por trabajador y año
    no_laborables: frozenset = frozenset()  # fechas de festivos y cierres
    coef_productividad: Decimal = CIEN  # %
    vacaciones: frozenset = frozenset()  # fechas de vacaciones marcadas en el calendario

    def laborables(self, desde: datetime.date, hasta: datetime.date) -> int:
        """Días de lunes a viernes entre dos fechas (incluidas) que no son festivos."""
        dias, dia = 0, desde
        while dia <= hasta:
            if dia.weekday() < 5 and dia not in self.no_laborables:
                dias += 1
            dia += datetime.timedelta(days=1)
        return dias

    def _vacaciones_entre(self, desde, hasta) -> int:
        """Días de vacaciones marcados entre dos fechas que caen en día laborable."""
        return sum(1 for d in self.vacaciones if desde <= d <= hasta and d.weekday() < 5
                   and d not in self.no_laborables)  # fmt: skip

    @property
    def vacaciones_anio(self) -> int:
        """Las del convenio o, si son más, las marcadas en el calendario."""
        marcadas = self._vacaciones_entre(datetime.date(self.anio, 1, 1),
                                          datetime.date(self.anio, 12, 31))  # fmt: skip
        return max(self.dias_vacaciones, marcadas)

    @property
    def dias_laborables_anio(self) -> int:
        """Días que trabaja un operario en el año: lunes a viernes − festivos − vacaciones."""
        total = self.laborables(datetime.date(self.anio, 1, 1), datetime.date(self.anio, 12, 31))
        return max(total - self.vacaciones_anio, 0)

    @property
    def horas_anio_operario(self) -> Decimal:
        return self.dias_laborables_anio * self.jornada

    @property
    def factor(self) -> Decimal:
        return self.coef_productividad / CIEN

    @property
    def horas_productivas_anio(self) -> Decimal:
        """Horas productivas del año por operario. La única fuente de horas: el coste hora
        vigente, el cierre y el simulador usan esta."""
        return self.horas_anio_operario * self.factor

    @property
    def horas_mes_operario(self) -> Decimal:
        """Horas productivas al mes por operario: la parte del año (horas del año ÷ 12)."""
        return self.horas_productivas_anio / 12

    def laborables_mes(self, mes: int) -> int:
        ultimo = calendar.monthrange(self.anio, mes)[1]
        return self.laborables(datetime.date(self.anio, mes, 1),
                               datetime.date(self.anio, mes, ultimo))  # fmt: skip

    def vacaciones_mes(self, mes: int) -> int:
        ultimo = calendar.monthrange(self.anio, mes)[1]
        return self._vacaciones_entre(datetime.date(self.anio, mes, 1),
                                      datetime.date(self.anio, mes, ultimo))  # fmt: skip

    def disponibles_mes(self, mes: int) -> int:
        """Días laborables del mes sin festivos ni vacaciones colectivas."""
        return self.laborables_mes(mes) - self.vacaciones_mes(mes)

    @property
    def vacaciones_sin_periodo(self) -> int:
        """Días de vacaciones del año que no cubren los periodos colectivos (los coge cada
        trabajador cuando sea)."""
        return self.vacaciones_anio - self.vacaciones_mes_anio

    @property
    def vacaciones_mes_anio(self) -> int:
        return self._vacaciones_entre(datetime.date(self.anio, 1, 1),
                                      datetime.date(self.anio, 12, 31))  # fmt: skip

    def vacaciones_repartidas_mes(self, mes: int) -> Decimal:
        """Parte del mes de las vacaciones sin periodo: repartidas entre los 12 meses en
        proporción a sus días disponibles (laborables sin festivos ni vacaciones colectivas).
        Cuando existan las ausencias reales por operario, el cierre usará las reales."""
        total = sum(self.disponibles_mes(m) for m in range(1, 13))
        if not total or not self.vacaciones_sin_periodo:
            return CERO
        return Decimal(self.vacaciones_sin_periodo) * self.disponibles_mes(mes) / total

    def dias_trabajo_mes(self, mes: int) -> Decimal:
        """Días que se trabajan en el mes: sin festivos, sin vacaciones colectivas y sin su
        parte de las demás vacaciones del año. Los 12 meses suman los días de trabajo del año."""
        return self.disponibles_mes(mes) - self.vacaciones_repartidas_mes(mes)


SIN_VACACIONES = ("Sin vacaciones en el calendario: las horas del mes pueden salir por encima "
                  "del 100 %.")  # fmt: skip


@dataclass
class Persona:
    nombre: str
    dedicacion: Decimal  # productivo 1 · estructura 0 · mixto su % / 100
    alta: datetime.date
    baja: datetime.date | None = None
    nominas: list = field(default_factory=list)  # [(desde, coste mensual)], ordenadas
    seccion: int | None = None
    clave: int | None = None  # la de la base de datos (para quitarla en el simulador)
    ausencias: frozenset = frozenset()  # fechas de sus ausencias (vacaciones, bajas, permisos)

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
    clave: int | None = None
    concepto: str = ""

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
    horas_teoricas: Decimal = CERO  # la parte del año: horas productivas del año ÷ 12
    horas_efectivas: Decimal = CERO  # las del mes según el calendario
    pct_horas_efectivas: Decimal = CERO
    coste_hora_real: Decimal | None = None
    coste_hora_previsto: Decimal | None = None
    desviacion_pct: Decimal | None = None
    por_seccion: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    con_ausencias: bool = False  # horas del mes con las ausencias reales, no con el reparto
    dias_ausencia: Decimal = CERO  # días laborables de ausencia × dedicación a obra


def _dias(anio, mes):
    ultimo = calendar.monthrange(anio, mes)[1]
    return [datetime.date(anio, mes, d) for d in range(1, ultimo + 1)]


def cierre(anio, mes, calendarios, personas, gastos, otros_costes=CERO) -> Cierre:
    """Costes reales del mes por días; coste hora real con la parte del año de las horas y
    desviación frente al vigente del mes (media de los diarios); horas de trabajo del mes según
    el calendario frente a la parte del año."""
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
    if not cal.vacaciones:
        resultado.avisos.append(SIN_VACACIONES)
    resultado.dias_laborables = cal.disponibles_mes(mes)
    resultado.jornada = cal.jornada
    # La parte del año (la misma que usa el coste hora vigente) y las horas de trabajo del
    # mes según el calendario, para ver si el mes rinde más o menos que la media
    media = cal.horas_mes_operario
    resultado.horas_teoricas = r2(media * resultado.operarios_productivos)
    if _hay_ausencias(personas, dias):
        resultado.con_ausencias = True
        trabajo, resultado.dias_ausencia = _dias_con_ausencias(personas, dias, cal)
        resultado.horas_efectivas = r2(trabajo * cal.jornada * cal.factor)
    else:
        horas_mes = cal.dias_trabajo_mes(mes) * cal.jornada * cal.factor
        resultado.horas_efectivas = r2(horas_mes * resultado.operarios_productivos)
    costes = (resultado.nominas_productivas + resultado.nominas_estructura
              + resultado.gastos_estructura + otros_costes)  # fmt: skip
    if resultado.horas_teoricas > 0:
        resultado.pct_horas_efectivas = r2(resultado.horas_efectivas / resultado.horas_teoricas
                                           * CIEN)  # fmt: skip
        resultado.coste_hora_real = r4(costes / resultado.horas_teoricas)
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
                                         media)  # fmt: skip
    return resultado


def _hay_ausencias(personas, dias) -> bool:
    """¿Hay ausencias registradas del personal que produce en obra en esos días?"""
    return any(p.dedicacion and p.ausencias.intersection(dias) for p in personas)


def _dias_con_ausencias(personas, dias, cal):
    """(días de trabajo, días de ausencia) del mes con las ausencias reales, por dedicación a
    obra: cada persona de alta, en los laborables sin festivos ni vacaciones colectivas."""
    trabajo = ausencia = CERO
    for persona in personas:
        if not persona.dedicacion:
            continue
        for dia in dias:
            if (not persona.de_alta(dia) or dia.weekday() >= 5 or dia in cal.no_laborables
                    or dia in cal.vacaciones):  # fmt: skip
                continue
            if dia in persona.ausencias:
                ausencia += persona.dedicacion
            else:
                trabajo += persona.dedicacion
    return trabajo, r2(ausencia)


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


# ── Análisis del coste hora ────────────────────────────────────────────────────


@dataclass
class Analisis:
    """De qué está hecho el coste hora y cuánto pesa la estructura. Todo por hora productiva
    (las del mes: la parte del año), así que las tres partes suman el coste hora."""

    coste: CosteHora
    operario_h: Decimal | None = None  # nóminas productivas / horas
    estructura_personal_h: Decimal | None = None  # nóminas de estructura / horas
    resto_estructura_h: Decimal | None = None  # gastos / horas
    peso_estructura_pct: Decimal | None = None
    ratio_personas: Decimal | None = None  # personas de estructura / operarios productivos
    ratio_coste: Decimal | None = None  # coste de estructura / nóminas productivas
    horas_por_persona_estructura: Decimal | None = None  # horas productivas del mes / persona
    referencia: Decimal | None = None
    diferencia_referencia: Decimal | None = None  # referencia − coste hora
    diferencia_referencia_pct: Decimal | None = None
    horas_para_absorber: Decimal | None = None  # con la referencia, horas al mes necesarias

    @property
    def estructura_h(self) -> Decimal | None:
        if self.estructura_personal_h is None:
            return None
        return self.estructura_personal_h + self.resto_estructura_h

    @property
    def margen_estructura_h(self) -> Decimal | None:
        """Lo que deja cada hora productiva para la estructura al precio de referencia."""
        if self.referencia is None or self.operario_h is None:
            return None
        return self.referencia - self.operario_h

    @property
    def coste_estructura(self) -> Decimal:
        """Lo que cuesta al mes la estructura: su personal y los gastos."""
        return self.coste.nominas_estructura + self.coste.gastos


def analizar(coste: CosteHora, referencia: Decimal | None = None) -> Analisis:
    """Descompone el coste hora y lo compara con un precio hora de referencia:

    operario_h            = nóminas productivas / horas productivas
    estructura_personal_h = nóminas de estructura / horas productivas
    resto_estructura_h    = gastos de estructura / horas productivas
    peso_estructura_%     = (estructura_personal_h + resto_estructura_h) / coste hora
    ratio_personas        = personas de estructura / operarios productivos
    ratio_coste           = (nóminas de estructura + gastos) / nóminas productivas
    diferencia_referencia = referencia − coste hora
    horas_para_absorber   = (nóminas de estructura + gastos) / (referencia − operario_h)
    """
    a = Analisis(coste=coste, referencia=referencia)
    horas = coste.horas_productivas
    if coste.operarios_productivos:
        a.ratio_personas = r4(coste.personas_estructura / coste.operarios_productivos)
    if coste.nominas_productivas:
        a.ratio_coste = r4(a.coste_estructura / coste.nominas_productivas)
    if not horas or coste.origen != "calculado":
        return a
    a.operario_h = r4(coste.nominas_productivas / horas)
    a.estructura_personal_h = r4(coste.nominas_estructura / horas)
    a.resto_estructura_h = r4(coste.gastos / horas)
    if coste.coste_hora:
        a.peso_estructura_pct = r2(a.coste_estructura / coste.costes * CIEN)
    if coste.personas_estructura:
        a.horas_por_persona_estructura = r2(horas / coste.personas_estructura)
    if referencia is not None and coste.coste_hora is not None:
        a.diferencia_referencia = r4(referencia - coste.coste_hora)
        a.diferencia_referencia_pct = desviacion(referencia, coste.coste_hora)
        margen_h = referencia - a.operario_h
        if margen_h > 0:
            a.horas_para_absorber = r2(a.coste_estructura / margen_h)
    return a


# ── Simulador «¿qué pasa si…?» ─────────────────────────────────────────────────

PERIODICIDADES_SIMULADOR = ("mensual", "trimestral", "anual")


@dataclass
class Cambios:
    """Lo que cambia el usuario en el simulador. Nada de esto se guarda en los costes reales."""

    operarios_nuevos: int = 0
    coste_operario: Decimal | None = None  # mensual; vacío = la media de los productivos
    estructura_nuevos: int = 0
    coste_estructura: Decimal | None = None  # mensual; vacío = la media de los de estructura
    quitar_personas: frozenset = frozenset()  # claves
    pct_sueldos_productivos: Decimal = CERO  # +5 = un 5 % más
    pct_sueldos_estructura: Decimal = CERO
    gastos_nuevos: list = field(default_factory=list)  # [(concepto, importe, periodicidad)]
    quitar_gastos: frozenset = frozenset()  # claves
    dias_vacaciones: int | None = None
    jornada: Decimal | None = None

    @property
    def vacio(self) -> bool:
        return self == Cambios()


@dataclass
class Simulacion:
    vigente: CosteHora
    simulado: CosteHora
    cambios: Cambios
    avisos: list = field(default_factory=list)

    @property
    def diferencia(self) -> Decimal | None:
        if self.vigente.coste_hora is None or self.simulado.coste_hora is None:
            return None
        return self.simulado.coste_hora - self.vigente.coste_hora

    @property
    def diferencia_pct(self) -> Decimal | None:
        if self.diferencia is None:
            return None
        return desviacion(self.simulado.coste_hora, self.vigente.coste_hora)


def media_coste(personas, fecha, productivos: bool) -> Decimal | None:
    """Coste mensual medio del personal de alta productivo (dedicación > 0) o de estructura."""
    costes = [p.coste_en(fecha) for p in personas
              if p.de_alta(fecha) and (p.dedicacion > 0) == productivos]  # fmt: skip
    return r2(sum(costes, CERO) / len(costes)) if costes else None


def _persona_cambiada(persona, cambios):
    pct = (cambios.pct_sueldos_productivos if persona.dedicacion > 0
           else cambios.pct_sueldos_estructura)  # fmt: skip
    if not pct:
        return persona
    factor = UNO + pct / CIEN
    return dataclasses.replace(persona, nominas=[(d, r2(i * factor)) for d, i in persona.nominas])


def _nuevas(numero, coste, dedicacion, nombre, fecha):
    return [Persona(nombre=f"{nombre} {n}", dedicacion=dedicacion, alta=fecha,
                    nominas=[(fecha, coste)]) for n in range(1, numero + 1)]  # fmt: skip


def simular(fecha, calendarios: dict, personas, gastos, cambios: Cambios) -> Simulacion:
    """El coste hora a la fecha con los datos cambiados, con la misma función que el coste hora
    vigente (`coste_hora`, que usa `Calendario.horas_productivas_anio`)."""
    vigente = coste_hora(fecha, calendarios, personas, gastos)
    avisos = []
    nuevas = []
    for numero, coste, productivos, dedicacion, nombre in (
        (cambios.operarios_nuevos, cambios.coste_operario, True, UNO, "Operario nuevo"),
        (cambios.estructura_nuevos, cambios.coste_estructura, False, CERO, "Estructura nueva"),
    ):  # fmt: skip
        if numero <= 0:
            continue
        if coste is None:
            coste = media_coste(personas, fecha, productivos)
            if coste is None:
                avisos.append(f"{nombre}: sin coste mensual y sin personal parecido de alta "
                              "para tomar la media; escribe su coste.")  # fmt: skip
                continue
        nuevas += _nuevas(numero, coste, dedicacion, nombre, fecha)
    simuladas = [_persona_cambiada(p, cambios) for p in personas
                 if p.clave is None or p.clave not in cambios.quitar_personas] + nuevas  # fmt: skip
    simulados = [g for g in gastos if g.clave is None or g.clave not in cambios.quitar_gastos]
    for concepto, importe, periodicidad in cambios.gastos_nuevos:
        simulados.append(Gasto(importe=importe, periodicidad=periodicidad, desde=fecha,
                               concepto=concepto))  # fmt: skip
    cals = dict(calendarios)
    cal = cals.get(fecha.year)
    if cal is not None and (cambios.dias_vacaciones is not None or cambios.jornada):
        cal = dataclasses.replace(
            cal, jornada=cambios.jornada or cal.jornada,
            dias_vacaciones=(cal.dias_vacaciones if cambios.dias_vacaciones is None
                             else cambios.dias_vacaciones),
        )  # fmt: skip
        cals[fecha.year] = cal
        if cambios.dias_vacaciones is not None and cal.vacaciones_anio > cambios.dias_vacaciones:
            avisos.append(f"Los periodos de vacaciones colectivas del calendario ya suman "
                          f"{cal.vacaciones_anio} días: se cuentan esos.")  # fmt: skip
    simulado = coste_hora(fecha, cals, simuladas, simulados)
    return Simulacion(vigente=vigente, simulado=simulado, cambios=cambios, avisos=avisos)
