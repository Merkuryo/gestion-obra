"""Importar contactos de un CSV (agenda de contactos u hoja de cálculo) en tres pasos.

1. **Columnas:** qué columna es cada dato (propuesta por las cabeceras; el usuario la cambia).
2. **Empresas:** la app lista las palabras sueltas que pueden ser una empresa (no son nombres,
   apellidos, cargos ni palabras genéricas) y las organizaciones del fichero, con cuántos
   contactos las llevan. El usuario marca cuáles son empresas y con qué nombre: el de un
   tercero que ya existe lo enlaza; otro, la crea nueva; el mismo nombre en varias, las une.
   Nada se une solo y cada palabra es de una sola empresa. Lo elegido se recuerda para la
   siguiente importación del mismo usuario (`PalabraEmpresa`).
3. **Contactos:** por fila, la empresa (la de sus palabras; si salen dos distintas, queda «por
   elegir»; si no sale ninguna, el tercero con el mismo dominio de correo), el nombre sin las
   palabras de empresa ni de cargo, y qué hacer: crear; unir si ya hay un contacto con el
   mismo email o teléfono; omitir si se repite dentro del fichero o no tiene nombre.

`preparar_contactos` calcula los tres pasos sin guardar nada; `importar_contactos` guarda con
lo elegido. Unir rellena los datos que le falten al contacto que ya estaba (no pisa los que
tiene) y añade las notas; la empresa solo se pone si no tenía ninguna.
"""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from core import importaciones
from core.models import Importacion
from core.permisos import edita_contactos, edita_tercero, edita_terceros
from core.textos import contar, enumerar
from importadores import contactos_csv, nombres_comunes, traducciones

from . import dominios, servicios
from .models import Contacto, PalabraEmpresa, Tercero

CREAR, UNIR, OMITIR = "crear", "unir", "omitir"
NUEVA, NINGUNA, POR_ELEGIR, ES_NOMBRE = "nueva", "ninguna", "elegir", "es_nombre"
PASOS = [("columnas", "Columnas"), ("empresas", "Empresas"), ("contactos", "Contactos")]
PAPELES_NUEVAS = [(Tercero.CLIENTE, "Clientes"), (Tercero.SUBCONTRATA, "Subcontratas"),
                  (Tercero.PROVEEDOR, "Proveedores")]  # fmt: skip
TAMANO_MUESTRA = 5


@dataclass
class EmpresaElegida:
    """Una empresa del paso «Empresas»: un tercero que ya existe o una nueva."""

    valor: str  # «t<pk>» o «n:<nombre sin tildes ni forma jurídica>»
    nombre: str
    tercero: Tercero | None = None
    candidatas: list = field(default_factory=list)  # textos de las palabras que la forman
    contactos: int = 0

    @property
    def nueva(self):
        return self.tercero is None


@dataclass
class CandidataPrevista:
    """Una fila del paso «Empresas»."""

    candidata: contactos_csv.Candidata
    elegida: bool
    nombre: str  # el elegido o, sin elegir, el propuesto
    empresa: EmpresaElegida | None = None  # si está elegida
    recordada: bool = False
    enlazaria: Tercero | None = None  # sin elegir: el tercero con el que se enlazaría

    @property
    def clave(self):
        return self.candidata.clave

    @property
    def junto_con(self):
        """Las otras palabras de su misma empresa."""
        if self.empresa is None:
            return []
        return [c for c in self.empresa.candidatas if c != self.candidata.texto]

    @property
    def principal(self):
        """Se ve sin desplegar: en varios contactos, organización, elegida o recordada."""
        c = self.candidata
        return c.contactos >= 2 or c.es_organizacion or self.elegida or self.recordada


