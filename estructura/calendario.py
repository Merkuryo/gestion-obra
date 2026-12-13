"""Calendario laboral de la empresa: festivos oficiales que le aplican y vacaciones colectivas.

- **Festivos oficiales** (`FestivoOficial`), en tres niveles: nacionales, autonómicos (por
  comunidad) y locales (por municipio). Se cargan cada año pegando una lista y se corrigen a
  mano en la misma lista.
- **Calendario de la empresa** de un año = sus días no laborables escritos a mano (cierres y
  festivos) + los festivos oficiales que le aplican + sus periodos de vacaciones colectivas +
  la jornada. Los festivos locales que cuentan son los del municipio de la empresa.
- **Vacaciones:** las del año se descuentan de las horas productivas caigan donde caigan (días
  por convenio). Los periodos colectivos, en cualquier mes y tantos como haga falta, solo dicen
  en qué meses caen, para el cierre mensual.
"""

import datetime
import re
import unicodedata

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import CalendarioLaboral, FestivoOficial, PeriodoVacaciones

FECHA = r"(\d{1,2})/(\d{1,2})/(\d{4})"
LINEA_PERIODO = re.compile(rf"^\s*{FECHA}(?:\s*(?:-|a|al|hasta)\s*{FECHA})?\s*(.*)$")
LINEA_FESTIVO = re.compile(rf"^\s*{FECHA}\s+(\S+)\s*(.*)$")
AMBITOS = {"nacional": FestivoOficial.NACIONAL, "autonómico": FestivoOficial.AUTONOMICO,
           "autonomico": FestivoOficial.AUTONOMICO, "local": FestivoOficial.LOCAL}  # fmt: skip


def normalizar(texto: str) -> str:
    """Para comparar nombres de lugar: sin tildes, mayúsculas ni espacios de más."""
    texto = unicodedata.normalize("NFKD", texto or "")
    return " ".join("".join(c for c in texto if not unicodedata.combining(c)).lower().split())


def _fecha(dia, mes, anio):
    try:
        return datetime.date(int(anio), int(mes), int(dia))
    except ValueError:
        return None


def _comunidad(texto: str) -> str | None:
    """La clave de la comunidad autónoma por su nombre o su clave (sin tildes ni mayúsculas)."""
    from empresa.models import COMUNIDADES

    buscado = normalizar(texto)
    for clave, nombre in COMUNIDADES:
        if buscado in (clave.replace("_", " "), normalizar(nombre), clave):
            return clave
    return None


# ── Festivos oficiales ─────────────────────────────────────────────────────────


def leer_festivos(texto: str, anio: int):
    """Una línea por festivo: «dd/mm/aaaa nacional Descripción», «dd/mm/aaaa autonómico
    Comunidad | Descripción» o «dd/mm/aaaa local Municipio | Descripción» →
    [(fecha, ámbito, comunidad, municipio, descripción)]. Errores con el número de línea."""
    festivos, errores, vistos = [], [], set()
    for numero, linea in enumerate(texto.splitlines(), 1):
        if not linea.strip():
            continue
        encontrado = LINEA_FESTIVO.match(linea)
        fecha = _fecha(*encontrado.groups()[:3]) if encontrado else None
        if fecha is None:
            errores.append(f"Línea {numero}: «{linea.strip()}» no empieza por una fecha válida.")
            continue
        if fecha.year != anio:
            errores.append(f"Línea {numero}: {fecha:%d/%m/%Y} no es de {anio}.")
            continue
        ambito = AMBITOS.get(encontrado.group(4).lower())
        if ambito is None:
            errores.append(f"Línea {numero}: el ámbito ha de ser nacional, autonómico o local.")
            continue
        resto, comunidad, municipio = encontrado.group(5).strip(), "", ""
        if ambito != FestivoOficial.NACIONAL:
            lugar, _, resto = (p.strip() for p in resto.partition("|"))
            if not lugar:
                errores.append(f"Línea {numero}: falta la comunidad o el municipio antes de «|».")
                continue
            if ambito == FestivoOficial.AUTONOMICO:
                comunidad = _comunidad(lugar)
                if comunidad is None:
                    errores.append(f"Línea {numero}: «{lugar}» no es una comunidad autónoma.")
                    continue
            else:
                municipio = lugar[:100]
        clave = (fecha, ambito, comunidad, normalizar(municipio))
        if clave in vistos:
            errores.append(f"Línea {numero}: {fecha:%d/%m/%Y} está repetido.")
            continue
        vistos.add(clave)
        festivos.append((fecha, ambito, comunidad, municipio, resto[:100]))
    if errores:
        raise ValidationError({"festivos": errores})
    return festivos


def festivos_del_anio(anio: int):
    return FestivoOficial.objects.filter(fecha__year=anio)


def texto_festivos(anio: int) -> str:
    from empresa.models import COMUNIDADES

    nombres = dict(COMUNIDADES)
    lineas = []
    for f in festivos_del_anio(anio):
        if f.ambito == FestivoOficial.NACIONAL:
            lineas.append(f"{f.fecha:%d/%m/%Y} nacional {f.descripcion}".strip())
        else:
            lugar = nombres.get(f.comunidad, f.comunidad) if f.comunidad else f.municipio
            ambito = "autonómico" if f.ambito == FestivoOficial.AUTONOMICO else "local"
            lineas.append(f"{f.fecha:%d/%m/%Y} {ambito} {lugar} | {f.descripcion}".rstrip(" |"))
    return "\n".join(lineas)


