"""Importar el Excel del cliente a la versión abierta de un presupuesto. Comparte con el PDF
(presupuestos/documentos.py) el documento del cliente, la revisión, la importación y el
deshacer; cambian los primeros pasos:

1. `subir`: guarda el fichero y propone la hoja (la que tiene más filas con código y
   medición), la fila de cabecera y las columnas por el nombre de la cabecera
   (`importadores.excel_cliente`). Si el cliente del presupuesto tiene su mapeo guardado y
   las cabeceras coinciden, se aplica solo y se pasa a la revisión; si no coinciden, se avisa
   y se eligen las columnas.
2. `confirmar_columnas`: lee las partidas con la hoja, la fila de cabecera y las columnas
   elegidas y guarda el mapeo en el cliente del presupuesto (`MapeoImportacion`; todo
   presupuesto tiene cliente).

El Excel se lee en la misma petición (hasta `MAX_MB`): no hace falta segundo plano.
"""

from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction

from core.textos import enumerar
from importadores import excel_cliente as ec

from . import documentos, servicios
from .models import DocumentoCliente, MapeoImportacion

MAX_MB = 20
FILAS_VISTA_PREVIA = 40
EXTENSIONES = (".xlsx", ".xlsm")


def _excel(error) -> ValidationError:
    return ValidationError(str(error))


def mapeo_del_cliente(presupuesto) -> MapeoImportacion | None:
    return MapeoImportacion.objects.filter(tercero_id=presupuesto.cliente_id,
                                           formato=MapeoImportacion.EXCEL).first()  # fmt: skip


def hoja(documento, nombre: str, max_filas: int = ec.MAX_FILAS) -> ec.Hoja:
    try:
        return ec.leer_hoja(documento.original.path, nombre, max_filas=max_filas)
    except ec.ExcelIlegible as error:
        raise _excel(error) from error


def propuesta(documento, nombre: str, fila: int | None = None) -> dict:
    """Hoja, fila de cabecera (desde 1) y columnas propuestas por los nombres de la cabecera.
    Con `fila`, las columnas de esa fila."""
    datos = hoja(documento, nombre, max(ec.FILAS_CABECERA, fila or 0) + 1)
    indice = fila - 1 if fila else ec.detectar_cabecera(datos.filas)
    if indice is None or indice >= len(datos.filas):
        return {"hoja": nombre, "fila": fila or 1, "columnas": {}}
    return {"hoja": nombre, "fila": indice + 1,
            "columnas": ec.proponer_columnas(datos.filas[indice])}  # fmt: skip


def _con_mapeo(documento, guardado: MapeoImportacion, hojas: list[dict]) -> dict:
    """El mapeo del cliente aplicado a este Excel. Si las cabeceras no coinciden, «aviso» y
    columnas propuestas por los nombres de la cabecera de este Excel; el mapeo guardado solo
    rellena los datos que la propuesta deja vacíos."""
    nombres = [h["nombre"] for h in hojas]
    orden = sorted(nombres, key=lambda n: (n != guardado.hoja, -_partidas(hojas, n)))
    mejor = None
    filas = max(ec.FILAS_CABECERA, guardado.fila_cabecera) + 1
    for nombre in orden:
        datos = hoja(documento, nombre, filas)
        fila, columnas, faltan = ec.casar_mapeo(datos, guardado.columnas,
                                                guardado.fila_cabecera - 1)  # fmt: skip
        if not faltan:
            return {"hoja": nombre, "fila": fila + 1, "columnas": columnas, "origen": "cliente"}
        if mejor is None:
            mejor = (nombre, datos, fila, columnas, faltan)
    nombre, datos, fila_guardada, casadas, faltan = mejor
    fila = ec.detectar_cabecera(datos.filas)
    fila = fila_guardada if fila is None else fila
    columnas = ec.proponer_columnas(datos.filas[fila]) if fila < len(datos.filas) else {}
    if fila == fila_guardada:
        usadas = set(columnas.values())
        for campo, j in casadas.items():
            if campo not in columnas and j not in usadas:
                columnas[campo] = j
                usadas.add(j)
    cabeceras = [f"«{ec.cabecera_para_ver(guardado.columnas[c])}»" for c in faltan]
    aviso = (f"Las cabeceras de este Excel no coinciden con el mapeo de {guardado.tercero}: no "
             f"se encuentra{'n' if len(faltan) > 1 else ''} {enumerar(cabeceras)}. Se proponen "
             "las columnas por los nombres de este Excel: revísalas.")  # fmt: skip
    return {"hoja": nombre, "fila": fila + 1, "columnas": columnas, "aviso": aviso}


