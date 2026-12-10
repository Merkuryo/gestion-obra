"""Estados del presupuesto y sus transiciones. Cada una es un servicio con sus comprobaciones,
su motivo en el historial y su test:

    borrador → enviado                 enviar (al menos una incluida, todo valorado; congela)
    enviado / caducado → borrador      nueva_version (R2, R3…; la enviada queda intacta)
    enviado → aceptado                 aceptar (Gerencia; la obra llega con el alta de obra)
    aceptado → enviado                 deshacer_aceptacion (Gerencia)
    enviado / caducado → rechazado     rechazar (con motivo; «no adjudicada»)
    enviado → caducado                 caducar_vencidos (al pasar la validez)
    estudio → obra en firme (tipo)     pasar_a_firme (propone los demás del grupo)
    — → borrador                       duplicar_presupuesto (número nuevo, mismo grupo)

`copiar_version` copia el contenido entero de una versión (capítulos, líneas, mediciones,
notas y descompuesto) a otra; lo usan la versión nueva y el duplicado."""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from simple_history.utils import bulk_create_with_history

from core.permisos import acepta_presupuestos, edita_presupuestos

from . import servicios
from .documentos import LineaMedicion
from .models import Capitulo, Licitacion, Linea, NotaLinea, Presupuesto, RecursoLinea, Version

FUERA = ("id", "creado_en", "modificado_en")


def _copia(objeto, actor, **cambios):
    datos = {f.attname: getattr(objeto, f.attname) for f in type(objeto)._meta.concrete_fields
             if f.attname not in FUERA}  # fmt: skip
    datos.update(creado_por_id=actor.pk, modificado_por_id=actor.pk, **cambios)
    return type(objeto)(**datos)


def copiar_version(origen: Version, destino: Version, actor, motivo: str, *,
                   enlazar: bool = True) -> dict:  # fmt: skip
    """Copia el contenido de `origen` a `destino` (vacía). Con `enlazar`, cada línea copiada
    apunta a la suya (`linea_anterior`) para comparar versiones; en un duplicado, no.
    Devuelve {pk de la línea de origen: línea copiada}."""
    por_padre = {}
    for c in Capitulo.objects.filter(version=origen):
        por_padre.setdefault(c.padre_id, []).append(c)
    copia_capitulo = {}
    tanda = por_padre.get(None, [])
    while tanda:
        copias = [_copia(c, actor, version_id=destino.pk,
                         padre_id=copia_capitulo[c.padre_id].pk if c.padre_id else None)
                  for c in tanda]  # fmt: skip
        bulk_create_with_history(copias, Capitulo, batch_size=500, default_user=actor,
                                 default_change_reason=motivo)  # fmt: skip
        copia_capitulo.update({c.pk: copia for c, copia in zip(tanda, copias, strict=True)})
        tanda = [h for c in tanda for h in por_padre.get(c.pk, [])]

    viejas = list(Linea.objects.filter(version=origen))
    copias = [_copia(v, actor, version_id=destino.pk,
                     linea_anterior_id=v.pk if enlazar else None,
                     capitulo_id=copia_capitulo[v.capitulo_id].pk if v.capitulo_id else None)
              for v in viejas]  # fmt: skip
    bulk_create_with_history(copias, Linea, batch_size=500, default_user=actor,
                             default_change_reason=motivo)  # fmt: skip
    copia_de = {v.pk: c for v, c in zip(viejas, copias, strict=True)}
    copiar_detalle(copia_de, actor, motivo)
    from clausulas.presupuesto import copiar as copiar_clausulas

    copiar_clausulas(origen, destino, actor, motivo)
    return copia_de


def copiar_detalle(copia_de: dict, actor, motivo: str, *, sin_mediciones=()):
    """Mediciones, notas y descompuesto de las líneas copiadas ({pk de origen: copia}).
    `sin_mediciones`: líneas cuyo detalle de medición no se copia (viene uno nuevo)."""
    origen = list(copia_de)
    mediciones = [_copia(m, actor, linea_id=copia_de[m.linea_id].pk)
                  for m in LineaMedicion.objects.filter(linea_id__in=origen)
                  .exclude(linea_id__in=sin_mediciones).order_by("orden", "pk")]  # fmt: skip
    bulk_create_with_history(mediciones, LineaMedicion, batch_size=1000, default_user=actor,
                             default_change_reason=motivo)  # fmt: skip
    notas = [_copia(n, actor, linea_id=copia_de[n.linea_id].pk)
             for n in NotaLinea.objects.filter(linea_id__in=origen).order_by("pk")]  # fmt: skip
    bulk_create_with_history(notas, NotaLinea, batch_size=1000, default_user=actor,
                             default_change_reason=motivo)  # fmt: skip
    recursos = [_copia(r, actor, linea_id=copia_de[r.linea_id].pk)
                for r in RecursoLinea.objects.filter(linea_id__in=origen)
                .order_by("orden", "pk")]  # fmt: skip
    bulk_create_with_history(recursos, RecursoLinea, batch_size=1000, default_user=actor,
                             default_change_reason=motivo)  # fmt: skip


