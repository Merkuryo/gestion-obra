"""Estructura de costes: coste hora en tiempo real, cierre mensual y altas.

Las vistas llaman aquí. Las fórmulas están en estructura/calculos.py (sin base de datos); aquí
se leen los datos de una vez y se guardan los cambios con quién y cuándo (historial).
"""

import datetime
import re
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.permisos import puede

from . import calculos
from .models import (
    PARTE_CIERRE,
    CalendarioLaboral,
    CierreMensual,
    DiaNoLaborable,
    GastoEstructura,
    NominaPersonal,
    PeriodoVacaciones,
    Personal,
    RegistroCosteHora,
)

# ── Datos ──────────────────────────────────────────────────────────────────────


def _calendarios():
    """Calendario de la empresa por año: sus días no laborables + los festivos oficiales que le
    aplican; y las fechas de sus periodos de vacaciones colectivas."""
    from empresa.models import Empresa

    from . import calendario

    empresa = Empresa.actual()
    dias, vacaciones = {}, {}
    for dia in DiaNoLaborable.objects.values("calendario_id", "fecha"):
        dias.setdefault(dia["calendario_id"], set()).add(dia["fecha"])
    for periodo in PeriodoVacaciones.objects.values("calendario_id", "desde", "hasta"):
        vacaciones.setdefault(periodo["calendario_id"], []).append((periodo["desde"],
                                                                    periodo["hasta"]))  # fmt: skip
    resultado = {}
    for c in CalendarioLaboral.objects.all():
        oficiales = {f.fecha for f in calendario.festivos_aplicables(c.anio, empresa)}
        resultado[c.anio] = calculos.Calendario(
            anio=c.anio, jornada=c.jornada_horas, dias_vacaciones=c.dias_vacaciones,
            coef_productividad=c.coef_productividad,
            no_laborables=frozenset(dias.get(c.pk, set()) | oficiales),
            vacaciones=calendario.dias_de(vacaciones.get(c.pk, ())),
        )  # fmt: skip
    return resultado


def _personas():
    from personal.models import Ausencia

    from . import calendario

    ausencias = {}
    for a in Ausencia.objects.values_list("personal_id", "desde", "hasta"):
        ausencias.setdefault(a[0], []).append((a[1], a[2]))
    nominas = {}
    for n in NominaPersonal.objects.order_by("vigente_desde").values_list(
        "personal_id", "vigente_desde", "coste_mensual"
    ):
        nominas.setdefault(n[0], []).append((n[1], n[2]))
    return [
        calculos.Persona(nombre=p.nombre, dedicacion=p.dedicacion, alta=p.fecha_alta,
                         baja=p.fecha_baja, nominas=nominas.get(p.pk, []), seccion=p.seccion_id,
                         clave=p.pk, ausencias=calendario.dias_de(ausencias.get(p.pk, ())))
        for p in Personal.objects.all()
    ]  # fmt: skip


def _gastos():
    return [
        calculos.Gasto(importe=g.importe, periodicidad=g.periodicidad, desde=g.vigente_desde,
                       hasta=g.vigente_hasta, prorrateo_meses=g.prorrateo_meses,
                       seccion=g.seccion_id, clave=g.pk, concepto=g.concepto)
        for g in GastoEstructura.objects.all()
    ]  # fmt: skip


class Datos:
    """Todo lo que hace falta para el coste hora, leído una vez."""

    def __init__(self):
        self.calendarios = _calendarios()
        self.personas = _personas()
        self.gastos = _gastos()

    def coste_hora(self, fecha):
        return calculos.coste_hora(fecha, self.calendarios, self.personas, self.gastos)


# ── Coste hora ─────────────────────────────────────────────────────────────────


AVISO_MANUAL = "Coste hora manual: introduce tus costes para calcularlo."


def con_manual(coste: calculos.CosteHora) -> calculos.CosteHora:
    """Sin coste hora calculado (sin calendario o sin productivos), el manual provisional de
    Empresa, si lo hay, con su aviso. En cuanto se puede calcular, manda el calculado."""
    from empresa.models import Empresa

    if coste.coste_hora is None:
        empresa = Empresa.actual()
        if empresa and empresa.coste_hora_manual:
            coste.coste_hora = empresa.coste_hora_manual
            coste.origen = "manual"
            coste.avisos.insert(0, AVISO_MANUAL)
    return coste


def coste_hora_a_fecha(fecha: datetime.date | None = None) -> calculos.CosteHora:
    """Coste hora previsto a una fecha (hoy por defecto) con el personal y los gastos
    registrados para esa fecha, y su desglose (o el manual provisional, si no se puede
    calcular)."""
    return con_manual(Datos().coste_hora(fecha or timezone.localdate()))


