"""Registro de importaciones y cómo deshacerlas.

Cada importación guarda quién, cuándo, el fichero y lo que creó o cambió (`registrar`).
Durante `DIAS_PARA_DESHACER` días se puede deshacer (`deshacer`): borra lo creado y devuelve
lo cambiado a como estaba, pero solo lo que sigue intacto (`estado`):

- no se ha cambiado después (su historial no tiene registros nuevos);
- no lo usa ningún documento (`tiene_documentos()` del modelo);
- para borrarlo, nada que no sea de la importación depende de ello (relaciones PROTECT o
  CASCADE: un tercero creado con contactos que se han cambiado o que se dieron de alta a mano,
  un capítulo importado con líneas añadidas después).

Sirve para cualquier modelo con historial (`history = HistoricalRecords()`). Hoy lo usan los
contactos y el PDF del cliente; la plantilla de cálculo y el BC3, todavía no.
"""

from dataclasses import dataclass
from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Max
from django.utils import timezone

from .models import ElementoImportado, Importacion
from .textos import contar

DIAS_PARA_DESHACER = 7


def _ultimos_historiales(modelo, pks) -> dict:
    """{pk: último history_id} de esos objetos."""
    filas = (modelo.history.filter(id__in=pks).values("id")
             .annotate(ultimo=Max("history_id")).values_list("id", "ultimo"))  # fmt: skip
    return dict(filas)


def registrar(tipo, fichero, actor, *, creados=(), unidos=(), resumen="") -> Importacion:
    """Guarda la importación. `creados`: objetos dados de alta, en el orden en que se crearon
    (se deshacen al revés). `unidos`: [(objeto, {campo: valor que tenía})]."""
    importacion = Importacion.objects.create(
        tipo=tipo, fichero=fichero[:255], resumen=resumen[:255], creado_por=actor,
        modificado_por=actor,
    )  # fmt: skip
    pares = [(ElementoImportado.CREADO, o, {}) for o in creados]
    pares += [(ElementoImportado.UNIDO, o, antes) for o, antes in unidos]
    por_modelo = {}
    for _, objeto, _ in pares:
        por_modelo.setdefault(type(objeto), set()).add(objeto.pk)
    ultimos = {m: _ultimos_historiales(m, pks) for m, pks in por_modelo.items()}
    tipos = {m: ContentType.objects.get_for_model(m) for m in por_modelo}
    ElementoImportado.objects.bulk_create([
        ElementoImportado(
            importacion=importacion, accion=accion, tipo_objeto=tipos[type(objeto)],
            objeto_id=objeto.pk, texto=str(objeto)[:255], antes=antes,
            historial=ultimos[type(objeto)].get(objeto.pk), creado_por=actor,
            modificado_por=actor,
        )
        for accion, objeto, antes in pares
    ], batch_size=1000)  # fmt: skip
    return importacion


def plazo(importacion):
    return importacion.creado_en + timedelta(days=DIAS_PARA_DESHACER)


def se_puede_deshacer(importacion) -> bool:
    return importacion.deshecha_en is None and timezone.now() <= plazo(importacion)


@dataclass
class EstadoElemento:
    elemento: ElementoImportado
    objeto: object  # None si ya no existe
    motivo: str = ""  # por qué no se puede deshacer; vacío = intacto

    @property
    def intacto(self):
        return not self.motivo


