"""Seguimiento comercial de los presupuestos enviados: fecha de próximo seguimiento, registro de
contactos (llamada, correo o visita con una persona del banco de contactos), «Ofertas por
seguir» y las llamadas del día para el inicio.

- Al enviar, el próximo seguimiento es la fecha de envío + los días de Empresa según el tipo
  (obra en firme 7, estudio 15 por defecto). Al pasar a obra en firme se recalcula desde hoy.
- Al registrar un contacto se propone la siguiente fecha (hoy + esos días) y la que se guarde
  pasa a ser el próximo seguimiento del presupuesto.
- «Ofertas por seguir»: enviadas (no aceptadas, rechazadas ni caducadas) con el seguimiento
  vencido, sin fecha de seguimiento o sin ningún contacto en los últimos 15 días."""

from __future__ import annotations

import datetime

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from core.permisos import edita_presupuestos

from .models import ContactoSeguimiento, Presupuesto, Version

DIAS_SIN_CONTACTO = 15
DIAS_POR_DEFECTO = {Presupuesto.FIRME: 7, Presupuesto.ESTUDIO: 15}


def hoy() -> datetime.date:
    return timezone.localdate()


def dias_seguimiento(presupuesto) -> int:
    from empresa.models import Empresa

    empresa = Empresa.actual()
    if empresa is None:
        return DIAS_POR_DEFECTO[presupuesto.tipo]
    if presupuesto.tipo == Presupuesto.FIRME:
        return empresa.dias_seguimiento_firme
    return empresa.dias_seguimiento_estudio


def proponer_fecha(presupuesto, desde: datetime.date | None = None) -> datetime.date:
    """La siguiente fecha de seguimiento: `desde` (hoy) + los días de su tipo."""
    return (desde or timezone.localdate()) + datetime.timedelta(days=dias_seguimiento(presupuesto))


def al_enviar(presupuesto, version) -> None:
    """Pone el próximo seguimiento (sin guardar: lo guarda `estados.enviar`)."""
    enviado = timezone.localdate(version.fecha_envio) if version.fecha_envio else None
    presupuesto.fecha_proximo_seguimiento = proponer_fecha(presupuesto, enviado)


@transaction.atomic
def registrar_contacto(
    presupuesto,
    actor,
    *,
    medio: str,
    resultado: str = "",
    nota: str = "",
    contacto=None,
    fecha: datetime.date | None = None,
    proxima_fecha: datetime.date | None = None,
) -> ContactoSeguimiento:
    """Registra una llamada, un correo o una visita y pone el próximo seguimiento."""
    if not edita_presupuestos(actor):
        raise PermissionDenied
    presupuesto = Presupuesto.objects.select_for_update().get(pk=presupuesto.pk)
    if presupuesto.estado not in (Presupuesto.ENVIADO, Presupuesto.CADUCADO):
        raise ValidationError("El seguimiento es de los presupuestos enviados o caducados.")
    if medio not in dict(ContactoSeguimiento.MEDIOS):
        raise ValidationError("Elige si fue llamada, correo o visita.")
    hoy = timezone.localdate()
    fecha = fecha or hoy
    if fecha > hoy:
        raise ValidationError("La fecha del contacto no puede ser futura.")
    if proxima_fecha is not None and proxima_fecha < fecha:
        raise ValidationError("El próximo seguimiento no puede ser anterior al contacto.")
    if contacto is not None and contacto.tercero_id not in (presupuesto.cliente_id, None):
        raise ValidationError("La persona de contacto debe ser del cliente o sin empresa.")
    registro = ContactoSeguimiento(
        presupuesto=presupuesto, fecha=fecha, medio=medio, contacto=contacto,
        resultado=resultado.strip(), nota=nota.strip(), proxima_fecha=proxima_fecha,
        usuario=actor, creado_por=actor, modificado_por=actor,
    )  # fmt: skip
    registro._history_user = actor
    registro.full_clean()
    registro.save()
    presupuesto.fecha_proximo_seguimiento = proxima_fecha
    presupuesto.modificado_por = actor
    presupuesto._history_user = actor
    presupuesto._change_reason = f"Seguimiento: {registro.get_medio_display().lower()}" + (
        f"; próximo el {proxima_fecha:%d/%m/%Y}" if proxima_fecha else "; sin próximo"
    )
    presupuesto.save()
    return registro


def contactos(presupuesto):
    return (ContactoSeguimiento.objects.filter(presupuesto=presupuesto)
            .select_related("contacto", "usuario").order_by("-fecha", "-pk"))  # fmt: skip