def _partidas(hojas, nombre):
    return next((h["partidas"] for h in hojas if h["nombre"] == nombre), 0)


def subir(version, fichero, actor, *, modo=DocumentoCliente.ANADIR) -> DocumentoCliente:
    """Guarda el Excel y propone hoja y columnas. Con el mapeo del cliente que coincide, lo
    lee y lo deja en la revisión."""
    contenido = fichero.read()
    fichero.seek(0)
    try:
        hojas = ec.resumen_hojas(contenido)
    except ec.ExcelIlegible as error:
        raise _excel(error) from error
    if not hojas:
        raise ValidationError("El Excel no tiene ninguna hoja con datos.")
    extension = Path(fichero.name).suffix.lower()
    extension = extension if extension in EXTENSIONES else ".xlsx"
    with transaction.atomic():
        version = servicios._bloquear(version)
        documentos._limpiar_antiguos()
        documento = DocumentoCliente(
            version=version, formato=DocumentoCliente.EXCEL, nombre=Path(fichero.name).name[:255],
            tamano=fichero.size, estado=DocumentoCliente.ELEGIR, paso=DocumentoCliente.COLUMNAS,
            progreso=100, hojas=hojas, modo=modo, creado_por=actor, modificado_por=actor,
        )  # fmt: skip
        documento.original.save(f"cliente-{version.presupuesto.numero}{extension}", fichero,
                                save=False)  # fmt: skip
        guardado = mapeo_del_cliente(version.presupuesto)
        if guardado is not None:
            documento.mapeo = _con_mapeo(documento, guardado, hojas)
        else:
            mejor = max(hojas, key=lambda h: h["partidas"])["nombre"]
            documento.mapeo = propuesta(documento, mejor)
        if documento.mapeo.get("origen") == "cliente":
            try:
                documento.lectura = leer(documento, documento.mapeo)
                documento.estado = DocumentoCliente.REVISAR
            except ValidationError as error:
                documento.mapeo["aviso"] = " ".join(error.messages)
                documento.mapeo.pop("origen")
        documento._change_reason = "Subido"
        documento.save()
    return documento


# ── Paso de las columnas ───────────────────────────────────────────────────────


def comprobar(documento, mapeo: dict) -> list[str]:
    """Los motivos por los que esas columnas no sirven (vacío si sirven)."""
    errores = []
    nombres = [h["nombre"] for h in documento.hojas]
    if mapeo.get("hoja") not in nombres:
        errores.append("Elige una hoja del Excel.")
    if not isinstance(mapeo.get("fila"), int) or mapeo["fila"] < 1:
        errores.append("Escribe el número de la fila de cabecera.")
    columnas = mapeo.get("columnas") or {}
    if "codigo" not in columnas and "resumen" not in columnas:
        errores.append("Elige la columna del código o la del resumen.")
    if "medicion" not in columnas and "parcial" not in columnas:
        errores.append("Elige la columna de la medición (o la del parcial de las líneas de "
                       "medición).")  # fmt: skip
    vistas = {}
    for campo, j in columnas.items():
        if j in vistas:
            errores.append(f"La columna {ec.letra(j)} está elegida para "
                           f"{ec.ETIQUETAS[vistas[j]].lower()} y para "
                           f"{ec.ETIQUETAS[campo].lower()}.")  # fmt: skip
        vistas[j] = campo
    return errores


def leer(documento, mapeo: dict) -> dict:
    """La lectura completa con esas columnas. ValidationError si no sale ninguna partida."""
    datos = hoja(documento, mapeo["hoja"])
    if mapeo["fila"] > len(datos.filas):
        raise ValidationError(f"La hoja «{mapeo['hoja']}» no tiene la fila {mapeo['fila']}.")
    lectura = ec.interpretar(datos, mapeo["fila"] - 1, mapeo["columnas"]).como_dict()
    if not any(e["tipo"] == "partida" for e in lectura["elementos"]):
        raise ValidationError("Con estas columnas no sale ninguna partida: revisa la fila de "
                              "cabecera y las columnas del código, la unidad y la "
                              "medición.")  # fmt: skip
    return lectura


