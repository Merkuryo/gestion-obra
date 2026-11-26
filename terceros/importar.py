"""Importar contactos de un CSV (agenda de contactos u hoja de cálculo) con vista previa.

1. `preparar_contactos`: lee el fichero (importadores/contactos_csv.py), aplica el mapeo de
   columnas (propuesto por las cabeceras o el que elija el usuario) y, por fila, propone:
   - la empresa: el tercero con ese nombre (campo de empresa u organización), una empresa
     nueva con ese nombre, el tercero con el mismo dominio de correo o ninguna;
   - qué hacer: crear; unir si ya hay un contacto con el mismo email o teléfono; omitir si
     se repite dentro del fichero o no tiene nombre.
2. `importar_contactos`: lo mismo, guardando, con lo que el usuario haya elegido por fila.

Unir rellena los datos que le falten al contacto que ya estaba (no pisa los que tiene) y añade
las notas; la empresa solo se pone si no tenía ninguna.
"""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from core.permisos import puede
from core.textos import contar
from importadores import contactos_csv

from . import servicios
from .models import Contacto, Tercero

CREAR, UNIR, OMITIR = "crear", "unir", "omitir"
NUEVA, NINGUNA = "nueva", "ninguna"
PAPELES_NUEVAS = [(Tercero.CLIENTE, "Clientes"), (Tercero.SUBCONTRATA, "Subcontratas"),
                  (Tercero.PROVEEDOR, "Proveedores")]  # fmt: skip


@dataclass
class FilaPrevista:
    indice: int
    datos: dict
    accion: str
    empresa: str  # "t<pk>", NUEVA o NINGUNA
    duplicado: Contacto | None = None
    motivo: str = ""  # por qué se propone unir u omitir
    avisos: list = field(default_factory=list)
    tercero: Tercero | None = None  # el elegido, si es uno que ya existe

    @property
    def acciones(self):
        opciones = [(CREAR, "Crear")]
        if self.duplicado is not None:
            opciones.append((UNIR, f"Unir con {self.duplicado}"))
        return [*opciones, (OMITIR, "Omitir")]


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

    @property
    def errores(self):
        return list(self.resultado.errores)

    @property
    def columnas(self):
        """[(valor, texto)] para elegir la columna de cada dato."""
        return [(str(i), c or f"Columna {i + 1}") for i, c in enumerate(self.resultado.cabeceras)]

    @property
    def opciones_mapeo(self):
        """{dato: [(valor, texto)]}, con la combinación propuesta si junta varias columnas."""
        opciones = {}
        for dato in contactos_csv.DATOS:
            lista = [("", "—")] + self.columnas
            columnas = self.mapeo.get(dato, [])
            if len(columnas) > 1:
                nombres = " + ".join(self.resultado.cabeceras[i] for i in columnas)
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
            if fila.accion != OMITIR and fila.empresa == NUEVA:
                vistas.setdefault(contactos_csv.normalizar(fila.datos["empresa"]),
                                  fila.datos["empresa"])  # fmt: skip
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
        return not self.errores and any(f.accion != OMITIR for f in self.filas)

    def texto_recuento(self):
        r = self.recuento
        return (f"{contar(r['crear'], 'contacto nuevo', 'contactos nuevos')}, "
                f"{contar(r['unir'], 'unido', 'unidos')} a los que ya había, "
                f"{contar(r['omitir'], 'omitido', 'omitidos')} y "
                f"{contar(r['empresas'], 'empresa nueva', 'empresas nuevas')}")  # fmt: skip


def mapeo_de_peticion(datos) -> dict | None:
    """El mapeo elegido en la vista previa ({dato: [columnas]}), o None si no viene."""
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