def _contacto_reciente(hoy):
    desde = hoy - datetime.timedelta(days=DIAS_SIN_CONTACTO)
    return Exists(ContactoSeguimiento.objects.filter(presupuesto=OuterRef("pk"),
                                                     fecha__gt=desde))  # fmt: skip


def _enviado_reciente(hoy):
    desde = hoy - datetime.timedelta(days=DIAS_SIN_CONTACTO)
    inicio = timezone.make_aware(datetime.datetime.combine(desde, datetime.time.max))
    return Exists(Version.objects.filter(presupuesto=OuterRef("pk"), fecha_envio__gt=inicio))


def por_seguir(queryset=None, hoy: datetime.date | None = None):
    """Enviadas con el seguimiento vencido, sin fecha o sin contacto en 15 días (contando el
    envío como el primer contacto)."""
    hoy = hoy or timezone.localdate()
    queryset = Presupuesto.objects.all() if queryset is None else queryset
    return queryset.filter(estado=Presupuesto.ENVIADO).filter(
        Q(fecha_proximo_seguimiento__lte=hoy)
        | Q(fecha_proximo_seguimiento__isnull=True)
        | (~Q(_contacto_reciente(hoy)) & ~Q(_enviado_reciente(hoy)))
    )


def llamadas_del_dia(usuario, hoy: datetime.date | None = None):
    """Para el inicio: enviados con el seguimiento de hoy o vencido, con el teléfono de su
    persona de contacto. Los de cada uno primero."""
    hoy = hoy or timezone.localdate()
    llamadas = (Presupuesto.objects
                .filter(estado=Presupuesto.ENVIADO, fecha_proximo_seguimiento__lte=hoy)
                .select_related("cliente", "contacto", "responsable")
                .order_by("fecha_proximo_seguimiento", "numero"))  # fmt: skip
    return sorted(llamadas, key=lambda p: p.responsable_id != usuario.pk)


# ── Aviso diario por correo (tareas_diarias) ───────────────────────────────────


def avisos_por_responsable(hoy: datetime.date | None = None) -> dict:
    """{usuario: [presupuestos]}: los enviados con el seguimiento de hoy o vencido de cada
    responsable activo con correo. Los que no tienen responsable solo salen en el inicio."""
    hoy = hoy or timezone.localdate()
    avisos = {}
    pendientes = (Presupuesto.objects
                  .filter(estado=Presupuesto.ENVIADO, fecha_proximo_seguimiento__lte=hoy,
                          responsable__is_active=True)
                  .exclude(responsable__email="")
                  .select_related("responsable", "cliente", "contacto")
                  .order_by("fecha_proximo_seguimiento", "numero"))  # fmt: skip
    for presupuesto in pendientes:
        avisos.setdefault(presupuesto.responsable, []).append(presupuesto)
    return avisos


def texto_aviso(presupuestos, hoy: datetime.date, url_base: str = "") -> str:
    lineas = ["Buenos días. Hoy toca llamar por estos presupuestos enviados:", ""]
    for p in presupuestos:
        contacto = p.contacto
        telefono = (contacto.movil or contacto.telefono) if contacto else ""
        quien = f"{contacto} ({telefono})" if contacto and telefono else str(contacto or "")
        vencido = "" if p.fecha_proximo_seguimiento == hoy else (
            f" · tocaba el {p.fecha_proximo_seguimiento:%d/%m/%Y}")  # fmt: skip
        lineas.append(f"- {p.numero} · {p.cliente} · {p.obra_prevista_nombre or 'sin obra'}"
                      f"{' · ' + quien if quien else ''}{vencido}")  # fmt: skip
        if url_base:
            from django.urls import reverse

            ruta = reverse("presupuestos:seguimiento", args=[p.pk])
            lineas.append(f"  {url_base.rstrip('/')}{ruta}")
    lineas += [
        "",
        "Al registrar la llamada, el presupuesto toma la fecha del siguiente seguimiento.",
    ]
    return "\n".join(lineas)


def enviar_avisos(hoy: datetime.date | None = None, url_base: str = "") -> int:
    """Un correo a cada responsable con sus llamadas de hoy. Devuelve cuántos correos."""
    from django.core.mail import EmailMessage, get_connection

    from core.correo import remitente

    hoy = hoy or timezone.localdate()
    avisos = avisos_por_responsable(hoy)
    if not avisos:
        return 0
    de = remitente()
    correos = [EmailMessage(subject=f"Seguimiento de hoy: {len(lista)} presupuesto"
                                    f"{'s' if len(lista) != 1 else ''} por llamar",
                            body=texto_aviso(lista, hoy, url_base), from_email=de,
                            to=[usuario.email])
               for usuario, lista in avisos.items()]  # fmt: skip
    with get_connection() as conexion:
        return conexion.send_messages(correos) or 0