@dataclass
class FilaPrevista:
    indice: int
    datos: dict
    accion: str
    empresa: str  # «t<pk>», «n:<clave>», NINGUNA o POR_ELEGIR
    duplicado: Contacto | None = None
    motivo: str = ""  # por qué se propone unir u omitir
    avisos: list = field(default_factory=list)
    tercero: Tercero | None = None  # el elegido, si es uno que ya existe
    nueva: EmpresaElegida | None = None  # la elegida, si es nueva
    detectadas: list = field(default_factory=list)  # [EmpresaElegida] que salen en la fila
    opciones: list = field(default_factory=list)  # para el selector de empresa
    duda: str = ""  # palabra del principio que es empresa elegida y también nombre de pila
    empresa_duda: EmpresaElegida | None = None
    es_nombre: bool = False  # el usuario ha dicho que la palabra de la duda es su nombre

    @property
    def seleccion(self):
        """Lo que sale elegido en el selector de empresa de la fila."""
        if self.es_nombre:
            return ES_NOMBRE
        return "" if self.empresa == POR_ELEGIR else self.empresa

    @property
    def acciones(self):
        opciones = [(CREAR, "Crear")]
        if self.duplicado is not None:
            opciones.append((UNIR, f"Unir con {self.duplicado}"))
        return [*opciones, (OMITIR, "Omitir")]

    @property
    def por_elegir(self):
        return self.empresa == POR_ELEGIR and self.accion != OMITIR


@dataclass
class VistaPreviaContactos:
    resultado: object  # importadores.contactos_csv.ResultadoCSV
    fichero: str
    mapeo: dict
    filas: list
    terceros: list  # los que se pueden elegir como empresa
    puede_crear_empresas: bool
    papel_nuevas: str
    avisos: list = field(default_factory=list)
    candidatas: list = field(default_factory=list)  # [CandidataPrevista]
    empresas: list = field(default_factory=list)  # [EmpresaElegida]
    muestra: list = field(default_factory=list)  # primeros contactos, para ver las columnas
    paso: str = "columnas"
    empresas_vistas: bool = False  # el usuario ya ha pasado por el paso «Empresas»

    @property
    def pasos(self):
        return PASOS

    @property
    def candidatas_principales(self):
        return [c for c in self.candidatas if c.principal]

    @property
    def candidatas_sueltas(self):
        """Palabras de un solo contacto (suelen ser apellidos poco comunes): plegadas."""
        return [c for c in self.candidatas if not c.principal]

    @property
    def empresas_nuevas_elegidas(self):
        return [e for e in self.empresas if e.nueva]

    @property
    def errores(self):
        return list(self.resultado.errores)

    @property
    def filas_por_elegir(self):
        return [f.indice + 2 for f in self.filas if f.por_elegir]

    @property
    def columnas(self):
        """[(valor, texto)] para elegir la columna de cada dato."""
        return [(str(i), traducciones.etiqueta_cabecera(c) if c else f"Columna {i + 1}")
                for i, c in enumerate(self.resultado.cabeceras)]  # fmt: skip

    @property
    def opciones_mapeo(self):
        """{dato: [(valor, texto)]}, con la combinación propuesta si junta varias columnas."""
        opciones = {}
        for dato in contactos_csv.DATOS:
            lista = [("", "—")] + self.columnas
            columnas = self.mapeo.get(dato, [])
            if len(columnas) > 1:
                nombres = " + ".join(traducciones.etiqueta_cabecera(self.resultado.cabeceras[i])
                                     for i in columnas)  # fmt: skip
                lista.insert(1, (",".join(map(str, columnas)), nombres))
            opciones[dato] = lista
        return opciones

    @property
    def campos_mapeo(self):
        """[(dato, etiqueta, opciones, valor elegido)] para pintar los selectores."""
        opciones = self.opciones_mapeo
        return [
            (dato, etiqueta, opciones[dato], ",".join(map(str, self.mapeo.get(dato, []))))
            for dato, etiqueta in contactos_csv.DATOS.items()
        ]

    @property
    def empresas_nuevas(self):
        vistas = {}
        for fila in self.filas:
            if fila.accion != OMITIR and fila.nueva is not None:
                vistas.setdefault(fila.nueva.valor, fila.nueva.nombre)
        return list(vistas.values())

    @property
    def recuento(self):
        acciones = [f.accion for f in self.filas]
        return {
            "crear": acciones.count(CREAR),
            "unir": acciones.count(UNIR),
            "omitir": acciones.count(OMITIR),
            "empresas": len(self.empresas_nuevas),
        }

    @property
    def se_puede_importar(self):
        return (not self.errores and not self.filas_por_elegir
                and any(f.accion != OMITIR for f in self.filas))  # fmt: skip

    def texto_recuento(self):
        r = self.recuento
        return (f"{contar(r['crear'], 'contacto nuevo', 'contactos nuevos')}, "
                f"{contar(r['unir'], 'unido', 'unidos')} a los que ya había, "
                f"{contar(r['omitir'], 'omitido', 'omitidos')} y "
                f"{contar(r['empresas'], 'empresa nueva', 'empresas nuevas')}")  # fmt: skip

    def texto_por_elegir(self):
        filas = self.filas_por_elegir
        if not filas:
            return ""
        return (f"Elige la empresa de {'la fila' if len(filas) == 1 else 'las filas'} "
                f"{enumerar([str(n) for n in filas[:20]])}"
                f"{'…' if len(filas) > 20 else ''}: salen dos empresas distintas o una palabra que "
                "puede ser la empresa o el nombre de la persona.")  # fmt: skip


