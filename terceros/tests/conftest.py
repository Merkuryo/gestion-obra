import pytest
from django.contrib.auth.models import Group

from terceros import servicios
from terceros.models import Contacto, Tercero


@pytest.fixture
def gerente(django_user_model):
    usuario = django_user_model.objects.create_user("gerente_terceros", password="x")
    usuario.groups.add(Group.objects.get(name="Gerencia"))
    return usuario


@pytest.fixture
def nuevo_tercero(gerente):
    def crear(razon_social="Obras del Norte SL", **datos):
        datos.setdefault("es_cliente", True)
        return servicios.guardar_tercero(Tercero(razon_social=razon_social, **datos), gerente)

    return crear


@pytest.fixture
def nuevo_contacto(gerente):
    def crear(nombre="Ana Ruiz", **datos):
        return servicios.guardar_contacto(Contacto(nombre=nombre, **datos), gerente)

    return crear
