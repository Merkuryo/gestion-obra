import datetime
from decimal import Decimal

import pytest

from estructura import servicios as servicios_estructura
from estructura.models import CalendarioLaboral, Personal

D = Decimal
ALTA = datetime.date(2026, 1, 1)


@pytest.fixture
def calendario(empresa, gerente):
    """Calendario de 2026 con 22 días de vacaciones y las colectivas del 3 al 14 de agosto
    (10 días laborables)."""
    cal = servicios_estructura.guardar_calendario(
        CalendarioLaboral(anio=2026, dias_vacaciones=22), "", gerente,
        vacaciones_texto="03/08/2026-14/08/2026 Agosto")  # fmt: skip
    return cal


@pytest.fixture
def nueva_persona(gerente):
    def crear(nombre="Operario Prueba", **datos):
        from estructura.nombres import partir_nombre

        datos.setdefault("fecha_alta", ALTA)
        nombre, primero, segundo, _ = partir_nombre(nombre)
        datos.setdefault("primer_apellido", primero)
        datos.setdefault("segundo_apellido", segundo)
        return servicios_estructura.guardar_personal(Personal(nombre=nombre, **datos), gerente,
                                                     coste_mensual=D("2500"))  # fmt: skip

    return crear


@pytest.fixture
def nueva_obra(nuevo_tercero, empresa):
    """Fábrica de obras sin pasar por el presupuesto (para el personal no hace falta)."""
    from obras.models import Obra

    contador = iter(range(1, 100))

    def crear(nombre="Reforma Ejemplo", poblacion="Villa Ejemplo", **datos):
        cliente = datos.pop("cliente", None) or nuevo_tercero(f"Cliente Prueba {next(contador)} SL")
        datos.setdefault("estado", Obra.EN_PRODUCCION)
        return Obra.objects.create(cliente=cliente, codigo=f"00100{next(contador):02d}",
                                   nombre=nombre, poblacion=poblacion, **datos)  # fmt: skip

    return crear


@pytest.fixture(autouse=True)
def documentacion_sin_bloqueos(db):
    """Estas pruebas no van de la documentación CAE (la prueban las suyas): ningún tipo de
    serie bloquea la entrada a obra."""
    from cae.models import TipoDocumentoCAE

    TipoDocumentoCAE.objects.update(bloquea_entrada=False)
