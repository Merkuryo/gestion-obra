"""Estados de la obra y sus transiciones (cada una con comprobaciones, historial y motivo).

en preparación → en producción     automático con la primera valorada (obras/produccion)
en producción  → paralizada        quien edita la obra, con motivo
paralizada     → en producción     quien edita la obra (reanudar)
en producción  → terminada         quien edita la obra; avisa (sin bloquear) de las líneas
                                   por debajo de lo contratado
terminada      → liquidada         con la certificación final aprobada (llega con ella)
liquidada      → en garantía       quien edita la obra
en garantía    → cerrada           quien edita la obra (retenciones devueltas o vencidas)
retrocesos (terminada → en producción, cerrada → en garantía…): solo Gerencia («aprobar»
en obras), con motivo.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from core.permisos import puede

from .models import PARTE, LineaValorada, Obra, Valorada

AVANCES = {
    "paralizar": (Obra.EN_PRODUCCION, Obra.PARALIZADA, "Paralizada", True),
    "reanudar": (Obra.PARALIZADA, Obra.EN_PRODUCCION, "Reanudada", False),
    "terminar": (Obra.EN_PRODUCCION, Obra.TERMINADA, "Terminada", False),
    "garantia": (Obra.LIQUIDADA, Obra.EN_GARANTIA, "En garantía", False),
    "cerrar": (Obra.EN_GARANTIA, Obra.CERRADA, "Cerrada", False),
}
RETROCESOS = {
    Obra.TERMINADA: Obra.EN_PRODUCCION,
    Obra.EN_GARANTIA: Obra.LIQUIDADA,
    Obra.CERRADA: Obra.EN_GARANTIA,
}


def _exigir(condicion, mensaje):
    if not condicion:
        raise ValidationError(mensaje)


def _guardar(obra, actor, motivo):
    obra.modificado_por = actor
    obra._history_user, obra._change_reason = actor, motivo[:100]
    obra.save()


def lineas_por_debajo(obra) -> list:
    """Líneas de contrato cuya medición a origen (última valorada aprobada) no llega a lo
    contratado: aviso informativo al terminar."""
    ultimas = {}
    for lv in (LineaValorada.objects.filter(valorada__obra=obra,
                                            valorada__estado=Valorada.APROBADA)
               .select_related("linea").order_by("valorada__numero")):  # fmt: skip
        ultimas[lv.linea_id] = lv
    return [linea for linea in obra.lineas.all()
            if (ultimas[linea.pk].medicion_origen if linea.pk in ultimas else 0)
            < linea.medicion_contratada]  # fmt: skip


@transaction.atomic
def cambiar(obra, accion: str, actor, motivo: str = "") -> list[str]:
    """Aplica `accion` (paralizar, reanudar, terminar, garantia, cerrar) o «retroceder».
    Devuelve los avisos informativos."""
    obra = Obra.objects.select_for_update().get(pk=obra.pk)
    motivo = (motivo or "").strip()
    avisos = []
    if accion == "retroceder":
        if not puede(actor, PARTE, "aprobar", obra):
            raise PermissionDenied
        _exigir(obra.estado in RETROCESOS, "Esta obra no tiene a qué estado volver.")
        _exigir(motivo, "Di por qué vuelve atrás.")
        anterior = obra.get_estado_display()
        obra.estado = RETROCESOS[obra.estado]
        _guardar(obra, actor, f"De {anterior.lower()} a {obra.get_estado_display().lower()}: "
                              f"{motivo}")  # fmt: skip
        return avisos
    if accion not in AVANCES:
        raise ValidationError("Cambio de estado desconocido.")
    if not puede(actor, PARTE, "editar", obra):
        raise PermissionDenied
    desde, hasta, texto, con_motivo = AVANCES[accion]
    _exigir(obra.estado == desde, f"La obra está {obra.get_estado_display().lower()}.")
    if con_motivo:
        _exigir(motivo, "Di por qué se paraliza.")
    if accion == "terminar":
        _exigir(not Valorada.objects.filter(obra=obra).exclude(
            estado=Valorada.APROBADA).exists(),
            "Hay valoradas sin aprobar: apruébalas antes de terminar la obra.")  # fmt: skip
        debajo = lineas_por_debajo(obra)
        if debajo:
            avisos.append(f"{len(debajo)} línea{'s' if len(debajo) != 1 else ''} de contrato "
                          "por debajo de lo contratado.")  # fmt: skip
    obra.estado = hasta
    _guardar(obra, actor, f"{texto}: {motivo}" if motivo else texto)
    return avisos


def acciones(obra, usuario) -> list[dict]:
    """Botones de estado de la ficha según el estado y los permisos."""
    salida = []
    if puede(usuario, PARTE, "editar", obra):
        for clave, (desde, _hasta, _texto, con_motivo) in AVANCES.items():
            if obra.estado == desde:
                salida.append({"accion": clave, "texto": {
                    "paralizar": "Paralizar", "reanudar": "Reanudar", "terminar": "Terminar",
                    "garantia": "Pasar a garantía", "cerrar": "Cerrar"}[clave],
                    "motivo": con_motivo})  # fmt: skip
    if obra.estado in RETROCESOS and puede(usuario, PARTE, "aprobar", obra):
        nombre = dict(Obra.ESTADOS)[RETROCESOS[obra.estado]].lower()
        salida.append({"accion": "retroceder", "texto": f"Volver a {nombre}", "motivo": True})
    return salida


def guardar_ubicacion(obra, direccion: str, poblacion: str, provincia: str, actor):
    """Dirección, población (festivos locales) y provincia (festivos autonómicos)."""
    from empresa.provincias import PROVINCIAS

    if not puede(actor, PARTE, "editar", obra):
        raise PermissionDenied
    _exigir(not provincia or provincia in PROVINCIAS, "Esa provincia no existe.")
    obra.direccion = (direccion or "").strip()[:255]
    obra.poblacion = (poblacion or "").strip()[:100]
    obra.provincia = provincia or ""
    _guardar(obra, actor, "Ubicación de la obra")
    return obra
