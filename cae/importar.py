"""Importar el Excel de estados que se descarga a mano de una plataforma de CAE.

Nunca se entra en la web de la plataforma: el usuario descarga su Excel (o CSV) y lo sube.

1. `leer(contenido, nombre)` → (cabeceras, filas): la primera fila con dos o más textos es la
   cabecera; las fechas pasan a texto ISO para guardarlas en la sesión.
2. Columnas: cada cabecera se corresponde con un dato (`DATOS`, o «caducidad:<pk>»,
   «expedicion:<pk>» y «estado:<pk>» de un tipo nuestro cuando el Excel trae una columna por
   documento). Se proponen por el nombre (`proponer_columnas`) y se recuerdan por las cabeceras
   (`MapeoImportacionCAE`). Si el nombre del documento va en una columna, cada nombre de la
   plataforma se corresponde con uno de nuestros tipos (`proponer_tipos`).
3. `plan(...)` → la vista previa, sin guardar nada: por cada documento del Excel, qué se haría:
   - **crear**: no tenemos ese documento (o el suyo caduca más tarde que el nuestro);
   - **actualizar**: lo tenemos (misma caducidad o, sin ella, misma expedición) y cambia lo que
     dice la plataforma o le faltaba una fecha;
   - **igual**: ya está así; **más antiguo**: tenemos uno que caduca más tarde (no se toca);
   - **no se reconoce**: el titular (NIF, CIF o matrícula) o el documento no existen aquí, o
     falta la caducidad de un documento que caduca.
4. `aplicar(plan, elegidos, actor)` guarda solo lo elegido, con historial.
"""

from __future__ import annotations

import csv
import datetime
import io
from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.validadores import normalizar_documento
from importadores.excel_cliente import normalizar_cabecera

from .models import DocumentoCAE, Maquina, TipoDocumentoCAE, TrabajadorSubcontrata

MAX_FILAS = 5000
MAX_BYTES = 10 * 1024 * 1024

DATOS = {
    "nif": "NIF o NIE del trabajador",
    "nombre": "Nombre del trabajador",
    "cif": "CIF de la empresa",
    "empresa": "Nombre de la empresa",
    "maquina": "Matrícula o n.º de serie de la máquina",
    "documento": "Nombre del documento",
    "caducidad": "Caducidad",
    "expedicion": "Expedición",
    "estado": "Estado",
}
PREFIJOS = {"caducidad": "Caducidad de", "expedicion": "Expedición de", "estado": "Estado de"}

SINONIMOS = {
    "nif": ("nif", "dni", "nie", "dni nie", "nif nie", "dni nif", "documento de identidad",
            "identificacion", "nif trabajador", "dni trabajador"),
    "nombre": ("nombre", "trabajador", "nombre y apellidos", "apellidos y nombre",
               "nombre completo", "empleado"),
    "cif": ("cif", "cif empresa", "nif empresa", "cif nif"),
    "empresa": ("empresa", "razon social", "contrata", "subcontrata", "nombre empresa"),
    "maquina": ("matricula", "numero de serie", "n serie", "n de serie", "maquina", "equipo"),
    "documento": ("documento", "tipo de documento", "requisito", "documentacion",
                  "tipo documento", "nombre del documento"),
    "caducidad": ("caducidad", "fecha de caducidad", "fecha caducidad", "vencimiento",
                  "fecha de vencimiento", "fecha vencimiento", "valido hasta", "vigencia",
                  "fecha fin validez", "caduca"),
    "expedicion": ("expedicion", "fecha de expedicion", "emision", "fecha de emision",
                   "fecha emision", "fecha del documento", "fecha documento"),
    "estado": ("estado", "situacion", "validacion", "estado del documento", "resultado"),
}  # fmt: skip

# Estado de la plataforma → el nuestro. Primero lo negativo («no válido» antes que «válido»).
ESTADOS = [
    (DocumentoCAE.RECHAZADO, ("no apto", "no valid", "rechaz", "incorrect", "denegad",
                              "no conforme", "erroneo", "invalid")),
    (DocumentoCAE.CADUCADO, ("caducad", "vencid", "expirad")),
    (DocumentoCAE.PENDIENTE, ("pendiente", "revision", "tramite", "sin revisar", "enviado",
                              "por validar", "por revisar")),
    (DocumentoCAE.VALIDO, ("valid", "correct", "aceptad", "vigente", "conforme", "aprobad",
                           "apto", "ok")),
]  # fmt: skip

