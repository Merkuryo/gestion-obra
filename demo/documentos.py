"""Los documentos que llegan de los clientes de la demo, generados en el momento con los datos
de demo/datos.py: el libro del proyecto de instalaciones en PDF (unas 250 páginas, con la
memoria, los anejos y el pliego delante de las MEDICIONES, el PRESUPUESTO y el RESUMEN), las
mediciones del promotor en Excel, el BC3 de la reforma (y el modificado), el banco de precios
de referencia en BC3 y la plantilla de cálculo de pintura."""

import io
from datetime import date, timedelta
from decimal import Decimal

from . import datos, escritores
from .escritores import TAMANO, X_CODIGO, X_RESUMEN, Hoja, ancho, partir

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]  # fmt: skip


def es(valor: Decimal, decimales=2) -> str:
    """1234.5 → «1.234,50»."""
    texto = f"{valor:,.{decimales}f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def _uds(valor: Decimal) -> str:
    return es(valor, 0) if valor == valor.to_integral_value() else es(valor)


# ── Libro del proyecto (PDF) ───────────────────────────────────────────────────

ANCHO_TEXTO = 460  # de X_CODIGO al margen derecho, en las páginas de texto
ANCHO_TEXTO_PARTIDA = 170  # el texto de las partidas, lejos de las columnas de cifras
ARRIBA_TEXTO, ABAJO_TEXTO, PASO_TEXTO = 70, 780, 12


def _cabecera_texto(titulo, numero):
    return [(X_CODIGO, 16, titulo, TAMANO, True),
            (X_CODIGO, 32, datos.OBRA_CLINICA),
            (578 - ancho(str(numero)), 818, str(numero))]  # fmt: skip


def _paginas_de_texto(titulo, n_paginas, apartados, primera):
    """Páginas de texto corrido con su título arriba: los apartados y, después, sus párrafos
    en otro orden, hasta llenar las páginas pedidas (es texto de relleno)."""
    paginas = []
    vuelta = 0
    bloques = []

    def rellenar():
        nonlocal vuelta
        for subtitulo, parrafos in apartados:
            giro = vuelta % len(parrafos)
            if not vuelta:  # después, el texto sigue sin títulos
                bloques.append(("subtitulo", subtitulo))
            bloques.extend(("parrafo", p) for p in parrafos[giro:] + parrafos[:giro])
        vuelta += 1

    while len(paginas) < n_paginas:
        pagina = _cabecera_texto(titulo, primera + len(paginas))
        top = ARRIBA_TEXTO
        while top < ABAJO_TEXTO - 3 * PASO_TEXTO:
            if not bloques:
                rellenar()
            tipo, texto = bloques.pop(0)
            if tipo == "subtitulo":
                top += 6
                pagina.append((X_CODIGO, top, texto, TAMANO, True))
                top += PASO_TEXTO + 2
                continue
            for linea in partir(texto, ANCHO_TEXTO):
                pagina.append((X_CODIGO, top, linea))
                top += PASO_TEXTO
            top += 6
        paginas.append(pagina)
    return paginas


def _portadilla(*lineas, numero):
    pagina = [(X_CODIGO, 300 + 18 * i, texto, 12 if i == 0 else TAMANO, i == 0)
              for i, texto in enumerate(lineas)]  # fmt: skip
    pagina.append((578 - ancho(str(numero)), 818, str(numero)))
    return pagina


def _mediciones(primera):
    hoja = Hoja("MEDICIONES", "MEDICIONES", obra=datos.OBRA_CLINICA, primera=primera)
    for capitulo in datos.CLINICA:
        hoja.capitulo(capitulo.codigo, capitulo.titulo)
        for p in capitulo.partidas:
            hoja.partida(p.codigo, p.unidad, p.resumen)
            hoja.texto(*partir(p.texto, ANCHO_TEXTO_PARTIDA))
            for comentario, uds, largo, ancho_, alto, parcial in p.parciales():
                cifras = {"UDS": uds, "LONGITUD": largo, "ANCHURA": ancho_, "ALTURA": alto}
                cifras = {c: _uds(v) if c == "UDS" else es(v) for c, v in cifras.items()
                          if v is not None}  # fmt: skip
                hoja.detalle(comentario, **cifras, CANTIDAD=es(parcial))
            hoja.cifras(CANTIDAD=es(p.medicion))
        hoja.saltar_pagina() if capitulo is not datos.CLINICA[-1] else None
    return hoja.paginas