CAMBIO_POR_FECHAS = "Cambio por fechas (altas, bajas o gastos que empiezan o terminan)"


def coste_hora_vigente(motivo: str = "", usuario=None) -> calculos.CosteHora:
    """El coste hora vigente: el de este momento, con el personal y los gastos registrados.
    Es el que se usa para presupuestar. Si ha cambiado desde el último registrado, queda en el
    historial con su motivo (sin motivo: ha llegado la fecha de un alta, una baja o un gasto)."""
    coste = coste_hora_a_fecha(timezone.localdate())
    ultimo = RegistroCosteHora.objects.first()
    if coste.origen == "manual" and not motivo:
        motivo = "Coste hora manual provisional de Empresa"
    if ultimo is None or ultimo.coste_hora != coste.coste_hora:
        if ultimo is not None or coste.coste_hora is not None:
            RegistroCosteHora.objects.create(
                coste_hora=coste.coste_hora, desglose=coste.desglose(),
                motivo=(motivo or CAMBIO_POR_FECHAS)[:255], creado_por=usuario,
                modificado_por=usuario,
            )  # fmt: skip
            # La mano de obra propia del banco va siempre al coste hora vigente.
            from catalogos.servicios import actualizar_mano_obra_propia

            actualizar_mano_obra_propia(coste.coste_hora, usuario)
    return coste


def ultimo_cierre():
    return CierreMensual.objects.filter(estado=CierreMensual.CERRADO).first()


def aviso_desviacion(coste: calculos.CosteHora) -> str | None:
    """Aviso si el coste hora vigente difiere del real del último mes cerrado más del umbral
    de Empresa."""
    from empresa.models import Empresa

    cierre = ultimo_cierre()
    if coste.coste_hora is None or cierre is None or not cierre.coste_hora_real:
        return None
    empresa = Empresa.actual()
    umbral = empresa.umbral_aviso_coste_hora if empresa else Decimal("15")
    diferencia = calculos.desviacion(coste.coste_hora, cierre.coste_hora_real)
    if diferencia is not None and abs(diferencia) > umbral:
        return (
            f"El coste hora vigente difiere un {_pct(diferencia)} del real de {cierre} "
            f"({_euros(cierre.coste_hora_real)} €/h); el umbral es {_pct(umbral)}."
        )
    return None


def evolucion(meses: int = 12, hoy: datetime.date | None = None):
    """[(primer día del mes, coste hora previsto ese día, cierre del mes o None)], del más
    antiguo al de este mes."""
    hoy = hoy or timezone.localdate()
    datos = Datos()
    cierres = {(c.anio, c.mes): c for c in CierreMensual.objects.all()}
    filas = []
    anio, mes = hoy.year, hoy.month
    for _ in range(meses):
        dia = datetime.date(anio, mes, 1)
        filas.append((dia, datos.coste_hora(dia).coste_hora, cierres.get((anio, mes))))
        anio, mes = (anio, mes - 1) if mes > 1 else (anio - 1, 12)
    return list(reversed(filas))


def _euros(valor):
    from django.utils.formats import number_format

    return number_format(valor, 2, use_l10n=True, force_grouping=True)


def _pct(valor):
    return f"{_euros(abs(valor))} %"


# ── Altas y cambios ────────────────────────────────────────────────────────────


def _guardar(objeto, usuario):
    if objeto._state.adding:
        objeto.creado_por = usuario
    objeto.modificado_por = usuario
    objeto.full_clean()
    objeto.save()
    return objeto


@transaction.atomic
def guardar_gasto(gasto: GastoEstructura, usuario) -> GastoEstructura:
    if gasto.vigente_hasta and gasto.vigente_hasta < gasto.vigente_desde:
        raise ValidationError({"vigente_hasta": "La fecha final es anterior a la inicial."})
    if gasto.periodicidad != GastoEstructura.PUNTUAL:
        gasto.prorrateo_meses = 1
    accion = "alta" if gasto._state.adding else "cambio"
    _guardar(gasto, usuario)
    coste_hora_vigente(f"Gasto de estructura «{gasto.concepto}»: {accion}", usuario)
    return gasto


