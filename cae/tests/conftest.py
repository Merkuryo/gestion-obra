import pytest

from personal.tests.conftest import calendario, nueva_obra, nueva_persona  # noqa: F401


@pytest.fixture
def tipos(db):
    """Sin los tipos de serie, tres de trabajador (formación que bloquea y caduca a los 12
    meses, EPI que no bloquea, aptitud médica solo apto, sin caducidad, que bloquea y se pide
    también a estructura) y uno de empresa."""
    from cae.models import TipoDocumentoCAE as T

    T.objects.update(activo=False)
    return {
        "formacion": T.objects.create(nombre="Formación Prueba", bloquea_entrada=True,
                                      meses_validez=12, orden=1),
        "epi": T.objects.create(nombre="Entrega de EPI Prueba", orden=2),
        "aptitud": T.objects.create(nombre="Aptitud Prueba", bloquea_entrada=True, caduca=False,
                                    solo_apto=True, para_estructura=True, orden=3),
        "rea": T.objects.create(nombre="Registro Prueba", aplica_a=T.EMPRESA,
                                bloquea_entrada=True),
    }  # fmt: skip
