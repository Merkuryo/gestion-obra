"""Excel de carga para las plataformas de CAE: una fila por trabajador (los de la plantilla y,
detrás, los de las subcontratas, con su empresa) con las columnas de la plantilla elegida
(«Cabecera = dato», una por línea).

Datos posibles (genéricos; cada plataforma pide los suyos con su cabecera):
- del trabajador: nombre (completo), nombre_pila, apellidos, primer_apellido,
  segundo_apellido, nif, categoria, tipo, fecha_alta;
- de la empresa: empresa, empresa_cif;
- de la obra (si se exporta una obra): obra_codigo, obra_nombre, asignado_desde,
  asignado_hasta;
- de un documento: «caducidad:<tipo>», «expedicion:<tipo>» o «estado:<tipo>» (vigente,
  caducado, falta, apto o no apto), con el nombre del tipo de documento tal cual.
Un dato que no existe deja la columna vacía (se avisa al guardar la plantilla).
"""

from __future__ import annotations

import datetime
import io

from django.core.exceptions import ValidationError
from openpyxl import Workbook
from openpyxl.styles import Font

from .models import DocumentoCAE, TipoDocumentoCAE, TrabajadorSubcontrata

DATOS = ("nombre", "nombre_pila", "apellidos", "primer_apellido", "segundo_apellido", "nif",
         "categoria", "tipo", "fecha_alta",
         "empresa", "empresa_cif", "obra_codigo", "obra_nombre", "asignado_desde",
         "asignado_hasta")  # fmt: skip
PREFIJOS = ("caducidad:", "expedicion:", "estado:")

COLUMNAS_GENERICAS = """Nombre = nombre_pila
Apellidos = apellidos
DNI/NIE = nif
Puesto = categoria
Empresa = empresa
CIF empresa = empresa_cif
Fecha de alta = fecha_alta"""


def leer_columnas(texto: str) -> list[tuple[str, str]]:
    """«Cabecera = dato» por línea → [(cabecera, dato)]. Error si una línea no tiene «=»."""
    columnas = []
    for numero, linea in enumerate((texto or "").splitlines(), start=1):
        if not linea.strip():
            continue
        if "=" not in linea:
            raise ValidationError(f"Línea {numero}: escribe «Cabecera = dato».")
        cabecera, dato = (x.strip() for x in linea.split("=", 1))
        if not cabecera or not dato:
            raise ValidationError(f"Línea {numero}: falta la cabecera o el dato.")
        columnas.append((cabecera, dato))
    if not columnas:
        raise ValidationError("Escribe al menos una columna.")
    return columnas


def datos_desconocidos(columnas) -> list[str]:
    tipos = {t.nombre.lower() for t in TipoDocumentoCAE.objects.all()}
    malos = []
    for _, dato in columnas:
        if dato in DATOS:
            continue
        prefijo = next((p for p in PREFIJOS if dato.startswith(p)), None)
        if prefijo and dato[len(prefijo) :].strip().lower() in tipos:
            continue
        malos.append(dato)
    return malos


def _fecha(dia):
    return dia.strftime("%d/%m/%Y") if dia else ""


def _valor_documento(dato, documentos, dia):
    prefijo = next(p for p in PREFIJOS if dato.startswith(p))
    nombre = dato[len(prefijo) :].strip().lower()
    suyos = [d for d in documentos if d.tipo.nombre.lower() == nombre]
    vigentes = [d for d in suyos if d.fecha_caducidad is None or d.fecha_caducidad >= dia]
    elegido = max(vigentes or suyos, key=lambda d: d.fecha_caducidad or datetime.date.max,
                  default=None)  # fmt: skip
    if prefijo == "caducidad:":
        return _fecha(elegido.fecha_caducidad) if elegido else ""
    if prefijo == "expedicion:":
        return _fecha(elegido.fecha_expedicion) if elegido else ""
    if elegido is None:
        return "falta"
    if elegido.tipo.solo_apto:
        return "apto" if elegido.apto else "no apto"
    return "vigente" if vigentes else "caducado"