CREAR, ACTUALIZAR, IGUAL, ANTIGUO, NO_RECONOCIDA = (
    "crear", "actualizar", "igual", "antiguo", "no_reconocida")  # fmt: skip
ACCIONES = {CREAR: "Se crea", ACTUALIZAR: "Se actualiza", IGUAL: "Sin cambios",
            ANTIGUO: "Más antiguo que el nuestro", NO_RECONOCIDA: "No se reconoce"}  # fmt: skip
NOTA = "Importado del Excel de la plataforma de CAE"


def normalizar(texto) -> str:
    return normalizar_cabecera(texto)


# ── Leer el fichero ────────────────────────────────────────────────────────────


def _texto(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, datetime.datetime):
        return valor.date().isoformat()
    if isinstance(valor, datetime.date):
        return valor.isoformat()
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return " ".join(str(valor).split())


def _filas_excel(contenido: bytes):
    from openpyxl import load_workbook

    try:
        libro = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    except Exception as error:  # fichero que openpyxl no abre
        raise ValidationError("No se puede leer como Excel (.xlsx). Si es un .xls antiguo, "
                              "ábrelo y guárdalo como .xlsx.") from error  # fmt: skip
    hoja = libro.worksheets[0]
    for fila in hoja.iter_rows(values_only=True):
        yield [_texto(v) for v in fila]
    libro.close()


def _filas_csv(contenido: bytes):
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            texto = contenido.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue
    muestra = texto[:2000]
    separador = ";" if muestra.count(";") >= muestra.count(",") else ","
    for fila in csv.reader(io.StringIO(texto), delimiter=separador):
        yield [_texto(v) for v in fila]


def leer(contenido: bytes, nombre: str) -> tuple[list[str], list[list[str]]]:
    """(cabeceras, filas) de la primera hoja. Las filas vacías se saltan; cada fila lleva al
    final su número en el fichero."""
    if len(contenido) > MAX_BYTES:
        raise ValidationError("El fichero pasa de 10 MB.")
    nombre = (nombre or "").lower()
    if nombre.endswith(".xls"):
        raise ValidationError("Es un .xls antiguo: ábrelo y guárdalo como .xlsx.")
    filas = _filas_csv(contenido) if nombre.endswith(".csv") else _filas_excel(contenido)
    cabeceras, datos = None, []
    for numero, fila in enumerate(filas, start=1):
        if cabeceras is None:
            if sum(1 for v in fila if v and not v[0].isdigit()) >= 2:
                cabeceras = fila
            continue
        if not any(fila):
            continue
        datos.append((fila + [""] * len(cabeceras))[: len(cabeceras)] + [str(numero)])
        if len(datos) > MAX_FILAS:
            raise ValidationError(f"Más de {MAX_FILAS} filas: divídelo en varios ficheros.")
    if cabeceras is None:
        raise ValidationError("No encuentro la fila de cabecera (la primera con dos o más "
                              "títulos).")  # fmt: skip
    vistas, unicas = {}, []
    for i, c in enumerate(cabeceras):  # cabeceras vacías o repetidas: «Columna N»
        c = c or f"Columna {i + 1}"
        if c in vistas:
            c = f"{c} ({i + 1})"
        vistas[c] = True
        unicas.append(c)
    if not datos:
        raise ValidationError("El fichero no tiene filas debajo de la cabecera.")
    return unicas, datos


def clave_cabeceras(cabeceras) -> list[str]:
    return sorted(normalizar(c) for c in cabeceras)


# ── Columnas y tipos ───────────────────────────────────────────────────────────


def opciones_columna(tipos) -> list[tuple[str, str]]:
    """Las opciones de cada columna: no importar, los datos y, por tipo, su caducidad,
    expedición o estado (Excel con una columna por documento)."""
    opciones = [("", "No importar"), *DATOS.items()]
    for tipo in tipos:
        for prefijo, texto in PREFIJOS.items():
            opciones.append((f"{prefijo}:{tipo.pk}", f"{texto} «{tipo.nombre}»"))
    return opciones


