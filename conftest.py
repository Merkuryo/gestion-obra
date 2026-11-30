import pytest
from django.contrib.auth.models import Group

from empresa.models import Empresa
from terceros import servicios as servicios_terceros
from terceros.models import Contacto, Tercero


@pytest.fixture
def empresa(db):
    return Empresa.objects.create(razon_social="Construcciones Ejemplo SL", cif="B12345674")


@pytest.fixture
def usuario_con_rol(django_user_model):
    """Fábrica: usuario_con_rol("Gerencia") → usuario del grupo (sin rol si es None)."""

    def crear(rol=None):
        usuario = django_user_model.objects.create_user(
            f"u_{(rol or 'sin_rol').replace(' ', '_')}", password="x"
        )
        if rol:
            usuario.groups.add(Group.objects.get(name=rol))
        return usuario

    return crear


@pytest.fixture
def cliente_con_rol(client, usuario_con_rol):
    """Fábrica: cliente_con_rol("Gerencia") → cliente HTTP ya identificado con ese rol."""

    def crear(rol=None):
        client.force_login(usuario_con_rol(rol))
        return client

    return crear


@pytest.fixture
def gerente(django_user_model):
    usuario = django_user_model.objects.create_user("gerente_terceros", password="x")
    usuario.groups.add(Group.objects.get(name="Gerencia"))
    return usuario


@pytest.fixture
def nuevo_tercero(gerente):
    def crear(razon_social="Obras del Norte SL", **datos):
        datos.setdefault("es_cliente", True)
        tercero = Tercero(razon_social=razon_social, **datos)
        return servicios_terceros.guardar_tercero(tercero, gerente)

    return crear


@pytest.fixture
def nuevo_contacto(gerente):
    def crear(nombre="Ana Ruiz", **datos):
        return servicios_terceros.guardar_contacto(Contacto(nombre=nombre, **datos), gerente)

    return crear
