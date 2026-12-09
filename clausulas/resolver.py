"""Variables de las cláusulas: de dónde sale cada valor y el texto final.

`resolver_clausulas(version)` sustituye las variables de las cláusulas de la versión con los
valores de ahora (condiciones efectivas, empresa y presupuesto) y falla diciendo cuáles faltan.
Al enviar, el texto final se guarda en cada cláusula (`texto_resuelto`) y ya no cambia.
"""

from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import ValidationError

from .models import ClausulaPresupuesto
from .servicios import PATRON


@dataclass
class Valor:
    texto: str | None  # None = falta
    falta: str = ""  # por qué falta y dónde se pone


def _numero(valor: Decimal, decimales: int = 2) -> str:
    """1.234,5 → «1.234,50»; sin decimales si es entero y `decimales` es 0."""
    texto = f"{valor:,.{decimales}f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    return texto


def _corto(valor: Decimal) -> str:
    """8.00 → «8»; 7.50 → «7,5»."""
    texto = f"{valor.normalize():f}"
    return texto.replace(".", ",")


def forma_pago(presupuesto) -> Valor:
    from condiciones.models import BASES_COMPUTO, FORMAS_PAGO, SIN_DIAS_FIJOS
    from condiciones.servicios import resolver_condicion

    forma, _ = resolver_condicion(presupuesto, "forma_pago")
    if not forma:
        return Valor(None, "falta la forma de pago (condiciones de la empresa, del cliente o "
                           "de esta obra)")  # fmt: skip
    if forma == "otra":
        return Valor(None, "la forma de pago es «Otra»: escríbela en la cláusula")
    texto = dict(FORMAS_PAGO)[forma].lower()
    plazo, _ = resolver_condicion(presupuesto, "plazo_pago_dias")
    if plazo:
        texto += f" a {plazo} días"
        base, _ = resolver_condicion(presupuesto, "base_computo")
        if base:
            texto += f" desde la {dict(BASES_COMPUTO)[base].lower()}"
    dias, _ = resolver_condicion(presupuesto, "dias_pago_fijos")
    if dias and dias != SIN_DIAS_FIJOS:
        lista = [d.strip() for d in dias.split(",") if d.strip()]
        juntos = lista[0] if len(lista) == 1 else ", ".join(lista[:-1]) + " y " + lista[-1]
        texto += f", con día{'s' if len(lista) != 1 else ''} de pago {juntos}"
    return Valor(texto)


def valores(presupuesto) -> dict[str, Valor]:
    """El valor de cada variable para este presupuesto (texto listo para la cláusula)."""
    from empresa.models import Empresa
    from presupuestos.valoracion import precio_hora_administracion

    empresa = Empresa.actual()
    salida = {
        "cliente": Valor(presupuesto.cliente.razon_social if presupuesto.cliente_id else None,
                         "falta el cliente del presupuesto"),
        "obra": Valor(presupuesto.obra_prevista_nombre or None,
                      "falta el nombre de la obra prevista (cabecera del presupuesto)"),
        "forma_pago": forma_pago(presupuesto),
    }  # fmt: skip
    if empresa is None:
        falta = "faltan los datos de la empresa (Ajustes → Empresa)"
        salida |= {n: Valor(None, falta) for n in
                   ("jornada_horas", "recargo_festivos", "mes_revision_precios")}  # fmt: skip
    else:
        mes = empresa.get_mes_revision_precios_display() if empresa.mes_revision_precios else None
        salida |= {
            "jornada_horas": Valor(_corto(empresa.jornada_horas)),
            "recargo_festivos": Valor(f"{_corto(empresa.recargo_festivos)} %"),
            "mes_revision_precios": Valor(mes, "falta el mes de revisión de precios (Ajustes → "
                                               "Empresa)"),
        }  # fmt: skip
    precio = precio_hora_administracion(presupuesto).precio
    salida["precio_hora_administracion"] = Valor(
        _numero(precio) if precio is not None else None,
        "falta el precio hora de administración (sin coste hora: calendario y personal en Costes, "
        "o escríbelo en los parámetros del presupuesto)",
    )
    return salida


def resolver(texto: str, tabla: dict[str, Valor]) -> tuple[str, list[str]]:
    """(texto con las variables sustituidas, [variables que faltan]). Las que faltan quedan
    tal cual, entre llaves."""
    faltan = []

    def poner(encontrado):
        nombre = encontrado.group(1)
        valor = tabla.get(nombre)
        if valor is None or valor.texto is None:
            if nombre not in faltan:
                faltan.append(nombre)
            return encontrado.group(0)
        return valor.texto

    return PATRON.sub(poner, texto), faltan


def resolver_clausulas(version, tabla=None) -> list[tuple[ClausulaPresupuesto, str]]:
    """[(cláusula, texto final)] de la versión. Falla si queda alguna variable sin valor, con
    cuáles son y dónde se ponen."""
    tabla = valores(version.presupuesto) if tabla is None else tabla
    resultado, faltan = [], []
    for cp in ClausulaPresupuesto.objects.filter(version=version).select_related("categoria"):
        texto, sin_valor = resolver(cp.texto, tabla)
        faltan += [n for n in sin_valor if n not in faltan]
        resultado.append((cp, texto))
    if faltan:
        raise ValidationError(mensaje_faltan(faltan, tabla))
    return resultado


def mensaje_faltan(faltan, tabla) -> str:
    partes = []
    for nombre in faltan:
        valor = tabla.get(nombre)
        motivo = valor.falta if valor is not None else "variable desconocida"
        partes.append(f"{{{nombre}}}: {motivo}")
    return "Las cláusulas no se pueden completar. " + "; ".join(partes) + "."


def faltan_en(version) -> list[str]:
    """Mensajes de lo que falta para resolver las cláusulas (vacío si nada)."""
    try:
        resolver_clausulas(version)
    except ValidationError as error:
        return error.messages
    return []
