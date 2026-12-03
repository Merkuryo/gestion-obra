"""Lectura del fichero PDF, sin Django: lo que necesita `importadores/pdf_cliente.py`.

- pypdfium2 (rápido) para la primera línea de cada página, las páginas sin texto, las
  miniaturas y el PDF con solo el rango importado;
- pdfplumber para las palabras con su posición en las páginas elegidas.

`ruta` es la ruta del fichero o su contenido (bytes).

pdfium no se puede usar desde dos hilos a la vez: todo lo que lo toca pasa por `_PDFIUM`
(la lectura en segundo plano y las miniaturas de la misma página web pueden coincidir).
"""

import io
import re
import threading

import pdfplumber
import pypdfium2 as pdfium

from .pdf_cliente import Pagina

_PDFIUM = threading.Lock()
BANDA_TITULO = 0.2  # la primera línea se busca en la quinta parte de arriba de la página
# Fuente en negrita por su nombre («Helvetica-Bold», «ABCDEF+Arial,Bold», «…-Black»)
NEGRITA = re.compile(r"bold|black|heavy|semibold|demi", re.IGNORECASE)
MIN_CARACTERES = 20  # por debajo, la página no tiene texto (escaneada o un plano)


class PdfIlegible(Exception):
    """El fichero no es un PDF que se pueda abrir (dañado, cifrado…)."""


def es_pdf(inicio: bytes) -> bool:
    return inicio.lstrip()[:5] == b"%PDF-"


def _abrir(ruta):
    try:
        return pdfium.PdfDocument(ruta)
    except pdfium.PdfiumError as error:
        raise PdfIlegible(str(error)) from error


def numero_de_paginas(ruta) -> int:
    with _PDFIUM:
        documento = _abrir(ruta)
        try:
            return len(documento)
        finally:
            documento.close()


def recorrer_paginas(ruta, progreso=None):
    """(primeras líneas, páginas sin texto) de todo el documento. `progreso(hechas, total)`
    se llama de vez en cuando."""
    with _PDFIUM:
        documento = _abrir(ruta)
        total = len(documento)
    primeras, sin_texto = [], []
    try:
        for i in range(total):
            with _PDFIUM:  # se suelta en cada página para que pasen las miniaturas
                pagina = documento[i]
                texto = pagina.get_textpage()
                ancho, alto = pagina.get_size()
                caracteres = texto.count_chars()
                arriba = texto.get_text_bounded(0, alto * (1 - BANDA_TITULO), ancho, alto)
                texto.close()
                pagina.close()
            linea = next((x.strip() for x in arriba.splitlines() if x.strip()), "")
            primeras.append(linea[:200])
            if caracteres < MIN_CARACTERES:
                sin_texto.append(i + 1)
            if progreso and (i % 10 == 9 or i == total - 1):
                progreso(i + 1, total)
    finally:
        with _PDFIUM:
            documento.close()
    return primeras, sin_texto


def miniatura(ruta, numero: int, ancho: int = 160) -> bytes:
    """PNG de la página `numero` (desde 1) con ese ancho en píxeles."""
    with _PDFIUM:
        documento = _abrir(ruta)
        try:
            if not 1 <= numero <= len(documento):
                raise IndexError(numero)
            pagina = documento[numero - 1]
            escala = ancho / pagina.get_width()
            imagen = pagina.render(scale=escala).to_pil()
            pagina.close()
        finally:
            documento.close()
    salida = io.BytesIO()
    imagen.save(salida, format="PNG", optimize=True)
    return salida.getvalue()


def recortar(ruta, numeros: list[int]) -> bytes:
    """Un PDF con solo esas páginas (desde 1), en ese orden."""
    with _PDFIUM:
        origen = _abrir(ruta)
        nuevo = pdfium.PdfDocument.new()
        try:
            nuevo.import_pages(origen, [n - 1 for n in numeros])
            salida = io.BytesIO()
            nuevo.save(salida)
        finally:
            nuevo.close()
            origen.close()
    return salida.getvalue()


def paginas(ruta, elegidas: list[tuple[int, str]], progreso=None) -> list[Pagina]:
    """Las páginas elegidas [(número, clase)] con sus palabras, posiciones y si van en
    negrita (las palabras se cortan donde cambia la fuente)."""
    numeros = [n for n, _ in elegidas]
    salida = []
    try:
        pdf = pdfplumber.open(io.BytesIO(ruta) if isinstance(ruta, bytes) else ruta, pages=numeros)
    except Exception as error:  # pdfminer lanza de todo con un PDF dañado
        raise PdfIlegible(str(error)) from error
    with pdf:
        clases = dict(elegidas)
        for hechas, pagina in enumerate(pdf.pages, start=1):
            palabras = [
                {"text": p["text"], "x0": p["x0"], "x1": p["x1"], "top": p["top"],
                 "negrita": bool(NEGRITA.search(p.get("fontname") or ""))}
                for p in pagina.extract_words(keep_blank_chars=False, use_text_flow=False,
                                              extra_attrs=["fontname"])
                if p.get("upright", True)
            ]  # fmt: skip
            salida.append(Pagina(pagina.page_number, clases[pagina.page_number],
                                 float(pagina.height), palabras))  # fmt: skip
            pagina.close()
            if progreso:
                progreso(hechas, len(numeros))
    return salida
