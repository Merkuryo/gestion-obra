"""Aceptar un presupuesto → alta de obra, y deshacerlo.

- `propuesta(presupuesto)`: lo que el asistente enseña (obra nueva o existente, códigos
  propuestos sin gastarlos).
- `preparar_alta(...)`: Administración deja el asistente rellenado, sin confirmar.
- `aceptar_presupuesto(...)`: Gerencia confirma. En una sola transacción: versión aceptada,
  código de cliente si no tenía, obra nueva (con su código analítico, «en preparación») o la
  existente, líneas de contrato a precio cerrado desde las partidas que cuentan en el total,
  presupuesto aceptado, todo con historial.
- `deshacer_aceptacion(...)`: solo sin movimientos en la obra; borra sus líneas de contrato y la
  obra si nació con este presupuesto. Los códigos gastados no se liberan.

El código de obra es el código del cliente seguido de un número de obra del cliente con el
ancho de la empresa (p. ej. cliente 123, obra 45 → 1230045)."""

from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from simple_history.utils import bulk_create_with_history

from condiciones.models import CAMPOS as CAMPOS_CONDICIONES
from core.permisos import acepta_presupuestos, prepara_aceptacion
from empresa.models import Empresa
from terceros.models import ContadorCodigo, Tercero
from terceros.servicios import SERIE_CLIENTE

from .models import AltaPreparada, LineaContrato, Obra

CERO = Decimal("0")


def _exigir(condicion, mensaje):
    if not condicion:
        raise ValidationError(mensaje)


def _anchos() -> tuple[int, int]:
    empresa = Empresa.actual()
    return (empresa.ancho_cliente, empresa.ancho_obra) if empresa else (3, 4)


def serie_obra(codigo_cliente: str) -> str:
    return f"obra{codigo_cliente}"


def _ultimo(serie: str) -> int:
    contador = ContadorCodigo.objects.filter(serie=serie).first()
    return contador.ultimo if contador else 0


def _numero(texto: str, ancho: int, que: str) -> int:
    texto = (texto or "").strip()
    _exigir(texto.isdigit() and len(texto) <= ancho,
            f"El {que} son cifras, como mucho {ancho}.")  # fmt: skip
    numero = int(texto)
    _exigir(numero > 0, f"El {que} no puede ser 0.")
    return numero


# ── Lo que propone el asistente ───────────────────────────────────────────────


@dataclass
class Propuesta:
    codigo_cliente: str  # el que tiene o el que se le daría
    cliente_nuevo: bool  # True si aún no tenía código
    sufijo_obra: str  # número de obra del cliente que se le daría a una obra nueva
    obras_existentes: list  # obras del mismo cliente que pueden recibir las líneas
    nombre: str
    direccion: str
    poblacion: str

    @property
    def codigo_obra(self) -> str:
        return f"{self.codigo_cliente}{self.sufijo_obra}"


def propuesta(presupuesto) -> Propuesta:
    """Los códigos que se darían si se aceptara ahora. No gasta ninguno: al confirmar se
    vuelven a calcular dentro de la transacción (si otro se adelanta, toca el siguiente)."""
    ancho_cliente, ancho_obra = _anchos()
    cliente = Tercero.objects.get(pk=presupuesto.cliente_id)  # al día, no el de memoria
    codigo = cliente.codigo_cliente
    nuevo = not codigo
    if nuevo:
        codigo = f"{_ultimo(SERIE_CLIENTE) + 1:0{ancho_cliente}d}"
    sufijo = f"{_ultimo(serie_obra(codigo)) + 1:0{ancho_obra}d}"
    return Propuesta(
        codigo_cliente=codigo, cliente_nuevo=nuevo, sufijo_obra=sufijo,
        obras_existentes=list(Obra.objects.filter(cliente=cliente).exclude(
            estado__in=(Obra.LIQUIDADA, Obra.EN_GARANTIA, Obra.CERRADA))),
        nombre=presupuesto.obra_prevista_nombre,
        direccion=presupuesto.obra_prevista_direccion,
        poblacion=presupuesto.obra_prevista_poblacion,
    )  # fmt: skip


@dataclass
class DatosAlta:
    """Lo que se confirma en el asistente."""

    obra_existente: Obra | None = None
    nombre: str = ""
    direccion: str = ""
    poblacion: str = ""
    provincia: str = ""
    codigo_cliente: str = ""  # vacío = el propuesto
    sufijo_obra: str = ""  # vacío = el propuesto
    nivel_propio: int = 1  # 1: subcontrata de una constructora; 0: el cliente es la propiedad