def proponer_columnas(cabeceras, tipos) -> dict:
    """{cabecera: dato} por el nombre (cada dato, una sola vez)."""
    propuesta, usados = {}, set()
    por_tipo = {normalizar(t.nombre): t for t in tipos}
    for cabecera in cabeceras:
        n = normalizar(cabecera)
        dato = next((d for d, nombres in SINONIMOS.items() if n in nombres), "")
        if not dato:
            for nombre_tipo, tipo in por_tipo.items():
                if nombre_tipo and nombre_tipo in n:
                    prefijo = "caducidad"
                    if "estado" in n:
                        prefijo = "estado"
                    elif "expedicion" in n or "emision" in n:
                        prefijo = "expedicion"
                    dato = f"{prefijo}:{tipo.pk}"
                    break
        if dato and dato not in usados:
            propuesta[cabecera] = dato
            usados.add(dato)
        else:
            propuesta[cabecera] = ""
    return propuesta


def nombres_documento(cabeceras, filas, columnas) -> list[str]:
    """Los nombres de documento distintos de la columna «documento», en orden de aparición."""
    indice = _indice(cabeceras, columnas).get("documento")
    if indice is None:
        return []
    vistos = {}
    for fila in filas:
        if fila[indice]:
            vistos.setdefault(fila[indice], True)
    return list(vistos)


VACIAS = {"de", "del", "la", "el", "los", "las", "en", "o", "y", "a", "al", "por", "para"}


def _raices(texto: str) -> set[str]:
    """Las palabras con significado, por sus cinco primeras letras («médico» = «médica»)."""
    return {p[:5] for p in normalizar(texto).split() if p not in VACIAS and len(p) > 2}


def proponer_tipos(nombres, tipos) -> dict:
    """{nombre en la plataforma: pk}: el nuestro con el mismo nombre, el que lo contiene (o al
    revés) o, si no, el que comparte más palabras (dos o más, o una si el nombre es corto y no
    hay empate). Si no, vacío (lo elige el usuario). Solo es una propuesta."""
    propuesta = {}
    normalizados = [(normalizar(t.nombre), _raices(t.nombre), t) for t in tipos]
    for nombre in nombres:
        n = normalizar(nombre)
        tipo = next((t for nt, _, t in normalizados if nt == n), None) or next(
            (t for nt, _, t in normalizados if nt and (nt in n or n in nt)), None)  # fmt: skip
        if tipo is None:
            raices = _raices(nombre)
            puntos = sorted(((len(raices & r), t) for _, r, t in normalizados),
                            key=lambda x: -x[0])  # fmt: skip
            if puntos and puntos[0][0]:
                mejor, segundo = puntos[0][0], puntos[1][0] if len(puntos) > 1 else 0
                if mejor >= 2 or (mejor == 1 and len(raices) <= 2 and segundo < mejor):
                    tipo = puntos[0][1]
        propuesta[nombre] = str(tipo.pk) if tipo else ""
    return propuesta


def _indice(cabeceras, columnas) -> dict:
    """{dato: posición} de las columnas elegidas."""
    return {dato: cabeceras.index(c) for c, dato in columnas.items()
            if dato and c in cabeceras}  # fmt: skip


def comprobar_columnas(columnas) -> None:
    datos = set(columnas.values())
    if not datos & {"nif", "cif", "maquina"}:
        raise ValidationError("Elige la columna que dice de quién es cada documento: el NIF "
                              "del trabajador, el CIF de la empresa o la matrícula.")  # fmt: skip
    por_tipo = any(":" in d for d in datos)
    if "documento" not in datos and not por_tipo:
        raise ValidationError(
            "Elige la columna con el nombre del documento o, si hay una "
            "columna por documento, a qué documento corresponde cada una."
        )
    if "documento" in datos and not datos & {"caducidad", "estado", "expedicion"}:
        raise ValidationError("Elige al menos la columna de la caducidad o la del estado.")
    repetidos = [d for d in datos if d and list(columnas.values()).count(d) > 1]
    if repetidos:
        raise ValidationError("Cada dato, en una sola columna: " + ", ".join(
            DATOS.get(d, d) for d in sorted(set(repetidos))) + ".")  # fmt: skip


