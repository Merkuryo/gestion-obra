"""Importar el PDF del cliente a la versión abierta de un presupuesto, en cuatro pasos (el
Excel del cliente cambia los dos primeros, presupuestos/documentos_excel.py, y comparte la
revisión, la importación y el deshacer):

1. `subir`: guarda el fichero y, en segundo plano, busca las secciones por el título de la
   primera línea de cada página (`importadores.pdf_cliente.detectar_secciones`). El usuario
   elige las secciones y ajusta sus páginas, también en tramos no seguidos (`elegir_tramos`).
2. En segundo plano, lee capítulos, partidas y mediciones de esas páginas (`leer_partidas`).
3. El usuario revisa y corrige (`aplicar_cambios`), con los avisos de cada fila
   (`importadores.pdf_cliente.revisar`). Nada se guarda en el presupuesto todavía.
4. `importar`: crea capítulos, líneas y líneas de medición al final de la versión, guarda el
   PDF con solo las páginas importadas y registra la importación para poder deshacerla
   (`deshacer`, core/importaciones.py).

**Segundo plano.** La lectura va en un hilo del propio servidor (sin colas): el progreso queda
en la base de datos y la página lo consulta. Si el servidor se reinicia a mitad, el documento
se queda «leyendo» sin avanzar; pasado `SIN_RESPUESTA` se ofrece volver a leerlo
(`interrumpido`, `volver_a_leer`). Con `PDF_EN_SEGUNDO_PLANO = False` (los tests) se lee en el
momento.
"""

import logging
import re
import threading
from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import connections, transaction
from django.utils import timezone
from simple_history.utils import bulk_create_with_history

from catalogos import servicios as catalogos
from core import importaciones, unidades
from core.models import Importacion
from core.numeros import leer_numero
from core.textos import contar
from importadores import pdf_cliente, pdf_fichero

from . import servicios, versiones
from .models import Capitulo, DocumentoCliente, Linea, LineaMedicion

registro = logging.getLogger(__name__)

MAX_MB = 100
DIAS_ORIGINAL = 3  # el fichero subido de una importación sin terminar se borra a los 3 días
SIN_RESPUESTA = timedelta(minutes=2)
MIN_CON_TEXTO = 0.1  # por debajo de esta parte de páginas con texto, es un escaneado
MAX_NUMERO = Decimal("99999999999")  # lo que cabe en una medición o un precio
ESCANEADO = ("Las páginas elegidas no tienen texto: parece un PDF escaneado. La lectura con "
             "inteligencia artificial llegará con el servidor MCP; de momento, da de alta las "
             "líneas a mano.")  # fmt: skip


# ── Segundo plano ──────────────────────────────────────────────────────────────


def _hilo(funcion, pk):
    try:
        funcion(pk)
    finally:
        connections.close_all()


def _en_segundo_plano(funcion, pk):
    if getattr(settings, "PDF_EN_SEGUNDO_PLANO", True):
        transaction.on_commit(
            lambda: threading.Thread(target=_hilo, args=(funcion, pk), daemon=True).start()
        )
    else:
        funcion(pk)


def interrumpido(documento) -> bool:
    """Leyendo, pero sin avanzar desde hace rato (el servidor se reinició a mitad)."""
    return (documento.estado == DocumentoCliente.LEYENDO
            and timezone.now() - documento.modificado_en > SIN_RESPUESTA)  # fmt: skip


def _leyendo(pk):
    """Queryset del documento solo si sigue leyendo (si se canceló a mitad, no se toca)."""
    return DocumentoCliente.objects.filter(pk=pk, estado=DocumentoCliente.LEYENDO)


