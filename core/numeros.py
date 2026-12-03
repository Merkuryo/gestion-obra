"""Números escritos a mano, en formato de España, sea cual sea el idioma del navegador. Sin
Django.

- La coma es siempre el decimal: «12,5».
- El punto, como decimal, solo si no puede ser de miles: «12.5», «0.125», «2.7100».
- Los miles con punto, al pegar: «1.234,56», «1.234.567».
- «1.234» es ambiguo (¿mil doscientos o uno con dos?): se pide que se escriba con coma o sin
  punto. Lo mismo «1,234.56» (formato inglés).
- Se admiten espacios, «€» y «%» alrededor: «12,5 %», «1.234,56 €».
"""

import re
from decimal import Decimal, InvalidOperation

NO_SE_ENTIENDE = "No se entiende el número «{}»: escríbelo con coma decimal, como 12,5 o 1.234,56."
AMBIGUO = "«{}» puede ser {} o {}: escríbelo con coma decimal ({}) o sin el punto ({})."
_MILES = re.compile(r"^\d{1,3}(\.\d{3})+$")


def leer_numero(texto) -> Decimal | None:
    """El número de un texto (None si está vacío). ValueError con el motivo, en español, si no
    se entiende."""
    if texto is None:
        return None
    original = str(texto).strip()
    limpio = re.sub(r"[\s  €%]", "", original)
    if not limpio:
        return None
    signo = ""
    if limpio[0] in "+-":
        signo, limpio = ("-" if limpio[0] == "-" else ""), limpio[1:]
    if not re.fullmatch(r"[\d.,]+", limpio) or not re.search(r"\d", limpio):
        raise ValueError(NO_SE_ENTIENDE.format(original))
    comas, puntos = limpio.count(","), limpio.count(".")
    if comas > 1:
        raise ValueError(NO_SE_ENTIENDE.format(original))
    if comas == 1:
        entera, decimal = limpio.split(",")
        if puntos:  # «1.234,56»: los puntos son de miles
            if not _MILES.fullmatch(entera):
                raise ValueError(NO_SE_ENTIENDE.format(original))
            entera = entera.replace(".", "")
        numero = f"{entera or '0'}.{decimal or '0'}"
    elif puntos > 1:  # «1.234.567»
        if not _MILES.fullmatch(limpio):
            raise ValueError(NO_SE_ENTIENDE.format(original))
        numero = limpio.replace(".", "")
    elif puntos == 1:
        entera, decimal = limpio.split(".")
        if len(decimal) == 3 and entera not in ("", "0") and len(entera) <= 3:
            como_decimal = f"{entera},{decimal}"
            como_miles = f"{entera}{decimal}"
            raise ValueError(AMBIGUO.format(original, como_decimal, como_miles, como_decimal,
                                            como_miles))  # fmt: skip
        numero = f"{entera or '0'}.{decimal or '0'}"
    else:
        numero = limpio
    try:
        return Decimal(signo + numero)
    except InvalidOperation as error:
        raise ValueError(NO_SE_ENTIENDE.format(original)) from error


def numero_o_none(texto) -> Decimal | None:
    """Como `leer_numero`, pero None si no se entiende (para filtros de búsqueda)."""
    try:
        return leer_numero(texto)
    except ValueError:
        return None


def para_editar(valor) -> str:
    """Un número tal como se ve en un campo para editarlo: con coma decimal y sin miles
    («1234,5600»), para que al volver a guardar se lea igual."""
    if valor is None or valor == "":
        return ""
    if isinstance(valor, (Decimal, int, float)):
        texto = format(Decimal(str(valor)), "f")
        return texto.replace(".", ",")
    return str(valor)


def guardado_para_editar(texto) -> str:
    """Un número guardado como texto con punto decimal («572.54», como se guarda en un campo
    JSON) tal como se edita en un campo («572,54»). `para_editar` deja los textos como
    vienen porque pueden ser lo que escribió el usuario."""
    if texto is None or texto == "":
        return ""
    try:
        return para_editar(Decimal(str(texto)))
    except InvalidOperation:
        return str(texto)
