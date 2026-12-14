"""Pantallas de obras: el asistente de aceptación en dos pasos (Gerencia confirma,
Administración prepara), la lista con el ámbito «solo las asignadas» y la ficha."""

import pytest

from core.tests.test_anchura import _comprobar_pantalla, _Tablas
from obras import servicios
from obras.models import AltaPreparada, Obra
from presupuestos.models import Presupuesto

from .test_aceptar import _nueva, enviado  # noqa: F401

pytestmark = pytest.mark.django_db


def _sin_anchos_fijos(html, nombre):
    """Pantallas sin tablas (el asistente): ningún ancho fijo que no quepa en 360 px."""
    lector = _Tablas()
    lector.feed(html)
    assert lector.anchos == [], f"{nombre}: anchos fijos {lector.anchos}"


def _paso1(cliente, p, **datos):
    datos = {"destino": "nueva", "nombre": "Oficinas Demo", "poblacion": "Villa Ejemplo",
             **datos}  # fmt: skip
    return cliente.post(f"/presupuestos/{p.pk}/aceptar/", datos)


def test_asistente_gerencia_en_dos_pasos(enviado, cliente_con_rol):  # noqa: F811
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get(f"/presupuestos/{enviado.pk}/").content.decode()
    assert f"/presupuestos/{enviado.pk}/aceptar/" in html
    html = cliente.get(f"/presupuestos/{enviado.pk}/aceptar/").content.decode()
    assert "1. Obra nueva o existente" in html and "Se crearán 2 líneas de contrato" in html
    _sin_anchos_fijos(html, "Aceptar paso 1")
    # Sin nombre no pasa del paso 1
    assert "Escribe el nombre" in _paso1(cliente, enviado, nombre="").content.decode()
    html = _paso1(cliente, enviado).content.decode()
    assert "Código de obra propuesto: <strong>0010001</strong>" in html
    assert 'name="codigo_cliente"' in html and "Aceptar y dar de alta" in html
    assert 'name="nivel_propio"' in html and "el cliente es la propiedad" in html
    assert 'data-confirmar="Se acepta el presupuesto' in html
    _sin_anchos_fijos(html, "Aceptar paso 2")
    respuesta = cliente.post(f"/presupuestos/{enviado.pk}/aceptar/", {
        "destino": "nueva", "nombre": "Oficinas Demo", "poblacion": "Villa Ejemplo",
        "paso": "2", "codigo_cliente": "001", "sufijo_obra": "0001", "nivel_propio": "0",
        "accion": "confirmar"})  # fmt: skip
    obra = Obra.objects.get()
    assert obra.nivel_propio == 0
    assert respuesta.status_code == 302 and respuesta.url == f"/obras/{obra.pk}/"
    assert obra.nombre == "Oficinas Demo" and obra.codigo == "0010001"
    html = cliente.get(f"/obras/{obra.pk}/").content.decode()
    assert "Obra 0010001 · Oficinas Demo" in html and "En preparación" in html
    assert f"Presupuesto {enviado}</a> → obra 0010001" in html and "Paredes" in html
    _comprobar_pantalla(html, "Ficha de obra")
    html = cliente.get(f"/presupuestos/{enviado.pk}/").content.decode()
    assert f"/obras/{obra.pk}/" in html and "Deshacer la aceptación" in html
    # Deshacer desde la ficha del presupuesto
    cliente.post(f"/presupuestos/{enviado.pk}/estado/deshacer-aceptacion/",
                 {"motivo": "Se equivocó el cliente"})  # fmt: skip
    assert not Obra.objects.exists()


def test_codigo_ocupado_se_dice_en_el_paso_2(enviado, cliente_con_rol, nuevo_tercero):  # noqa: F811
    nuevo_tercero("Ya Ejemplo SL", codigo_cliente="005")
    cliente = cliente_con_rol("Gerencia")
    respuesta = cliente.post(f"/presupuestos/{enviado.pk}/aceptar/", {
        "destino": "nueva", "nombre": "Oficinas Demo", "paso": "2", "codigo_cliente": "5",
        "sufijo_obra": "1", "accion": "confirmar"})  # fmt: skip
    assert "ya es de otro cliente" in respuesta.content.decode()
    assert not Obra.objects.exists()


