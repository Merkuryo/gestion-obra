"""Lectura del campo JSON con las filas de un formulario largo."""

import json

import pytest
from django.core.exceptions import ValidationError

from core.envio import MAX_VALOR, filas_de_peticion


def test_filas_de_peticion():
    assert filas_de_peticion({}, "filas") is None
    assert filas_de_peticion({"filas": ""}, "filas") == {}
    datos = {"filas": json.dumps({"3": {"accion": "omitir", "nombre": "x" * 2000, "n": 5}})}
    filas = filas_de_peticion(datos, "filas")
    assert filas == {"3": {"accion": "omitir", "nombre": "x" * MAX_VALOR}}  # sin el número


@pytest.mark.parametrize("malo", ["no es json", "[1, 2]", '{"3": "crear"}', '"texto"',
                                  json.dumps({"x" * 300: {}})])  # fmt: skip
def test_filas_de_peticion_no_validas(malo):
    with pytest.raises(ValidationError, match="no se entienden"):
        filas_de_peticion({"filas": malo}, "filas")