@transaction.atomic
def preparar_alta(presupuesto, datos: DatosAlta, actor) -> AltaPreparada:
    """Administración (o Gerencia) deja el asistente rellenado para confirmarlo después."""
    if not prepara_aceptacion(actor):
        raise PermissionDenied
    from presupuestos.models import Presupuesto

    _exigir(presupuesto.estado == Presupuesto.ENVIADO, "Solo se acepta un presupuesto enviado.")
    _validar(presupuesto, datos)
    alta, _ = AltaPreparada.objects.get_or_create(
        presupuesto=presupuesto, defaults={"creado_por": actor})  # fmt: skip
    alta.obra_existente = datos.obra_existente
    alta.nombre, alta.direccion, alta.poblacion = datos.nombre, datos.direccion, datos.poblacion
    alta.provincia = datos.provincia
    alta.codigo_cliente, alta.sufijo_obra = datos.codigo_cliente, datos.sufijo_obra
    alta.nivel_propio = datos.nivel_propio
    alta.modificado_por = actor
    alta._change_reason = "Alta de obra preparada"
    alta.save()
    return alta


def datos_preparados(presupuesto) -> DatosAlta | None:
    alta = AltaPreparada.objects.filter(presupuesto=presupuesto).first()
    if alta is None:
        return None
    return DatosAlta(obra_existente=alta.obra_existente, nombre=alta.nombre,
                     direccion=alta.direccion, poblacion=alta.poblacion,
                     provincia=alta.provincia,
                     codigo_cliente=alta.codigo_cliente, sufijo_obra=alta.sufijo_obra,
                     nivel_propio=alta.nivel_propio)  # fmt: skip


def _validar(presupuesto, datos: DatosAlta):
    if datos.obra_existente is not None:
        _exigir(datos.obra_existente.cliente_id == presupuesto.cliente_id,
                "La obra existente tiene que ser del mismo cliente.")  # fmt: skip
        return
    _exigir(datos.nombre.strip(), "Escribe el nombre de la obra.")
    ancho_cliente, ancho_obra = _anchos()
    cliente = Tercero.objects.get(pk=presupuesto.cliente_id)
    if datos.codigo_cliente.strip() and cliente.codigo_cliente:
        mensaje = f"El cliente ya tiene el código {cliente.codigo_cliente}: no se cambia."
        _exigir(datos.codigo_cliente.strip() == cliente.codigo_cliente, mensaje)
    if datos.codigo_cliente.strip() and not cliente.codigo_cliente:
        numero = _numero(datos.codigo_cliente, ancho_cliente, "código de cliente")
        codigo = f"{numero:0{ancho_cliente}d}"
        _exigir(not Tercero.objects.filter(codigo_cliente=codigo).exists(),
                f"El código de cliente {codigo} ya es de otro cliente.")  # fmt: skip
    if datos.sufijo_obra.strip():
        _numero(datos.sufijo_obra, ancho_obra, "número de obra")


# ── Códigos (dentro de la transacción) ─────────────────────────────────────────


def _usar(serie: str, numero: int | None, ancho: int, que: str) -> int:
    """Gasta el siguiente número de la serie o el elegido (si es mayor que el último, el
    contador salta hasta él; si es menor, tiene que estar libre: lo comprueba quien llama)."""
    contador, _ = ContadorCodigo.objects.select_for_update().get_or_create(serie=serie)
    if numero is None:
        numero = contador.ultimo + 1
    _exigir(numero < 10**ancho, f"Se han agotado los {que} de {ancho} cifras: amplía el ancho.")
    if numero > contador.ultimo:
        contador.ultimo = numero
        contador.save(update_fields=["ultimo"])
    return numero


def _codigo_cliente(cliente: Tercero, elegido: str, actor) -> Tercero:
    cliente = Tercero.objects.select_for_update().get(pk=cliente.pk)
    if cliente.codigo_cliente:
        return cliente
    ancho, _ = _anchos()
    numero = _numero(elegido, ancho, "código de cliente") if elegido.strip() else None
    codigo = f"{_usar(SERIE_CLIENTE, numero, ancho, 'códigos de cliente'):0{ancho}d}"
    _exigir(not Tercero.objects.filter(codigo_cliente=codigo).exists(),
            f"El código de cliente {codigo} ya es de otro cliente.")  # fmt: skip
    cliente.codigo_cliente = codigo
    cliente.es_cliente = True
    cliente.modificado_por = actor
    cliente._change_reason = "Código de cliente al aceptar su primer presupuesto"
    cliente.save()
    return cliente


