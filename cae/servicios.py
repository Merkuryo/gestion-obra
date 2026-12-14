"""Documentación CAE: qué se pide a cada uno, su semáforo, los avisos de caducidad y lo que
falta para entrar en una obra. Las vistas llaman aquí.

Qué se pide (requisitos según el tipo de personal):
- Trabajador productivo: los documentos de trabajador obligatorios.
- Estructura: solo los marcados «también al personal de estructura» (la revisión médica).
- Mixto: todos cuando está asignado a una obra; sin obra, como el de estructura.
- Trabajador de una subcontrata: los de trabajador obligatorios (como un productivo).
- Subcontrata: los de empresa obligatorios. Máquina: los de máquina obligatorios.

Para entrar en una obra (`faltan_para_entrar`): los que bloquean la entrada y no están en regla
el primer día; del trabajador de una subcontrata, también los de su empresa.

Un documento que la plataforma de CAE da por rechazado (Excel de estados importado) no vale:
pone el semáforo en rojo, aunque sus fechas estén bien, y bloquea la entrada si su tipo la
bloquea. Uno pendiente de revisión en la plataforma, ámbar con el aviso.

Semáforo de un documento: rojo si está caducado, es «no apto» o la plataforma lo rechazó; ámbar
si caduca dentro del primer aviso (30 días por defecto) o está pendiente de revisión en la
plataforma; verde si no. De una persona, subcontrata o máquina: rojo si
le falta (o tiene en rojo) uno que bloquea la entrada; ámbar si le falta uno que no bloquea o
alguno está en ámbar; verde si todo está en regla.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.permisos import puede, solo_asignadas

from .models import PARTE_CAE, DocumentoCAE, TipoDocumentoCAE, TrabajadorSubcontrata

VERDE, AMBAR, ROJO = "verde", "ambar", "rojo"
DIAS_AVISO = (30, 15, 7)
ORDEN = {VERDE: 0, AMBAR: 1, ROJO: 2}


def dias_aviso() -> list[int]:
    """Los días de antelación de los avisos (Empresa; 30, 15 y 7 por defecto), de mayor a
    menor."""
    from empresa.models import Empresa

    empresa = Empresa.actual()
    texto = getattr(empresa, "dias_aviso_cae", "") if empresa else ""
    dias = sorted({int(x) for x in texto.replace(";", ",").split(",") if x.strip().isdigit()},
                  reverse=True)  # fmt: skip
    return dias or list(DIAS_AVISO)


def leer_dias_aviso(texto: str) -> str:
    """Valida «30, 15, 7» → «30,15,7»."""
    partes = [x.strip() for x in (texto or "").replace(";", ",").split(",") if x.strip()]
    if not partes or not all(p.isdigit() and 0 < int(p) <= 365 for p in partes):
        raise ValidationError("Escribe los días separados por comas (de 1 a 365): 30, 15, 7.")
    return ",".join(str(d) for d in sorted({int(p) for p in partes}, reverse=True))


def edita(usuario) -> bool:
    return puede(usuario, PARTE_CAE, "editar")


# ── Estado de los documentos ───────────────────────────────────────────────────


def estado_documento(documento: DocumentoCAE, hoy: datetime.date | None = None) -> str:
    hoy = hoy or timezone.localdate()
    if documento.apto is False or documento.estado_plataforma == DocumentoCAE.RECHAZADO:
        return ROJO
    if documento.fecha_caducidad is not None and documento.fecha_caducidad < hoy:
        return ROJO
    if documento.estado_plataforma == DocumentoCAE.PENDIENTE:
        return AMBAR
    if documento.fecha_caducidad is None:
        return VERDE
    if (documento.fecha_caducidad - hoy).days <= dias_aviso()[0]:
        return AMBAR
    return VERDE


def requeridos_persona(persona, con_obra: bool = False):
    """Tipos de documento que se piden a una persona (con obra: los de un mixto asignado)."""
    from estructura.models import Personal

    tipos = TipoDocumentoCAE.objects.filter(activo=True, obligatorio=True,
                                            aplica_a=TipoDocumentoCAE.TRABAJADOR)  # fmt: skip
    if persona.tipo == Personal.ESTRUCTURA or (persona.tipo == Personal.MIXTO and not con_obra):
        tipos = tipos.filter(para_estructura=True)
    return list(tipos)


def _requeridos(titular, con_obra=False):
    from estructura.models import Personal
    from terceros.models import Tercero

    if isinstance(titular, Personal):
        return requeridos_persona(titular, con_obra)
    if isinstance(titular, TrabajadorSubcontrata):  # sin lo que es cosa de su empresa
        return list(TipoDocumentoCAE.objects.filter(activo=True, obligatorio=True,
                                                    aplica_a=TipoDocumentoCAE.TRABAJADOR,
                                                    para_subcontratas=True))  # fmt: skip
    if isinstance(titular, Tercero):
        ambito = TipoDocumentoCAE.EMPRESA
    else:
        ambito = TipoDocumentoCAE.MAQUINA
    return list(TipoDocumentoCAE.objects.filter(activo=True, obligatorio=True, aplica_a=ambito))


def _filtro(titular) -> dict:
    from estructura.models import Personal
    from terceros.models import Tercero

    if isinstance(titular, Personal):
        return {"personal": titular}
    if isinstance(titular, Tercero):
        return {"tercero": titular}
    if isinstance(titular, TrabajadorSubcontrata):
        return {"trabajador_subcontrata": titular}
    return {"maquina": titular}


def documentos_de(titular):
    return DocumentoCAE.objects.filter(**_filtro(titular)).select_related("tipo")


def _en_fecha(documentos, tipo, dia):
    return [d for d in documentos if d.tipo_id == tipo.pk and d.apto is not False
            and (d.fecha_expedicion is None or d.fecha_expedicion <= dia)
            and (d.fecha_caducidad is None or d.fecha_caducidad >= dia)]  # fmt: skip


def _vigente(documentos, tipo, dia):
    """El documento de ese tipo que vale ese día (el que caduca más tarde), o None. Uno
    rechazado en la plataforma de CAE no vale."""
    validos = [d for d in _en_fecha(documentos, tipo, dia)
               if d.estado_plataforma != DocumentoCAE.RECHAZADO]  # fmt: skip
    return max(validos, key=lambda d: d.fecha_caducidad or datetime.date.max, default=None)


def _rechazado(documentos, tipo, dia) -> bool:
    """Sin ninguno que valga, ¿hay uno en fecha que la plataforma ha rechazado?"""
    return any(d.estado_plataforma == DocumentoCAE.RECHAZADO
               for d in _en_fecha(documentos, tipo, dia))  # fmt: skip


def _texto_falta(documentos, tipo, dia) -> str:
    if _rechazado(documentos, tipo, dia):
        return f"{tipo} (rechazado en la plataforma de CAE)"
    return str(tipo)


@dataclass
class Semaforo:
    color: str = VERDE
    faltan: list = field(default_factory=list)  # [texto] de lo que falta o está caducado
    avisos: list = field(default_factory=list)  # [texto] de lo que caduca pronto
    de_empresa: list = field(default_factory=list)  # [texto] de su empresa (ya en «faltan»)

    @property
    def propios(self) -> list:
        return [t for t in self.faltan if t not in self.de_empresa]

    def subir(self, color):
        if ORDEN[color] > ORDEN[self.color]:
            self.color = color


def semaforo(titular, dia: datetime.date | None = None, con_obra: bool = False,
             documentos=None, documentos_empresa=None) -> Semaforo:  # fmt: skip
    """Semáforo de un trabajador, subcontrata o máquina en un día (hoy por defecto). El de un
    trabajador de subcontrata sale también en rojo si su empresa no tiene en regla un documento
    que bloquea la entrada (sin él no entra en obra sin aprobación con motivo)."""
    hoy = timezone.localdate()
    dia = dia or hoy
    documentos = list(documentos_de(titular)) if documentos is None else documentos
    resultado = Semaforo()
    limite = dias_aviso()[0]
    for tipo in _requeridos(titular, con_obra):
        vigente = _vigente(documentos, tipo, dia)
        if vigente is None and _rechazado(documentos, tipo, dia):
            bloquea = ", bloquea" if tipo.bloquea_entrada else ""
            resultado.faltan.append(f"{tipo} (rechazado en la plataforma de CAE{bloquea})")
            resultado.subir(ROJO)
            continue
        if vigente is None:
            resultado.faltan.append(f"{tipo} ({'bloquea' if tipo.bloquea_entrada else 'falta'})")
            resultado.subir(ROJO if tipo.bloquea_entrada else AMBAR)
            continue
        if vigente.fecha_caducidad and (vigente.fecha_caducidad - dia).days <= limite:
            resultado.avisos.append(f"{tipo} caduca el {vigente.fecha_caducidad:%d/%m/%Y}")
            resultado.subir(AMBAR)
        if vigente.estado_plataforma == DocumentoCAE.PENDIENTE:
            resultado.avisos.append(f"{tipo} pendiente de revisión en la plataforma de CAE")
            resultado.subir(AMBAR)
    if isinstance(titular, TrabajadorSubcontrata):
        empresa = titular.subcontrata
        suyos = (list(documentos_de(empresa)) if documentos_empresa is None
                 else documentos_empresa)  # fmt: skip
        for tipo in _requeridos(empresa):
            if tipo.bloquea_entrada and _vigente(suyos, tipo, dia) is None:
                texto = f"{_texto_falta(suyos, tipo, dia)} de {empresa} (bloquea)"
                resultado.faltan.append(texto)
                resultado.de_empresa.append(texto)
                resultado.subir(ROJO)
    return resultado


def faltan_para_obra(persona, obra, dia) -> list[str]:
    """Los documentos que bloquean la entrada a obra y no tiene en regla ese día."""
    return faltan_para_entrar(persona, dia)


def faltan_para_entrar(titular, dia) -> list[str]:
    """Lo que bloquea la entrada a obra y no está en regla ese día: del trabajador (propio o de
    una subcontrata) o de la máquina y, del trabajador de una subcontrata, de su empresa."""
    documentos = list(documentos_de(titular))
    faltan = [_texto_falta(documentos, tipo, dia) for tipo in _requeridos(titular, con_obra=True)
              if tipo.bloquea_entrada and _vigente(documentos, tipo, dia) is None]  # fmt: skip
    if isinstance(titular, TrabajadorSubcontrata):
        empresa = titular.subcontrata
        suyos = list(documentos_de(empresa))
        faltan += [f"{_texto_falta(suyos, tipo, dia)} de {empresa}" for tipo in _requeridos(empresa)
                   if tipo.bloquea_entrada and _vigente(suyos, tipo, dia) is None]  # fmt: skip
    return faltan


# ── Altas y bajas ──────────────────────────────────────────────────────────────


@transaction.atomic
def guardar_documento(documento: DocumentoCAE, actor) -> DocumentoCAE:
    if not puede(actor, PARTE_CAE, "crear"):
        raise PermissionDenied
    tipo = documento.tipo
    if (tipo.caduca and tipo.meses_validez and documento.fecha_expedicion
            and not documento.fecha_caducidad):  # fmt: skip
        documento.fecha_caducidad = sumar_meses(documento.fecha_expedicion, tipo.meses_validez)
    documento.modificado_por = actor
    if documento._state.adding:
        documento.creado_por = actor
    documento._history_user = actor
    documento.full_clean()
    documento.save()
    return documento


@transaction.atomic
def borrar_documento(documento: DocumentoCAE, actor):
    if not edita(actor):
        raise PermissionDenied
    documento._history_user = actor
    documento.delete()


def sumar_meses(dia: datetime.date, meses: int) -> datetime.date:
    import calendar

    mes = dia.month - 1 + meses
    anio, mes = dia.year + mes // 12, mes % 12 + 1
    return dia.replace(year=anio, month=mes, day=min(dia.day, calendar.monthrange(anio, mes)[1]))


@transaction.atomic
def guardar_trabajador(trabajador: TrabajadorSubcontrata, actor) -> TrabajadorSubcontrata:
    """Alta o cambio de un trabajador de subcontrata: quien añade documentos CAE y ve todo."""
    if not puede(actor, PARTE_CAE, "crear") or solo_asignadas(actor, PARTE_CAE):
        raise PermissionDenied
    if not trabajador.subcontrata.es_subcontrata:
        raise ValidationError("Ese tercero no es subcontrata.")
    trabajador.modificado_por = actor
    if trabajador._state.adding:
        trabajador.creado_por = actor
    trabajador._history_user = actor
    trabajador.full_clean()
    trabajador.save()
    return trabajador


@transaction.atomic
def guardar(objeto, actor):
    """Tipos, máquinas y plantillas: quien edita la parte CAE."""
    if not edita(actor):
        raise PermissionDenied
    objeto.modificado_por = actor
    if objeto._state.adding:
        objeto.creado_por = actor
    objeto._history_user = actor
    objeto.full_clean()
    objeto.save()
    return objeto


# ── Quién ve qué ───────────────────────────────────────────────────────────────


def personas_visibles(usuario):
    """Todo el personal o, con «solo las asignadas», el asignado a sus obras (hoy o más
    adelante)."""
    from django.db.models import Q

    from estructura.models import Personal
    from personal.models import AsignacionObra

    hoy = timezone.localdate()
    personas = Personal.objects.filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gt=hoy))
    if solo_asignadas(usuario, PARTE_CAE):
        suyas = AsignacionObra.objects.filter(obra__asignados=usuario).filter(
            Q(hasta__isnull=True) | Q(hasta__gte=hoy)).values("personal")  # fmt: skip
        personas = personas.filter(pk__in=suyas)
    return personas.order_by("nombre")


def trabajadores_visibles(usuario):
    """Trabajadores de subcontratas: todos (en activo) o, con «solo las asignadas», los que
    entran en sus obras (hoy o más adelante)."""
    from django.db.models import Q

    from personal.models import AsignacionTrabajadorSubcontrata

    trabajadores = TrabajadorSubcontrata.objects.filter(activo=True).select_related(
        "subcontrata")  # fmt: skip
    if solo_asignadas(usuario, PARTE_CAE):
        hoy = timezone.localdate()
        suyos = AsignacionTrabajadorSubcontrata.objects.filter(obra__asignados=usuario).filter(
            Q(hasta__isnull=True) | Q(hasta__gte=hoy)).values("trabajador")  # fmt: skip
        trabajadores = trabajadores.filter(pk__in=suyos)
    return trabajadores.order_by("nombre")


def ve_titular(usuario, titular) -> bool:
    from estructura.models import Personal

    if not puede(usuario, PARTE_CAE, "ver"):
        return False
    if not solo_asignadas(usuario, PARTE_CAE):
        return True
    if isinstance(titular, TrabajadorSubcontrata):
        return trabajadores_visibles(usuario).filter(pk=titular.pk).exists()
    return isinstance(titular, Personal) and personas_visibles(usuario).filter(
        pk=titular.pk).exists()  # fmt: skip


@dataclass
class FilaPanel:
    titular: object
    semaforo: Semaforo
    tipo: str  # trabajador · trabajador de subcontrata · subcontrata · máquina


def panel(usuario, hoy: datetime.date | None = None) -> list[FilaPanel]:
    """El semáforo de cada trabajador visible (propio o de subcontrata) y, a quien ve todo, de
    cada subcontrata y máquina. Primero los rojos."""
    from personal.models import AsignacionObra
    from terceros.models import Tercero

    from .models import Maquina

    hoy = hoy or timezone.localdate()
    personas = list(personas_visibles(usuario))
    con_obra = set(AsignacionObra.objects.filter(personal__in=personas, desde__lte=hoy).exclude(
        hasta__lt=hoy).values_list("personal_id", flat=True))  # fmt: skip
    documentos = {}
    for d in DocumentoCAE.objects.select_related("tipo"):
        clave = (
            d.personal_id
            and ("p", d.personal_id)
            or d.tercero_id
            and ("t", d.tercero_id)
            or d.maquina_id
            and ("m", d.maquina_id)
            or ("s", d.trabajador_subcontrata_id)
        )
        documentos.setdefault(clave, []).append(d)
    filas = [FilaPanel(p, semaforo(p, hoy, p.pk in con_obra, documentos.get(("p", p.pk), [])),
                       "trabajador") for p in personas]  # fmt: skip
    filas += [
        FilaPanel(
            t,
            semaforo(
                t,
                hoy,
                documentos=documentos.get(("s", t.pk), []),
                documentos_empresa=documentos.get(("t", t.subcontrata_id), []),
            ),
            "trabajador de subcontrata",
        )
        for t in trabajadores_visibles(usuario)
    ]
    if not solo_asignadas(usuario, PARTE_CAE):
        for t in Tercero.objects.filter(es_subcontrata=True, activo=True).order_by(
                "razon_social"):  # fmt: skip
            filas.append(FilaPanel(t, semaforo(t, hoy, documentos=documentos.get(("t", t.pk), [])),
                                   "subcontrata"))  # fmt: skip
        for m in Maquina.objects.filter(activa=True):
            filas.append(FilaPanel(m, semaforo(m, hoy, documentos=documentos.get(("m", m.pk), [])),
                                   "máquina"))  # fmt: skip
    return sorted(filas, key=lambda f: -ORDEN[f.semaforo.color])


# ── Avisos de caducidad (tareas diarias) ───────────────────────────────────────


def caducan(hoy: datetime.date | None = None) -> list[DocumentoCAE]:
    """Los documentos que caducan justo dentro de uno de los días de aviso (30, 15, 7) o que
    caducan hoy."""
    hoy = hoy or timezone.localdate()
    fechas = [hoy + datetime.timedelta(days=d) for d in (*dias_aviso(), 0)]
    return list(DocumentoCAE.objects.filter(fecha_caducidad__in=fechas).select_related(
        "tipo", "personal", "tercero", "maquina", "trabajador_subcontrata").order_by(
        "fecha_caducidad"))  # fmt: skip


def avisos_por_usuario(hoy: datetime.date | None = None) -> dict:
    """{usuario: [documentos]}: a quien lleva toda la CAE (la ve toda y añade documentos),
    todos; a quien solo ve la de sus obras, los de las personas asignadas a ellas. Quien la ve
    toda sin poder añadir documentos no los recibe. Solo usuarios activos con correo."""
    from core.models import Usuario

    documentos = caducan(hoy)
    if not documentos:
        return {}
    avisos = {}
    for usuario in Usuario.objects.filter(is_active=True).exclude(email=""):
        if not puede(usuario, PARTE_CAE, "ver"):
            continue
        if solo_asignadas(usuario, PARTE_CAE):
            suyas = set(personas_visibles(usuario).values_list("pk", flat=True))
            trabajadores = set(trabajadores_visibles(usuario).values_list("pk", flat=True))
            lista = [d for d in documentos if d.personal_id in suyas
                     or d.trabajador_subcontrata_id in trabajadores]  # fmt: skip
        elif not puede(usuario, PARTE_CAE, "crear"):
            continue
        else:
            lista = documentos
        if lista:
            avisos[usuario] = lista
    return avisos


def texto_aviso(documentos, hoy: datetime.date, url_base: str = "") -> str:
    lineas = ["Buenos días. Documentación CAE que caduca:", ""]
    for d in documentos:
        dias = (d.fecha_caducidad - hoy).days
        cuando = "hoy" if dias == 0 else f"en {dias} días"
        lineas.append(f"- {d.tipo} de {d.titular}: caduca {cuando} ({d.fecha_caducidad:%d/%m/%Y})")
    if url_base:
        lineas += ["", f"Panel de la CAE: {url_base.rstrip('/')}/cae/"]
    return "\n".join(lineas)


def enviar_avisos(hoy: datetime.date | None = None, url_base: str = "") -> int:
    from django.core.mail import EmailMessage, get_connection

    from core.correo import remitente

    hoy = hoy or timezone.localdate()
    avisos = avisos_por_usuario(hoy)
    if not avisos:
        return 0
    de = remitente()
    correos = [EmailMessage(subject=f"CAE: {len(lista)} documento{'s' if len(lista) != 1 else ''}"
                                    " por caducar", body=texto_aviso(lista, hoy, url_base),
                            from_email=de, to=[usuario.email])
               for usuario, lista in avisos.items()]  # fmt: skip
    with get_connection() as conexion:
        return conexion.send_messages(correos) or 0
