"""Condición efectiva y de dónde viene: obra (prevista, en el presupuesto) → cliente →
empresa. Cada nivel hereda del anterior salvo que tenga una condición especial (valor no
vacío)."""

import re
from dataclasses import dataclass

from .models import CAMPOS, SIN_DIAS_FIJOS, Condiciones

EMPRESA, CLIENTE, OBRA = "empresa", "cliente", "obra"
NOMBRES_ORIGEN = {EMPRESA: "de la empresa", CLIENTE: "del cliente", OBRA: "especial de la obra"}


def _vacio(valor) -> bool:
    return valor is None or valor == ""


def cadena(objeto) -> list:
    """[(origen, objeto)] del nivel más concreto al más general."""
    from empresa.models import Empresa
    from obras.models import Obra
    from presupuestos.models import Presupuesto
    from terceros.models import Tercero

    niveles = []
    if isinstance(objeto, Obra | Presupuesto):
        niveles.append((OBRA, objeto))
        objeto = objeto.cliente if objeto.cliente_id else None
    if isinstance(objeto, Tercero):
        niveles.append((CLIENTE, objeto))
    niveles.append((EMPRESA, Empresa.actual()))
    return [(origen, o) for origen, o in niveles if o is not None]


def resolver_condicion(objeto, campo: str, niveles=None):
    """(valor, origen) de la condición: el del nivel más concreto que la tenga. Origen
    "empresa", "cliente" u "obra"; ("" , "") si nadie la ha definido. `niveles`: la `cadena`
    ya calculada (para no leerla otra vez en cada campo)."""
    if campo not in CAMPOS:
        raise ValueError(f"No es una condición: {campo}")
    for origen, nivel in cadena(objeto) if niveles is None else niveles:
        valor = getattr(nivel, campo)
        if not _vacio(valor):
            return valor, origen
    return None, ""


@dataclass
class CondicionEfectiva:
    campo: str
    etiqueta: str
    valor: object
    texto: str
    origen: str
    aviso: str = ""

    @property
    def texto_origen(self):
        return NOMBRES_ORIGEN.get(self.origen, "sin definir")


def _texto(campo, valor) -> str:
    if _vacio(valor):
        return "—"
    field = Condiciones._meta.get_field(campo)
    if field.choices:
        return dict(field.choices).get(valor, str(valor))
    if campo == "dias_pago_fijos":
        return "ninguno" if valor == SIN_DIAS_FIJOS else valor.replace(",", ", ")
    if campo == "pct_retencion_garantia":
        return f"{valor:.2f}".replace(".", ",").rstrip("0").rstrip(",") + " %"
    if campo == "plazo_pago_dias":
        return f"{valor} días"
    if campo == "meses_devolucion_retencion":
        return f"{valor} {'mes' if valor == 1 else 'meses'}"
    return str(valor)


def condiciones_efectivas(objeto) -> list[CondicionEfectiva]:
    """Todas las condiciones del objeto con su valor efectivo, de dónde viene y los avisos
    (plazo de pago por encima del máximo configurado en la empresa)."""
    from empresa.models import Empresa

    niveles = cadena(objeto)
    empresa = next((n for o, n in niveles if o == EMPRESA), None) or Empresa.actual()
    salida = []
    for campo in CAMPOS:
        valor, origen = resolver_condicion(objeto, campo, niveles)
        efectiva = CondicionEfectiva(campo, Condiciones._meta.get_field(campo).verbose_name,
                                     valor, _texto(campo, valor), origen)  # fmt: skip
        maximo = empresa.dias_aviso_pago if empresa else None
        if campo == "plazo_pago_dias" and valor and maximo and valor > maximo:
            efectiva.aviso = f"Supera el plazo máximo de pago configurado ({maximo} días)."
        salida.append(efectiva)
    return salida


def heredada(objeto, campo, niveles=None):
    """(valor, origen) que tendría el campo si el objeto no tuviera condición especial: la del
    nivel siguiente (para enseñar «hereda: …» en los formularios)."""
    niveles = (cadena(objeto) if niveles is None else niveles)[1:]
    for origen, nivel in niveles:
        valor = getattr(nivel, campo)
        if not _vacio(valor):
            return valor, origen
    return None, ""


def normalizar_dias_fijos(texto: str) -> str:
    """«10 y 25», «10, 25», «25,10» → «10,25»; «ninguno» se queda; vacío = hereda.
    ValueError si hay algo que no es un día del mes."""
    texto = (texto or "").strip().lower()
    if not texto:
        return ""
    if texto in (SIN_DIAS_FIJOS, "ninguna", "no", "sin"):
        return SIN_DIAS_FIJOS
    partes = [p for p in re.split(r"[\s,;y/]+", texto) if p]
    if not all(p.isdigit() and 1 <= int(p) <= 31 for p in partes):
        raise ValueError(
            "Escribe días del mes del 1 al 31 separados por comas (10, 25) o «ninguno»."
        )
    return ",".join(str(d) for d in sorted({int(p) for p in partes}))


def fecha_vencimiento(fecha, plazo_dias, dias_fijos: str = ""):
    """Fecha + plazo y, con días de pago fijos («10,25»), el siguiente de esos días (si el mes
    no lo tiene, su último día). Sin plazo, la misma fecha."""
    import calendar
    import datetime

    dia = fecha + datetime.timedelta(days=plazo_dias or 0)
    dias = [int(d) for d in (dias_fijos or "").split(",") if d.strip().isdigit()]
    if not dias:
        return dia
    anio, mes = dia.year, dia.month
    for _ in range(3):
        ultimo = calendar.monthrange(anio, mes)[1]
        for d in sorted(dias):
            candidato = datetime.date(anio, mes, min(d, ultimo))
            if candidato >= dia:
                return candidato
        anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    return dia