# ── Valores ────────────────────────────────────────────────────────────────────


def leer_fecha(texto: str) -> datetime.date | None:
    texto = (texto or "").strip()
    if not texto:
        return None
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%Y/%m/%d"):
        try:
            return datetime.datetime.strptime(texto[:10] if formato == "%Y-%m-%d" else texto,
                                              formato).date()  # fmt: skip
        except ValueError:
            continue
    raise ValueError(texto)


def leer_estado(texto: str) -> str:
    """El estado nuestro de un texto de la plataforma, o "" si no se sabe."""
    n = f" {normalizar(texto)} "
    if not n.strip():
        return ""
    for estado, trozos in ESTADOS:
        if any(t in n for t in trozos):
            return estado
    return ""


def leer_apto(texto: str) -> bool | None:
    n = normalizar(texto)
    if "no apto" in n:
        return False
    if "apto" in n:
        return True
    return None


# ── Vista previa ───────────────────────────────────────────────────────────────


@dataclass
class Entrada:
    clave: str  # «fila-tipo» para elegirla
    fila: int
    quien: str  # lo que dice el Excel del titular
    documento_texto: str
    titular: object = None
    tipo: TipoDocumentoCAE | None = None
    caducidad: datetime.date | None = None
    expedicion: datetime.date | None = None
    estado: str = ""
    texto_estado: str = ""
    apto: bool | None = None
    accion: str = NO_RECONOCIDA
    motivo: str = ""
    documento: DocumentoCAE | None = None
    cambios: list = field(default_factory=list)

    @property
    def elegible(self) -> bool:
        return self.accion in (CREAR, ACTUALIZAR)

    @property
    def texto_accion(self) -> str:
        return ACCIONES[self.accion]


@dataclass
class Plan:
    entradas: list
    tipos_sin_elegir: list = field(default_factory=list)  # nombres de documento sin tipo

    def de(self, accion):
        return [e for e in self.entradas if e.accion == accion]

    @property
    def cuentas(self) -> dict:
        return {a: len(self.de(a)) for a in ACCIONES}


class _Titulares:
    """Busca personas, trabajadores de subcontratas, subcontratas y máquinas una sola vez."""

    def __init__(self):
        from estructura.models import Personal
        from terceros.models import Tercero

        self.personas = {}
        for p in Personal.objects.exclude(nif=""):
            self.personas.setdefault(normalizar_documento(p.nif), p)
        self.trabajadores = {}
        for t in TrabajadorSubcontrata.objects.exclude(nif="").select_related("subcontrata"):
            self.trabajadores.setdefault(normalizar_documento(t.nif), []).append(t)
        self.empresas = {
            normalizar_documento(t.nif): t
            for t in Tercero.objects.filter(es_subcontrata=True).exclude(nif="")
        }
        self.maquinas = {normalizar_documento(m.identificador): m
                         for m in Maquina.objects.exclude(identificador="")}  # fmt: skip

    def buscar(self, tipo, nif, cif, maquina):
        """(titular, motivo si no se encuentra)."""
        if tipo.aplica_a == TipoDocumentoCAE.EMPRESA:
            if not cif:
                return None, "sin CIF de la empresa"
            empresa = self.empresas.get(normalizar_documento(cif))
            return empresa, "" if empresa else f"no hay ninguna subcontrata con CIF {cif}"
        if tipo.aplica_a == TipoDocumentoCAE.MAQUINA:
            if not maquina:
                return None, "sin matrícula o número de serie"
            encontrada = self.maquinas.get(normalizar_documento(maquina))
            return encontrada, "" if encontrada else f"no hay ninguna máquina {maquina}"
        if not nif:
            return None, "sin NIF del trabajador"
        clave = normalizar_documento(nif)
        if clave in self.personas:
            return self.personas[clave], ""
        candidatos = self.trabajadores.get(clave, [])
        if cif and len(candidatos) > 1:
            candidatos = [
                t
                for t in candidatos
                if normalizar_documento(t.subcontrata.nif) == normalizar_documento(cif)
            ]
        if len(candidatos) == 1:
            return candidatos[0], ""
        if candidatos:
            return None, f"el NIF {nif} está en varias subcontratas"
        return None, f"no hay ningún trabajador con NIF {nif}"