@transaction.atomic
def guardar_personal(persona: Personal, usuario, coste_mensual=None) -> Personal:
    """Alta o cambio de una persona. En el alta, `coste_mensual` es su primera nómina, desde
    la fecha de incorporación."""
    if persona.tipo == Personal.MIXTO and persona.pct_obra is None:
        raise ValidationError({"pct_obra": "Indica qué parte de su tiempo trabaja en obra."})
    if persona.tipo != Personal.MIXTO:
        persona.pct_obra = None
    if persona.fecha_baja and persona.fecha_baja <= persona.fecha_alta:
        raise ValidationError({"fecha_baja": "La baja tiene que ser posterior a la incorporación."})
    alta = persona._state.adding
    _guardar(persona, usuario)
    if alta and coste_mensual is not None:
        cambiar_nomina(persona, persona.fecha_alta, coste_mensual, usuario, registrar=False)
    if alta:
        motivo = f"Alta de {persona} ({persona.get_tipo_display().lower()})"
    elif persona.fecha_baja:
        motivo = f"Baja de {persona} el {persona.fecha_baja:%d/%m/%Y}"
    else:
        motivo = f"Cambio en la ficha de {persona}"
    coste_hora_vigente(motivo, usuario)
    return persona


@transaction.atomic
def cambiar_nomina(
    persona: Personal, desde: datetime.date, coste_mensual: Decimal, usuario, registrar=True
):
    """Nuevo coste mensual desde una fecha (si ya había uno desde ese día, se cambia)."""
    if desde < persona.fecha_alta:
        raise ValidationError("La nómina no puede empezar antes de la incorporación.")
    nomina = NominaPersonal.objects.filter(personal=persona, vigente_desde=desde).first()
    nomina = nomina or NominaPersonal(personal=persona, vigente_desde=desde)
    nomina.coste_mensual = coste_mensual
    _guardar(nomina, usuario)
    if registrar:
        coste_hora_vigente(f"Nómina de {persona} desde el {desde:%d/%m/%Y}", usuario)
    return nomina


TIPOS_DIA = {"nacional": DiaNoLaborable.NACIONAL, "autonómico": DiaNoLaborable.AUTONOMICO,
             "autonomico": DiaNoLaborable.AUTONOMICO, "local": DiaNoLaborable.LOCAL,
             "empresa": DiaNoLaborable.EMPRESA}  # fmt: skip
LINEA_DIA = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*(.*)$")


def leer_dias(texto: str, anio: int):
    """«dd/mm/aaaa [nacional|autonómico|local|empresa] descripción», uno por línea →
    [(fecha, tipo, descripción)]. Errores con el número de línea."""
    dias, errores, vistas = [], [], set()
    for numero, linea in enumerate(texto.splitlines(), 1):
        if not linea.strip():
            continue
        encontrado = LINEA_DIA.match(linea)
        try:
            dia, mes, an = (int(x) for x in encontrado.groups()[:3]) if encontrado else (0, 0, 0)
            fecha = datetime.date(an, mes, dia)
        except ValueError:
            errores.append(f"Línea {numero}: «{linea.strip()}» no empieza por una fecha válida.")
            continue
        if fecha.year != anio:
            errores.append(f"Línea {numero}: {fecha:%d/%m/%Y} no es de {anio}.")
            continue
        if fecha in vistas:
            errores.append(f"Línea {numero}: {fecha:%d/%m/%Y} está repetida.")
            continue
        vistas.add(fecha)
        resto = encontrado.group(4).strip()
        palabra = resto.split(" ", 1)[0].lower() if resto else ""
        tipo = TIPOS_DIA.get(palabra, DiaNoLaborable.NACIONAL)
        if palabra in TIPOS_DIA:
            resto = resto[len(palabra) :].strip()
        dias.append((fecha, tipo, resto[:100]))
    if errores:
        raise ValidationError({"dias": errores})
    return dias


def texto_dias(calendario: CalendarioLaboral) -> str:
    nombres = {v: k for k, v in TIPOS_DIA.items() if k != "autonomico"}
    return "\n".join(f"{d.fecha:%d/%m/%Y} {nombres[d.tipo]} {d.descripcion}".strip()
                     for d in calendario.dias_no_laborables.all())  # fmt: skip


@transaction.atomic
def guardar_calendario(calendario: CalendarioLaboral, dias_texto: str, usuario,
                       vacaciones_texto: str | None = None):  # fmt: skip
    """Guarda el calendario y deja sus días no laborables (y, si se dan, sus periodos de
    vacaciones colectivas) como dicen los textos."""
    from . import calendario as calendario_empresa

    dias = leer_dias(dias_texto, calendario.anio)
    if vacaciones_texto is not None:
        calendario_empresa.leer_periodos(vacaciones_texto, calendario.anio)  # errores, antes
    _guardar(calendario, usuario)
    if vacaciones_texto is not None:
        calendario_empresa.guardar_periodos(calendario, vacaciones_texto, usuario)
    nuevos = {fecha: (tipo, descripcion) for fecha, tipo, descripcion in dias}
    for dia in calendario.dias_no_laborables.all():
        if dia.fecha not in nuevos:
            dia.delete()
        else:
            tipo, descripcion = nuevos.pop(dia.fecha)
            if (dia.tipo, dia.descripcion) != (tipo, descripcion):
                dia.tipo, dia.descripcion = tipo, descripcion
                _guardar(dia, usuario)
    for fecha, (tipo, descripcion) in nuevos.items():
        _guardar(DiaNoLaborable(calendario=calendario, fecha=fecha, tipo=tipo,
                                descripcion=descripcion), usuario)  # fmt: skip
    coste_hora_vigente(f"{calendario}", usuario)
    return calendario


