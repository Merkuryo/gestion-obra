"""Lectura del campo JSON con las filas de un formulario largo (static/componentes/
envio-por-filas.js): {clave de la fila: {campo: valor}}. Sirve para las vistas previas de
importación, que tienen miles de campos y pasarían del límite de campos por petición."""

import json

from django.core.exceptions import ValidationError

MAX_FILAS = 20000
MAX_CLAVE = 200
MAX_CAMPO = 40
MAX_VALOR = 1000


def filas_de_peticion(datos, nombre="filas", *, max_valor=MAX_VALOR) -> dict | None:
    """{clave: {campo: texto}} del campo `nombre`, o None si no viene. Comprueba que sea un
    objeto de objetos con textos y recorta lo que pase de largo (cada valor, a `max_valor`
    caracteres); si no lo es, ValidationError."""
    if nombre not in datos:
        return None
    try:
        filas = json.loads(datos.get(nombre) or "{}")
    except ValueError as error:
        raise ValidationError("Los cambios enviados no se entienden.") from error
    if not isinstance(filas, dict) or len(filas) > MAX_FILAS:
        raise ValidationError("Los cambios enviados no se entienden.")
    salida = {}
    for clave, campos in filas.items():
        if not isinstance(campos, dict) or len(clave) > MAX_CLAVE:
            raise ValidationError("Los cambios enviados no se entienden.")
        salida[clave] = {
            str(campo)[:MAX_CAMPO]: valor[:max_valor]
            for campo, valor in campos.items()
            if isinstance(valor, str)
        }
    return salida