def mapeo_de_peticion(datos) -> dict | None:
    """El mapeo elegido ({dato: [columnas]}), o None si no viene."""
    if not any(f"col_{d}" in datos for d in contactos_csv.DATOS):
        return None
    mapeo = {}
    for dato in contactos_csv.DATOS:
        valor = datos.get(f"col_{dato}", "")
        mapeo[dato] = [int(v) for v in valor.split(",") if v.strip().isdigit()]
    return mapeo


def _dominio(texto: str) -> str:
    texto = (texto or "").strip().lower()
    if "@" in texto:
        texto = texto.rsplit("@", 1)[1]
    for prefijo in ("https://", "http://", "www."):
        texto = texto.removeprefix(prefijo)
    return texto.split("/")[0]


def _dominios_terceros():
    dominios = {}
    for tercero in Tercero.objects.filter(activo=True).order_by("pk"):
        for valor in (tercero.email, tercero.web):
            dominio = _dominio(valor)
            if "." in dominio:
                dominios.setdefault(dominio, tercero)
    return dominios


def _indices_terceros(activos):
    """({nombre sin tildes ni forma jurídica: tercero}, {palabra: tercero}), por razón social
    y nombre comercial. Las palabras son las distintivas y los nombres de pila que forman parte
    del nombre de la empresa («Bernat Ejemplo SL»); las genéricas («Pintores», «Construcciones») y
    los apellidos no enlazan con ningún tercero."""
    por_nombre, por_palabra = {}, {}
    for tercero in activos:
        for nombre in (tercero.razon_social, tercero.nombre_comercial):
            clave = contactos_csv.clave_empresa(nombre)
            if clave:
                por_nombre.setdefault(clave, tercero)
            for palabra in contactos_csv.palabras_distintivas(nombre):
                por_palabra.setdefault(palabra, tercero)
            for palabra in contactos_csv.palabras(nombre)[1]:
                if palabra in nombres_comunes.NOMBRES:  # «Bernat» de «Bernat Ejemplo SL»
                    por_palabra.setdefault(palabra, tercero)
    return por_nombre, por_palabra


def _preparar_filas(extraidos):
    """La organización que es la propia persona no cuenta; las palabras de cargo pasan del
    nombre al cargo (si estaba vacío)."""
    for d in extraidos:
        d["organizacion_descartada"] = ""
        if d["empresa"] and contactos_csv.es_la_persona(d["empresa"], d["nombre"]):
            d["organizacion_descartada"], d["empresa"] = d["empresa"], ""
        d["nombre"], d["cargo_sacado"] = contactos_csv.quitar_cargos(d["nombre"])
        if d["cargo_sacado"] and not d["cargo"]:
            d["cargo"] = d["cargo_sacado"]
        d["organizacion"] = d["empresa"]
        d["quitado"] = ""


def _recordadas(actor):
    if not getattr(actor, "pk", None):
        return {}
    return {p.clave: p for p in PalabraEmpresa.objects.filter(usuario=actor)
            .select_related("tercero")}  # fmt: skip