def estado(importacion) -> list[EstadoElemento]:
    """Cada elemento de la importación con su objeto y si se puede deshacer."""
    elementos = list(importacion.elementos.select_related("tipo_objeto"))
    por_modelo = {}
    for e in elementos:
        por_modelo.setdefault(e.tipo_objeto.model_class(), []).append(e.objeto_id)
    objetos = {m: m.objects.in_bulk(ids) for m, ids in por_modelo.items()}
    ultimos = {m: _ultimos_historiales(m, ids) for m, ids in por_modelo.items()}
    estados = []
    for e in elementos:
        modelo = e.tipo_objeto.model_class()
        objeto = objetos[modelo].get(e.objeto_id)
        motivo = ""
        if e.deshecho:
            motivo = "ya deshecho"
        elif objeto is None:
            motivo = "ya no existe"
        elif e.historial is not None and (ultimos[modelo].get(e.objeto_id) or 0) > e.historial:
            motivo = "se ha cambiado después de importar"
        elif getattr(objeto, "tiene_documentos", lambda: False)():
            motivo = "lo usa un documento"
        estados.append(EstadoElemento(e, objeto, motivo))
    # Lo creado solo se borra si nada que no se vaya a deshacer depende de ello (en cadena: un
    # contacto que se queda impide borrar su empresa)
    cambiado = True
    while cambiado:
        cambiado = False
        se_borran = {(type(s.objeto), s.objeto.pk) for s in estados
                     if s.intacto and s.elemento.accion == ElementoImportado.CREADO}  # fmt: skip
        se_revierten = {(type(s.objeto), s.objeto.pk): s.elemento.antes for s in estados
                        if s.intacto and s.elemento.accion == ElementoImportado.UNIDO}  # fmt: skip
        for s in estados:
            if not s.intacto or s.elemento.accion != ElementoImportado.CREADO:
                continue
            bloqueo = _lo_que_impide_borrar(s.objeto, se_borran, se_revierten)
            if bloqueo:
                s.motivo, cambiado = bloqueo, True
    return estados


def _lo_que_impide_borrar(objeto, se_borran, se_revierten) -> str:
    for relacion in objeto._meta.related_objects:
        # PROTECT impediría borrarlo; CASCADE se llevaría por delante lo que no es de la
        # importación (las líneas que se añadieron a mano a un capítulo importado)
        if relacion.on_delete not in (models.PROTECT, models.CASCADE):
            continue
        modelo = relacion.related_model
        campo = relacion.field.attname
        for pk in modelo._default_manager.filter(**{relacion.field.name: objeto}).values_list(
            "pk", flat=True
        ):
            if (modelo, pk) in se_borran:
                continue
            antes = se_revierten.get((modelo, pk))
            if antes is not None and campo in antes and antes[campo] != objeto.pk:
                continue  # al revertirlo deja de apuntarle
            return f"tiene {modelo._meta.verbose_name_plural} que no son de esta importación"
    return ""


@dataclass
class ResultadoDeshacer:
    borrados: int = 0
    revertidos: int = 0
    quedan: int = 0

    def texto(self):
        borrados = contar(self.borrados, "borrado", "borrados")
        revertidos = contar(self.revertidos, "devuelto a como estaba", "devueltos a como estaban")
        texto = f"{borrados} y {revertidos}"
        if self.quedan:
            quedan = contar(self.quedan, "se queda como está porque ha cambiado o se usa",
                            "se quedan como están porque han cambiado o se usan")  # fmt: skip
            texto += f"; {quedan}"
        return texto


@transaction.atomic
def deshacer(importacion, actor) -> ResultadoDeshacer:
    """Deshace lo intacto de la importación, de lo último a lo primero. Lo que se ha cambiado
    o se usa se queda como está."""
    importacion = Importacion.objects.select_for_update().get(pk=importacion.pk)
    if not se_puede_deshacer(importacion):
        raise ValidationError("Esta importación ya no se puede deshacer.")
    motivo = f"Deshecha la importación de {importacion.fichero}"[:100]
    resultado = ResultadoDeshacer()
    estados = estado(importacion)
    for s in reversed(estados):
        e = s.elemento
        if e.deshecho:
            continue
        if not s.intacto:
            resultado.quedan += 1
            continue
        objeto = s.objeto
        objeto._change_reason = motivo
        objeto._history_user = actor
        if e.accion == ElementoImportado.CREADO:
            objeto.delete()
            resultado.borrados += 1
        else:
            for campo, valor in e.antes.items():
                setattr(objeto, campo, valor)
            if hasattr(objeto, "modificado_por"):
                objeto.modificado_por = actor
            objeto.save()
            resultado.revertidos += 1
        e.deshecho = True
        e.modificado_por = actor
        e.save(update_fields=["deshecho", "modificado_por", "modificado_en"])
    importacion.deshecha_en = timezone.now()
    importacion.deshecha_por = actor
    importacion.resumen_deshecha = resultado.texto()[:255]
    importacion.modificado_por = actor
    importacion.save()
    return resultado