@transaction.atomic
def guardar_festivos(anio: int, texto: str, usuario):
    """Deja los festivos oficiales del año como dice la lista (con historial)."""
    from . import servicios

    nuevos = {(f, a, c, normalizar(m)): (m, d) for f, a, c, m, d in leer_festivos(texto, anio)}
    for festivo in festivos_del_anio(anio):
        clave = (festivo.fecha, festivo.ambito, festivo.comunidad, normalizar(festivo.municipio))
        if clave not in nuevos:
            festivo._history_user = usuario
            festivo.delete()
            continue
        municipio, descripcion = nuevos.pop(clave)
        if (festivo.municipio, festivo.descripcion) != (municipio, descripcion):
            festivo.municipio, festivo.descripcion = municipio, descripcion
            servicios._guardar(festivo, usuario)
    for (fecha, ambito, comunidad, _), (municipio, descripcion) in nuevos.items():
        servicios._guardar(FestivoOficial(fecha=fecha, ambito=ambito, comunidad=comunidad,
                                          municipio=municipio, descripcion=descripcion),
                           usuario)  # fmt: skip
    if CalendarioLaboral.objects.filter(anio=anio).exists():
        servicios.coste_hora_vigente(f"Festivos oficiales de {anio}", usuario)


def festivos_aplicables(anio: int, empresa=None) -> list:
    """Los festivos oficiales del año que aplican a la empresa: los nacionales, los de su
    comunidad autónoma y los locales de su municipio (su población)."""
    from empresa.models import Empresa

    empresa = empresa if empresa is not None else Empresa.actual()
    comunidad = empresa.comunidad_autonoma if empresa else ""
    municipio = normalizar(empresa.poblacion) if empresa else ""
    return [f for f in festivos_del_anio(anio)
            if f.ambito == FestivoOficial.NACIONAL
            or (f.ambito == FestivoOficial.AUTONOMICO and comunidad and f.comunidad == comunidad)
            or (f.ambito == FestivoOficial.LOCAL and municipio
                and normalizar(f.municipio) == municipio)]  # fmt: skip


# ── Vacaciones colectivas ──────────────────────────────────────────────────────


def leer_periodos(texto: str, anio: int):
    """«dd/mm/aaaa-dd/mm/aaaa descripción» (o una sola fecha), uno por línea →
    [(desde, hasta, descripción)], sin solaparse. Errores con el número de línea."""
    periodos, errores = [], []
    for numero, linea in enumerate(texto.splitlines(), 1):
        if not linea.strip():
            continue
        encontrado = LINEA_PERIODO.match(linea)
        desde = _fecha(*encontrado.groups()[:3]) if encontrado else None
        hasta = _fecha(*encontrado.groups()[3:6]) if encontrado and encontrado.group(4) else desde
        if desde is None or hasta is None:
            errores.append(f"Línea {numero}: «{linea.strip()}» no empieza por una fecha o un "
                           "periodo válido (dd/mm/aaaa-dd/mm/aaaa).")  # fmt: skip
            continue
        if desde.year != anio or hasta.year != anio:
            errores.append(f"Línea {numero}: el periodo ha de ser de {anio}.")
            continue
        if hasta < desde:
            errores.append(f"Línea {numero}: termina antes de empezar.")
            continue
        if any(desde <= h and d <= hasta for d, h, _ in periodos):
            errores.append(f"Línea {numero}: se solapa con otro periodo.")
            continue
        periodos.append((desde, hasta, encontrado.group(7).strip()[:100]))
    if errores:
        raise ValidationError({"vacaciones": errores})
    return sorted(periodos)


def texto_periodos(calendario: CalendarioLaboral) -> str:
    lineas = []
    for p in calendario.periodos_vacaciones.all():
        fechas = (f"{p.desde:%d/%m/%Y}" if p.desde == p.hasta
                  else f"{p.desde:%d/%m/%Y}-{p.hasta:%d/%m/%Y}")  # fmt: skip
        lineas.append(f"{fechas} {p.descripcion}".strip())
    return "\n".join(lineas)


def guardar_periodos(calendario: CalendarioLaboral, texto: str, usuario):
    from . import servicios

    nuevos = {(d, h): texto for d, h, texto in leer_periodos(texto, calendario.anio)}
    for periodo in calendario.periodos_vacaciones.all():
        clave = (periodo.desde, periodo.hasta)
        if clave not in nuevos:
            periodo._history_user = usuario
            periodo.delete()
        elif periodo.descripcion != nuevos[clave]:
            periodo.descripcion = nuevos.pop(clave)
            servicios._guardar(periodo, usuario)
        else:
            nuevos.pop(clave)
    for (desde, hasta), descripcion in nuevos.items():
        servicios._guardar(PeriodoVacaciones(calendario=calendario, desde=desde, hasta=hasta,
                                             descripcion=descripcion), usuario)  # fmt: skip


def dias_de(periodos) -> frozenset:
    """Las fechas de unos periodos (desde, hasta)."""
    dias = set()
    for desde, hasta in periodos:
        dia = desde
        while dia <= hasta:
            dias.add(dia)
            dia += datetime.timedelta(days=1)
    return frozenset(dias)