def _codigo_obra(codigo_cliente: str, elegido: str) -> str:
    _, ancho = _anchos()
    numero = _numero(elegido, ancho, "número de obra") if elegido.strip() else None
    numero = _usar(serie_obra(codigo_cliente), numero, ancho, "números de obra del cliente")
    codigo = f"{codigo_cliente}{numero:0{ancho}d}"
    _exigir(not Obra.objects.filter(codigo=codigo).exists(), f"La obra {codigo} ya existe.")
    return codigo


# ── Lo que se va a contratar y lo contratado ───────────────────────────────────


def _lineas_que_cuentan(version):
    from presupuestos import valoracion
    from presupuestos.models import Linea

    return (Linea.objects.filter(version=version, clase__in=valoracion.CLASES_EN_TOTAL,
                                 eliminada_cliente=False)
            .select_related("capitulo").order_by("capitulo__orden", "orden", "pk"))  # fmt: skip


def resumen_contrato(presupuesto) -> dict:
    """Cuántas líneas de contrato saldrían y por cuánto (las que cuentan en el total)."""
    version = presupuesto.versiones.order_by("-numero").first()
    lineas = list(_lineas_que_cuentan(version)) if version else []
    return {"version": version, "lineas": len(lineas),
            "importe": sum((linea.importe or CERO for linea in lineas), CERO)}  # fmt: skip


def lineas_por_presupuesto(obra) -> list[dict]:
    """Las líneas de contrato de la obra agrupadas por el presupuesto del que salen."""
    grupos = {}
    for linea in obra.lineas.select_related("presupuesto").order_by("presupuesto__numero",
                                                                    "orden"):  # fmt: skip
        grupo = grupos.setdefault(linea.presupuesto_id, {
            "presupuesto": linea.presupuesto, "lineas": [], "importe": CERO})  # fmt: skip
        grupo["lineas"].append(linea)
        grupo["importe"] += linea.importe
    return list(grupos.values())


# ── Aceptar y deshacer ─────────────────────────────────────────────────────────


def _guardar_con_relaciones(obra, actor, motivo, **relaciones):
    """Guarda la obra y le añade contactos, secciones y personas asignadas dejando un solo
    asiento en el historial (el alta, con todo, o el cambio), no uno por cada relación."""
    nueva = obra._state.adding
    obra.skip_history_when_saving = True
    try:
        obra.save()
        for campo, pk in relaciones.items():
            if pk:
                getattr(obra, campo).add(pk)
    finally:
        del obra.skip_history_when_saving
    obra._history_user, obra._change_reason = actor, motivo
    obra.save()
    del obra._change_reason
    if nueva:  # el único asiento es el alta, con las relaciones ya puestas
        ultimo = obra.history.order_by("-history_id").values_list("history_id", flat=True)[:1]
        type(obra).history.filter(history_id__in=list(ultimo)).update(history_type="+")


def _lineas_contrato(obra, presupuesto, version, actor) -> list[LineaContrato]:
    from presupuestos import valoracion

    lineas = _lineas_que_cuentan(version)
    nuevas = []
    for orden, linea in enumerate(lineas, 1):
        medicion = valoracion.medicion(linea) or CERO
        nuevas.append(LineaContrato(
            obra=obra, presupuesto=presupuesto, seccion=presupuesto.seccion,
            partida_origen=linea, orden=orden * 10,
            capitulo=linea.capitulo.titulo if linea.capitulo_id else "",
            codigo=linea.codigo, unidad=linea.unidad,
            descripcion=linea.descripcion_trabajo or linea.resumen,
            medicion_contratada=medicion, precio=linea.precio_ud or CERO,
            importe=linea.importe or CERO, creado_por=actor, modificado_por=actor,
        ))  # fmt: skip
    return bulk_create_with_history(nuevas, LineaContrato, default_user=actor,
                                    default_change_reason=f"Contrato de {presupuesto}")  # fmt: skip


