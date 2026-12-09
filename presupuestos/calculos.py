"""Cálculo de una partida del presupuesto, sin base de datos.

`calcular_partida` recibe los datos ya resueltos (herencias de porcentajes, coste hora vigente,
parámetros del presupuesto) y devuelve un `Calculo` sin guardar. El modelo es el de la plantilla
de cálculo de referencia, corregido:

    coste_día          = coste_hora × jornada
    rendimiento        = coste_día / precio_MO_ud           (ud por día-operario)   ← doble entrada
    precio_MO_ud       = coste_día / rendimiento
    días_hombre        = medición / rendimiento
    materiales_ud      = Σ consumo × (1 + merma) × precio × (1 − dto)
    maquinaria_ud, subcontrata_ud, otros_ud: igual, cada tipo por su lado
    desplazamiento_ud  = (días_hombre / operarios_desplazados) × km × 2 × €/km / medición
                         + días_hombre × horas_viaje × coste_hora / medición
                         + (días_hombre / operarios_desplazados) × peajes_día / medición
    financiero_ud      = materiales_ud × %financiero
    estructura_sub_ud  = subcontrata_ud × %estructura_subcontrata   (preparado; 0 % por defecto)
    coste_directo_ud   = materiales + fijaciones + transportes + MO + maquinaria + subcontrata
                         + otros + desplazamiento + financiero + estructura_sub
    desvío_ud          = coste_directo × %desvío (con tope)
    coste_total_ud     = coste_directo + desvío
    beneficio_ud       = coste_total × %beneficio; comercial y departamento igual (0 por defecto)
    precio_venta_ud    = coste_total + beneficio + comercial + departamento   (o el fijado a mano)
    importe            = precio_venta_ud × medición

Redondeo: cada componente por unidad a 2 decimales y el importe = medición × precio redondeado
(como la plantilla). Sin «gastos de empresa» en %: la estructura va dentro del coste hora.
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

CERO, UNO, DOS, CIEN = Decimal("0"), Decimal("1"), Decimal("2"), Decimal("100")
D2, D4 = Decimal("0.01"), Decimal("0.0001")
PRECIO, RENDIMIENTO = "precio", "rendimiento"
MATERIAL, MAQUINARIA, SUBCONTRATA, OTRO = "material", "maquinaria", "subcontrata", "otro"
ROJO, NARANJA, AMARILLO = "rojo", "naranja", "amarillo"


def r2(valor: Decimal) -> Decimal:
    return valor.quantize(D2, ROUND_HALF_UP)


def r4(valor: Decimal) -> Decimal:
    return valor.quantize(D4, ROUND_HALF_UP)


def pct(valor) -> Decimal:
    return (valor or CERO) / CIEN


@dataclass
class Recurso:
    """Una línea del descompuesto: consumo por unidad de partida (sin merma), merma %, precio
    por unidad de consumo y descuento %."""

    tipo: str = MATERIAL
    consumo: Decimal = CERO
    precio: Decimal | None = None
    merma_pct: Decimal = CERO
    dto_pct: Decimal = CERO

    @property
    def cantidad(self) -> Decimal:
        """Por unidad de partida, con la merma."""
        return self.consumo * (UNO + pct(self.merma_pct))

    @property
    def importe(self) -> Decimal:
        if self.precio is None:
            return CERO
        return self.cantidad * self.precio * (UNO - pct(self.dto_pct))


@dataclass
class Parametros:
    """Los del presupuesto (y la empresa), ya resueltos para la partida."""

    coste_hora: Decimal | None
    jornada: Decimal = Decimal("8")
    km: Decimal = CERO  # de la base a la obra, ida
    importe_km: Decimal = CERO  # €/km (o consumo × precio del combustible)
    operarios_desplazados: int = 1
    horas_viaje: Decimal = CERO  # ida y vuelta por día y operario (dentro de la jornada)
    peajes_dia: Decimal = CERO  # peajes y aparcamiento por vehículo y día
    pct_financiero: Decimal = CERO
    pct_desvio: Decimal = CERO
    pct_beneficio: Decimal = CERO
    pct_comercial: Decimal = CERO
    pct_departamento: Decimal = CERO
    pct_estructura_subcontrata: Decimal = CERO


@dataclass
class Partida:
    medicion: Decimal | None
    modo_mo: str = PRECIO
    precio_mo_ud: Decimal | None = None
    rendimiento: Decimal | None = None
    fijaciones: Decimal = CERO
    transportes: Decimal = CERO
    recursos: list = field(default_factory=list)
    precio_fijado: Decimal | None = None


@dataclass
class Aviso:
    nivel: str  # rojo · naranja · amarillo · info
    texto: str


@dataclass
class Calculo:
    coste_dia: Decimal | None = None
    precio_mo_ud: Decimal | None = None
    rendimiento: Decimal | None = None
    horas_ud: Decimal = CERO
    dias_ud: Decimal = CERO  # días-operario por unidad, sin redondear (= 1 / rendimiento)
    dias_hombre: Decimal = CERO
    materiales: Decimal = CERO
    fijaciones: Decimal = CERO
    transportes: Decimal = CERO
    mano_obra: Decimal = CERO
    maquinaria: Decimal = CERO
    subcontrata: Decimal = CERO
    otros: Decimal = CERO
    desplazamiento: Decimal = CERO
    financiero: Decimal = CERO
    estructura_subcontrata: Decimal = CERO
    coste_directo: Decimal = CERO
    desvio: Decimal = CERO
    coste_total: Decimal = CERO
    beneficio: Decimal = CERO
    comercial: Decimal = CERO
    departamento: Decimal = CERO
    precio_calculado: Decimal = CERO
    precio: Decimal = CERO  # el de venta: el calculado o el fijado a mano
    fijado: bool = False
    importe: Decimal | None = None
    avisos: list = field(default_factory=list)

    @property
    def beneficio_real(self) -> Decimal:
        """Lo que queda sobre el coste total con el precio de venta."""
        return self.precio - self.coste_total

    @property
    def pct_beneficio_real(self) -> Decimal | None:
        return r2(self.beneficio_real / self.coste_total * CIEN) if self.coste_total else None

    @property
    def k(self) -> Decimal | None:
        """K = precio / coste directo."""
        return r4(self.precio / self.coste_directo) if self.coste_directo else None

    def peso(self, componente: Decimal) -> Decimal | None:
        """% de un componente sobre el precio."""
        return r2(componente / self.precio * CIEN) if self.precio else None

    @property
    def pct_mano_obra(self):
        return self.peso(self.mano_obra)

    @property
    def pct_materiales(self):
        return self.peso(self.materiales)

    @property
    def nivel(self) -> str | None:
        """El aviso más grave (rojo, naranja o amarillo), o None."""
        for nivel in (ROJO, NARANJA, AMARILLO):
            if any(a.nivel == nivel for a in self.avisos):
                return nivel
        return None

    def resumen(self) -> dict:
        """Para guardarlo (JSON): los componentes por unidad y los indicadores."""
        datos = {}
        for nombre in ("coste_dia", "precio_mo_ud", "rendimiento", "horas_ud", "dias_hombre",
                       "materiales", "fijaciones", "transportes", "mano_obra", "maquinaria",
                       "subcontrata", "otros", "desplazamiento", "financiero",
                       "estructura_subcontrata", "coste_directo", "desvio", "coste_total",
                       "beneficio", "comercial", "departamento", "precio_calculado", "precio",
                       "importe"):  # fmt: skip
            valor = getattr(self, nombre)
            datos[nombre] = None if valor is None else str(valor)
        datos["fijado"] = self.fijado
        datos["avisos"] = [[a.nivel, a.texto] for a in self.avisos]
        return datos


def _mano_obra(partida: Partida, p: Parametros, c: Calculo):
    """Doble entrada precio de MO por unidad ↔ rendimiento (ud por día-operario)."""
    if p.coste_hora is not None:
        c.coste_dia = r2(p.coste_hora * p.jornada)
    if partida.modo_mo == RENDIMIENTO:
        if not partida.rendimiento:
            return
        c.rendimiento = partida.rendimiento
        if c.coste_dia is None:
            c.avisos.append(Aviso("naranja", "Sin coste hora vigente: la mano de obra no tiene "
                                  "precio."))  # fmt: skip
            c.dias_ud = UNO / c.rendimiento
            c.horas_ud = r4(p.jornada * c.dias_ud)
            return
        c.precio_mo_ud = r4(c.coste_dia / c.rendimiento)
        c.dias_ud = UNO / c.rendimiento
    else:
        if not partida.precio_mo_ud:
            return
        c.precio_mo_ud = partida.precio_mo_ud
        if c.coste_dia is None:
            c.avisos.append(Aviso("naranja", "Sin coste hora vigente: no se sabe el rendimiento "
                                  "ni las horas de la partida."))  # fmt: skip
            c.mano_obra = r2(c.precio_mo_ud)
            return
        c.rendimiento = r4(c.coste_dia / c.precio_mo_ud)
        c.dias_ud = c.precio_mo_ud / c.coste_dia  # sin redondear el rendimiento antes
    c.mano_obra = r2(c.precio_mo_ud)
    c.horas_ud = r4(p.jornada * c.dias_ud)


def calcular_partida(partida: Partida, p: Parametros) -> Calculo:
    c = Calculo()
    _mano_obra(partida, p, c)
    medicion = partida.medicion
    por_tipo = {MATERIAL: CERO, MAQUINARIA: CERO, SUBCONTRATA: CERO, OTRO: CERO}
    for recurso in partida.recursos:
        por_tipo[recurso.tipo if recurso.tipo in por_tipo else OTRO] += recurso.importe
    if any(r.precio is None for r in partida.recursos):
        c.avisos.append(Aviso("naranja", "Hay recursos sin precio en el descompuesto."))
    c.materiales = r2(por_tipo[MATERIAL])
    c.maquinaria = r2(por_tipo[MAQUINARIA])
    c.subcontrata = r2(por_tipo[SUBCONTRATA])
    c.otros = r2(por_tipo[OTRO])
    c.fijaciones = r2(partida.fijaciones or CERO)
    c.transportes = r2(partida.transportes or CERO)

    if medicion and c.dias_ud:
        c.dias_hombre = medicion * c.dias_ud
        operarios = Decimal(max(p.operarios_desplazados or 1, 1))
        coste = c.dias_hombre / operarios * (p.km * DOS * p.importe_km + p.peajes_dia)
        if p.horas_viaje and p.coste_hora:
            coste += c.dias_hombre * p.horas_viaje * p.coste_hora
        c.desplazamiento = r2(coste / medicion)
    c.financiero = r2(c.materiales * pct(p.pct_financiero))
    c.estructura_subcontrata = r2(c.subcontrata * pct(p.pct_estructura_subcontrata))
    c.coste_directo = (c.materiales + c.fijaciones + c.transportes + c.mano_obra + c.maquinaria
                       + c.subcontrata + c.otros + c.desplazamiento + c.financiero
                       + c.estructura_subcontrata)  # fmt: skip
    c.desvio = r2(c.coste_directo * pct(p.pct_desvio))
    c.coste_total = c.coste_directo + c.desvio
    c.beneficio = r2(c.coste_total * pct(p.pct_beneficio))
    c.comercial = r2(c.coste_total * pct(p.pct_comercial))
    c.departamento = r2(c.coste_total * pct(p.pct_departamento))
    c.precio_calculado = c.coste_total + c.beneficio + c.comercial + c.departamento
    if partida.precio_fijado is not None:
        c.precio, c.fijado = r2(partida.precio_fijado), True
    else:
        c.precio = c.precio_calculado
    if medicion is not None:
        c.importe = r2(c.precio * medicion)
    _avisos(c, p)
    return c


def _avisos(c: Calculo, p: Parametros):
    """Tres niveles de aviso y el precio por hora implícito frente al coste hora."""
    if c.precio < c.coste_directo:
        c.avisos.append(Aviso(ROJO, "Precio por debajo del coste directo: pérdida segura."))
    elif c.precio < c.coste_total:
        c.avisos.append(Aviso(NARANJA, "Precio por debajo del coste total: el desvío no queda "
                              "cubierto."))  # fmt: skip
    elif c.coste_total and c.beneficio_real < r2(c.coste_total * pct(p.pct_beneficio)):
        c.avisos.append(Aviso(AMARILLO, "Beneficio por debajo del objetivo "
                              f"({_num(c.pct_beneficio_real)} % frente a "
                              f"{_num(p.pct_beneficio)} %)."))  # fmt: skip
    if c.horas_ud and p.coste_hora:
        sin_mano_obra = c.coste_directo - c.mano_obra
        implicito = (c.precio - sin_mano_obra) / c.horas_ud
        if implicito < p.coste_hora:
            c.avisos.append(Aviso(ROJO, f"El precio deja {_num(r2(implicito))} €/h para la mano "
                                  f"de obra, por debajo del coste hora ({_num(r2(p.coste_hora))} "
                                  "€/h)."))  # fmt: skip


def _num(valor) -> str:
    if valor is None:
        return "—"
    entero, _, decimales = f"{valor:,.2f}".partition(".")
    return f"{entero.replace(',', '.')},{decimales}"