# ── Ayudas ─────────────────────────────────────────────────────────────────────


def _bloquear(presupuesto) -> Presupuesto:
    return Presupuesto.objects.select_for_update().get(pk=presupuesto.pk)


def _guardar(objeto, actor, motivo):
    objeto.modificado_por = actor
    objeto._history_user, objeto._change_reason = actor, motivo[:100]
    objeto.save()


def _exigir(condicion, mensaje):
    if not condicion:
        raise ValidationError(mensaje)


def _ultima(presupuesto) -> Version:
    return Version.objects.select_for_update().filter(presupuesto=presupuesto).latest("numero")


def _puede_editar(actor):
    if not edita_presupuestos(actor):
        raise PermissionDenied


def lineas_sin_valorar(version):
    """Las que cuentan en el total (incluidas y alzadas, no eliminadas) y no tienen precio."""
    from .valoracion import CLASES_EN_TOTAL

    return Linea.objects.filter(version=version, clase__in=CLASES_EN_TOTAL,
                                eliminada_cliente=False, precio_ud__isnull=True)  # fmt: skip


def totales(version) -> dict:
    """Lo que se congela al enviar (y se guarda en la versión)."""
    from . import resultados
    from .valoracion import precio_hora_administracion

    res = resultados.calcular(version)
    hora = precio_hora_administracion(version.presupuesto)
    return {
        "precio_hora_administracion": None if hora.precio is None else str(hora.precio),
        "precio_hora_festivos": None if hora.precio is None else str(hora.precio_festivos),
        "fecha": timezone.now().isoformat(),
        "importe": str(res.precio), "coste_total": str(res.coste_total),
        "coste_directo": str(res.coste_directo), "margen": str(res.margen),
        "horas": str(res.horas_total), "opcionales": str(res.opcionales),
        "costes": {k: str(v) for k, v in res.costes.items()},
        "coste_hora": sorted({str(c) for c in Linea.objects.filter(version=version)
                              .exclude(coste_hora_usado=None)
                              .values_list("coste_hora_usado", flat=True)}),
    }  # fmt: skip


# ── Transiciones ───────────────────────────────────────────────────────────────


@transaction.atomic
def enviar(presupuesto, actor) -> Presupuesto:
    """Borrador → enviado: al menos una partida incluida y todas las que cuentan valoradas;
    congela la versión (no se cambia más) con sus totales y copia los datos del contacto."""
    _puede_editar(actor)
    presupuesto = _bloquear(presupuesto)
    _exigir(presupuesto.estado == Presupuesto.BORRADOR, "Solo se envía un borrador.")
    version = _ultima(presupuesto)
    _exigir(version.estado == Version.ABIERTA, "La versión actual no está abierta.")
    _exigir(Linea.objects.filter(version=version, clase=Linea.INCLUIDA,
                                 eliminada_cliente=False).exists(),
            "Para enviar hace falta al menos una partida incluida.")  # fmt: skip
    sin_valorar = lineas_sin_valorar(version).count()
    _exigir(not sin_valorar, f"Hay {sin_valorar} línea{'s' if sin_valorar != 1 else ''} "
            "incluida{} sin valorar: valóralas o exclúyelas antes de enviar.".format(
                "s" if sin_valorar != 1 else ""))  # fmt: skip
    from core.textos import contar

    from .valoracion import lineas_desactualizadas

    viejas = len(lineas_desactualizadas(version))
    texto = contar(viejas, "línea valorada", "líneas valoradas")
    _exigir(not viejas, f"Hay {texto} con parámetros antiguos: revalora antes de enviar.")
    from clausulas.resolver import resolver_clausulas

    resueltas = resolver_clausulas(version)  # falla diciendo qué variables faltan
    for cp, texto in resueltas:
        cp.texto_resuelto, cp.modificado_por = texto, actor
        cp._history_user, cp._change_reason = actor, "Resuelta al enviar"
        cp.save(update_fields=["texto_resuelto", "modificado_por", "modificado_en"])
    version.estado, version.fecha_envio = Version.ENVIADA, timezone.now()
    version.snapshot_totales = totales(version)
    _guardar(version, actor, "Enviada")
    contacto = presupuesto.contacto
    if contacto is not None:
        presupuesto.atencion_de = str(contacto)[:200]
        presupuesto.telefono = (getattr(contacto, "telefono", "") or "")[:40]
        presupuesto.email = getattr(contacto, "email", "") or ""
    presupuesto.estado = Presupuesto.ENVIADO
    _guardar(presupuesto, actor, f"Enviado ({version})")
    return presupuesto


