"""Tabla de un informe: columnas con su tipo, filas y totales, la misma para la pantalla, el
Excel y el PDF. Los importes y los márgenes se quitan aquí según los permisos de cada fila
(`aplicar_permisos`), nunca en las plantillas."""

import io
from dataclasses import dataclass, field
from decimal import Decimal

CERO = Decimal("0")
TEXTO, EUROS, NUMERO, HORAS, PCT, FECHA, ENTERO = (
    "texto", "euros", "numero", "horas", "pct", "fecha", "entero")  # fmt: skip
SUMABLES = {EUROS, HORAS, ENTERO}
IMPORTE, MARGEN = "importe", "margen"


@dataclass
class Columna:
    clave: str
    titulo: str
    tipo: str = TEXTO
    clase: str = ""  # IMPORTE o MARGEN: se ocultan sin el permiso
    sumar: bool = True  # en el total, si el tipo se suma
    pct_de: tuple | None = None  # (clave del numerador, clave del denominador) para el total

    @property
    def cifra(self) -> bool:
        return self.tipo not in (TEXTO, FECHA)


@dataclass
class Fila:
    valores: dict
    obra: object = None  # para el ámbito de los permisos
    enlace: str = ""
    ve_importes: bool = True
    ve_margenes: bool = True


@dataclass
class Tabla:
    titulo: str
    columnas: list
    filas: list = field(default_factory=list)
    totales: dict | None = None
    avisos: list = field(default_factory=list)
    filtros: list = field(default_factory=list)  # [(nombre, valor)] para el Excel y el PDF

    def celdas(self, fila):
        return [(c, fila.valores.get(c.clave)) for c in self.columnas]

    @property
    def celdas_totales(self):
        return [(c, (self.totales or {}).get(c.clave)) for c in self.columnas]

    @property
    def filas_con_celdas(self):
        return [(f, self.celdas(f)) for f in self.filas]


def pct(numerador, denominador) -> Decimal | None:
    if numerador is None or not denominador:
        return None
    return (Decimal(numerador) / Decimal(denominador) * 100).quantize(Decimal("0.01"))


def aplicar_permisos(tabla: Tabla, con_totales: bool = True) -> Tabla:
    """Vacía los importes y márgenes de las filas que el usuario no puede ver, quita las
    columnas que no ve en ninguna fila, avisa si hay filas fuera de los totales y los calcula."""
    ocultas = 0
    for fila in tabla.filas:
        for c in tabla.columnas:
            if (c.clase == IMPORTE and not fila.ve_importes) or (
                    c.clase == MARGEN and not (fila.ve_margenes and fila.ve_importes)):  # fmt: skip
                fila.valores[c.clave] = None
        ocultas += not fila.ve_importes
    ve = {IMPORTE: any(f.ve_importes for f in tabla.filas),
          MARGEN: any(f.ve_importes and f.ve_margenes for f in tabla.filas)}  # fmt: skip
    if not tabla.filas:
        ve = {IMPORTE: True, MARGEN: True}
    tabla.columnas = [c for c in tabla.columnas if not c.clase or ve[c.clase]]
    if ocultas and ve[IMPORTE]:
        from core.textos import contar

        tabla.avisos.append(f"No ves los importes de {contar(ocultas, 'fila', 'filas')}: no "
                            "cuentan en los totales.")  # fmt: skip
    if con_totales and tabla.filas:
        tabla.totales = totales(tabla)
    return tabla


def totales(tabla: Tabla) -> dict:
    resultado = {}
    for c in tabla.columnas:
        if c.tipo in SUMABLES and c.sumar:
            valores = [f.valores.get(c.clave) for f in tabla.filas]
            resultado[c.clave] = sum((v for v in valores if v is not None), CERO)
    for c in tabla.columnas:
        if c.pct_de:
            resultado[c.clave] = pct(resultado.get(c.pct_de[0]), resultado.get(c.pct_de[1]))
    return resultado


# ── Excel ──────────────────────────────────────────────────────────────────────

FORMATOS = {EUROS: "#,##0.00", HORAS: "#,##0.00", NUMERO: "#,##0.000", PCT: "0.00",
            ENTERO: "0", FECHA: "DD/MM/YYYY"}  # fmt: skip


def a_excel(tabla: Tabla, empresa: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    libro = Workbook()
    hoja = libro.active
    hoja.title = tabla.titulo[:31]
    hoja.append([tabla.titulo])
    hoja["A1"].font = Font(bold=True, size=13)
    if empresa:
        hoja.append([empresa])
    for nombre, valor in tabla.filtros:
        hoja.append([f"{nombre}: {valor}"])
    for aviso in tabla.avisos:
        hoja.append([aviso])
    hoja.append([])
    hoja.append([c.titulo + (" (%)" if c.tipo == PCT else "") + (" (€)" if c.tipo == EUROS
                                                                   else "")
                 for c in tabla.columnas])  # fmt: skip
    cabecera = hoja.max_row
    for celda in hoja[cabecera]:
        celda.font = Font(bold=True)
    for fila in tabla.filas:
        hoja.append([_valor_excel(c, fila.valores.get(c.clave)) for c in tabla.columnas])
        for n, c in enumerate(tabla.columnas, 1):
            if c.tipo in FORMATOS:
                hoja.cell(hoja.max_row, n).number_format = FORMATOS[c.tipo]
    if tabla.totales:
        hoja.append([_valor_excel(c, tabla.totales.get(c.clave)) if n else "Total"
                     for n, c in enumerate(tabla.columnas)])  # fmt: skip
        for n, c in enumerate(tabla.columnas, 1):
            hoja.cell(hoja.max_row, n).font = Font(bold=True)
            if c.tipo in FORMATOS and n > 1:
                hoja.cell(hoja.max_row, n).number_format = FORMATOS[c.tipo]
    for n, c in enumerate(tabla.columnas, 1):
        hoja.column_dimensions[get_column_letter(n)].width = 40 if n == 1 else (
            14 if c.cifra else 22)  # fmt: skip
    hoja.freeze_panes = hoja.cell(cabecera + 1, 1)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _valor_excel(columna, valor):
    if valor is None:
        return None
    if isinstance(valor, Decimal):
        return float(valor) if columna.tipo != ENTERO else int(valor)
    return valor