def _cuadro_de_precios(primera):
    titulo = "CUADRO DE PRECIOS Nº 1"
    paginas, top = [], None
    for capitulo in datos.CLINICA:
        for p in capitulo.partidas:
            if top is None or top > ABAJO_TEXTO - 30:
                paginas.append(_cabecera_texto(titulo, primera + len(paginas)))
                top = ARRIBA_TEXTO
            pagina = paginas[-1]
            precio = es(p.precio)
            pagina += [(X_CODIGO, top, p.codigo), (X_RESUMEN, top, p.unidad),
                       (142, top, p.resumen), (578 - ancho(precio), top, precio)]  # fmt: skip
            pagina.append((142, top + 11, f"Precio de la unidad: {precio} euros."))
            top += 30
    return paginas


def _presupuesto(primera):
    hoja = Hoja("PRESUPUESTO", "PRESUPUESTO", obra=datos.OBRA_CLINICA, primera=primera)
    for capitulo in datos.CLINICA:
        hoja.capitulo(capitulo.codigo, capitulo.titulo)
        for p in capitulo.partidas:
            hoja.partida(p.codigo, p.unidad, p.resumen, CANTIDAD=es(p.medicion),
                         PRECIO=es(p.precio), IMPORTE=es(p.importe))  # fmt: skip
            hoja.texto(*partir(p.texto, ANCHO_TEXTO_PARTIDA))
        hoja.total(capitulo.codigo, es(capitulo.importe))
    return hoja.paginas


def _resumen(primera):
    hoja = Hoja("RESUMEN DE PRESUPUESTO", "RESUMEN", obra=datos.OBRA_CLINICA, primera=primera)
    total = sum((c.importe for c in datos.CLINICA), Decimal(0))
    for c in datos.CLINICA:
        pct = (c.importe * 100 / total).quantize(Decimal("0.01"))
        hoja.fila((X_CODIGO, c.codigo), (X_RESUMEN, c.titulo + "." * 40),
                  cifras={"IMPORTE": es(c.importe), "%": es(pct)}, salto=14)  # fmt: skip
    hoja.fila((300, "PRESUPUESTO DE EJECUCIÓN MATERIAL"), cifras={"IMPORTE": es(total)},
              salto=18)  # fmt: skip
    gg, bi = (total * Decimal("0.13")).quantize(Decimal("0.01")), (
        total * Decimal("0.06")).quantize(Decimal("0.01"))  # fmt: skip
    contrata = total + gg + bi
    iva = (contrata * Decimal("0.21")).quantize(Decimal("0.01"))
    for texto, importe in [("Gastos generales (13 %)", gg), ("Beneficio industrial (6 %)", bi),
                           ("PRESUPUESTO DE EJECUCIÓN POR CONTRATA", contrata),
                           ("IVA (21 %)", iva),
                           ("PRESUPUESTO BASE DE LICITACIÓN", contrata + iva)]:  # fmt: skip
        hoja.fila((300, texto), cifras={"IMPORTE": es(importe)}, salto=14)
    return hoja.paginas