@transaction.atomic
def nueva_version(presupuesto, actor, nota: str = "") -> Version:
    """Enviado o caducado → borrador con una versión nueva (R2, R3…) copia de la última; la
    enviada queda intacta."""
    _puede_editar(actor)
    presupuesto = _bloquear(presupuesto)
    _exigir(presupuesto.estado in (Presupuesto.ENVIADO, Presupuesto.CADUCADO),
            "Solo se hace una versión nueva de un presupuesto enviado o caducado.")  # fmt: skip
    anterior = _ultima(presupuesto)
    nueva = Version(presupuesto=presupuesto, numero=anterior.numero + 1, anterior=anterior,
                    nota=nota[:100], creado_por=actor, modificado_por=actor)  # fmt: skip
    motivo = f"Versión nueva tras el envío de {anterior}"
    nueva._history_user, nueva._change_reason = actor, motivo[:100]
    nueva.save()
    copiar_version(anterior, nueva, actor, motivo[:100])
    presupuesto.estado = Presupuesto.BORRADOR
    _guardar(presupuesto, actor, f"Borrador: versión nueva {nueva}")
    return nueva


@transaction.atomic
def aceptar(presupuesto, actor) -> Presupuesto:
    """Enviado → aceptado (Gerencia). El alta de la obra con su código llega en su bloque."""
    if not acepta_presupuestos(actor):
        raise PermissionDenied
    presupuesto = _bloquear(presupuesto)
    _exigir(presupuesto.estado == Presupuesto.ENVIADO, "Solo se acepta un presupuesto enviado.")
    version = _ultima(presupuesto)
    version.estado = Version.ACEPTADA
    _guardar(version, actor, "Aceptada")
    presupuesto.estado = Presupuesto.ACEPTADO
    _guardar(presupuesto, actor, f"Aceptado ({version})")
    return presupuesto


@transaction.atomic
def deshacer_aceptacion(presupuesto, actor, motivo: str) -> Presupuesto:
    """Aceptado → enviado (Gerencia, con motivo). Cuando haya obras: solo sin movimientos."""
    if not acepta_presupuestos(actor):
        raise PermissionDenied
    _exigir(motivo.strip(), "Di por qué se deshace la aceptación.")
    presupuesto = _bloquear(presupuesto)
    _exigir(presupuesto.estado == Presupuesto.ACEPTADO, "El presupuesto no está aceptado.")
    version = _ultima(presupuesto)
    version.estado = Version.ENVIADA
    _guardar(version, actor, "Aceptación deshecha")
    presupuesto.estado = Presupuesto.ENVIADO
    _guardar(presupuesto, actor, f"Aceptación deshecha: {motivo.strip()}")
    return presupuesto


@transaction.atomic
def rechazar(presupuesto, actor, motivo: str, nota: str = "", adjudicado_a: str = "",
             precio_adjudicacion: Decimal | None = None) -> Presupuesto:  # fmt: skip
    """Enviado o caducado → rechazado, con motivo obligatorio (precio, plazo, perdido, sin
    respuesta o no adjudicada) y, si se sabe, a quién se adjudicó y por cuánto."""
    _puede_editar(actor)
    motivos = dict(Presupuesto.MOTIVOS_RECHAZO)
    _exigir(motivo in motivos, "Elige el motivo del rechazo.")
    presupuesto = _bloquear(presupuesto)
    _exigir(presupuesto.estado in (Presupuesto.ENVIADO, Presupuesto.CADUCADO),
            "Solo se rechaza un presupuesto enviado o caducado.")  # fmt: skip
    presupuesto.estado = Presupuesto.RECHAZADO
    presupuesto.motivo_rechazo, presupuesto.nota_rechazo = motivo, nota.strip()[:255]
    presupuesto.adjudicado_a = adjudicado_a.strip()[:200]
    presupuesto.precio_adjudicacion = precio_adjudicacion
    _guardar(presupuesto, actor, f"Rechazado: {motivos[motivo]}")
    return presupuesto


def vence(presupuesto, version=None) -> datetime.date | None:
    """Fecha en que caduca un presupuesto enviado: envío + días de validez."""
    version = version or presupuesto.versiones.order_by("-numero").first()
    if version is None or version.fecha_envio is None:
        return None
    return timezone.localdate(version.fecha_envio) + datetime.timedelta(
        days=presupuesto.validez_dias
    )