def preparar_contactos(datos: bytes, fichero: str, actor, *, mapeo=None, ajustes=None,
                       papel_nuevas=Tercero.CLIENTE) -> VistaPreviaContactos:  # fmt: skip
    """Vista previa sin guardar nada. `ajustes`: {fila: {"accion": …, "empresa": …}}."""
    resultado = contactos_csv.leer_csv(datos)
    if mapeo is None:
        mapeo = contactos_csv.proponer_mapeo(resultado.cabeceras)
    tipos = contactos_csv.moviles_por_tipo(resultado.cabeceras)
    ajustes = ajustes or {}
    crea_empresas = puede(actor, "terceros", "editar")
    if papel_nuevas not in dict(PAPELES_NUEVAS):
        papel_nuevas = Tercero.CLIENTE
    activos = list(Tercero.objects.filter(activo=True).order_by("razon_social"))
    por_nombre = {}
    for tercero in activos:
        for nombre in (tercero.razon_social, tercero.nombre_comercial):
            if nombre:
                por_nombre.setdefault(contactos_csv.normalizar(nombre), tercero)
    por_dominio = _dominios_terceros()
    por_email, por_telefono = servicios.indice_contactos()
    vistos_email, vistos_telefono = {}, {}
    avisos = list(resultado.avisos)
    if not any(mapeo.get("nombre")) and not any(mapeo.get("apellidos")):
        avisos.append("Ninguna columna está marcada como nombre: elige cuál es.")

    filas = []
    for indice, fila in enumerate(resultado.filas):
        d = contactos_csv.extraer(fila, mapeo, tipos)
        prevista = FilaPrevista(indice, d, CREAR, NINGUNA)
        if d["email"]:
            try:
                validate_email(d["email"])
            except ValidationError:
                prevista.avisos.append(f"email no válido («{d['email']}»): no se guarda")
                d["email"] = ""
        # Empresa propuesta
        empresa = por_nombre.get(contactos_csv.normalizar(d["empresa"])) if d["empresa"] else None
        if empresa is None and d["email"]:
            empresa = por_dominio.get(_dominio(d["email"]))
        if empresa is not None:
            prevista.empresa = f"t{empresa.pk}"
        elif d["empresa"] and crea_empresas:
            prevista.empresa = NUEVA
        elif d["empresa"]:
            prevista.avisos.append(f"la empresa «{d['empresa']}» no está en terceros y no puedes "
                                   "darla de alta: elige una o déjalo sin empresa")  # fmt: skip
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

        # Lo que haya elegido el usuario
        ajuste = ajustes.get(indice, {})
        if ajuste.get("accion") in dict(prevista.acciones):
            prevista.accion = ajuste["accion"]
        elegida = ajuste.get("empresa")
        if elegida in (NINGUNA, NUEVA) or (elegida or "").startswith("t"):
            prevista.empresa = elegida
        if prevista.empresa == NUEVA and (not d["empresa"] or not crea_empresas):
            prevista.empresa = NINGUNA
        if prevista.empresa.startswith("t"):
            pk = prevista.empresa[1:]
            prevista.tercero = next((t for t in activos if str(t.pk) == pk), None)
            if prevista.tercero is None:
                prevista.empresa = NINGUNA
        if prevista.accion != OMITIR and not d["nombre"]:
            prevista.accion = OMITIR
        filas.append(prevista)

    return VistaPreviaContactos(resultado, fichero, mapeo, filas, activos, crea_empresas,
                                papel_nuevas, avisos)  # fmt: skip


@dataclass
class ResumenContactos:
    creados: int = 0
    unidos: int = 0
    omitidos: int = 0
    empresas: int = 0


def _unir(contacto: Contacto, d: dict, tercero, actor):
    """Rellena lo que le falta al contacto, sin pisar lo que tiene."""
    for campo in ("cargo", "email", "telefono", "movil"):
        if d[campo] and not getattr(contacto, campo):
            setattr(contacto, campo, d[campo][: Contacto._meta.get_field(campo).max_length])
    if d["notas"] and d["notas"] not in contacto.notas:
        contacto.notas = f"{contacto.notas}\n{d['notas']}".strip()
    if contacto.tercero_id is None and tercero is not None:
        contacto.tercero = tercero
    contacto._change_reason = "Unido con un contacto importado"
    servicios.guardar_contacto(contacto, actor)


@transaction.atomic
def importar_contactos(datos: bytes, fichero: str, actor, *, mapeo=None, ajustes=None,
                       papel_nuevas=Tercero.CLIENTE) -> ResumenContactos:  # fmt: skip
    if not puede(actor, "terceros", "crear"):
        raise ValidationError("No tienes permiso para crear contactos.")
    vista = preparar_contactos(datos, fichero, actor, mapeo=mapeo, ajustes=ajustes,
                               papel_nuevas=papel_nuevas)  # fmt: skip
    if not vista.se_puede_importar:
        raise ValidationError(vista.errores or ["No hay contactos que importar."])
    resumen = ResumenContactos()
    nuevas = {}
    for fila in vista.filas:
        if fila.accion == OMITIR:
            resumen.omitidos += 1
            continue
        d = fila.datos
        tercero = fila.tercero
        if fila.empresa == NUEVA:
            clave = contactos_csv.normalizar(d["empresa"])
            if clave not in nuevas:
                empresa = Tercero(razon_social=d["empresa"][:200])
                setattr(empresa, f"es_{vista.papel_nuevas}", True)
                empresa._change_reason = f"Importado de {fichero}"[:100]
                nuevas[clave] = servicios.guardar_tercero(empresa, actor)
                resumen.empresas += 1
            tercero = nuevas[clave]
        if fila.accion == UNIR and fila.duplicado is not None:
            _unir(Contacto.objects.get(pk=fila.duplicado.pk), d, tercero, actor)
            resumen.unidos += 1
            continue
        contacto = Contacto(
            tercero=tercero, nombre=d["nombre"][:200], cargo=d["cargo"][:100],
            email=d["email"][:254], telefono=d["telefono"][:30], movil=d["movil"][:30],
            notas=d["notas"],
        )  # fmt: skip
        contacto._change_reason = f"Importado de {fichero}"[:100]
        servicios.guardar_contacto(contacto, actor)
        resumen.creados += 1
    return resumen
