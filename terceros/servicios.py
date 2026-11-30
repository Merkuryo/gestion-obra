"""Terceros y contactos: altas, cambios, códigos, archivo y búsqueda.

Las vistas no escriben en los modelos: todo pasa por aquí.
"""

import re

from django.contrib.postgres.lookups import Unaccent
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Value
from django.db.models.functions import Lower
from simple_history.utils import bulk_create_with_history

from core.permisos import edita_terceros, es_cliente_potencial_puro
from core.validadores import normalizar_documento

from .models import Contacto, ContadorCodigo, Tercero

# Códigos por papel: subcontratas «S» + 3 cifras y proveedores «PV» + 3 cifras. Los clientes,
# numéricos con el ancho de la empresa, al aceptar su primer presupuesto.
SERIES = {Tercero.SUBCONTRATA: ("S", 3), Tercero.PROVEEDOR: ("PV", 3)}
SERIE_CLIENTE = "cliente"


def _siguiente(serie: str, ancho: int, prefijo: str = "") -> str:
    """Siguiente código de la serie, sin huecos ni repetidos aunque haya altas a la vez."""
    contador, _ = ContadorCodigo.objects.select_for_update().get_or_create(serie=serie)
    contador.ultimo += 1
    if contador.ultimo >= 10**ancho:
        raise ValidationError(
            f"Se han agotado los códigos {prefijo or serie} de {ancho} cifras: amplía el ancho."
        )
    contador.save(update_fields=["ultimo"])
    return f"{prefijo}{contador.ultimo:0{ancho}d}"


def _asignar_codigos(tercero: Tercero):
    """Da su código a cada papel de subcontrata o proveedor que aún no lo tenga. Un código ya
    dado no cambia nunca, aunque se quite el papel (si se vuelve a dar, es el mismo)."""
    for papel, (prefijo, ancho) in SERIES.items():
        campo = f"codigo_{papel}"
        if getattr(tercero, f"es_{papel}") and not getattr(tercero, campo):
            setattr(tercero, campo, _siguiente(prefijo, ancho, prefijo))


@transaction.atomic
def asignar_codigo_cliente(tercero: Tercero, actor) -> str:
    """Código de cliente (numérico, con el ancho de la empresa). Se llamará al aceptar su
    primer presupuesto; si ya lo tiene, lo devuelve sin cambiarlo."""
    from empresa.models import Empresa

    tercero = Tercero.objects.select_for_update().get(pk=tercero.pk)
    if tercero.codigo_cliente:
        return tercero.codigo_cliente
    empresa = Empresa.actual()
    ancho = empresa.ancho_cliente if empresa else 3
    tercero.codigo_cliente = _siguiente(SERIE_CLIENTE, ancho)
    tercero.es_cliente = True
    tercero.modificado_por = actor
    tercero._change_reason = "Código de cliente al aceptar su primer presupuesto"
    tercero.save()
    return tercero.codigo_cliente


def duplicado_nif(nif: str, excluir_pk=None):
    """El tercero que ya tiene ese NIF/CIF (para avisar), o None."""
    nif = normalizar_documento(nif)
    if not nif:
        return None
    return Tercero.objects.filter(nif=nif).exclude(pk=excluir_pk).first()


@transaction.atomic
def guardar_tercero(tercero: Tercero, actor) -> Tercero:
    anterior = Tercero.objects.filter(pk=tercero.pk).first() if tercero.pk else None
    if not edita_terceros(actor) and not (
        es_cliente_potencial_puro(tercero)
        and (anterior is None or es_cliente_potencial_puro(anterior))
    ):
        raise ValidationError("Solo puedes dar de alta y corregir clientes potenciales.")
    if not (tercero.es_cliente or tercero.es_subcontrata or tercero.es_proveedor):
        raise ValidationError("Marca al menos un papel: cliente, subcontrata o proveedor.")
    otro = duplicado_nif(tercero.nif, tercero.pk)
    if otro is not None:
        raise ValidationError(f"Ya hay un tercero con el NIF/CIF {otro.nif}: {otro}.")
    _asignar_codigos(tercero)
    if tercero.pk is None:
        tercero.creado_por = actor
    tercero.modificado_por = actor
    tercero.save()
    return tercero