def caducar_vencidos(hoy: datetime.date | None = None, actor=None, solo=None) -> int:
    """Enviado → caducado al pasar la validez (sin usuario: lo hace la app). `solo`: el pk de
    un presupuesto (al abrir su ficha). Devuelve cuántos."""
    hoy = hoy or timezone.localdate()
    n = 0
    enviados = Presupuesto.objects.filter(estado=Presupuesto.ENVIADO)
    if solo is not None:
        enviados = enviados.filter(pk=solo)
    for presupuesto in enviados:
        fin = vence(presupuesto)
        if fin is None or fin >= hoy:
            continue
        with transaction.atomic():
            bloqueado = _bloquear(presupuesto)
            if bloqueado.estado != Presupuesto.ENVIADO:
                continue
            bloqueado.estado = Presupuesto.CADUCADO
            bloqueado.modificado_por = actor
            bloqueado._history_user = actor
            bloqueado._change_reason = f"Caducado: validez hasta el {fin:%d/%m/%Y}"
            bloqueado.save()
            n += 1
    return n


def otros_del_grupo(presupuesto):
    """Los demás presupuestos del grupo de licitación que se podrían marcar como no
    adjudicados (enviados o caducados)."""
    if not presupuesto.licitacion_id:
        return Presupuesto.objects.none()
    return (Presupuesto.objects.filter(licitacion_id=presupuesto.licitacion_id,
                                       estado__in=(Presupuesto.ENVIADO, Presupuesto.CADUCADO))
            .exclude(pk=presupuesto.pk).select_related("cliente"))  # fmt: skip


@transaction.atomic
def pasar_a_firme(presupuesto, actor) -> list[Presupuesto]:
    """Estudio → obra en firme: el cliente comunica la adjudicación. Devuelve los demás del
    grupo de licitación para proponer marcarlos como no adjudicados (nunca automático)."""
    _puede_editar(actor)
    presupuesto = _bloquear(presupuesto)
    _exigir(presupuesto.tipo == Presupuesto.ESTUDIO, "El presupuesto ya es de obra en firme.")
    presupuesto.tipo = Presupuesto.FIRME
    _guardar(presupuesto, actor, "Obra en firme: el cliente comunica la adjudicación")
    return list(otros_del_grupo(presupuesto))


@transaction.atomic
def marcar_no_adjudicados(adjudicado: Presupuesto, otros, actor) -> int:
    """Rechaza como «no adjudicada» los presupuestos elegidos del mismo grupo (con
    confirmación del usuario), anotando a quién se adjudicó."""
    validos = {p.pk for p in otros_del_grupo(adjudicado)}
    n = 0
    for otro in otros:
        _exigir(otro.pk in validos, f"{otro} no se puede marcar como no adjudicado.")
        rechazar(otro, actor, Presupuesto.NO_ADJUDICADA, adjudicado_a=str(adjudicado.cliente),
                 nota=f"Adjudicada a {adjudicado.cliente} ({adjudicado.numero})")  # fmt: skip
        n += 1
    return n


@transaction.atomic
def duplicar_presupuesto(presupuesto, cliente, contacto, actor) -> Presupuesto:
    """Copia de la versión actual (cabecera, capítulos, partidas, mediciones, descompuestos y
    precios) como primera versión de un presupuesto nuevo, con número nuevo, el cliente y el
    contacto elegidos y el mismo grupo de licitación (se crea si no había)."""
    _puede_editar(actor)
    original = _bloquear(presupuesto)
    if contacto is not None and contacto.tercero_id not in (None, cliente.pk):
        raise ValidationError("El contacto no es de ese cliente.")
    if original.licitacion_id is None:
        grupo = Licitacion(nombre=original.obra_prevista_nombre[:200], creado_por=actor,
                           modificado_por=actor)  # fmt: skip
        grupo._history_user, grupo._change_reason = actor, f"Creado al duplicar {original}"
        grupo.save()
        original.licitacion = grupo
        _guardar(original, actor, f"En el grupo de licitación «{grupo}»")
    copia = _copia(original, actor, numero="", estado=Presupuesto.BORRADOR,
                   cliente_id=cliente.pk, contacto_id=contacto.pk if contacto else None,
                   duplicado_de_id=original.pk, motivo_rechazo="", nota_rechazo="",
                   adjudicado_a="", precio_adjudicacion=None, atencion_de="", telefono="",
                   email="")  # fmt: skip
    copia = servicios.crear_presupuesto(copia, actor, copiar_de_empresa=False)
    origen = original.versiones.order_by("-numero").first()
    destino = copia.version_actual
    copiar_version(origen, destino, actor, f"Duplicado de {origen}"[:100], enlazar=False)
    return copia