def libro_clinica(hoy: date | None = None) -> bytes:
    """El libro del proyecto de instalaciones de la clínica (unas 250 páginas)."""
    hoy = hoy or date.today()
    paginas = [
        _portadilla(datos.PROYECTO_CLINICA, datos.OBRA_CLINICA,
                    f"Promotor: {datos.TERCEROS[0].razon_social}",
                    "Redacta: Estudio de Ingeniería Ejemplo SLP",
                    f"{MESES[hoy.month - 1].capitalize()} de {hoy.year}", numero=1),
        [(X_CODIGO, 16, "ÍNDICE", TAMANO, True), (X_CODIGO, 32, datos.OBRA_CLINICA)]
        + [(X_CODIGO, ARRIBA_TEXTO + 14 * i, linea.strip() if not linea.startswith(" ")
            else "– " + linea.strip()) for i, linea in enumerate(datos.INDICE)],
    ]  # fmt: skip
    portadillas = {"MEMORIA DESCRIPTIVA": "DOCUMENTO 1. MEMORIA",
                   "ESTUDIO BÁSICO DE SEGURIDAD Y SALUD": "DOCUMENTO 2. ESTUDIO BÁSICO DE "
                                                         "SEGURIDAD Y SALUD",
                   "PLIEGO DE CONDICIONES": "DOCUMENTO 3. PLIEGO DE CONDICIONES"}  # fmt: skip
    for titulo, n_paginas, apartados in datos.MEMORIA:
        if titulo in portadillas:
            paginas.append(_portadilla(portadillas[titulo], datos.OBRA_CLINICA,
                                       numero=len(paginas) + 1))  # fmt: skip
        paginas += _paginas_de_texto(titulo, n_paginas, apartados, len(paginas) + 1)
    paginas.append(_portadilla("DOCUMENTO 4. MEDICIONES Y PRESUPUESTO", datos.OBRA_CLINICA,
                               numero=len(paginas) + 1))  # fmt: skip
    for seccion in (_mediciones, _cuadro_de_precios, _presupuesto, _resumen):
        paginas += seccion(len(paginas) + 1)
    return escritores.pdf(paginas, comprimir=True)


# ── Mediciones del promotor (Excel) ────────────────────────────────────────────

CABECERA_EXCEL = ["Código", "Ud", "Resumen", "Comentario", "Uds", "Largo", "Ancho", "Alto",
                  "Parcial", "Cantidad", "Precio", "Importe"]  # fmt: skip


def _n(valor: Decimal | None):
    return None if valor is None else float(valor)


def excel_viviendas() -> bytes:
    filas = [[datos.EXCEL_TITULO], [datos.EXCEL_LOTE], [], CABECERA_EXCEL]
    for capitulo in datos.VIVIENDAS:
        filas.append([capitulo.codigo, None, capitulo.titulo])
        for p in capitulo.partidas:
            filas.append([p.codigo, p.unidad, p.resumen, None, None, None, None, None, None,
                          _n(p.medicion)])  # fmt: skip
            filas.append([None, None, p.texto])
            for comentario, uds, largo, ancho_, alto, parcial in p.parciales():
                filas.append([None, None, None, comentario, _n(uds), _n(largo), _n(ancho_),
                              _n(alto), _n(parcial)])  # fmt: skip
    hoja = "Mediciones"
    return escritores.libro({hoja: filas}, combinar={hoja: ["A1:L1", "A2:L2"]},
                            anchos={hoja: {"C": 48, "D": 28}})  # fmt: skip


# ── BC3 de la reforma y banco de referencia ────────────────────────────────────


def _fecha_bc3(dia: date) -> str:
    return f"{dia:%d%m%Y}"


def _arbol_bc3(capitulos):
    arbol = []
    for capitulo in capitulos:
        hijos = []
        for p in capitulo.partidas:
            nodo = {"codigo": p.codigo, "unidad": p.unidad, "resumen": p.resumen,
                    "texto": p.texto, "descompuesto": p.descompuesto,
                    "precio": None if p.precio is None else str(p.precio)}  # fmt: skip
            if p.detalle:
                nodo["medicion"] = str(p.medicion)
                nodo["lineas"] = [("", c, *("" if v is None else str(v) for v in valores[:4]))
                                  for c, *valores in p.parciales()]  # fmt: skip
            hijos.append(nodo)
        arbol.append({"capitulo": capitulo.codigo, "titulo": capitulo.titulo, "hijos": hijos})
    return arbol


def bc3_reforma(dia: date, *, modificado=False) -> bytes:
    titulo = datos.TITULO_REFORMA + (" (proyecto modificado)" if modificado else "")
    capitulos = datos.reforma(modificado)
    usados = {r for c in capitulos for p in c.partidas for r, _ in p.descompuesto}
    recursos = [r for r in datos.RECURSOS_REFORMA if r[0] in usados]
    return escritores.bc3(_arbol_bc3(capitulos), recursos=recursos, raiz="REFORMA##",
                          titulo=titulo, propietario=datos.ARQUITECTA_BC3,
                          fecha=_fecha_bc3(dia))  # fmt: skip


