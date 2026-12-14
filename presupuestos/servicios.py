"""Servicios del presupuesto: numeración, alta, cabecera y el árbol de capítulos y líneas.

Las vistas no escriben en los modelos: todo pasa por aquí.

**Árbol.** Los hijos de un capítulo (o de la raíz de la versión) son sus subcapítulos y sus
líneas, mezclados y ordenados por `orden` (una numeración común; puede tener huecos). Las
operaciones (`nuevo_capitulo`, `nueva_linea`, `mover`, `sangrar`, `sacar`, `borrar`)
bloquean la versión para que dos usuarios no se pisen y solo se hacen con la versión abierta.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, Max
from django.utils import timezone

from condiciones.models import TIPO_IVA_GENERAL
from core import unidades
from empresa.models import Empresa

from .models import (
    Capitulo,
    ContadorDiario,
    Linea,
    LineaMedicion,
    NotaLinea,
    Presupuesto,
    Version,
)

# ── Numeración ─────────────────────────────────────────────────────────────────


def numerar_presupuesto(fecha: date | None = None) -> str:
    """Siguiente número del día, `AAAAMMDD` el primero y `AAAAMMDD-n` los siguientes. Global
    para toda la empresa, atómico (bloqueo de la fila del día) y sin reutilizar números."""
    fecha = fecha or timezone.localdate()
    with transaction.atomic():
        ContadorDiario.objects.bulk_create([ContadorDiario(fecha=fecha)], ignore_conflicts=True)
        contador = ContadorDiario.objects.select_for_update().get(fecha=fecha)
        n = contador.ultimo
        contador.ultimo = n + 1
        contador.save(update_fields=["ultimo", "modificado_en"])
    base = f"{fecha:%Y%m%d}"
    return base if n == 0 else f"{base}-{n}"


# ── Alta y cabecera ────────────────────────────────────────────────────────────


@transaction.atomic
def crear_presupuesto(presupuesto: Presupuesto, actor, *, copiar_de_empresa=True) -> Presupuesto:
    """Alta en borrador con número, fecha de hoy, la validez y el % de gasto financiero por
    defecto de la empresa (copiados: cambiar la empresa después no cambia el presupuesto), su
    primera versión, abierta, y las cláusulas por defecto de la biblioteca. Sin
    `copiar_de_empresa` (un duplicado) conserva sus valores y no propone cláusulas (copia las
    suyas)."""
    if not presupuesto.tipo:
        raise ValidationError({"tipo": "Elige si es un estudio o una obra en firme."})
    if presupuesto.cliente_id and not presupuesto.cliente.es_cliente:
        raise ValidationError({"cliente": "Ese tercero no tiene el papel de cliente."})
    empresa = Empresa.actual()
    presupuesto.fecha = timezone.localdate()
    presupuesto.numero = numerar_presupuesto(presupuesto.fecha)
    presupuesto.estado = Presupuesto.BORRADOR
    if presupuesto.validez_dias is None:
        presupuesto.validez_dias = empresa.validez_dias_defecto if empresa else 30
    if presupuesto.pct_financiero is None:
        presupuesto.pct_financiero = empresa.pct_financiero_defecto if empresa else 0
    if presupuesto.tipo_iva is None:
        presupuesto.tipo_iva = empresa.tipo_iva if empresa else TIPO_IVA_GENERAL
    if (copiar_de_empresa and empresa and presupuesto._state.adding
            and presupuesto.pct_desvio == Decimal("2.00")):  # fmt: skip
        presupuesto.pct_desvio = empresa.pct_desvio_defecto
    _margenes_por_defecto(presupuesto)
    presupuesto.creado_por = presupuesto.modificado_por = actor
    if presupuesto.responsable_id is None or not copiar_de_empresa:
        presupuesto.responsable = actor  # quien lo crea (o lo duplica) lo lleva
    presupuesto.fecha_proximo_seguimiento = None
    presupuesto.save()
    version = Version.objects.create(presupuesto=presupuesto, numero=1, creado_por=actor,
                                     modificado_por=actor)  # fmt: skip
    if copiar_de_empresa:
        from clausulas.presupuesto import proponer

        proponer(version, actor)
    return presupuesto


def _margenes_por_defecto(presupuesto):
    """El beneficio objetivo, el de la sección si no se ha escrito otro (copiado: cambiar la
    sección después no cambia el presupuesto). El desvío no puede pasar del tope de Empresa."""
    if presupuesto.pct_beneficio is None and presupuesto.seccion_id:
        presupuesto.pct_beneficio = presupuesto.seccion.pct_beneficio_defecto
    empresa = Empresa.actual()
    if empresa and presupuesto.pct_desvio is not None:
        if not 0 <= presupuesto.pct_desvio <= empresa.pct_desvio_tope:
            raise ValidationError({"pct_desvio": "El desvío debe estar entre 0 y "
                                   f"{empresa.pct_desvio_tope} %."})  # fmt: skip


def guardar_cabecera(presupuesto: Presupuesto, actor, *, asignar_contacto=False) -> Presupuesto:
    """Cambios de la cabecera. Con `asignar_contacto`, un contacto sin empresa pasa a ser del
    cliente del presupuesto (queda en su historial)."""
    from terceros import servicios as terceros

    if presupuesto.cliente_id and not presupuesto.cliente.es_cliente:
        raise ValidationError({"cliente": "Ese tercero no tiene el papel de cliente."})
    contacto = presupuesto.contacto
    if contacto is not None and contacto.tercero_id not in (None, presupuesto.cliente_id):
        raise ValidationError({"contacto": "Esa persona es de otra empresa."})
    _margenes_por_defecto(presupuesto)
    with transaction.atomic():
        if asignar_contacto and contacto is not None and contacto.tercero_id is None:
            contacto.tercero = presupuesto.cliente
            terceros.guardar_contacto(contacto, actor)
        presupuesto.modificado_por = actor
        presupuesto.save()
    return presupuesto


def se_puede_eliminar(presupuesto) -> bool:
    """Solo un borrador que no se ha enviado nunca (ninguna versión enviada ni aceptada)."""
    if presupuesto.estado != Presupuesto.BORRADOR:
        return False
    return not presupuesto.versiones.exclude(
        estado=Version.ABIERTA, fecha_envio__isnull=True
    ).exists()


@transaction.atomic
def eliminar_presupuesto(presupuesto, actor):
    """Borra un borrador que no se ha enviado nunca, con sus versiones, capítulos y líneas. El
    historial guarda quién y cuándo; el número no se reutiliza. Los enviados no se borran: se
    anulan (llega con los estados del presupuestador)."""
    presupuesto = Presupuesto.objects.select_for_update().get(pk=presupuesto.pk)
    if not se_puede_eliminar(presupuesto):
        raise ValidationError(f"El presupuesto {presupuesto} ya se ha enviado: no se puede "
                              "eliminar.")  # fmt: skip
    motivo = f"Eliminado el presupuesto {presupuesto}"[:100]
    for version in presupuesto.versiones.all():
        version._history_user = actor
        version._change_reason = motivo
        version.delete()  # se lleva sus capítulos y líneas
    presupuesto._history_user = actor
    presupuesto._change_reason = "Eliminado"
    presupuesto.delete()


# ── Árbol de capítulos y líneas ────────────────────────────────────────────────


@dataclass
class Nodo:
    objeto: object  # Capitulo o Linea
    nivel: int = 0
    hijos: list = field(default_factory=list)

    @property
    def es_capitulo(self):
        return isinstance(self.objeto, Capitulo)

    @property
    def clave(self):
        return clave(self.objeto)


def clave(objeto) -> str:
    """«c<pk>» de un capítulo, «l<pk>» de una línea (en las direcciones y en la página)."""
    return f"{'c' if isinstance(objeto, Capitulo) else 'l'}{objeto.pk}"


def de_clave(version, texto: str):
    """El capítulo o la línea de la versión con esa clave, o ValidationError."""
    tipo, pk = (texto or " ")[0], (texto or "")[1:]
    modelo = {"c": Capitulo, "l": Linea}.get(tipo)
    if modelo is None or not pk.isdigit():
        raise ValidationError("No existe.")
    objeto = modelo.objects.filter(version=version, pk=int(pk)).first()
    if objeto is None:
        raise ValidationError("Ya no existe: recarga la página.")
    return objeto


def arbol(version) -> list[Nodo]:
    """El árbol entero de la versión, con dos consultas (una más si hay líneas con detalle de
    medición y otra si hay líneas con notas)."""
    capitulos = list(Capitulo.objects.filter(version=version))
    lineas = list(Linea.objects.filter(version=version).select_related("partida_banco__banco")
                  .annotate(num_mediciones=Count("mediciones", distinct=True),
                            num_notas=Count("notas", distinct=True)))  # fmt: skip
    # El detalle de medición y las notas, solo si alguna línea los tiene
    detalle, notas = {}, {}
    con_detalle = [linea.pk for linea in lineas if linea.num_mediciones]
    if con_detalle:
        for m in LineaMedicion.objects.filter(linea_id__in=con_detalle):
            detalle.setdefault(m.linea_id, []).append(m)
    con_notas = [linea.pk for linea in lineas if linea.num_notas]
    if con_notas:
        for n in NotaLinea.objects.filter(linea_id__in=con_notas):
            notas.setdefault(n.linea_id, []).append(n)
    for linea in lineas:
        linea._detalle_medicion = detalle.get(linea.pk, [])
        linea._notas = notas.get(linea.pk, [])
    hijos = {}
    for c in capitulos:
        hijos.setdefault(c.padre_id, []).append(c)
    for linea in lineas:
        hijos.setdefault(linea.capitulo_id, []).append(linea)

    def construir(padre_id, nivel):
        nodos = []
        for objeto in sorted(
            hijos.get(padre_id, []), key=lambda o: (o.orden, isinstance(o, Linea), o.pk)
        ):
            nodo = Nodo(objeto, nivel)
            if isinstance(objeto, Capitulo):
                nodo.hijos = construir(objeto.pk, nivel + 1)
            nodos.append(nodo)
        return nodos

    return construir(None, 0)


def _padre_de(objeto):
    return objeto.padre_id if isinstance(objeto, Capitulo) else objeto.capitulo_id


def _hermanos(version, padre_id):
    """Querysets de los capítulos y las líneas que cuelgan de `padre_id` (None = raíz)."""
    return (Capitulo.objects.filter(version=version, padre_id=padre_id),
            Linea.objects.filter(version=version, capitulo_id=padre_id))  # fmt: skip


def _ultimo_orden(version, padre_id) -> int:
    capitulos, lineas = _hermanos(version, padre_id)
    maximos = [qs.aggregate(m=Max("orden"))["m"] or 0 for qs in (capitulos, lineas)]
    return max(maximos)


def _hacer_hueco(version, padre_id, desde: int):
    """Corre una posición los hermanos con orden ≥ `desde` (sin tocar su historial: el orden
    es interno)."""
    for qs in _hermanos(version, padre_id):
        qs.filter(orden__gte=desde).update(orden=F("orden") + 1)


def _bloquear(version) -> Version:
    version = Version.objects.select_for_update().get(pk=version.pk)
    if not version.editable:
        raise ValidationError(f"La versión {version} está {version.get_estado_display().lower()}: "
                              "no se puede cambiar.")  # fmt: skip
    return version


def _posicion(version, padre_id, despues_de):
    """Orden para un elemento nuevo: detrás de `despues_de` (hermano) o al final."""
    if despues_de is None:
        return _ultimo_orden(version, padre_id) + 1
    posicion = despues_de.orden + 1
    _hacer_hueco(version, padre_id, posicion)
    return posicion


def _guardar(objeto, actor, motivo=""):
    objeto.modificado_por = actor
    if objeto.pk is None:
        objeto.creado_por = actor
    if motivo:
        objeto._change_reason = motivo
    objeto.full_clean(exclude=["version", "capitulo", "padre", "partida_banco"])
    objeto.save()
    return objeto


@transaction.atomic
def nuevo_capitulo(version, actor, *, titulo="", codigo="", dentro_de=None, despues_de=None):
    """Capítulo nuevo al final de `dentro_de` (None = raíz) o detrás de `despues_de`."""
    version = _bloquear(version)
    padre_id = _padre_de(despues_de) if despues_de is not None else getattr(dentro_de, "pk", None)
    capitulo = Capitulo(version=version, padre_id=padre_id, titulo=titulo or "Capítulo nuevo",
                        codigo=codigo)  # fmt: skip
    capitulo.orden = _posicion(version, padre_id, despues_de)
    return _guardar(capitulo, actor)


@transaction.atomic
def nueva_linea(version, actor, *, dentro_de=None, despues_de=None, **datos):
    """Línea nueva al final de `dentro_de` (capítulo; None = raíz) o detrás de `despues_de`."""
    version = _bloquear(version)
    padre_id = _padre_de(despues_de) if despues_de is not None else getattr(dentro_de, "pk", None)
    datos.setdefault("resumen", "Línea nueva")
    linea = Linea(version=version, capitulo_id=padre_id, **datos)
    linea.unidad = unidades.unidad(linea.unidad)
    linea.orden = _posicion(version, padre_id, despues_de)
    return _guardar(linea, actor)


def guardar_capitulo(capitulo, actor):
    with transaction.atomic():
        _bloquear(capitulo.version)
        return _guardar(capitulo, actor)


@dataclass
class LineaGuardada:
    linea: Linea
    aviso: str = ""


def guardar_linea(linea, actor, *, partida=None) -> LineaGuardada:
    """Cambios de una línea. La descripción original, una vez escrita, no cambia (es el texto
    del cliente). La unidad se guarda normalizada. Con `partida` (del banco), la partida se
    copia a la línea con su descompuesto y la línea se valora (presupuestos/valoracion.py); si
    la unidad no coincide, avisa. Una línea ya valorada se revalora al cambiarla (medición,
    clase…)."""
    with transaction.atomic():
        _bloquear(linea.version)
        if linea.pk:
            # Una vez escrita (o importada), no cambia
            original = (Linea.objects.filter(pk=linea.pk)
                        .values_list("descripcion_original", flat=True).first())  # fmt: skip
            if original:
                linea.descripcion_original = original
        aviso = ""
        if partida is not None:
            linea.partida_banco = partida
            linea.origen = Linea.BANCO
            if not linea.resumen or linea.resumen == "Línea nueva":
                linea.resumen = partida.resumen
            if not linea.unidad:
                linea.unidad = partida.unidad
            if not linea.descripcion_trabajo:
                linea.descripcion_trabajo = partida.texto
        linea.unidad = unidades.unidad(linea.unidad)
        _guardar(linea, actor)
        if partida is not None:
            # La partida se copia a la línea (independiente del banco) y se valora
            from . import valoracion

            aviso = valoracion.copiar_del_banco(linea, partida, actor)
        elif linea.valorada_en:
            from . import valoracion

            valoracion.aplicar(linea, valoracion.Contexto.de(linea.version), actor)
    return LineaGuardada(linea, aviso)


def _hermanos_ordenados(version, padre_id):
    capitulos, lineas = _hermanos(version, padre_id)
    todos = list(capitulos) + list(lineas)
    return sorted(todos, key=lambda o: (o.orden, isinstance(o, Linea), o.pk))


def _actualizar_orden(objeto, orden):
    type(objeto).objects.filter(pk=objeto.pk).update(orden=orden)
    objeto.orden = orden


@transaction.atomic
def mover(objeto, direccion: str, actor):
    """Sube o baja un capítulo o una línea entre sus hermanos (con todo lo que tenga dentro)."""
    version = _bloquear(objeto.version)
    hermanos = _hermanos_ordenados(version, _padre_de(objeto))
    i = next(i for i, h in enumerate(hermanos) if type(h) is type(objeto) and h.pk == objeto.pk)
    j = i - 1 if direccion == "arriba" else i + 1
    if not 0 <= j < len(hermanos):
        raise ValidationError("Ya está el primero." if direccion == "arriba" else
                              "Ya está el último.")  # fmt: skip
    otro = hermanos[j]
    a, b = hermanos[i].orden, otro.orden
    if a == b:  # huecos repetidos: se separan
        b = a - 1 if direccion == "arriba" else a + 1
    _actualizar_orden(otro, a)
    _actualizar_orden(objeto, b)
    return objeto


@transaction.atomic
def sangrar(objeto, actor):
    """Mete el capítulo o la línea dentro del capítulo que tiene justo encima, al final."""
    version = _bloquear(objeto.version)
    hermanos = _hermanos_ordenados(version, _padre_de(objeto))
    i = next(i for i, h in enumerate(hermanos) if type(h) is type(objeto) and h.pk == objeto.pk)
    anterior = hermanos[i - 1] if i > 0 else None
    if not isinstance(anterior, Capitulo):
        raise ValidationError("Para sangrar, encima tiene que haber un capítulo.")
    objeto.orden = _ultimo_orden(version, anterior.pk) + 1
    if isinstance(objeto, Capitulo):
        objeto.padre = anterior
    else:
        objeto.capitulo = anterior
    return _guardar(objeto, actor, f"Dentro de «{anterior}»"[:100])


@transaction.atomic
def sacar(objeto, actor):
    """Saca el capítulo o la línea de su capítulo: queda justo detrás de él."""
    version = _bloquear(objeto.version)
    padre_id = _padre_de(objeto)
    if padre_id is None:
        raise ValidationError("Ya está en el primer nivel.")
    padre = Capitulo.objects.get(pk=padre_id)
    objeto.orden = _posicion(version, padre.padre_id, padre)
    if isinstance(objeto, Capitulo):
        objeto.padre_id = padre.padre_id
    else:
        objeto.capitulo_id = padre.padre_id
    return _guardar(objeto, actor, f"Fuera de «{padre}»"[:100])


@transaction.atomic
def borrar(objeto, actor):
    """Borra una línea, o un capítulo con todo lo que tiene dentro (queda en el historial).
    Solo con la versión abierta."""
    _bloquear(objeto.version)
    objeto._history_user = actor
    objeto.delete()


def numero_de_lineas(version) -> int:
    return Linea.objects.filter(version=version).count()


@transaction.atomic
def recuperar(objeto, actor):
    """Vuelve a contar una línea eliminada por el cliente (al actualizar las mediciones)."""
    _bloquear(objeto.version)
    if not isinstance(objeto, Linea) or not objeto.eliminada_cliente:
        raise ValidationError("Solo se recuperan las líneas eliminadas por el cliente.")
    objeto.eliminada_cliente = False
    return _guardar(objeto, actor, "Recuperada: el cliente la había eliminado")


def guardar_nota(version, nota: str, actor) -> Version:
    """La nota corta de la versión («Proyecto modificado nº 2»). También en las cerradas: no
    cambia su contenido."""
    version.nota = (nota or "").strip()[:100]
    version.modificado_por = actor
    version._history_user, version._change_reason = actor, "Nota"
    version.save(update_fields=["nota", "modificado_por", "modificado_en"])
    return version