def _paso_empresas(candidatas, empresas, recordadas, por_nombre, por_palabra):
    """[CandidataPrevista] y {valor: EmpresaElegida}. `empresas`: {clave de candidata: nombre}
    de las marcadas, o None si el usuario aún no ha pasado por el paso (se marcan las
    recordadas y las organizaciones)."""
    previstas, elegidas = [], {}
    for c in candidatas:
        recordada = recordadas.get(c.clave)
        tercero_recordado = recordada.tercero if recordada and recordada.tercero else None
        if tercero_recordado is not None and not tercero_recordado.activo:
            tercero_recordado = None
        if recordada:
            propuesto = str(tercero_recordado) if tercero_recordado else recordada.empresa
        elif c.es_organizacion:
            clave_org = tuple(c.clave.removeprefix(contactos_csv.ORGANIZACION).split())
            tercero = por_nombre.get(clave_org)
            propuesto = str(tercero) if tercero else c.texto
        else:
            tercero = por_palabra.get(c.clave.removeprefix(contactos_csv.PALABRA))
            propuesto = str(tercero) if tercero else (c.organizacion_habitual or c.texto)
        if empresas is None:
            marcada, nombre = bool(recordada) or c.es_organizacion, propuesto
        else:
            marcada = c.clave in empresas
            nombre = " ".join((empresas.get(c.clave) or "").split())[:200] or propuesto
        clave_nombre = contactos_csv.clave_empresa(nombre)
        tercero = por_nombre.get(clave_nombre)
        if tercero_recordado is not None and nombre == str(tercero_recordado):
            tercero = tercero_recordado
        prevista = CandidataPrevista(c, marcada and bool(clave_nombre), nombre,
                                     recordada=bool(recordada))  # fmt: skip
        if prevista.elegida:
            valor = f"t{tercero.pk}" if tercero else "n:" + " ".join(clave_nombre)
            empresa = elegidas.setdefault(valor, EmpresaElegida(valor, str(tercero or nombre),
                                                                tercero))  # fmt: skip
            empresa.candidatas.append(c.texto)
            prevista.empresa = empresa
        else:
            prevista.enlazaria = tercero
        previstas.append(prevista)
    return previstas, elegidas


def _opciones_empresa(prevista, validas, elegida_aparte=None):
    """[(grupo, [(valor, texto)])] para el selector de empresa de la fila: sin empresa, las
    que salen en el contacto y la elegida si es otra. Las demás se eligen escribiendo su
    nombre en «otra» (una sola lista de sugerencias para toda la página: con miles de filas y
    cientos de empresas, repetirlas en cada fila haría la página enorme)."""
    salen = [(e.valor, f"Nueva: «{e.nombre}»" if e.nueva else e.nombre) for e in validas]
    primeras = [("", "— Por elegir —")] if prevista.empresa == POR_ELEGIR else []
    primeras.append((NINGUNA, "Sin empresa"))
    grupos = [("", primeras)]
    if prevista.duda:
        empresa = prevista.empresa_duda
        grupos.append((f"¿«{prevista.duda}» es la empresa o su nombre?", [
            (empresa.valor, f"Es la empresa «{empresa.nombre}»"),
            (ES_NOMBRE, f"Es su nombre ({prevista.duda})"),
        ]))  # fmt: skip
        salen = [(v, t) for v, t in salen if v != empresa.valor]
    if salen:
        grupos.append(("Salen en el contacto", salen))
    vistos = {v for _, opciones in grupos for v, _ in opciones}
    if elegida_aparte and elegida_aparte[0] not in vistos:
        grupos.append(("Elegida", [elegida_aparte]))
    return grupos