def _datos(titular, empresa, asignacion):
    """Los datos de una persona de la plantilla o de un trabajador de una subcontrata (con su
    empresa, la subcontrata)."""
    from estructura.nombres import nombre_completo, partir_nombre

    if isinstance(titular, TrabajadorSubcontrata):
        nombre, primero, segundo, _ = partir_nombre(titular.nombre)
        empresa = titular.subcontrata
        datos = {"nombre": nombre_completo(nombre, primero, segundo), "nombre_pila": nombre,
                 "apellidos": nombre_completo("", primero, segundo), "primer_apellido": primero,
                 "segundo_apellido": segundo, "nif": titular.nif,
                 "categoria": titular.categoria, "tipo": "Trabajador de subcontrata",
                 "fecha_alta": "", "empresa": empresa.razon_social,
                 "empresa_cif": empresa.nif}  # fmt: skip
    else:
        datos = {
            "nombre": titular.nombre_completo, "nombre_pila": titular.nombre,
            "apellidos": titular.apellidos, "primer_apellido": titular.primer_apellido,
            "segundo_apellido": titular.segundo_apellido, "nif": titular.nif,
            "categoria": titular.categoria, "tipo": titular.get_tipo_display(),
            "fecha_alta": _fecha(titular.fecha_alta),
            "empresa": empresa.razon_social if empresa else "",
            "empresa_cif": empresa.cif if empresa else "",
        }  # fmt: skip
    datos.update({
        "obra_codigo": asignacion.obra.codigo if asignacion else "",
        "obra_nombre": asignacion.obra.nombre if asignacion else "",
        "asignado_desde": _fecha(asignacion.desde) if asignacion else "",
        "asignado_hasta": _fecha(asignacion.hasta) if asignacion else "",
    })  # fmt: skip
    return datos


def fila(persona, columnas, empresa, documentos, asignacion=None, dia=None):
    dia = dia or datetime.date.today()
    valores = _datos(persona, empresa, asignacion)
    salida = []
    for _, dato in columnas:
        if dato in valores:
            salida.append(valores[dato])
        elif any(dato.startswith(p) for p in PREFIJOS):
            salida.append(_valor_documento(dato, documentos, dia))
        else:
            salida.append("")
    return salida


def excel(plantilla, personas, obra=None, dia=None, trabajadores=()) -> bytes:
    """El Excel de la plantilla con una fila por persona y, detrás, una por trabajador de
    subcontrata (de la obra, si se da: con las fechas de su entrada)."""
    from empresa.models import Empresa

    columnas = leer_columnas(plantilla.columnas)
    empresa = Empresa.actual()
    personas = list(personas)
    documentos = {}
    for d in DocumentoCAE.objects.filter(personal__in=personas).select_related("tipo"):
        documentos.setdefault(d.personal_id, []).append(d)
    asignaciones = {}
    if obra is not None:
        for a in obra.asignaciones_personal.select_related("obra").order_by("desde"):
            asignaciones.setdefault(a.personal_id, a)
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Trabajadores"
    hoja.append([c for c, _ in columnas])
    for celda in hoja[1]:
        celda.font = Font(bold=True)
    for persona in personas:
        hoja.append(fila(persona, columnas, empresa, documentos.get(persona.pk, []),
                         asignaciones.get(persona.pk), dia))  # fmt: skip
    trabajadores = list(trabajadores)
    suyos, entradas = {}, {}
    for d in DocumentoCAE.objects.filter(trabajador_subcontrata__in=trabajadores).select_related(
            "tipo"):  # fmt: skip
        suyos.setdefault(d.trabajador_subcontrata_id, []).append(d)
    if obra is not None:
        for a in obra.asignaciones_subcontrata.select_related("obra").order_by("desde"):
            entradas.setdefault(a.trabajador_id, a)
    for trabajador in trabajadores:
        hoja.append(fila(trabajador, columnas, None, suyos.get(trabajador.pk, []),
                         entradas.get(trabajador.pk), dia))  # fmt: skip
    for i, (cabecera, _) in enumerate(columnas, start=1):
        hoja.column_dimensions[hoja.cell(1, i).column_letter].width = max(12, len(cabecera) + 4)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()
