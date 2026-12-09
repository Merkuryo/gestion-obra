"""Salidas del presupuesto: PDF de la oferta, PDF interno de despiece y horas y Excel de
respuesta en el formato del cliente.

- La oferta lleva lo que cuenta (incluidas y alzadas) por capítulos con su subtotal, las
  opcionales aparte, las exclusiones con su motivo, las partidas a medir in situ, las notas de
  medición revisada distinta de la del cliente y el total sin IVA. Las eliminadas por el
  cliente no salen.
- El PDF se hace con WeasyPrint; si no está instalado en el servidor (necesita pango), se
  avisa (`PdfNoDisponible`) y se puede ver el mismo documento en HTML.
- El Excel de respuesta: si el presupuesto vino de un Excel del cliente, se rellena su mismo
  libro (sus códigos, su orden y sus columnas) con nuestros precios; si no, uno nuevo con sus
  códigos y su orden."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone

from core import unidades

from .models import Capitulo, DocumentoCliente, Linea
from .valoracion import CLASES_EN_TOTAL, medicion

CERO = Decimal("0")


class PdfNoDisponible(Exception):
    """WeasyPrint no está instalado (o le faltan las librerías del sistema)."""


def a_pdf(html: str) -> bytes:
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as error:
        raise PdfNoDisponible(
            "Este servidor no puede generar PDF todavía (falta WeasyPrint): se muestra el "
            "documento para imprimirlo desde el navegador."
        ) from error
    return HTML(string=html, base_url=str(settings.MEDIA_ROOT)).write_pdf()


def _r2(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.01"), ROUND_HALF_UP)


# ── Oferta ─────────────────────────────────────────────────────────────────────


@dataclass
class Bloque:
    """Un capítulo de la oferta con sus líneas y sus subcapítulos."""

    capitulo: Capitulo | None
    nivel: int = 0
    lineas: list = field(default_factory=list)
    hijos: list = field(default_factory=list)
    subtotal: Decimal = CERO

    @property
    def vacio(self) -> bool:
        return not self.lineas and all(h.vacio for h in self.hijos)


@dataclass
class Oferta:
    bloques: list
    opcionales: list
    exclusiones: list
    in_situ: list
    discrepancias: list
    total: Decimal
    total_opcionales: Decimal


def oferta(version) -> Oferta:
    capitulos = list(Capitulo.objects.filter(version=version))
    lineas = list(Linea.objects.filter(version=version, eliminada_cliente=False))
    hijos = {}
    for objeto in [*capitulos, *lineas]:
        padre = objeto.padre_id if isinstance(objeto, Capitulo) else objeto.capitulo_id
        hijos.setdefault(padre, []).append(objeto)
    opcionales, exclusiones, in_situ, discrepancias = [], [], [], []

    def construir(padre_id, capitulo, nivel) -> Bloque:
        bloque = Bloque(capitulo, nivel)
        orden = sorted(hijos.get(padre_id, []), key=lambda o: (o.orden, isinstance(o, Linea),
                                                               o.pk))  # fmt: skip
        for objeto in orden:
            if isinstance(objeto, Capitulo):
                hijo = construir(objeto.pk, objeto, nivel + 1)
                if not hijo.vacio:
                    bloque.hijos.append(hijo)
                    bloque.subtotal += hijo.subtotal
                continue
            linea = objeto
            linea.medicion_oferta = medicion(linea)
            if (linea.medicion_revisada is not None and linea.medicion_cliente is not None
                    and linea.medicion_revisada != linea.medicion_cliente):  # fmt: skip
                discrepancias.append(linea)
            if linea.clase in CLASES_EN_TOTAL:
                bloque.lineas.append(linea)
                bloque.subtotal += linea.importe or CERO
            elif linea.clase == Linea.OPCIONAL:
                opcionales.append(linea)
            elif linea.clase == Linea.EXCLUIDA:
                exclusiones.append(linea)
            elif linea.clase == Linea.IN_SITU:
                in_situ.append(linea)
        return bloque

    raiz = construir(None, None, 0)
    bloques = ([raiz] if raiz.lineas else []) + raiz.hijos
    if raiz.lineas:
        raiz.hijos, raiz.subtotal = [], sum((ln.importe or CERO for ln in raiz.lineas), CERO)
    total = sum((b.subtotal for b in bloques), CERO)
    return Oferta(bloques, opcionales, exclusiones, in_situ, discrepancias, _r2(total),
                  _r2(sum((ln.importe or CERO for ln in opcionales), CERO)))  # fmt: skip


def html_oferta(version, usuario) -> str:
    from condiciones.servicios import condiciones_efectivas
    from empresa.models import Empresa

    presupuesto = version.presupuesto
    return render_to_string("presupuestos/pdf/oferta.html", {
        "empresa": Empresa.actual(), "presupuesto": presupuesto, "version": version,
        "oferta": oferta(version), "condiciones": condiciones_efectivas(presupuesto),
        "fecha": timezone.localdate(version.fecha_envio) if version.fecha_envio
        else timezone.localdate(),
        "responsable": usuario, "media_url": _media(),
    })  # fmt: skip


def html_despiece(version, usuario, operarios=None) -> str:
    from empresa.models import Empresa

    from . import resultados

    res = resultados.calcular(version)
    return render_to_string("presupuestos/pdf/despiece.html", {
        "empresa": Empresa.actual(), "presupuesto": version.presupuesto, "version": version,
        "res": res, "plazo": res.plazo(operarios), "ve_importes": False,
        "fecha": timezone.localdate(), "responsable": usuario,
    })  # fmt: skip


def _media() -> str:
    return settings.MEDIA_ROOT.as_uri() if hasattr(settings.MEDIA_ROOT, "as_uri") else (
        f"file://{settings.MEDIA_ROOT}")  # fmt: skip


def guardar_pdf_enviado(version) -> bool:
    """Al enviar: guarda el PDF de la oferta en la versión (lo enviado no cambia). Devuelve si
    se ha podido."""
    from django.core.files.base import ContentFile

    try:
        contenido = a_pdf(html_oferta(version, version.modificado_por))
    except PdfNoDisponible:
        return False
    version.pdf.save(f"{version}.pdf".replace(" ", "-"), ContentFile(contenido), save=False)
    Version = type(version)
    Version.objects.filter(pk=version.pk).update(pdf=version.pdf.name)  # sin historial nuevo
    return True


# ── Excel de respuesta ─────────────────────────────────────────────────────────


@dataclass
class Respuesta:
    contenido: bytes
    nombre: str
    rellenas: int = 0
    avisos: list = field(default_factory=list)


def _clave(codigo: str, resumen: str):
    from .versiones import normalizar

    return ("c", codigo.strip().upper()) if codigo.strip() else ("r", normalizar(resumen))


def documento_excel(version):
    """El último Excel del cliente importado en esta versión o en las anteriores."""
    versiones = [version.pk]
    anterior = version.anterior
    while anterior is not None:
        versiones.append(anterior.pk)
        anterior = anterior.anterior
    return (DocumentoCliente.objects.filter(version_id__in=versiones,
                                            formato=DocumentoCliente.EXCEL,
                                            estado=DocumentoCliente.IMPORTADO)
            .exclude(original="").order_by("-pk").first())  # fmt: skip


def excel_respuesta(version) -> Respuesta:
    documento = documento_excel(version)
    if documento is not None and documento.mapeo.get("columnas", {}).get("precio") is not None:
        return _rellenar_libro_del_cliente(version, documento)
    return _libro_nuevo(version)


def _precio_de(linea):
    if linea.eliminada_cliente or linea.clase not in (*CLASES_EN_TOTAL, Linea.OPCIONAL):
        return None
    return linea.precio_ud


def _rellenar_libro_del_cliente(version, documento) -> Respuesta:
    import openpyxl

    nombre = documento.nombre
    macros = nombre.lower().endswith(".xlsm")
    with documento.original.open("rb") as fichero:
        libro = openpyxl.load_workbook(io.BytesIO(fichero.read()), keep_vba=macros)
    mapeo = documento.mapeo
    hoja = libro[mapeo["hoja"]] if mapeo.get("hoja") in libro.sheetnames else libro.active
    columnas = mapeo["columnas"]
    col_precio = columnas["precio"] + 1
    col_importe = columnas.get("importe")
    col_importe = None if col_importe is None else col_importe + 1
    filas = {}
    for e in (documento.lectura or {}).get("elementos", []):
        if e.get("tipo") == "partida" and e.get("fila"):
            filas.setdefault(_clave(e.get("codigo") or "", e.get("resumen") or ""), e["fila"])
    respuesta = Respuesta(b"", nombre)
    sin_fila = []
    for linea in Linea.objects.filter(version=version).order_by("orden_cliente", "pk"):
        fila = filas.get(_clave(linea.codigo, linea.resumen))
        precio = _precio_de(linea)
        if fila is None:
            if precio is not None:
                sin_fila.append(linea)
            continue
        hoja.cell(fila, col_precio).value = float(precio) if precio is not None else None
        if col_importe is not None:
            celda = hoja.cell(fila, col_importe)
            if not (isinstance(celda.value, str) and celda.value.startswith("=")):
                celda.value = float(linea.importe) if precio is not None and linea.importe \
                    is not None else None  # fmt: skip
        if precio is not None:
            respuesta.rellenas += 1
        elif linea.clase == Linea.EXCLUIDA:
            respuesta.avisos.append(f"{linea.codigo or linea.resumen}: excluida, sin precio.")
    if sin_fila:
        respuesta.avisos.append(
            f"{len(sin_fila)} línea{'s' if len(sin_fila) != 1 else ''} nuestra"
            f"{'s' if len(sin_fila) != 1 else ''} no está{'n' if len(sin_fila) != 1 else ''} "
            "en el Excel del cliente: van en la hoja «Añadidas».")  # fmt: skip
        extra = libro.create_sheet("Añadidas")
        extra.append(["Código", "Unidad", "Resumen", "Medición", "Precio", "Importe"])
        for linea in sin_fila:
            extra.append(
                [
                    linea.codigo,
                    linea.unidad,
                    linea.resumen,
                    _num(medicion(linea)),
                    _num(linea.precio_ud),
                    _num(linea.importe),
                ]
            )
    salida = io.BytesIO()
    libro.save(salida)
    respuesta.contenido = salida.getvalue()
    respuesta.nombre = _nombre_respuesta(version, nombre)
    return respuesta


def _num(valor):
    return None if valor is None else float(valor)


def _nombre_respuesta(version, original: str) -> str:
    base, punto, extension = original.rpartition(".")
    base = base or original
    return f"{base} - oferta {version}.{extension if punto else 'xlsx'}".replace("/", "-")


def _libro_nuevo(version) -> Respuesta:
    import openpyxl
    from openpyxl.styles import Font

    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Presupuesto"
    hoja.append([f"Presupuesto {version}", "", version.presupuesto.obra_prevista_nombre])
    hoja.append([])
    hoja.append(["Código", "Unidad", "Resumen", "Medición", "Precio", "Importe"])
    for celda in hoja[3]:
        celda.font = Font(bold=True)
    respuesta = Respuesta(b"", "")
    datos = oferta(version)

    def volcar(bloque):
        if bloque.capitulo is not None:
            hoja.append([bloque.capitulo.codigo, "", bloque.capitulo.titulo])
            hoja.cell(hoja.max_row, 3).font = Font(bold=True)
        for linea in bloque.lineas:
            hoja.append([linea.codigo, unidades.unidad(linea.unidad), linea.resumen,
                         _num(linea.medicion_oferta), _num(linea.precio_ud),
                         _num(linea.importe)])  # fmt: skip
            respuesta.rellenas += linea.precio_ud is not None
        for hijo in bloque.hijos:
            volcar(hijo)
        if bloque.capitulo is not None:
            hoja.append(["", "", f"Total {bloque.capitulo.titulo}", None, None,
                         _num(_r2(bloque.subtotal))])  # fmt: skip

    for bloque in datos.bloques:
        volcar(bloque)
    hoja.append([])
    hoja.append(["", "", "TOTAL (sin IVA)", None, None, _num(datos.total)])
    hoja.cell(hoja.max_row, 3).font = Font(bold=True)
    if datos.opcionales:
        hoja.append([])
        hoja.append(["", "", "Opcionales (fuera del total)"])
        for linea in datos.opcionales:
            hoja.append([linea.codigo, linea.unidad, linea.resumen, _num(linea.medicion_oferta),
                         _num(linea.precio_ud), _num(linea.importe)])  # fmt: skip
    for columna, ancho in zip("ABCDEF", (12, 8, 60, 12, 12, 14), strict=True):
        hoja.column_dimensions[columna].width = ancho
    for fila in hoja.iter_rows(min_row=4, min_col=4, max_col=6):
        for celda in fila:
            celda.number_format = "#,##0.00" if celda.column > 4 else "#,##0.000"
    salida = io.BytesIO()
    libro.save(salida)
    respuesta.contenido = salida.getvalue()
    respuesta.nombre = f"Presupuesto {version}.xlsx".replace("/", "-")
    return respuesta
