"""Las herramientas de lectura del servidor MCP con los permisos de pantalla
(conector/herramientas.py): sin «ver» en una parte no se lee nada de ella; sin «ver importes»,
ni precios ni importes."""

import pytest

from conector import herramientas as h

pytestmark = pytest.mark.django_db


def test_buscar_partidas_en_el_banco_propio_y_en_los_externos(usuario, banco):
    gerencia = usuario("Gerencia")
    todas = h.buscar_partidas(gerencia, texto="pintura plastica")
    assert [p["codigo"] for p in todas["partidas"]] == ["PIN-100"]
    assert todas["partidas"][0] | {"id": 0} == {
        "id": 0, "banco": "Banco externo de ejemplo", "propio": False, "codigo": "PIN-100",
        "unidad": "m2", "resumen": "Pintura plástica en paredes", "capitulo": None,
        "precio": "7.2", "fecha_precio": None}  # fmt: skip
    assert h.buscar_partidas(gerencia, texto="enlucido", bancos="propio")["total"] == 1
    assert h.buscar_partidas(gerencia, texto="enlucido", bancos="externos")["total"] == 0
    assert h.buscar_partidas(gerencia, texto="")["total"] == 2
    with pytest.raises(h.DatosNoValidos):
        h.buscar_partidas(gerencia, bancos="otros")


def test_ver_partida_con_su_descompuesto(usuario, banco):
    partida = h.ver_partida(usuario("Gerencia"), id=banco["enlucido"].pk)
    assert (partida["codigo"], partida["precio"], partida["propio"]) == ("REV-010", "7.535", True)
    assert partida["texto"].startswith("Enlucido de yeso a buena vista")
    assert [(d["codigo"], d["rendimiento"], d["precio"], d["importe"])
            for d in partida["descompuesto"]] == [
        ("MO-OF", "0.25", "21.5", "5.375"), ("MT-YESO", "12", "0.18", "2.16")]  # fmt: skip
    assert partida["descompuesto"][0]["tipo_recurso"] == "Mano de obra"
    with pytest.raises(h.NoExiste, match="No existe ninguna partida con id 999999"):
        h.ver_partida(usuario("Administración"), id=999999)


def test_recursos(usuario, banco):
    gerencia = usuario("Gerencia")
    encontrados = h.buscar_recursos(gerencia, texto="oficial")
    assert [r["codigo"] for r in encontrados["recursos"]] == ["MO-OF"]
    assert h.buscar_recursos(gerencia, tipo="material")["total"] == 1
    recurso = h.ver_recurso(gerencia, id=banco["oficial"].pk)
    assert (recurso["precio"], recurso["fecha_precio"], recurso["usado_en_partidas"]) == (
        "21.5", "2026-01-01", 1)  # fmt: skip


def test_sin_ver_importes_no_hay_precios_ni_importes(usuario, banco, presupuesto, sin_importes):
    tecnico = usuario("Oficina técnica")
    for datos in (h.buscar_partidas(tecnico)["partidas"][0], h.ver_partida(tecnico, id=banco[
            "enlucido"].pk), h.ver_recurso(tecnico, id=banco["oficial"].pk),
            h.buscar_recursos(tecnico)["recursos"][0]):  # fmt: skip
        assert "precio" not in datos and "fecha_precio" not in datos
    assert all(
        "importe" not in d and "precio" not in d
        for d in h.ver_partida(tecnico, id=banco["enlucido"].pk)["descompuesto"]
    )
    lineas = h.ver_lineas(tecnico, presupuesto_id=presupuesto.pk)["lineas"]
    assert all("precio_proyectista" not in linea for linea in lineas)
    assert "precio_proyectista" not in h.ver_linea(tecnico, id=lineas[0]["id"])
    # quien sí puede, los ve
    gerencia = h.ver_lineas(usuario("Gerencia"), presupuesto_id=presupuesto.pk)["lineas"]
    assert gerencia[0]["precio_proyectista"] == "9.1"


def test_sin_acceso_no_se_lee_nada(usuario, banco, presupuesto):
    encargado = usuario("Encargado")  # ni banco ni presupuestos
    llamadas = [
        lambda: h.buscar_partidas(encargado), lambda: h.ver_partida(encargado, id=1),
        lambda: h.buscar_recursos(encargado), lambda: h.ver_recurso(encargado, id=1),
        lambda: h.listar_presupuestos(encargado),
        lambda: h.ver_presupuesto(encargado, id=presupuesto.pk),
        lambda: h.ver_lineas(encargado, presupuesto_id=presupuesto.pk),
        lambda: h.ver_linea(encargado, id=1), lambda: h.ver_parametros_coste(encargado),
    ]  # fmt: skip
    for llamada in llamadas:
        with pytest.raises(h.SinPermiso):
            llamada()


def test_presupuestos_cabecera_versiones_capitulos_y_lineas(usuario, presupuesto):
    jefe = usuario("Administración")  # ve todos (el Jefe de obra, los de sus obras)
    lista = h.listar_presupuestos(jefe, texto="norte")
    assert [p["numero"] for p in lista["presupuestos"]] == [presupuesto.numero]
    assert h.listar_presupuestos(jefe, texto="no hay tal")["total"] == 0
    ficha = h.ver_presupuesto(jefe, id=presupuesto.pk)
    assert (ficha["cliente"], ficha["obra_prevista"], ficha["lineas"]) == (
        "Obras del Norte SL", "Reforma de oficinas", 2)  # fmt: skip
    assert ficha["version"] == {"numero": 1, "nombre": presupuesto.numero, "estado": "Abierta",
                                "editable": True}  # fmt: skip
    assert [(c["codigo"], c["titulo"], c["lineas"]) for c in ficha["capitulos"]] == [
        ("01", "Revestimientos", 1), ("02", "Pinturas", 1)]  # fmt: skip
    capitulo = ficha["capitulos"][1]["id"]
    lineas = h.ver_lineas(jefe, presupuesto_id=presupuesto.pk, capitulo_id=capitulo)["lineas"]
    assert [(linea["codigo"], linea["capitulo"], linea["medicion_cliente"])
            for linea in lineas] == [("P01", "02 Pinturas", "300")]  # fmt: skip
    linea = h.ver_linea(jefe, id=h.ver_lineas(jefe, presupuesto_id=presupuesto.pk)
                        ["lineas"][0]["id"])  # fmt: skip
    assert linea["descripcion_original"] == "Enlucido de yeso en paredes interiores."
    assert (linea["capitulo"], linea["version"]["editable"]) == ("01 Revestimientos", True)
    with pytest.raises(h.NoExiste, match="no tiene la versión 7"):
        h.ver_presupuesto(jefe, id=presupuesto.pk, version=7)


def test_parametros_de_coste(usuario, presupuesto):
    datos = h.ver_parametros_coste(usuario("Gerencia"), presupuesto_id=presupuesto.pk)
    assert (
        datos["coste_hora"] is None and "todavía no tiene coste hora" in datos["aviso_coste_hora"]
    )
    assert datos["empresa"]["jornada_horas"] == "8"
    assert datos["presupuesto"]["validez_dias"] == presupuesto.validez_dias
    assert any(c["condicion"] for c in datos["presupuesto"]["condiciones"])


def test_quien_soy(token_de):
    from conector import tokens

    usuario, texto = token_de("Jefe de obra")
    datos = h.quien_soy(usuario, tokens.comprobar(texto))
    assert datos["usuario"] == "Eva Jefe de obra"
    assert datos["permisos"]["presupuestos"] == {"ver": True, "editar": False,
                                                 "ver_importes": True}  # fmt: skip
    assert texto not in str(datos)