# ── Cierre mensual ─────────────────────────────────────────────────────────────

CAMPOS_CIERRE = ("dias_laborables", "jornada", "operarios_productivos", "personas_estructura",
                 "nominas_productivas", "nominas_estructura", "gastos_estructura",
                 "horas_teoricas", "horas_efectivas", "pct_horas_efectivas", "coste_hora_real",
                 "coste_hora_previsto", "desviacion_pct", "por_seccion", "con_ausencias",
                 "dias_ausencia")  # fmt: skip


def _umbral():
    from empresa.models import Empresa

    empresa = Empresa.actual()
    return empresa.umbral_aviso_coste_hora if empresa else Decimal("15")


@transaction.atomic
def proponer_cierre(anio: int, mes: int, usuario, otros_costes=None, nota=None) -> CierreMensual:
    """Calcula (o recalcula) los costes reales del mes con lo registrado y los deja en el
    cierre, abierto. Un mes cerrado no se recalcula."""
    hoy = timezone.localdate()
    if (anio, mes) > (hoy.year, hoy.month):
        raise ValidationError("No se puede cerrar un mes que aún no ha empezado.")
    cierre = CierreMensual.objects.select_for_update().filter(anio=anio, mes=mes).first()
    cierre = cierre or CierreMensual(anio=anio, mes=mes)
    if cierre.cerrado:
        raise ValidationError(f"{cierre} ya está cerrado: reábrelo para recalcularlo.")
    if otros_costes is not None:
        cierre.otros_costes = otros_costes
    if nota is not None:
        cierre.nota_otros_costes = nota
    datos = Datos()
    calculo = calculos.cierre(anio, mes, datos.calendarios, datos.personas, datos.gastos,
                              cierre.otros_costes)  # fmt: skip
    for campo in CAMPOS_CIERRE:
        setattr(cierre, campo, getattr(calculo, campo))
    cierre.aviso_desviacion = bool(calculo.desviacion_pct is not None
                                   and abs(calculo.desviacion_pct) > _umbral())  # fmt: skip
    cierre._avisos = calculo.avisos
    return _guardar(cierre, usuario)


def avisos_cierre(cierre: CierreMensual) -> list[str]:
    """Avisos que se ven en la pantalla del cierre (no se guardan con él)."""
    calendario = CalendarioLaboral.objects.filter(anio=cierre.anio).first()
    if calendario and not calendario.periodos_vacaciones.exists():
        return [calculos.SIN_VACACIONES]
    return []


def puede_cerrar(usuario) -> bool:
    return puede(usuario, PARTE_CIERRE, "aprobar")


@transaction.atomic
def cerrar_mes(cierre: CierreMensual, usuario) -> CierreMensual:
    """Cierra el mes (Gerencia): fija el coste real y la desviación. Antes se recalcula con
    los últimos datos."""
    if not puede_cerrar(usuario):
        raise ValidationError("Solo Gerencia puede cerrar el mes.")
    hoy = timezone.localdate()
    if (cierre.anio, cierre.mes) >= (hoy.year, hoy.month):
        raise ValidationError("El mes aún no ha terminado.")
    cierre = proponer_cierre(cierre.anio, cierre.mes, usuario)
    if cierre.coste_hora_real is None:
        raise ValidationError("Sin coste hora real (falta el calendario o el personal "
                              "productivo): no se puede cerrar.")  # fmt: skip
    cierre.estado = CierreMensual.CERRADO
    cierre.cerrado_por, cierre.cerrado_en = usuario, timezone.now()
    cierre.motivo_reapertura = ""
    return _guardar(cierre, usuario)


@transaction.atomic
def reabrir_mes(cierre: CierreMensual, usuario, motivo: str) -> CierreMensual:
    if not puede_cerrar(usuario):
        raise ValidationError("Solo Gerencia puede reabrir un mes cerrado.")
    if not cierre.cerrado:
        raise ValidationError("El mes no está cerrado.")
    if not (motivo or "").strip():
        raise ValidationError("Indica el motivo de la reapertura.")
    cierre.estado = CierreMensual.REABIERTO
    cierre.motivo_reapertura = motivo.strip()[:255]
    cierre._change_reason = f"Reabierto: {cierre.motivo_reapertura}"
    return _guardar(cierre, usuario)
