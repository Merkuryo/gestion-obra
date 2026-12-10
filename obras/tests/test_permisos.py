"""Matriz de permisos de Obras y Valoradas por rol de serie (una fila por rol), con el ámbito:
quien solo ve sus obras asignadas no ve las demás. Y el Encargado, en pantalla: ve su obra y
su valorada en solo lectura, sin importes ni márgenes, sin medir ni aprobar."""

import pytest
from django.core.exceptions import PermissionDenied

from core.permisos import puede, puede_ver_margenes
from obras import produccion, servicios

from .test_aceptar import _nueva, enviado  # noqa: F401

pytestmark = pytest.mark.django_db

ACCIONES = ("ver", "crear", "editar", "aprobar", "ver_importes")
# rol: (obras, valoradas, solo las asignadas), cada una con las acciones de ACCIONES
MATRIZ = {
    "Gerencia": ("VCEAI", "VCEAI", False),
    "Administración": ("VCE-I", "V---I", False),
    "Oficina técnica": ("V---I", "VCE-I", False),
    "Jefe de obra": ("V---I", "VC--I", True),
    "Encargado": ("V----", "V----", True),
}


@pytest.fixture
def obra(enviado, gerente):  # noqa: F811
    return servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)


@pytest.mark.parametrize("rol", MATRIZ)
def test_fila_de_la_matriz(rol, obra, usuario_con_rol):
    usuario = usuario_con_rol(rol)
    obras, valoradas, asignadas = MATRIZ[rol]
    for parte, letras in (("obras", obras), ("valoradas", valoradas)):
        for accion, letra in zip(ACCIONES, letras, strict=True):
            esperado = letra != "-"
            assert puede(usuario, parte, accion, obra) is (esperado and not asignadas), (
                parte, accion, "obra no asignada")  # fmt: skip
            obra.asignados.add(usuario)
            assert puede(usuario, parte, accion, obra) is esperado, (parte, accion)
            obra.asignados.remove(usuario)


@pytest.mark.parametrize("rol, ve", [("Gerencia", True), ("Administración", True),
                                     ("Jefe de obra", True), ("Encargado", False)])  # fmt: skip
def test_margenes_de_la_obra(rol, ve, obra, usuario_con_rol):
    usuario = usuario_con_rol(rol)
    obra.asignados.add(usuario)
    assert puede_ver_margenes(usuario, "obras", obra=obra) is ve


def test_el_encargado_ve_su_obra_en_solo_lectura(obra, gerente, cliente_con_rol,
                                                 django_user_model):  # fmt: skip
    seccion = obra.lineas.first().seccion
    valorada = produccion.abrir_valorada(obra, seccion, gerente)
    cliente = cliente_con_rol("Encargado")
    encargado = django_user_model.objects.get(username="u_Encargado")
    assert obra.codigo not in cliente.get("/obras/").content.decode()  # no es suya
    assert cliente.get(f"/obras/{obra.pk}/").status_code == 404
    obra.asignados.add(encargado)
    html = cliente.get("/obras/").content.decode()
    assert obra.codigo in html
    html = cliente.get(f"/obras/{obra.pk}/?pestana=valoradas").content.decode()
    assert "Valorada del periodo" not in html  # no abre valoradas
    html = cliente.get(f"/valoradas/{valorada.pk}/").content.decode()
    assert "Guardar mediciones" not in html and "Marcar como revisada" not in html
    assert "Importe" not in html and "PDF" not in html  # sin importes
    linea = valorada.lineas.first()
    medir = cliente.post(f"/valoradas/{valorada.pk}/", {f"origen_{linea.pk}": "5"})
    assert medir.status_code == 403
    assert cliente.post(f"/valoradas/{valorada.pk}/estado/aprobar/").status_code == 403
    assert cliente.get(f"/valoradas/{valorada.pk}/valorada.pdf").status_code == 403
    with pytest.raises(PermissionDenied):
        produccion.medir(valorada, {linea.pk: 5}, encargado)
