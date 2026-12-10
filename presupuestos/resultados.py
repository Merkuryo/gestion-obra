"""Resultados del presupuesto (una versión): horas objetivo (total, por capítulo, por partida y
por categoría), plazo según el equipo, despiece de materiales con merma y unidades de compra,
costes separados y coste total, precio y margen.

Cuentan solo las líneas que van en el total: incluidas y alzadas, sin las eliminadas por el
cliente. Las excluidas, las in situ y las opcionales no suman (las opcionales se dan aparte).
Todo sale de lo congelado al valorar cada línea (`Linea.calculo`, `horas_ud` y su
descompuesto), así que lo que se envió no cambia aunque cambie el coste hora."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from .models import Capitulo, Linea, RecursoLinea
from .valoracion import CLASES_EN_TOTAL, medicion

CERO = Decimal("0")
CENT = Decimal("0.01")
COMPONENTES = ["mano_obra", "materiales", "maquinaria", "subcontrata", "desplazamiento",
               "otros", "desvio"]  # fmt: skip
NOMBRES = {"mano_obra": "Mano de obra", "materiales": "Materiales",
           "maquinaria": "Maquinaria y medios", "subcontrata": "Subcontratas",
           "desplazamiento": "Desplazamiento", "otros": "Otros (fijaciones, transportes, "
           "financiero y estructura de lo subcontratado)", "desvio": "Desvío"}  # fmt: skip


def r2(valor: Decimal) -> Decimal:
    return valor.quantize(CENT, ROUND_HALF_UP)


def _d(valor) -> Decimal:
    return CERO if valor in (None, "") else Decimal(str(valor))


@dataclass
class FilaHoras:
    nombre: str
    horas: Decimal = CERO
    codigo: str = ""
    nivel: int = 0
    unidad: str = ""
    medicion: Decimal | None = None
    horas_ud: Decimal | None = None


@dataclass
class Material:
    codigo: str
    descripcion: str
    unidad: str
    cantidad: Decimal = CERO  # con merma
    coste: Decimal = CERO
    unidad_compra: str = ""
    contenido_compra: Decimal | None = None
    peso_kg: Decimal | None = None
    volumen_m3: Decimal | None = None
    sin_precio: bool = False

    @property
    def unidades_compra(self) -> Decimal | None:
        """Redondeadas hacia arriba: no se compra medio bote."""
        if not self.contenido_compra:
            return None
        return (self.cantidad / self.contenido_compra).to_integral_value(ROUND_CEILING)

    @property
    def peso_total(self) -> Decimal | None:
        return None if self.peso_kg is None else r2(self.cantidad * self.peso_kg)

    @property
    def volumen_total(self) -> Decimal | None:
        if self.volumen_m3 is None:
            return None
        return (self.cantidad * self.volumen_m3).quantize(Decimal("0.001"), ROUND_HALF_UP)


@dataclass
class Resultados:
    horas_total: Decimal = CERO
    por_capitulo: list = field(default_factory=list)  # FilaHoras con nivel (árbol)
    por_partida: list = field(default_factory=list)
    por_categoria: list = field(default_factory=list)
    despiece: list = field(default_factory=list)  # Material
    costes: dict = field(default_factory=dict)  # componente → €
    coste_directo: Decimal = CERO
    coste_total: Decimal = CERO
    precio: Decimal = CERO  # suma de los importes de las líneas
    opcionales: Decimal = CERO  # importe de las opcionales, fuera del total
    lineas: int = 0
    sin_valorar: list = field(default_factory=list)  # líneas que cuentan y no tienen precio
    jornada: Decimal = Decimal("8")
    operarios: int = 1

    @property
    def margen(self) -> Decimal:
        return self.precio - self.coste_total

    @property
    def pct_margen_coste(self) -> Decimal | None:
        """Margen sobre el coste total (como el beneficio objetivo)."""
        return r2(self.margen / self.coste_total * 100) if self.coste_total else None

    @property
    def pct_margen_venta(self) -> Decimal | None:
        return r2(self.margen / self.precio * 100) if self.precio else None

    @property
    def costes_lista(self) -> list[tuple[str, Decimal]]:
        return [(NOMBRES[c], self.costes.get(c, CERO)) for c in COMPONENTES]

    @property
    def peso_total(self) -> Decimal | None:
        pesos = [m.peso_total for m in self.despiece if m.peso_total is not None]
        return sum(pesos, CERO) if pesos else None

    @property
    def volumen_total(self) -> Decimal | None:
        volumenes = [m.volumen_total for m in self.despiece if m.volumen_total is not None]
        return sum(volumenes, CERO) if volumenes else None

    def plazo(self, operarios: int | None = None) -> dict:
        """Días de trabajo con el equipo (por defecto, los operarios desplazados del
        presupuesto): horas ÷ (operarios × jornada), redondeado hacia arriba a medio día."""
        operarios = max(int(operarios or self.operarios or 1), 1)
        if not self.horas_total or not self.jornada:
            return {"operarios": operarios, "dias": CERO, "semanas": CERO}
        dias = self.horas_total / (operarios * self.jornada)
        dias = (dias * 2).to_integral_value(ROUND_CEILING) / 2
        semanas = (dias / 5).quantize(Decimal("0.1"), ROUND_CEILING)
        return {"operarios": operarios, "dias": dias, "semanas": semanas}


def _orden(objeto):
    return (objeto.orden, isinstance(objeto, Linea), objeto.pk)


def calcular(version) -> Resultados:
    """Los resultados de la versión (tres consultas)."""
    from empresa.models import Empresa

    presupuesto = version.presupuesto
    empresa = Empresa.actual()
    res = Resultados(jornada=empresa.jornada_horas if empresa else Decimal("8"),
                     operarios=presupuesto.operarios_desplazados or 1)  # fmt: skip
    capitulos = list(Capitulo.objects.filter(version=version))
    lineas = list(Linea.objects.filter(version=version))
    hijos = {}
    for objeto in [*capitulos, *lineas]:
        padre = objeto.padre_id if isinstance(objeto, Capitulo) else objeto.capitulo_id
        hijos.setdefault(padre, []).append(objeto)

    cuentan = []
    categorias: dict[str, Decimal] = {}

    def recorrer(padre_id, nivel) -> Decimal:
        total = CERO
        for objeto in sorted(hijos.get(padre_id, []), key=_orden):
            if isinstance(objeto, Capitulo):
                fila = FilaHoras(objeto.titulo, codigo=objeto.codigo, nivel=nivel)
                res.por_capitulo.append(fila)
                fila.horas = recorrer(objeto.pk, nivel + 1)
                total += fila.horas
                continue
            linea = objeto
            if linea.eliminada_cliente:
                continue
            if linea.clase == Linea.OPCIONAL:
                res.opcionales += linea.importe or CERO
                continue
            if linea.clase not in CLASES_EN_TOTAL:
                continue
            res.lineas += 1
            if linea.precio_ud is None:
                res.sin_valorar.append(linea)
                continue
            cuentan.append(linea)
            m = medicion(linea) or CERO
            horas = r2(linea.horas_ud * m)
            res.por_partida.append(FilaHoras(linea.resumen, horas, linea.codigo, nivel,
                                             linea.unidad, m, linea.horas_ud))  # fmt: skip
            if horas:
                categoria = linea.categoria_mo or "Sin categoría"
                categorias[categoria] = categorias.get(categoria, CERO) + horas
            total += horas
            _sumar_costes(res, linea, m)
        return total

    res.horas_total = recorrer(None, 0)
    res.por_categoria = [FilaHoras(nombre, horas) for nombre, horas
                         in sorted(categorias.items(), key=lambda par: -par[1])]  # fmt: skip
    res.costes = {c: r2(v) for c, v in res.costes.items()}
    res.coste_directo = r2(res.coste_directo)
    res.coste_total = r2(res.coste_total)
    res.despiece = _despiece(cuentan)
    return res


def _sumar_costes(res, linea, m):
    calc = linea.calculo or {}
    componentes = {
        "mano_obra": _d(calc.get("mano_obra")), "materiales": _d(calc.get("materiales")),
        "maquinaria": _d(calc.get("maquinaria")), "subcontrata": _d(calc.get("subcontrata")),
        "desplazamiento": _d(calc.get("desplazamiento")),
        "otros": sum((_d(calc.get(c)) for c in ("fijaciones", "transportes", "otros",
                                                "financiero", "estructura_subcontrata")), CERO),
        "desvio": _d(calc.get("desvio")),
    }  # fmt: skip
    for nombre, por_ud in componentes.items():
        res.costes[nombre] = res.costes.get(nombre, CERO) + por_ud * m
    res.coste_directo += _d(linea.coste_directo_ud) * m
    res.coste_total += _d(linea.coste_total_ud) * m
    res.precio += linea.importe or CERO


def _despiece(lineas) -> list[Material]:
    """Materiales de las líneas que cuentan, agrupados por recurso del banco (o, si no viene
    del banco, por código, descripción y unidad): cantidad con merma y coste."""
    medidas = {linea.pk: medicion(linea) or CERO for linea in lineas}
    recursos = (RecursoLinea.objects.filter(linea_id__in=medidas, tipo=RecursoLinea.MATERIAL)
                .select_related("recurso").order_by("linea_id", "orden", "pk"))  # fmt: skip
    grupos: dict = {}
    for r in recursos:
        clave = ("r", r.recurso_id) if r.recurso_id else ("t", r.codigo, r.descripcion, r.unidad)
        banco = r.recurso
        material = grupos.get(clave)
        if material is None:
            material = grupos[clave] = Material(
                codigo=r.codigo, descripcion=r.descripcion, unidad=r.unidad,
                unidad_compra=getattr(banco, "unidad_compra", "") or "",
                contenido_compra=getattr(banco, "contenido_compra", None),
                peso_kg=getattr(banco, "peso_kg", None),
                volumen_m3=getattr(banco, "volumen_m3", None),
            )  # fmt: skip
        cantidad = (r.consumo or CERO) * (1 + (r.merma_pct or CERO) / 100) * medidas[r.linea_id]
        material.cantidad += cantidad
        if r.precio is None:
            material.sin_precio = True
        else:
            material.coste += cantidad * r.precio * (1 - (r.dto_pct or CERO) / 100)
    for material in grupos.values():
        material.cantidad = material.cantidad.quantize(Decimal("0.001"), ROUND_HALF_UP)
        material.coste = r2(material.coste)
    return sorted(grupos.values(), key=lambda m: (-m.coste, m.descripcion))