def test_administracion_prepara_sin_confirmar(enviado, cliente_con_rol, gerente):  # noqa: F811
    cliente = cliente_con_rol("Administración")
    html = cliente.get(f"/presupuestos/{enviado.pk}/").content.decode()
    assert "Preparar la aceptación" in html
    html = _paso1(cliente, enviado).content.decode()
    assert "Aceptar y dar de alta" not in html and "Guardar preparado para Gerencia" in html
    # Aunque mande «confirmar», no acepta
    respuesta = cliente.post(f"/presupuestos/{enviado.pk}/aceptar/", {
        "destino": "nueva", "nombre": "Oficinas Demo", "paso": "2", "sufijo_obra": "3",
        "codigo_cliente": "001", "accion": "confirmar"})  # fmt: skip
    assert respuesta.status_code == 403
    cliente.post(f"/presupuestos/{enviado.pk}/aceptar/", {
        "destino": "nueva", "nombre": "Oficinas Demo", "paso": "2", "sufijo_obra": "3",
        "codigo_cliente": "001", "accion": "preparar"})  # fmt: skip
    assert AltaPreparada.objects.get().sufijo_obra == "3"
    enviado.refresh_from_db()
    assert enviado.estado == Presupuesto.ENVIADO
    # Gerencia lo encuentra preparado
    cliente.force_login(gerente)
    html = cliente.get(f"/presupuestos/{enviado.pk}/aceptar/").content.decode()
    assert "Administración dejó esta alta preparada" in html


@pytest.mark.parametrize("rol", ["Oficina técnica", "Jefe de obra", "Encargado"])
def test_sin_permiso_no_hay_asistente(enviado, cliente_con_rol, rol):  # noqa: F811
    cliente = cliente_con_rol(rol)
    assert cliente.get(f"/presupuestos/{enviado.pk}/aceptar/").status_code == 403


def test_jefe_de_obra_ve_solo_sus_obras(enviado, gerente, cliente_con_rol,  # noqa: F811
                                        django_user_model):  # fmt: skip
    obra = servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    cliente = cliente_con_rol("Jefe de obra")
    jefe = django_user_model.objects.get(username="u_Jefe_de_obra")
    html = cliente.get("/obras/").content.decode()
    assert "0010001" not in html
    assert cliente.get(f"/obras/{obra.pk}/").status_code == 404
    obra.asignados.add(jefe)
    html = cliente.get("/obras/").content.decode()
    assert "0010001" in html
    _comprobar_pantalla(html, "Lista de obras")
    assert cliente.get(f"/obras/{obra.pk}/").status_code == 200
    # Oficina técnica ve todas; Encargado, solo las suyas (esta no)
    assert "0010001" in cliente_con_rol("Oficina técnica").get("/obras/").content.decode()
    assert "0010001" not in cliente_con_rol("Encargado").get("/obras/").content.decode()


def test_lista_de_obras_con_importe_y_filtro(enviado, gerente, cliente_con_rol):  # noqa: F811
    servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get("/obras/").content.decode()
    assert "0010001" in html and "Contratado" in html
    assert "0010001" not in cliente.get("/obras/?estado=produccion").content.decode()
    assert "0010001" in cliente.get("/obras/?q=oficinas").content.decode()


def test_filtro_por_obra_en_la_lista_de_presupuestos(enviado, gerente, cliente_con_rol,  # noqa: F811
                                                     nuevo_presupuesto):  # fmt: skip
    from presupuestos import filtros

    obra = servicios.aceptar_presupuesto(enviado, _nueva(enviado), gerente)
    otro = nuevo_presupuesto(obra_prevista_nombre="Otra obra")
    resultado = filtros.Filtros.desde({"obra": str(obra.pk)}).aplicar(
        Presupuesto.objects.all(), gerente, True)  # fmt: skip
    assert list(resultado) == [enviado] and otro not in resultado
    html = cliente_con_rol("Gerencia").get("/presupuestos/").content.decode()
    assert 'name="obra"' in html and f"{obra}" in html