def _progreso(pk):
    def avisar(hechas, total):
        _leyendo(pk).update(progreso=min(99, hechas * 100 // max(total, 1)),
                            modificado_en=timezone.now())  # fmt: skip

    return avisar


def _fallo(pk, texto):
    _leyendo(pk).update(estado=DocumentoCliente.ERROR, error=texto[:255],
                        modificado_en=timezone.now())  # fmt: skip


# ── Paso 1: subir y buscar las secciones ───────────────────────────────────────


def _limpiar_antiguos():
    """Borra los ficheros subidos de las importaciones que nadie terminó."""
    limite = timezone.now() - timedelta(days=DIAS_ORIGINAL)
    importados = [DocumentoCliente.IMPORTADO, DocumentoCliente.DESHECHO]
    antiguos = (DocumentoCliente.objects.filter(creado_en__lt=limite).exclude(original="")
                .exclude(estado__in=importados))  # fmt: skip
    for documento in antiguos:  # el Excel importado se queda
        documento.original.delete(save=False)
        estado = DocumentoCliente.CANCELADO if documento.en_curso else documento.estado
        DocumentoCliente.objects.filter(pk=documento.pk).update(original="", estado=estado)


def subir(version, fichero, actor, *, modo=DocumentoCliente.ANADIR) -> DocumentoCliente:
    with transaction.atomic():
        version = servicios._bloquear(version)
        _limpiar_antiguos()
        documento = DocumentoCliente(version=version, nombre=Path(fichero.name).name[:255],
                                     tamano=fichero.size, modo=modo, creado_por=actor,
                                     modificado_por=actor)  # fmt: skip
        documento.original.save(f"cliente-{version.presupuesto.numero}.pdf", fichero, save=False)
        documento._change_reason = "Subido"
        documento.save()
        _en_segundo_plano(leer_secciones, documento.pk)
    documento.refresh_from_db()
    return documento


def leer_secciones(pk):
    documento = DocumentoCliente.objects.get(pk=pk)
    try:
        primeras, sin_texto = pdf_fichero.recorrer_paginas(documento.original.path, _progreso(pk))
    except pdf_fichero.PdfIlegible:
        _fallo(pk, "No se puede abrir el PDF: puede estar dañado o protegido con contraseña.")
        return
    except Exception:
        registro.exception("Lectura del PDF %s", pk)
        _fallo(pk, "No se ha podido leer el PDF.")
        return
    secciones = pdf_cliente.detectar_secciones(primeras)
    marcadas = pdf_cliente.propuesta(secciones)
    tramos = [{"titulo": s.titulo, "clase": s.clase, "paginas": _texto_paginas(s.desde, s.hasta),
               "incluir": i in marcadas} for i, s in enumerate(secciones)]  # fmt: skip
    _leyendo(pk).update(
        estado=DocumentoCliente.ELEGIR, progreso=100, paginas=len(primeras),
        primeras_lineas=primeras, sin_texto=sin_texto,
        secciones=[asdict(s) for s in secciones], tramos=tramos, modificado_en=timezone.now(),
    )  # fmt: skip


def escaneado(documento) -> bool:
    """¿Casi ninguna página del documento tiene texto?"""
    if not documento.paginas:
        return False
    return 1 - len(documento.sin_texto) / documento.paginas < MIN_CON_TEXTO


def _texto_paginas(desde, hasta):
    return str(desde) if desde == hasta else f"{desde}-{hasta}"


def leer_paginas(texto: str, maximo: int) -> list[int]:
    """«829-843, 850, 852-853» → [829, …, 843, 850, 852, 853]. ValidationError si no se
    entiende o pasa del documento."""
    numeros = []
    for trozo in re.split(r"[,;\s]+", (texto or "").strip()):
        if not trozo:
            continue
        partes = re.fullmatch(r"(\d+)(?:[-–](\d+))?", trozo)
        if not partes:
            raise ValidationError(f"No se entiende «{trozo}»: escribe páginas o tramos como "
                                  "«829-843, 850».")  # fmt: skip
        desde = int(partes[1])
        hasta = int(partes[2] or desde)
        if desde > hasta:
            raise ValidationError(f"El tramo «{trozo}» va al revés.")
        if desde < 1 or hasta > maximo:
            raise ValidationError(f"La página {hasta if hasta > maximo else desde} no existe: el "
                                  f"PDF tiene {maximo}.")  # fmt: skip
        numeros.extend(range(desde, hasta + 1))
    return numeros


def comprobar_tramos(documento, tramos: list[dict]) -> list[tuple[int, str]]:
    """Las páginas elegidas [(número, clase)], en orden. ValidationError con los motivos."""
    errores, elegidas, vistas = [], [], {}
    for tramo in tramos:
        if not tramo.get("incluir"):
            continue
        nombre = tramo.get("titulo") or dict(pdf_cliente.CLASES).get(tramo["clase"], "")
        if tramo["clase"] not in pdf_cliente.SE_LEEN:
            errores.append(f"{nombre}: los cuadros de precios y de descompuestos no se leen; "
                           "desmárcalo o cambia la clase.")  # fmt: skip
            continue
        try:
            numeros = leer_paginas(tramo.get("paginas", ""), documento.paginas)
        except ValidationError as error:
            errores.append(f"{nombre}: {' '.join(error.messages)}")
            continue
        if not numeros:
            errores.append(f"{nombre}: escribe sus páginas.")
        for n in numeros:
            if n in vistas:
                errores.append(f"La página {n} está en dos secciones.")
                break
            vistas[n] = tramo["clase"]
        elegidas.extend((n, tramo["clase"]) for n in numeros)
    if not errores and not any(c in pdf_cliente.CON_PARTIDAS for _, c in elegidas):
        errores.append("Elige al menos una sección de presupuesto o de mediciones.")
    if errores:
        raise ValidationError(errores)
    sin_texto = set(documento.sin_texto)
    con_texto = [n for n, _ in elegidas if n not in sin_texto]
    if len(con_texto) < MIN_CON_TEXTO * len(elegidas) or not con_texto:
        raise ValidationError(ESCANEADO)
    return sorted(elegidas)


def elegir_tramos(documento, tramos: list[dict], actor) -> DocumentoCliente:
    """Guarda las secciones elegidas y lee sus partidas en segundo plano."""
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        if documento.estado not in (DocumentoCliente.ELEGIR, DocumentoCliente.ERROR):
            raise ValidationError("Este documento ya no está eligiendo páginas.")
        documento.tramos = tramos
        comprobar_tramos(documento, tramos)
        documento.estado, documento.paso = DocumentoCliente.LEYENDO, DocumentoCliente.PARTIDAS
        documento.progreso, documento.lectura, documento.error = 0, {}, ""
        documento.modificado_por = actor
        documento._change_reason = "Páginas elegidas"
        documento.save()
        _en_segundo_plano(leer_partidas, documento.pk)
    documento.refresh_from_db()
    return documento


# ── Paso 2: leer las partidas ──────────────────────────────────────────────────


def leer_partidas(pk):
    documento = DocumentoCliente.objects.get(pk=pk)
    try:
        elegidas = comprobar_tramos(documento, documento.tramos)
        paginas = pdf_fichero.paginas(documento.original.path, elegidas, _progreso(pk))
        lectura = pdf_cliente.leer(paginas).como_dict()
    except ValidationError as error:
        _fallo(pk, " ".join(error.messages))
        return
    except pdf_fichero.PdfIlegible:
        _fallo(pk, "No se puede leer el PDF: puede estar dañado.")
        return
    except Exception:
        registro.exception("Lectura de partidas del PDF %s", pk)
        _fallo(pk, "No se han podido leer las partidas.")
        return
    _leyendo(pk).update(estado=DocumentoCliente.REVISAR, progreso=100, lectura=lectura,
                        modificado_en=timezone.now())  # fmt: skip


def volver_a_leer(documento, actor) -> DocumentoCliente:
    """Vuelve a lanzar la lectura interrumpida (o que falló)."""
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        if not (interrumpido(documento) or documento.estado == DocumentoCliente.ERROR):
            raise ValidationError("Este documento no está parado.")
        if not documento.original:
            raise ValidationError("El fichero subido ya no está: súbelo otra vez.")
        documento.estado, documento.progreso, documento.error = DocumentoCliente.LEYENDO, 0, ""
        documento.modificado_por = actor
        documento.save()
        leer = leer_partidas if documento.paso == DocumentoCliente.PARTIDAS else leer_secciones
        _en_segundo_plano(leer, documento.pk)
    documento.refresh_from_db()
    return documento


def volver_a_elegir(documento, actor):
    """Desde la revisión, otra vez al paso de las páginas (se pierde lo corregido)."""
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        if documento.estado not in (DocumentoCliente.REVISAR, DocumentoCliente.ERROR):
            raise ValidationError("Este documento no se está revisando.")
        if documento.es_bc3:
            raise ValidationError("El BC3 no tiene páginas ni columnas que elegir.")
        if not documento.paginas and not documento.es_excel:
            raise ValidationError("Este documento no se llegó a leer: súbelo otra vez.")
        if not documento.original:
            raise ValidationError("El fichero subido ya no está: súbelo otra vez.")
        documento.estado, documento.lectura, documento.error = DocumentoCliente.ELEGIR, {}, ""
        documento.mapeo.pop("origen", None)
        documento.modificado_por = actor
        documento.save()


def cancelar(documento, actor):
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        if not documento.en_curso:
            raise ValidationError("Este documento ya no se está importando.")
        documento.original.delete(save=False)
        documento.estado, documento.lectura = DocumentoCliente.CANCELADO, {}
        documento.modificado_por = actor
        documento._change_reason = "Cancelado"
        documento.save()


# ── Paso 3: revisar ────────────────────────────────────────────────────────────


def codigos_existentes(version) -> set[str]:
    """Códigos que ya están en la versión (al añadir al final, se saltan)."""
    return set(Linea.objects.filter(version=version).exclude(codigo="")
               .values_list("codigo", flat=True))  # fmt: skip


def revision(documento, elementos=None):
    lectura = documento.lectura
    return pdf_cliente.revisar(
        lectura["elementos"] if elementos is None else elementos,
        totales_resumen=lectura.get("totales_resumen"),
        totales_capitulo=lectura.get("totales_capitulo"),
        existentes=set() if documento.actualiza else codigos_existentes(documento.version),
        origen_totales=lectura.get("origen_totales", "total"),
    )  # fmt: skip


CAMPOS_TEXTO = {"codigo": 40, "unidad": 20, "resumen": 255, "texto": 20000}
CAMPOS_NUMERO = ("medicion", "precio")


def aplicar_cambios(documento, cambios: dict, *, ve_importes=True):
    """Aplica lo corregido en la revisión: {"e<índice>": {campo: texto}}. Devuelve
    (elementos, errores {índice: [textos]}, crudos {índice: {campo: texto tal cual}}). Si no
    hay errores, lo guarda en el documento."""
    elementos = [dict(e) for e in documento.lectura["elementos"]]
    errores, crudos = {}, {}
    for clave, campos in cambios.items():
        if not clave.startswith("e") or not clave[1:].isdigit():
            continue
        indice = int(clave[1:])
        if indice >= len(elementos):
            continue
        e = elementos[indice]
        if "incluir" in campos:
            e["incluir"] = campos["incluir"] == "on"
        if campos.get("tipo") in ("capitulo", "partida"):
            e["tipo"] = campos["tipo"]
        if campos.get("existente") in ("saltar", "anadir"):
            e["existente"] = campos["existente"]
        for campo, maximo in CAMPOS_TEXTO.items():
            if campo in campos:
                e[campo] = campos[campo].strip()[:maximo]
        for campo in CAMPOS_NUMERO:
            if campo not in campos or (campo == "precio" and not ve_importes):
                continue
            try:
                valor = leer_numero(campos[campo])
                if valor is not None and (valor < 0 or valor > MAX_NUMERO):
                    raise ValueError(f"«{campos[campo]}» no vale aquí.")
            except ValueError as error:
                errores.setdefault(indice, []).append(str(error))
                crudos.setdefault(indice, {})[campo] = campos[campo]
                continue
            e[campo] = "" if valor is None else str(valor)
    if not errores:
        lectura = {**documento.lectura, "elementos": elementos}
        DocumentoCliente.objects.filter(pk=documento.pk).update(lectura=lectura)
        documento.lectura = lectura
    return elementos, errores, crudos


# ── Paso 4: importar ───────────────────────────────────────────────────────────


def _decimal(texto, decimales):
    if texto in (None, ""):
        return None
    return Decimal(texto).quantize(Decimal(1).scaleb(-decimales))


TIPOS_IMPORTACION = {DocumentoCliente.PDF: Importacion.PDF_CLIENTE,
                     DocumentoCliente.EXCEL: Importacion.EXCEL_CLIENTE,
                     DocumentoCliente.BC3: Importacion.BC3_CLIENTE}  # fmt: skip


def importar(documento, actor, *, banco_externo=False):
    """Crea lo revisado en la versión y guarda el PDF del rango (el Excel y el BC3 se guardan
    enteros). Con `banco_externo`, las partidas del BC3 (con sus descompuestos) se guardan
    también como banco externo (catalogos.servicios.importar_bc3), que no se deshace con la
    importación. Devuelve la importación (con `banco`, el resumen del banco, si lo hay)."""
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        if documento.estado != DocumentoCliente.REVISAR:
            raise ValidationError("Este documento no está listo para importar.")
        if documento.actualiza:
            raise ValidationError("Este documento actualiza las mediciones: compáralo con la "
                                  "versión.")  # fmt: skip
        version = servicios._bloquear(documento.version)
        elementos = documento.lectura["elementos"]
        existentes = codigos_existentes(version)
        motivo = f"Importado del {documento.get_formato_display()} {documento.nombre}"[:100]
        suyos = pdf_cliente.padres(elementos)
        capitulos, lineas, detalle = {}, [], {}
        siguiente = {None: servicios._ultimo_orden(version, None) + 1}
        orden_cliente = 0
        for i, e in enumerate(elementos):
            if e["tipo"] == "partida" and not e.get("solo_en_mediciones"):
                orden_cliente += 1
            if not e.get("incluir"):
                continue
            padre = suyos[i]
            while padre is not None and padre not in capitulos:
                padre = suyos[padre]  # su capítulo no se importa: va al de más arriba
            capitulo = capitulos.get(padre)
            clave = capitulo.pk if capitulo else None
            orden = siguiente.setdefault(clave, 1)
            if e["tipo"] == "capitulo":
                nuevo = Capitulo(version=version, padre=capitulo, orden=orden,
                                 codigo=(e.get("codigo") or "")[:40],
                                 titulo=(e.get("resumen") or e.get("codigo") or "Capítulo")[:255],
                                 creado_por=actor, modificado_por=actor)  # fmt: skip
                nuevo._history_user, nuevo._change_reason = actor, motivo
                nuevo.save()
                capitulos[i] = nuevo
                siguiente[clave] = orden + 1
                continue
            codigo = (e.get("codigo") or "")[:40]
            if codigo and codigo in existentes and e.get("existente", "saltar") != "anadir":
                continue
            texto = e.get("texto") or ""
            resumen = e.get("resumen") or texto[:255] or codigo or "Línea"
            linea = Linea(
                version=version, capitulo=capitulo, orden=orden, codigo=codigo,
                orden_cliente=None if e.get("solo_en_mediciones") else orden_cliente,
                unidad=unidades.unidad(e.get("unidad") or "")[:20], resumen=resumen[:255],
                descripcion_original=texto or resumen,
                medicion_cliente=_decimal(e.get("medicion"), 3),
                precio_referencia=_decimal(e.get("precio"), 4),
                creado_por=actor, modificado_por=actor,
            )  # fmt: skip
            lineas.append(linea)
            detalle[id(linea)] = e.get("detalle") or []
            siguiente[clave] = orden + 1
        if not lineas and not capitulos:
            raise ValidationError("No hay nada marcado para importar.")
        bulk_create_with_history(lineas, Linea, batch_size=500, default_user=actor,
                                 default_change_reason=motivo)  # fmt: skip
        mediciones = [
            LineaMedicion(linea=linea, orden=n, comentario=(d.get("comentario") or "")[:255],
                          **{c: _decimal(d.get(c), 3) for c in ("uds", "largo", "ancho", "alto",
                                                                "parcial")},
                          subtotal=bool(d.get("subtotal")), creado_por=actor,
                          modificado_por=actor)
            for linea in lineas for n, d in enumerate(detalle[id(linea)], start=1)
        ]  # fmt: skip
        bulk_create_with_history(mediciones, LineaMedicion, batch_size=1000, default_user=actor,
                                 default_change_reason=motivo)  # fmt: skip
        resumen = (f"{contar(len(capitulos), 'capítulo', 'capítulos')} y "
                   f"{contar(len(lineas), 'línea', 'líneas')} en {version}")  # fmt: skip
        importacion = importaciones.registrar(
            TIPOS_IMPORTACION[documento.formato], documento.nombre, actor,
            creados=[*capitulos.values(), *lineas, *mediciones], resumen=resumen,
        )  # fmt: skip
        importacion.banco = None
        if banco_externo and documento.es_bc3:
            with documento.original.open("rb") as f:
                importacion.banco = catalogos.importar_bc3(f.read(), documento.nombre, actor)
        terminar(documento, importacion, actor)
    return importacion


def terminar(documento, importacion, actor):
    """El documento, importado: guarda el Excel o el BC3 enteros o, del PDF, solo las páginas
    importadas (el PDF subido se borra al confirmar). También al crear una versión nueva."""
    documento.estado, documento.importacion = DocumentoCliente.IMPORTADO, importacion
    documento.modificado_por, documento._change_reason = actor, "Importado"
    if documento.guarda_original:
        documento.save()
        return
    numeros = [n for n, _ in comprobar_tramos(documento, documento.tramos)]
    rango = pdf_fichero.recortar(documento.original.path, numeros)
    documento.rango.save(f"cliente-{documento.version.presupuesto.numero}-paginas.pdf",
                         ContentFile(rango), save=False)  # fmt: skip
    documento.paginas_rango = _texto_tramos(numeros)[:255]
    original = documento.original.name
    documento.original = ""
    documento.save()
    almacen = documento.rango.storage
    transaction.on_commit(lambda: almacen.delete(original))


def _texto_tramos(numeros: list[int]) -> str:
    """[829, 830, 831, 850] → «829-831, 850»."""
    tramos = []
    for n in numeros:
        if tramos and tramos[-1][1] == n - 1:
            tramos[-1][1] = n
        else:
            tramos.append([n, n])
    return ", ".join(_texto_paginas(a, b) for a, b in tramos)


def se_puede_deshacer(documento) -> bool:
    if documento.actualiza:
        return not versiones.motivo_para_no_deshacer(documento)
    return (documento.estado == DocumentoCliente.IMPORTADO and documento.importacion is not None
            and documento.version.editable
            and importaciones.se_puede_deshacer(documento.importacion))  # fmt: skip


def _quitar_fichero(documento, campo):
    fichero = getattr(documento, campo)
    if fichero:
        almacen, nombre = fichero.storage, fichero.name
        transaction.on_commit(lambda: almacen.delete(nombre))
        setattr(documento, campo, "")


def deshacer(documento, actor):
    """Deshace la importación: borra lo importado que sigue intacto (core/importaciones.py).
    Si no queda nada, borra también el PDF de las páginas (o el Excel o el BC3). Si creó una
    versión nueva, la borra y reabre la anterior (presupuestos/versiones.py)."""
    if documento.actualiza:
        with transaction.atomic():
            resultado = versiones.deshacer(documento, actor)
            documento = DocumentoCliente.objects.get(pk=documento.pk)
            _quitar_fichero(documento, "original" if documento.guarda_original else "rango")
            documento.save()
        return resultado
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        servicios._bloquear(documento.version)
        if not se_puede_deshacer(documento):
            raise ValidationError("Esta importación ya no se puede deshacer.")
        resultado = importaciones.deshacer(documento.importacion, actor)
        if not resultado.quedan:
            _quitar_fichero(documento, "original" if documento.guarda_original else "rango")
        documento.estado = DocumentoCliente.DESHECHO
        documento.modificado_por, documento._change_reason = actor, "Deshecho"
        documento.save()
    return resultado