def _documentos(titular):
    from .servicios import documentos_de

    return list(documentos_de(titular))


def _decidir(entrada: Entrada, documentos, hoy):
    tipo = entrada.tipo
    suyos = [d for d in documentos if d.tipo_id == tipo.pk]
    encontrado = None
    if entrada.caducidad:
        encontrado = next((d for d in suyos if d.fecha_caducidad == entrada.caducidad), None)
    if encontrado is None and entrada.expedicion:
        encontrado = next((d for d in suyos if d.fecha_expedicion == entrada.expedicion), None)
    if encontrado is None and not entrada.caducidad and not entrada.expedicion and suyos:
        encontrado = max(suyos, key=lambda d: d.fecha_caducidad or datetime.date.max)
    if encontrado is not None:
        entrada.documento = encontrado
        if entrada.estado and entrada.estado != encontrado.estado_plataforma:
            antes = encontrado.get_estado_plataforma_display() or "sin estado"
            ahora = dict(DocumentoCAE.ESTADOS_PLATAFORMA)[entrada.estado]
            entrada.cambios.append(f"estado en la plataforma: {antes.lower()} → {ahora.lower()}")
        if entrada.caducidad and encontrado.fecha_caducidad is None and tipo.caduca:
            entrada.cambios.append(f"caducidad: {entrada.caducidad:%d/%m/%Y}")
        if entrada.caducidad and entrada.expedicion and encontrado.fecha_caducidad and (
                encontrado.fecha_caducidad != entrada.caducidad):  # fmt: skip
            entrada.cambios.append(f"caducidad: {encontrado.fecha_caducidad:%d/%m/%Y} → "
                                   f"{entrada.caducidad:%d/%m/%Y}")  # fmt: skip
        if entrada.expedicion and encontrado.fecha_expedicion is None:
            entrada.cambios.append(f"expedición: {entrada.expedicion:%d/%m/%Y}")
        entrada.accion = ACTUALIZAR if entrada.cambios else IGUAL
        return
    if tipo.solo_apto and entrada.apto is None:
        entrada.motivo = "no dice si es apto o no apto"
        return
    caducidad = entrada.caducidad
    if tipo.caduca and caducidad is None and tipo.meses_validez and entrada.expedicion:
        from .servicios import sumar_meses

        caducidad = entrada.caducidad = sumar_meses(entrada.expedicion, tipo.meses_validez)
    if tipo.caduca and caducidad is None:
        entrada.motivo = "falta la caducidad"
        return
    ultima = max((d.fecha_caducidad for d in suyos if d.fecha_caducidad), default=None)
    if caducidad and ultima and caducidad < ultima:
        entrada.accion = ANTIGUO
        entrada.motivo = f"el nuestro caduca el {ultima:%d/%m/%Y}"
        return
    entrada.accion = CREAR