def bc3_banco(dia: date) -> bytes:
    """El banco de precios de referencia: varios oficios, con descompuestos y sin mediciones."""
    precios = {c: Decimal(p) for c, _, _, p, _ in datos.RECURSOS_BANCO}
    for capitulo in datos.BANCO:
        for p in capitulo.partidas:
            p.precio = sum((precios[r] * Decimal(x) for r, x in p.descompuesto),
                           Decimal(0)).quantize(datos.CENTIMO)  # fmt: skip
    return escritores.bc3(_arbol_bc3(datos.BANCO), recursos=datos.RECURSOS_BANCO,
                          raiz="BANCO##", titulo=datos.BANCO_EXTERNO,
                          propietario="ASOCIACIÓN DE EMPRESAS EJEMPLO", fecha=_fecha_bc3(dia),
                          tipo_informacion="1")  # fmt: skip


def plantilla_pintura() -> bytes:
    return escritores.plantilla(datos.PLANTILLA_PINTURA)


# ── Los documentos de los clientes, con su nombre ──────────────────────────────

PDF_CLINICA = "proyecto-instalaciones-clinica-dental.pdf"
EXCEL_VIVIENDAS = "mediciones-tabiqueria-y-techos.xlsx"
BC3_REFORMA = "reforma-vivienda.bc3"
BC3_MODIFICADO = "reforma-vivienda-modificado.bc3"


ESTADOS_CAE = "estados-plataforma-cae.xlsx"


def estados_cae(hoy: date) -> bytes:
    """El Excel de estados que se descargaría de una plataforma de CAE para probar la
    importación: una fila por trabajador y documento, con nombres de documento suyos (que hay
    que corresponder con los nuestros) y un NIF que no está en la plantilla."""
    from openpyxl import Workbook

    from .personal_obra import OPERARIOS, TRABAJADORES_SUBCONTRATA

    renovado = hoy + timedelta(days=12 + 3650)  # el DNI que caducaba, ya renovado
    caducado = hoy - timedelta(days=5)
    filas = [[nif, nombre, "Construcciones Ejemplo", "Formación PRL del puesto", "",
              "Validado"] for nombre, _, nif in OPERARIOS]  # fmt: skip
    filas += [
        ["00000002W", "Raúl Demo Vidal", "Construcciones Ejemplo", "DNI / NIE",
         renovado.strftime("%d/%m/%Y"), "Pendiente de validar"],
        ["00000004G", "Óscar Ejemplo Gil", "Construcciones Ejemplo", "Reconocimiento médico",
         caducado.strftime("%d/%m/%Y"), "Caducado"],
        [TRABAJADORES_SUBCONTRATA[0][1], TRABAJADORES_SUBCONTRATA[0][0], "Techos Demo",
         "Formación PRL del puesto", "", "Rechazado: certificado ilegible"],
        ["00000099X", "Persona Desconocida Prueba", "Otra Demo", "Formación PRL del puesto", "",
         "Validado"],
        ["00000001R", "Pau Ejemplo Font", "Construcciones Ejemplo", "Curso de trabajos en altura",
         "", "Validado"],
    ]  # fmt: skip
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Estados"
    hoja.append(["Estado de la documentación de trabajadores"])
    hoja.append(["DNI/NIE", "Trabajador", "Empresa", "Documento", "Fecha de caducidad", "Estado"])
    for fila in filas:
        hoja.append(fila)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def para_probar(hoy: date) -> dict[str, bytes]:
    """Los de los clientes y el Excel de estados de la plataforma de CAE."""
    return {**de_los_clientes(hoy), ESTADOS_CAE: estados_cae(hoy)}


def de_los_clientes(hoy: date) -> dict[str, bytes]:
    """{nombre del fichero: contenido} de los documentos que llegan de los clientes, los mismos
    que importa la demo: el libro del proyecto en PDF, el Excel del promotor y el BC3 de la
    reforma (el de hace 12 días) y el modificado (el de hace 2)."""
    return {
        PDF_CLINICA: libro_clinica(hoy),
        EXCEL_VIVIENDAS: excel_viviendas(),
        BC3_REFORMA: bc3_reforma(hoy - timedelta(days=12)),
        BC3_MODIFICADO: bc3_reforma(hoy - timedelta(days=2), modificado=True),
    }