def preparar_contactos(
    datos: bytes, fichero: str, actor, *, mapeo=None, ajustes=None, empresas=None,
    papel_nuevas=Tercero.CLIENTE, paso="columnas",
) -> VistaPreviaContactos:  # fmt: skip
    """Los tres pasos sin guardar nada.

    `empresas`: {clave de candidata: nombre de la empresa} de las marcadas en el paso
    «Empresas», o None para proponer (las recordadas del usuario y las organizaciones).
    `ajustes`: {fila: {"accion", "empresa", "nombre", "nombre_propuesto"}} (lo elegido en cada
    fila; el nombre solo cuenta si el usuario lo ha cambiado).
    """
    resultado = contactos_csv.leer_csv(datos)
    if mapeo is None:
        mapeo = contactos_csv.proponer_mapeo(resultado.cabeceras)
    etiquetas = contactos_csv.etiquetas_de_telefono(resultado.cabeceras)
    ajustes = ajustes or {}
    crea_empresas = edita_tercero(actor)
    # Sin «editar», las empresas nuevas solo pueden ser clientes potenciales
    if papel_nuevas not in dict(PAPELES_NUEVAS) or not edita_terceros(actor):
        papel_nuevas = Tercero.CLIENTE
    activos = list(Tercero.objects.filter(activo=True).order_by("razon_social"))
    por_pk = {t.pk: t for t in activos}
    por_nombre, por_palabra = _indices_terceros(activos)
    por_dominio = _dominios_terceros()
    por_email, por_telefono = servicios.indice_contactos()
    vistos_email, vistos_telefono = {}, {}
    avisos = list(resultado.avisos)
    if not any(mapeo.get(c) for c in ("nombre", "segundo", "apellidos")):
        avisos.append("Ninguna columna está marcada como nombre: elige cuál es.")

    extraidos = [contactos_csv.extraer(fila, mapeo, etiquetas) for fila in resultado.filas]
    muestra = [dict(d) for d in extraidos[:TAMANO_MUESTRA]]
    _preparar_filas(extraidos)
    candidatas = contactos_csv.candidatas(
        [(d["nombre"], d["organizacion"]) for d in extraidos],
        tambien=frozenset(p for p in por_palabra if p in nombres_comunes.NOMBRES),
    )
    previstas, elegidas = _paso_empresas(candidatas, empresas, _recordadas(actor), por_nombre,
                                         por_palabra)  # fmt: skip
    claves_elegidas = {p.clave: p.empresa.valor for p in previstas if p.elegida}
    if not crea_empresas and any(e.nueva for e in elegidas.values()):
        avisos.append("No puedes dar de alta empresas: en el paso «Empresas», escribe el nombre "
                      "de un tercero que ya exista (las demás se quedan sin empresa).")  # fmt: skip

    filas = []
    for indice, d in enumerate(extraidos):
        prevista = FilaPrevista(indice, d, CREAR, NINGUNA)
        if d["email"]:
            try:
                validate_email(d["email"])
            except ValidationError:
                prevista.avisos.append(f"email no válido («{d['email']}»): no se guarda")
                d["email"] = ""

        # Empresa: la de sus palabras elegidas; dos distintas, por elegir; ninguna, el dominio.
        # Una palabra del principio que también es nombre de pila: el usuario elige si es la
        # empresa o su nombre
        asignacion = contactos_csv.asignar(d["nombre"], d["organizacion"], claves_elegidas)
        ajuste = ajustes.get(indice, {})
        elegida = ajuste.get("empresa") or ""
        prevista.duda = asignacion.duda
        prevista.es_nombre = bool(asignacion.duda) and elegida == ES_NOMBRE
        usada = asignacion
        if prevista.es_nombre:
            usada = contactos_csv.asignar(d["nombre"], d["organizacion"], claves_elegidas,
                                          es_nombre=True)  # fmt: skip
        prevista.detectadas = [elegidas[v] for v in asignacion.empresas]
        for empresa in prevista.detectadas:
            empresa.contactos += 1
        if asignacion.duda:
            prevista.empresa_duda = elegidas[asignacion.empresa_duda]
        detectadas = [elegidas[v] for v in usada.empresas]
        validas = [e for e in detectadas if not e.nueva or crea_empresas]
        if len(validas) > 1 or (asignacion.duda and not prevista.es_nombre):
            prevista.empresa = POR_ELEGIR
        elif validas:
            prevista.empresa = validas[0].valor
        elif detectadas:
            prevista.avisos.append(f"la empresa «{detectadas[0].nombre}» no está en "
                                   "terceros y no puedes darla de alta")  # fmt: skip
        dominio = _dominio(d["email"]) if d["email"] else ""
        if (not detectadas and dominio and not dominios.es_generico(dominio)
                and dominio in por_dominio):  # fmt: skip
            prevista.empresa = f"t{por_dominio[dominio].pk}"
        if elegida == NUEVA:  # la nueva que sale en la fila
            elegida = next((e.valor for e in validas if e.nueva), "")
        nuevas = {e.valor for e in elegidas.values() if e.nueva} if crea_empresas else set()
        otra = " ".join((ajuste.get("otra") or "").split())
        if otra:  # escrita a mano: un tercero o una empresa del paso «Empresas»
            clave_otra = contactos_csv.clave_empresa(otra)
            if clave_otra in por_nombre:
                elegida = f"t{por_nombre[clave_otra].pk}"
            elif "n:" + " ".join(clave_otra) in nuevas:
                elegida = "n:" + " ".join(clave_otra)
            else:
                prevista.avisos.append(f"«{otra}» no es un tercero ni una empresa elegida en el "
                                       "paso «Empresas»")  # fmt: skip
        if (
            elegida == NINGUNA
            or elegida in nuevas
            or (elegida[:1] == "t" and elegida[1:].isdigit() and int(elegida[1:]) in por_pk)
        ):
            prevista.empresa = elegida
        if prevista.empresa.startswith("t"):
            prevista.tercero = por_pk.get(int(prevista.empresa[1:]))
        elif prevista.empresa.startswith("n:"):
            prevista.nueva = elegidas[prevista.empresa]
        # El nombre, sin las palabras de empresa si la empresa es una de las suyas (con la duda
        # sin resolver, entero)
        if prevista.empresa == POR_ELEGIR and not asignacion.duda:
            d["nombre"], d["quitado"] = usada.nombre, usada.quitado
        elif prevista.es_nombre or any(e.valor == prevista.empresa for e in detectadas):
            d["nombre"], d["quitado"] = usada.nombre, usada.quitado
        elegida_obj = prevista.nueva or prevista.tercero
        d["empresa"] = elegida_obj.nombre if prevista.nueva else str(elegida_obj or "")
        d["nombre_propuesto"] = d["nombre"]
        if ajuste.get("nombre") is not None and ajuste.get("nombre") != ajuste.get(
            "nombre_propuesto", d["nombre_propuesto"]
        ):
            d["nombre"] = " ".join(ajuste["nombre"].split())

        # Duplicados: con los que ya hay y dentro del fichero
        cifras = [c for c in (servicios.solo_cifras(d["telefono"]),
                              servicios.solo_cifras(d["movil"])) if len(c) >= 6]  # fmt: skip
        email = d["email"].lower()
        duplicado = por_email.get(email) if email else None
        if duplicado is None:
            duplicado = next((por_telefono[c] for c in cifras if c in por_telefono), None)
        repetida = vistos_email.get(email) if email else None
        if repetida is None:
            repetida = next((vistos_telefono[c] for c in cifras if c in vistos_telefono), None)
        if not d["nombre"]:
            prevista.accion, prevista.motivo = OMITIR, "sin nombre"
        elif repetida is not None:
            prevista.accion, prevista.motivo = OMITIR, f"repetido en la fila {repetida + 2}"
        elif duplicado is not None:
            prevista.duplicado = duplicado
            prevista.accion = UNIR
            prevista.motivo = "mismo email" if email and por_email.get(email) else "mismo teléfono"
        if email:
            vistos_email.setdefault(email, indice)
        for c in cifras:
            vistos_telefono.setdefault(c, indice)
        if ajuste.get("accion") in dict(prevista.acciones):
            prevista.accion = ajuste["accion"]
        if prevista.accion != OMITIR and not d["nombre"]:
            prevista.accion = OMITIR
        aparte = None
        if prevista.tercero is not None:
            aparte = (prevista.empresa, str(prevista.tercero))
        elif prevista.nueva is not None:
            aparte = (prevista.empresa, f"Nueva: «{prevista.nueva.nombre}»")
        prevista.opciones = _opciones_empresa(prevista, validas, aparte)
        filas.append(prevista)

    if paso not in dict(PASOS):
        paso = "columnas"
    return VistaPreviaContactos(
        resultado,
        fichero,
        mapeo,
        filas,
        activos,
        crea_empresas,
        papel_nuevas,
        avisos,
        previstas,
        list(elegidas.values()),
        muestra,
        paso,
        empresas is not None,
    )