def vista_previa(documento, mapeo: dict, *, ve_importes=True) -> dict:
    """Las filas de alrededor de la cabecera tal cual, las primeras ya interpretadas y las
    columnas de la hoja para los desplegables. Sin `ve_importes`, las celdas de las columnas
    del precio y del importe no se enseñan (salvo la cabecera)."""
    filas = max(ec.FILAS_COLUMNAS, (mapeo.get("fila") or 0) + FILAS_VISTA_PREVIA)
    datos = hoja(documento, mapeo["hoja"], filas)
    fila = mapeo["fila"] - 1 if mapeo.get("fila") else None
    if fila is not None and fila >= len(datos.filas):
        fila = None
    lectura = None
    if fila is not None:
        lectura = ec.interpretar(datos, fila, mapeo.get("columnas") or {},
                                 limite=FILAS_VISTA_PREVIA)  # fmt: skip
    muestra = ec.muestra(datos, fila)
    if not ve_importes:
        ocultas = {j for c, j in (mapeo.get("columnas") or {}).items() if c in ec.IMPORTES}
        for f in muestra:
            if not f["cabecera"]:
                f["celdas"] = ["(oculto)" if j in ocultas and c else c
                               for j, c in enumerate(f["celdas"])]  # fmt: skip
    ancho = max((len(f["celdas"]) for f in muestra), default=0)
    return {
        "muestra": muestra,
        "letras": [ec.letra(j) for j in range(ancho)],
        "elementos": [vars(e) for e in lectura.elementos] if lectura else [],
        "avisos": lectura.avisos if lectura else [],
        "opciones": ec.columnas_de(datos, fila),
    }  # fmt: skip


def confirmar_columnas(documento, mapeo: dict, actor) -> MapeoImportacion:
    """Lee las partidas con esas columnas, pasa a la revisión y guarda el mapeo en el cliente
    del presupuesto. Devuelve el mapeo guardado."""
    errores = comprobar(documento, mapeo)
    if errores:
        raise ValidationError(errores)
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        if documento.estado != DocumentoCliente.ELEGIR or not documento.es_excel:
            raise ValidationError("Este documento ya no está eligiendo las columnas.")
        lectura = leer(documento, mapeo)
        documento.mapeo = {k: mapeo[k] for k in ("hoja", "fila", "columnas")}
        documento.lectura = lectura
        documento.estado = DocumentoCliente.REVISAR
        documento.modificado_por, documento._change_reason = actor, "Columnas elegidas"
        documento.save()
        return guardar_mapeo(documento.version.presupuesto.cliente, documento, actor)


def guardar_mapeo(tercero, documento, actor) -> MapeoImportacion:
    mapeo = documento.mapeo
    datos = hoja(documento, mapeo["hoja"], mapeo["fila"])
    columnas = ec.cabeceras(datos, mapeo["fila"] - 1, mapeo["columnas"])
    guardado = MapeoImportacion.objects.filter(tercero=tercero,
                                               formato=MapeoImportacion.EXCEL).first()  # fmt: skip
    if guardado is None:
        guardado = MapeoImportacion(tercero=tercero, creado_por=actor)
    elif (guardado.hoja, guardado.fila_cabecera, guardado.columnas) == (
            mapeo["hoja"], mapeo["fila"], columnas):  # fmt: skip
        return guardado
    guardado.hoja, guardado.fila_cabecera, guardado.columnas = (mapeo["hoja"], mapeo["fila"],
                                                                columnas)  # fmt: skip
    guardado.modificado_por = actor
    guardado._change_reason = f"Del Excel {documento.nombre}"[:100]
    guardado.save()
    return guardado


def borrar_mapeo(mapeo: MapeoImportacion, actor):
    mapeo._history_user = actor
    mapeo._change_reason = "Borrado"
    mapeo.delete()