def plan(cabeceras, filas, columnas: dict, tipos_plataforma: dict,
         hoy: datetime.date | None = None) -> Plan:  # fmt: skip
    """Lo que se haría con cada documento del fichero (no guarda nada)."""
    hoy = hoy or timezone.localdate()
    indice = _indice(cabeceras, columnas)
    tipos = {str(t.pk): t for t in TipoDocumentoCAE.objects.all()}
    titulares = _Titulares()
    documentos = {}
    entradas, sin_elegir = [], set()

    def valor(fila, dato):
        i = indice.get(dato)
        return fila[i].strip() if i is not None else ""

    por_tipo = {}  # pk → {prefijo: posición}
    for dato, i in indice.items():
        if ":" in dato:
            prefijo, pk = dato.split(":", 1)
            por_tipo.setdefault(pk, {})[prefijo] = i
    for fila in filas:
        numero = int(fila[-1])
        nif, cif, maquina = valor(fila, "nif"), valor(fila, "cif"), valor(fila, "maquina")
        quien = " · ".join(x for x in (valor(fila, "nombre") or nif, valor(fila, "empresa")
                                       or cif, maquina) if x)  # fmt: skip
        trozos = []  # (clave del tipo o nombre, tipo, caducidad, expedición, estado)
        if "documento" in indice and valor(fila, "documento"):
            nombre = valor(fila, "documento")
            pk = tipos_plataforma.get(nombre, "")
            trozos.append((nombre, tipos.get(pk), valor(fila, "caducidad"),
                           valor(fila, "expedicion"), valor(fila, "estado")))  # fmt: skip
            if not pk:
                sin_elegir.add(nombre)
        for pk, posiciones in por_tipo.items():
            datos = {p: fila[i].strip() for p, i in posiciones.items()}
            if any(datos.values()) and pk in tipos:
                trozos.append((tipos[pk].nombre, tipos[pk], datos.get("caducidad", ""),
                               datos.get("expedicion", ""), datos.get("estado", "")))  # fmt: skip
        for nombre, tipo, caducidad, expedicion, estado in trozos:
            entrada = Entrada(clave=f"{numero}-{tipo.pk if tipo else normalizar(nombre)}",
                              fila=numero, quien=quien, documento_texto=nombre,
                              texto_estado=estado[:80])  # fmt: skip
            entradas.append(entrada)
            if tipo is None:
                entrada.motivo = "documento sin corresponder con uno nuestro"
                continue
            entrada.tipo = tipo
            try:
                entrada.caducidad = leer_fecha(caducidad)
                entrada.expedicion = leer_fecha(expedicion)
            except ValueError as error:
                entrada.motivo = f"fecha que no se entiende: «{error.args[0]}»"
                continue
            entrada.estado = leer_estado(estado)
            entrada.apto = leer_apto(estado) if tipo.solo_apto else None
            titular, motivo = titulares.buscar(tipo, nif, cif, maquina)
            if titular is None:
                entrada.motivo = motivo
                continue
            entrada.titular = titular
            clave = (type(titular).__name__, titular.pk)
            if clave not in documentos:
                documentos[clave] = _documentos(titular)
            _decidir(entrada, documentos[clave], hoy)
    return Plan(entradas, sorted(sin_elegir))


# ── Guardar lo elegido ─────────────────────────────────────────────────────────


CAMPOS_FOTO = ("fecha_caducidad", "fecha_expedicion", "estado_plataforma", "texto_plataforma",
               "fecha_plataforma", "apto")  # fmt: skip


def _foto(documento) -> dict:
    """Los campos que toca la importación, en JSON (fechas en ISO)."""
    foto = {}
    for campo in CAMPOS_FOTO:
        valor = getattr(documento, campo)
        foto[campo] = valor.isoformat() if isinstance(valor, datetime.date) else valor
    return foto


def _de_foto(documento, foto: dict):
    for campo in CAMPOS_FOTO:
        valor = foto.get(campo)
        if campo.startswith("fecha_") and valor:
            valor = datetime.date.fromisoformat(valor)
        setattr(documento, campo, valor)


@transaction.atomic
def aplicar(plan_: Plan, elegidos, actor, hoy: datetime.date | None = None,
            fichero: str = "") -> dict:  # fmt: skip
    """Crea y actualiza los documentos elegidos (claves de `Entrada`). Devuelve las cuentas y,
    en «importacion», el registro para poder deshacerla."""
    from core.permisos import puede, solo_asignadas

    from .models import PARTE_CAE, ImportacionEstadosCAE
    from .servicios import guardar_documento

    if not puede(actor, PARTE_CAE, "editar") or solo_asignadas(actor, PARTE_CAE):
        raise PermissionDenied
    hoy = hoy or timezone.localdate()
    elegidos = set(elegidos)
    cuentas = {CREAR: 0, ACTUALIZAR: 0}
    cambios = []
    for e in plan_.entradas:
        if e.clave not in elegidos or not e.elegible:
            continue
        if e.accion == CREAR:
            documento = DocumentoCAE(tipo=e.tipo, fecha_caducidad=e.caducidad,
                                     fecha_expedicion=e.expedicion, notas=NOTA,
                                     apto=e.apto if e.tipo.solo_apto else None)  # fmt: skip
            _poner_titular(documento, e.titular)
        else:
            documento = e.documento
            antes = _foto(documento)
            if e.caducidad and (documento.fecha_caducidad is None or e.expedicion):
                documento.fecha_caducidad = e.caducidad
            if e.expedicion and documento.fecha_expedicion is None:
                documento.fecha_expedicion = e.expedicion
        if e.estado:
            documento.estado_plataforma = e.estado
        documento.texto_plataforma = e.texto_estado
        documento.fecha_plataforma = hoy
        documento._change_reason = NOTA
        guardar_documento(documento, actor)
        cuentas[e.accion] += 1
        cambios.append({"documento": documento.pk, "creado": e.accion == CREAR,
                        "antes": None if e.accion == CREAR else antes,
                        "despues": _foto(documento)})  # fmt: skip
    registro = ImportacionEstadosCAE(fichero=(fichero or "")[:255], creados=cuentas[CREAR],
                                     actualizados=cuentas[ACTUALIZAR], cambios=cambios,
                                     creado_por=actor, modificado_por=actor)  # fmt: skip
    registro._history_user = actor
    registro.save()
    cuentas["importacion"] = registro
    return cuentas


