"""Presupuestos con el ámbito «solo las asignadas» (Jefe de obra): ni la lista ni lo general
del módulo; solo abre, en lectura, los presupuestos de sus obras asignadas. Sin cláusulas."""

import pytest

from conector import herramientas
from core.tests.test_aceptacion import _linea, coste_hora  # noqa: F401
from presupuestos import estados
from presupuestos.tests.conftest import cliente, nuevo_presupuesto  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def de_su_obra(nuevo_presupuesto, gerente, coste_hora):  # noqa: F811
    from obras import servicios as obras

    p = nuevo_presupuesto()
    _linea(p, gerente, "Paredes", "10")
    estados.enviar(p, gerente)
    obras.aceptar_presupuesto(p, obras.DatosAlta(nombre="Obra Demo"), gerente)
    p.refresh_from_db()
    return p


def test_jefe_de_obra_solo_los_presupuestos_de_sus_obras(de_su_obra, nuevo_presupuesto,  # noqa: F811
                                                         usuario_con_rol, client):  # fmt: skip
    jefe = usuario_con_rol("Jefe de obra")
    otro = nuevo_presupuesto()
    client.force_login(jefe)
    for url in ("/presupuestos/", "/presupuestos/nuevo/", f"/presupuestos/{de_su_obra.pk}/",
                f"/presupuestos/{otro.pk}/", f"/presupuestos/{de_su_obra.pk}/clausulas/",
                "/clausulas/"):  # fmt: skip
        assert client.get(url).status_code == 403, url
    assert 'href="/presupuestos/"' not in client.get("/").content.decode()

    de_su_obra.obra.asignados.add(jefe)
    respuesta = client.get(f"/presupuestos/{de_su_obra.pk}/")
    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert "/clausulas/" not in html and 'href="/presupuestos/"' not in html
    assert client.get(f"/presupuestos/{de_su_obra.pk}/resultados/").status_code == 200
    assert client.get(f"/presupuestos/{otro.pk}/").status_code == 403
    assert client.get("/presupuestos/").status_code == 403
    assert client.post(f"/presupuestos/{de_su_obra.pk}/duplicar/").status_code == 403


def test_el_asistente_del_jefe_de_obra_solo_ve_los_de_sus_obras(de_su_obra, nuevo_presupuesto,  # noqa: F811
                                                                usuario_con_rol):  # fmt: skip
    jefe = usuario_con_rol("Jefe de obra")
    otro = nuevo_presupuesto()
    assert herramientas.listar_presupuestos(jefe)["presupuestos"] == []
    de_su_obra.obra.asignados.add(jefe)
    lista = herramientas.listar_presupuestos(jefe)["presupuestos"]
    assert [p["id"] for p in lista] == [de_su_obra.pk]
    with pytest.raises(herramientas.NoExiste):
        herramientas.ver_presupuesto(jefe, id=otro.pk)
    assert herramientas.ver_presupuesto(jefe, id=de_su_obra.pk)


def test_quien_ve_todas_las_obras_ve_todos(de_su_obra, nuevo_presupuesto, usuario_con_rol,  # noqa: F811
                                           client):  # fmt: skip
    otro = nuevo_presupuesto()
    for rol in ("Gerencia", "Administración", "Oficina técnica"):
        client.force_login(usuario_con_rol(rol))
        for url in ("/presupuestos/", f"/presupuestos/{de_su_obra.pk}/",
                    f"/presupuestos/{otro.pk}/",
                    f"/presupuestos/{otro.pk}/clausulas/"):  # fmt: skip
            assert client.get(url).status_code == 200, (rol, url)
    client.force_login(usuario_con_rol("Encargado"))
    assert client.get(f"/presupuestos/{de_su_obra.pk}/").status_code == 403