@dataclass
class ResumenContactos:
    creados: int = 0
    unidos: int = 0
    omitidos: int = 0
    empresas: int = 0
    importacion: Importacion | None = None  # el registro, para poder deshacerla

    def texto(self):
        return (f"{contar(self.creados, 'nuevo', 'nuevos')}, "
                f"{contar(self.unidos, 'unido', 'unidos')} a los que ya había, "
                f"{contar(self.omitidos, 'omitido', 'omitidos')} y "
                f"{contar(self.empresas, 'empresa nueva', 'empresas nuevas')}")  # fmt: skip


CAMPOS_UNIR = ("cargo", "email", "telefono", "movil", "notas", "tercero_id")


def _unir(contacto: Contacto, d: dict, tercero, actor) -> dict:
    """Rellena lo que le falta al contacto, sin pisar lo que tiene. Devuelve lo que tenía
    (para poder deshacerlo)."""
    antes = {campo: getattr(contacto, campo) for campo in CAMPOS_UNIR}
    for campo in ("cargo", "email", "telefono", "movil"):
        if d[campo] and not getattr(contacto, campo):
            setattr(contacto, campo, d[campo][: Contacto._meta.get_field(campo).max_length])
    if d["notas"] and d["notas"] not in contacto.notas:
        contacto.notas = f"{contacto.notas}\n{d['notas']}".strip()
    if contacto.tercero_id is None and tercero is not None:
        contacto.tercero = tercero
    contacto._change_reason = "Unido con un contacto importado"
    servicios.guardar_contacto(contacto, actor)
    return antes