# ── Deshacer la última importación ────────────────────────────────────────────


def ultima_importacion():
    """La última importación de estados (deshecha o no): solo esa se puede deshacer."""
    from .models import ImportacionEstadosCAE

    return ImportacionEstadosCAE.objects.select_related("creado_por", "deshecha_por").first()


def tocados_despues(registro) -> list[str]:
    """Los documentos de la importación que han cambiado (o se han borrado) después: con
    alguno, no se deshace."""
    documentos = {d.pk: d for d in DocumentoCAE.objects.filter(
        pk__in=[c["documento"] for c in registro.cambios]).select_related("tipo")}  # fmt: skip
    tocados = []
    for cambio in registro.cambios:
        documento = documentos.get(cambio["documento"])
        if documento is None:
            tocados.append(f"un documento borrado después (n.º {cambio['documento']})")
        elif _foto(documento) != cambio["despues"]:
            tocados.append(f"{documento.tipo} de {documento.titular}")
    return tocados


@transaction.atomic
def deshacer(registro, actor, motivo: str, ahora=None):
    """Borra los documentos que creó la última importación y devuelve los actualizados a como
    estaban. Solo la última, sin deshacer, con motivo y si nada se ha tocado después."""
    from core.permisos import puede, solo_asignadas

    from .models import PARTE_CAE, ImportacionEstadosCAE

    if not puede(actor, PARTE_CAE, "editar") or solo_asignadas(actor, PARTE_CAE):
        raise PermissionDenied
    registro = ImportacionEstadosCAE.objects.select_for_update().get(pk=registro.pk)
    ultima = ImportacionEstadosCAE.objects.order_by("-pk").values_list("pk", flat=True).first()
    if registro.pk != ultima:
        raise ValidationError("Solo se deshace la última importación.")
    if registro.deshecha_en:
        raise ValidationError("Esa importación ya está deshecha.")
    motivo = (motivo or "").strip()
    if not motivo:
        raise ValidationError("Di por qué se deshace.")
    tocados = tocados_despues(registro)
    if tocados:
        raise ValidationError("No se deshace: después se ha cambiado " + "; ".join(tocados) + ".")
    razon = f"Deshecha la importación: {motivo}"[:100]
    for cambio in registro.cambios:
        documento = DocumentoCAE.objects.get(pk=cambio["documento"])
        documento._history_user, documento._change_reason = actor, razon
        if cambio["creado"]:
            documento.delete()
        else:
            _de_foto(documento, cambio["antes"])
            documento.modificado_por = actor
            documento.save()
    registro.deshecha_en = ahora or timezone.now()
    registro.deshecha_por = actor
    registro.motivo_deshacer = motivo[:255]
    registro.modificado_por = actor
    registro._history_user, registro._change_reason = actor, razon
    registro.save()
    return registro


def _poner_titular(documento, titular):
    from estructura.models import Personal
    from terceros.models import Tercero

    if isinstance(titular, Personal):
        documento.personal = titular
    elif isinstance(titular, TrabajadorSubcontrata):
        documento.trabajador_subcontrata = titular
    elif isinstance(titular, Tercero):
        documento.tercero = titular
    else:
        documento.maquina = titular