@transaction.atomic
def aceptar_presupuesto(presupuesto, datos: DatosAlta, actor) -> Obra:
    """Enviado → aceptado con el alta de la obra (solo quien aprueba la aceptación)."""
    from presupuestos.estados import _bloquear, _guardar, _ultima
    from presupuestos.models import Presupuesto, Version

    if not acepta_presupuestos(actor):
        raise PermissionDenied
    presupuesto = _bloquear(presupuesto)
    _exigir(presupuesto.estado == Presupuesto.ENVIADO, "Solo se acepta un presupuesto enviado.")
    _validar(presupuesto, datos)
    version = _ultima(presupuesto)
    _exigir(version.estado == Version.ENVIADA, "La última versión no está enviada.")

    version.estado = Version.ACEPTADA
    _guardar(version, actor, "Aceptada")
    if datos.obra_existente is not None:
        obra = Obra.objects.select_for_update().get(pk=datos.obra_existente.pk)
        motivo_obra = f"Presupuesto {presupuesto} aceptado: sus partidas se añaden a la obra"
    else:
        cliente = _codigo_cliente(presupuesto.cliente, datos.codigo_cliente, actor)
        obra = Obra(cliente=cliente, codigo=_codigo_obra(cliente.codigo_cliente,
                                                         datos.sufijo_obra),
                    nombre=datos.nombre.strip(), direccion=datos.direccion.strip(),
                    poblacion=datos.poblacion.strip(), provincia=datos.provincia,
                    km_base=presupuesto.km_obra,
                    fecha_inicio_prevista=presupuesto.fecha_inicio_prevista,
                    nivel_propio=datos.nivel_propio,
                    presupuesto_alta=presupuesto, creado_por=actor)  # fmt: skip
        for campo in CAMPOS_CONDICIONES:  # las condiciones de la obra prevista pasan a la obra
            setattr(obra, campo, getattr(presupuesto, campo))
        obra.tipo_iva = presupuesto.tipo_iva or Empresa.actual().tipo_iva
        motivo_obra = f"Alta al aceptar el presupuesto {presupuesto}"
    obra.modificado_por = actor
    _guardar_con_relaciones(obra, actor, motivo_obra, contactos=presupuesto.contacto_id,
                            secciones=presupuesto.seccion_id,
                            asignados=presupuesto.responsable_id)  # fmt: skip
    _lineas_contrato(obra, presupuesto, version, actor)

    presupuesto.obra = obra
    presupuesto.estado = Presupuesto.ACEPTADO
    presupuesto.fecha_proximo_seguimiento = None
    _guardar(presupuesto, actor, f"Aceptado ({version}): obra {obra.codigo}")
    AltaPreparada.objects.filter(presupuesto=presupuesto).delete()
    return obra


def se_puede_deshacer(presupuesto) -> str | None:
    """None si se puede deshacer la aceptación; si no, por qué."""
    obra = presupuesto.obra
    if obra is not None and obra.tiene_movimientos():
        return f"La obra {obra.codigo} ya tiene movimientos: la aceptación no se puede deshacer."
    return None


@transaction.atomic
def deshacer_aceptacion(presupuesto, actor, motivo: str):
    """Aceptado → enviado (quien aprueba la aceptación), con motivo y sin movimientos en la
    obra. Borra las líneas de contrato del presupuesto y la obra si nació con él y no tiene
    otros presupuestos. Los códigos de cliente y de obra no se liberan."""
    from presupuestos.estados import _bloquear, _guardar, _ultima
    from presupuestos.models import Presupuesto, Version

    if not acepta_presupuestos(actor):
        raise PermissionDenied
    motivo = (motivo or "").strip()
    _exigir(motivo, "Di por qué se deshace la aceptación.")
    presupuesto = _bloquear(presupuesto)
    _exigir(presupuesto.estado == Presupuesto.ACEPTADO, "El presupuesto no está aceptado.")
    no = se_puede_deshacer(presupuesto)
    _exigir(no is None, no or "")
    obra = presupuesto.obra
    if obra is not None:
        for linea in LineaContrato.objects.filter(obra=obra, presupuesto=presupuesto):
            linea._history_user = actor
            linea._change_reason = f"Aceptación deshecha: {motivo}"
            linea.delete()
    version = _ultima(presupuesto)
    version.estado = Version.ENVIADA
    _guardar(version, actor, "Aceptación deshecha")
    presupuesto.obra = None
    presupuesto.estado = Presupuesto.ENVIADO
    _guardar(presupuesto, actor, f"Aceptación deshecha: {motivo}")
    if obra is not None:
        otros = Presupuesto.objects.filter(obra=obra).exists()
        if obra.presupuesto_alta_id == presupuesto.pk and not otros:
            obra._history_user = actor
            obra._change_reason = f"Baja: aceptación de {presupuesto} deshecha ({motivo})"
            obra.delete()
    return presupuesto