def _recordar(vista, nuevas, actor):
    """Guarda lo elegido en el paso «Empresas» para la siguiente importación del usuario: las
    marcadas, con su empresa; las que salen en este fichero sin marcar se olvidan."""
    marcadas = {c.clave: c for c in vista.candidatas if c.elegida}
    PalabraEmpresa.objects.filter(
        usuario=actor, clave__in=[c.clave for c in vista.candidatas if not c.elegida]
    ).delete()
    for clave, c in marcadas.items():
        palabra, creada = PalabraEmpresa.objects.get_or_create(
            usuario=actor, clave=clave[:200],
            defaults={"empresa": "", "creado_por": actor},
        )  # fmt: skip
        palabra.empresa = c.empresa.nombre[:200]
        palabra.tercero = c.empresa.tercero or nuevas.get(c.empresa.valor)
        palabra.modificado_por = actor
        palabra.save()


@transaction.atomic
def importar_contactos(
    datos: bytes,
    fichero: str,
    actor,
    *,
    mapeo=None,
    ajustes=None,
    empresas=None,
    papel_nuevas=Tercero.CLIENTE,
) -> ResumenContactos:
    if not edita_contactos(actor):
        raise ValidationError("No tienes permiso para crear contactos.")
    vista = preparar_contactos(datos, fichero, actor, mapeo=mapeo, ajustes=ajustes,
                               empresas=empresas, papel_nuevas=papel_nuevas)  # fmt: skip
    if vista.filas_por_elegir:
        raise ValidationError(vista.texto_por_elegir())
    if not vista.se_puede_importar:
        raise ValidationError(vista.errores or ["No hay contactos que importar."])
    resumen = ResumenContactos()
    nuevas, nuevos, unidos = {}, [], []
    for fila in vista.filas:
        if fila.accion == OMITIR:
            resumen.omitidos += 1
            continue
        d = fila.datos
        tercero = fila.tercero
        if fila.nueva is not None:
            if fila.nueva.valor not in nuevas:
                empresa = Tercero(razon_social=fila.nueva.nombre[:200])
                setattr(empresa, f"es_{vista.papel_nuevas}", True)
                empresa._change_reason = f"Importado de {fichero}"[:100]
                nuevas[fila.nueva.valor] = servicios.guardar_tercero(empresa, actor)
                resumen.empresas += 1
            tercero = nuevas[fila.nueva.valor]
        if fila.accion == UNIR and fila.duplicado is not None:
            contacto = Contacto.objects.get(pk=fila.duplicado.pk)
            unidos.append((contacto, _unir(contacto, d, tercero, actor)))
            resumen.unidos += 1
            continue
        nuevos.append(Contacto(
            tercero=tercero, nombre=d["nombre"][:200], cargo=d["cargo"][:100],
            email=d["email"][:254], telefono=d["telefono"][:30], movil=d["movil"][:30],
            notas=d["notas"],
        ))  # fmt: skip
    servicios.crear_contactos(nuevos, actor, f"Importado de {fichero}")
    resumen.creados = len(nuevos)
    _recordar(vista, nuevas, actor)
    resumen.importacion = importaciones.registrar(
        Importacion.CONTACTOS, fichero, actor, creados=[*nuevas.values(), *nuevos],
        unidos=unidos, resumen=resumen.texto(),
    )  # fmt: skip
    return resumen