@transaction.atomic
def archivar(objeto, actor, activo=False):
    """Archiva (o recupera) un tercero o un contacto. Archivado no sale en las listas ni se
    elige en documentos nuevos, pero se conserva con su historial."""
    objeto.activo = activo
    objeto.modificado_por = actor
    objeto._change_reason = "Archivado" if not activo else "Recuperado"
    objeto.save()
    return objeto


def se_puede_eliminar(objeto) -> bool:
    """Solo se borra lo que no tiene nada colgando: un tercero sin contactos ni documentos, o
    un contacto que ningún documento usa. Lo demás se archiva."""
    if isinstance(objeto, Tercero) and objeto.contactos.exists():
        return False
    return not objeto.tiene_documentos()


@transaction.atomic
def eliminar(objeto, actor):
    if not se_puede_eliminar(objeto):
        raise ValidationError("Tiene contactos o documentos: no se puede eliminar; archívalo.")
    objeto._change_reason = "Eliminado"
    objeto.delete()


@transaction.atomic
def guardar_contacto(contacto: Contacto, actor) -> Contacto:
    """Alta o cambio de un contacto. Si cambia de empresa, el historial guarda dónde estaba
    (los documentos ya emitidos guardan su propia copia de los datos)."""
    cambia_empresa = False
    if contacto.pk:
        anterior = Contacto.objects.filter(pk=contacto.pk).values_list("tercero_id", flat=True)
        cambia_empresa = anterior.first() != contacto.tercero_id
    else:
        contacto.creado_por = actor
    contacto.modificado_por = actor
    if cambia_empresa:
        contacto._change_reason = f"Cambia de empresa: {contacto.tercero or 'sin empresa'}"[:100]
    contacto.save()
    return contacto


def crear_contactos(contactos, actor, motivo: str) -> list:
    """Alta de muchos contactos nuevos a la vez (importación), con su registro de historial,
    en lotes: uno a uno serían varios miles de consultas."""
    for contacto in contactos:
        contacto.creado_por = contacto.modificado_por = actor
    return bulk_create_with_history(contactos, Contacto, batch_size=500, default_user=actor,
                                    default_change_reason=motivo[:100])  # fmt: skip


# ── Búsqueda ───────────────────────────────────────────────────────────────────

CAMPOS_TERCERO = ("razon_social", "nombre_comercial", "nif", "poblacion", "contactos__nombre")
CAMPOS_CONTACTO = ("nombre", "cargo", "email", "telefono", "movil", "tercero__razon_social",
                   "tercero__nombre_comercial")  # fmt: skip


def buscar_sin_tildes(queryset, q: str, campos):
    """Cada palabra de `q` en alguno de los campos, sin tildes ni mayúsculas."""
    for palabra in (q or "").split():
        condicion = Q()
        for campo in campos:
            condicion |= Q(**{f"{campo}__unaccent__icontains": palabra})
        queryset = queryset.filter(condicion)
    return queryset.distinct()


def solo_cifras(telefono: str) -> str:
    """Las últimas 9 cifras de un teléfono (sin prefijo de país ni espacios), para comparar."""
    return re.sub(r"\D", "", telefono or "")[-9:]


def indice_contactos():
    """({email en minúsculas: contacto}, {últimas 9 cifras del teléfono o móvil: contacto}) de
    los contactos que hay, para detectar duplicados de una vez (p. ej. al importar)."""
    por_email, por_telefono = {}, {}
    for contacto in Contacto.objects.select_related("tercero").order_by("pk"):
        if contacto.email:
            por_email.setdefault(contacto.email.strip().lower(), contacto)
        for telefono in (contacto.telefono, contacto.movil):
            cifras = solo_cifras(telefono)
            if len(cifras) >= 6:
                por_telefono.setdefault(cifras, contacto)
    return por_email, por_telefono


def terceros_por_nombre(texto: str):
    """Terceros cuyo nombre (razón social o comercial) es `texto`, sin tildes ni mayúsculas."""
    texto = (texto or "").strip()
    if not texto:
        return Tercero.objects.none()
    buscado = Lower(Unaccent(Value(texto)))
    return Tercero.objects.annotate(
        rs=Lower(Unaccent("razon_social")), nc=Lower(Unaccent("nombre_comercial"))
    ).filter(Q(rs=buscado) | Q(nc=buscado))
