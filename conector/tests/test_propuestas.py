"""Propuestas del asistente: se crean por las herramientas «proponer_…» (con los permisos de quien
podría aceptarlas), se aceptan tal cual o editadas, se rechazan (también por lote) y se
deshacen si nada se ha cambiado después (conector/propuestas.py y sus pantallas)."""

import json
from datetime import date, timedelta
from decimal import Decimal as D

import anyio
import pytest
from django.utils import timezone
from mcp import Client

from catalogos.models import Partida, Recurso
from conector import herramientas as h
from conector import propuestas, tokens
from conector.models import LlamadaMCP, Propuesta
from conector.servidor import crear_servidor
from presupuestos import servicios as presupuestos
from presupuestos.models import Linea, NotaLinea, Version

pytestmark = pytest.mark.django_db

HACE_DOS_ANOS = (date.today() - timedelta(days=800)).isoformat()


def _linea(presupuesto, codigo="E01"):
    return Linea.objects.get(version__presupuesto=presupuesto, codigo=codigo)


def _descompuesto(banco, **cambios):
    datos = {"codigo": "REV-020", "unidad": "m2", "resumen": "Enlucido de yeso con malla",
             "texto": "Con malla de fibra de vidrio en encuentros.",
             "lineas": [
                 {"recurso_id": banco["oficial"].pk, "rendimiento": "0.3"},
                 {"codigo": "MT-MALLA", "tipo": "material", "unidad": "m2",
                  "resumen": "Malla de fibra de vidrio", "precio": "1.20",
                  "fecha_precio": "2026-11-15", "fuente_precio": "Tarifa de un almacén local",
                  "rendimiento": "0.15", "merma_pct": "10"},
             ]}  # fmt: skip
    return {**datos, **cambios}


# ── Proponer (herramientas) ────────────────────────────────────────────────────


def test_proponer_queda_pendiente_sin_cambiar_nada(usuario, banco, presupuesto):
    tecnico = usuario("Oficina técnica")
    linea = _linea(presupuesto)
    datos = h.proponer_partida_para_linea(tecnico, None, linea_id=linea.pk,
                                          partida_id=banco["enlucido"].pk,
                                          explicacion="Es la misma unidad de obra.")  # fmt: skip
    assert datos["estado"] == "Pendiente" and "Propuestas del asistente" in datos["donde_revisarla"]
    assert datos["propuesto"]["codigo"] == "REV-010"
    linea.refresh_from_db()
    assert linea.partida_banco_id is None  # nada cambia hasta aceptarla
    # la misma otra vez no se repite
    otra = h.proponer_partida_para_linea(tecnico, None, linea_id=linea.pk,
                                         partida_id=banco["enlucido"].pk)  # fmt: skip
    assert otra["id"] == datos["id"] and Propuesta.objects.count() == 1
    nota = h.proponer_nota(tecnico, None, linea_id=linea.pk, tipo="aviso",
                           texto="La medición del cliente no descuenta los huecos.")  # fmt: skip
    assert nota["tipo"] == "Nota o aviso en una línea"
    pendientes = h.ver_propuestas(tecnico, presupuesto_id=presupuesto.pk)["propuestas"]
    assert len(pendientes) == 2
    assert h.ver_linea(tecnico, id=linea.pk)["propuestas_pendientes"][0]["id"] in (
        datos["id"], nota["id"])  # fmt: skip


def test_proponer_exige_poder_aceptarlo(usuario, banco, presupuesto, sin_importes):
    linea = _linea(presupuesto)
    jefe = usuario("Administración")  # ve presupuestos, no los edita
    with pytest.raises(h.SinPermiso, match="no puede editar presupuestos"):
        h.proponer_nota(jefe, None, linea_id=linea.pk, texto="Ojo")
    tecnico = usuario("Oficina técnica")  # sin ver importes (fixture)
    with pytest.raises(h.SinPermiso, match="no puede ver los importes del banco"):
        h.proponer_descompuesto(tecnico, None, **_descompuesto(banco))
    # una nota o una partida sí, que no llevan precios
    h.proponer_nota(tecnico, None, linea_id=linea.pk, texto="Ojo")
    with pytest.raises(h.SinPermiso):
        h.proponer_nota(usuario("Encargado"), None, linea_id=linea.pk, texto="Ojo")


def test_lo_propuesto_se_comprueba(usuario, banco, presupuesto):
    gerencia = usuario("Gerencia")
    malla = _descompuesto(banco)["lineas"][1]
    casos = [
        ({**malla, "fecha_precio": "2099-01-01"}, "la fecha del precio no puede ser futura"),
        ({**malla, "fuente_precio": ""}, "Falta la fuente del precio"),
        ({**malla, "rendimiento": "0"}, "El rendimiento tiene que ser mayor que 0"),
        ({**malla, "tipo": "otra cosa"}, "El tipo tiene que ser uno de"),
        ({"recurso_id": 999999, "rendimiento": "1"}, "No existe el recurso con id 999999"),
    ]  # fmt: skip
    for linea, mensaje in casos:
        with pytest.raises(
            h.DatosNoValidos, match=f"En la línea 1 del descompuesto: (?i:{mensaje})"
        ):
            h.proponer_descompuesto(gerencia, None, **_descompuesto(banco, lineas=[linea]))
    with pytest.raises(h.DatosNoValidos, match="al menos una línea"):
        h.proponer_descompuesto(gerencia, None, **_descompuesto(banco, lineas=[]))
    with pytest.raises(h.NoExiste):
        h.proponer_nota(gerencia, None, linea_id=999999, texto="Ojo")


def test_no_se_propone_en_una_version_cerrada(usuario, presupuesto):
    Version.objects.filter(presupuesto=presupuesto).update(estado=Version.CERRADA)
    with pytest.raises(h.DatosNoValidos, match="está cerrada: no se le pueden proponer"):
        h.proponer_nota(usuario("Gerencia"), None, linea_id=_linea(presupuesto).pk, texto="Ojo")


# ── Aceptar, rechazar y deshacer ───────────────────────────────────────────────


def _proponer(tipo, datos, linea=None, quien=None):
    return propuestas.crear(quien, tipo, datos, linea=linea)


def test_aceptar_una_partida_para_la_linea_y_deshacerla(usuario, banco, presupuesto, gerente):
    linea = _linea(presupuesto)
    p = _proponer(Propuesta.PARTIDA, {"partida_id": banco["enlucido"].pk}, linea, gerente)
    propuestas.aceptar(p, gerente)
    linea.refresh_from_db()
    p.refresh_from_db()
    assert linea.partida_banco == banco["enlucido"] and linea.origen == Linea.BANCO
    assert linea.descripcion_trabajo == "Enlucido de yeso a buena vista, maestreado."
    assert (p.estado, p.resuelta_por) == (Propuesta.ACEPTADA, gerente)
    assert propuestas.motivo_para_no_deshacer(p) == ""
    propuestas.deshacer(p, gerente, "Me equivoqué")
    linea.refresh_from_db()
    assert linea.partida_banco_id is None and linea.descripcion_trabajo == ""
    assert (p.__class__.objects.get(pk=p.pk).estado, linea.origen) == ("deshecha", Linea.MANUAL)


def test_no_se_deshace_si_la_linea_se_ha_cambiado(usuario, banco, presupuesto, gerente):
    linea = _linea(presupuesto)
    p = propuestas.aceptar(_proponer(Propuesta.PARTIDA, {"partida_id": banco["pintura"].pk},
                                     linea, gerente), gerente)  # fmt: skip
    linea.refresh_from_db()
    linea.medicion_revisada = D("118")
    presupuestos.guardar_linea(linea, gerente)
    assert propuestas.motivo_para_no_deshacer(p) == "La línea se ha cambiado después de aceptarla."
    # y pasado el plazo, tampoco
    Propuesta.objects.filter(pk=p.pk).update(resuelta_en=timezone.now() - timedelta(days=8))
    p.refresh_from_db()
    assert "Han pasado más de 7 días" in propuestas.motivo_para_no_deshacer(p)


def test_aceptar_una_nota_y_deshacerla(presupuesto, gerente, cliente_con_rol):
    linea = _linea(presupuesto)
    p = _proponer(Propuesta.NOTA, {"tipo": "aviso", "texto": "No descuenta los huecos."},
                  linea, gerente)  # fmt: skip
    propuestas.aceptar(p, gerente)
    nota = NotaLinea.objects.get()
    assert (nota.linea, nota.tipo, nota.origen) == (linea, "aviso", "asistente")
    html = cliente_con_rol("Gerencia").get(f"/presupuestos/{presupuesto.pk}/").content.decode()
    assert "data-notas" in html and "No descuenta los huecos." in html
    assert "propuesta del asistente" in html
    p.refresh_from_db()
    propuestas.deshacer(p, gerente)
    assert not NotaLinea.objects.exists()


def test_aceptar_un_descompuesto_crea_la_partida_en_el_banco_propio(banco, presupuesto, gerente):
    linea = _linea(presupuesto)
    externo = Recurso.objects.create(banco=banco["externo"], codigo="MQ-ANDAMIO",
                                     tipo=Recurso.MAQUINARIA, unidad="d",
                                     resumen="Andamio tubular", precio=D("3"))  # fmt: skip
    datos = _descompuesto(banco)
    datos["lineas"].append({"recurso_id": externo.pk, "rendimiento": "0.02"})
    datos["lineas"][1]["fecha_precio"] = HACE_DOS_ANOS
    p = _proponer(Propuesta.DESCOMPUESTO, datos, linea, gerente)
    avisos = propuestas.avisos(p)
    assert any("MT-MALLA" in a and "tiene más de 12 meses" in a for a in avisos)
    propuestas.aceptar(p, gerente)
    p.refresh_from_db()
    partida = Partida.objects.get(pk=p.resultado["partida"])
    assert (partida.banco.es_propio, partida.codigo, partida.origen) == (
        True, "REV-020", "Propuesta del asistente")  # fmt: skip
    malla = Recurso.objects.get(codigo="MT-MALLA")
    assert (malla.precio, malla.fuente_precio, malla.fecha_precio.isoformat()) == (
        D("1.2000"), "Tarifa de un almacén local", HACE_DOS_ANOS)  # fmt: skip
    copia = Recurso.objects.get(banco__tipo="propio", codigo="MQ-ANDAMIO")
    assert sorted(p.resultado["recursos"]) == sorted([malla.pk, copia.pk])
    # 0,3 × 21,50 + 0,15 × 1,10 × 1,20 + 0,02 × 3
    assert partida.precio == D("6.4500") + D("0.1980") + D("0.0600")
    linea.refresh_from_db()
    assert linea.partida_banco == partida
    # deshacer: fuera la partida y los recursos creados; la línea, como estaba
    propuestas.deshacer(p, gerente)
    assert not Partida.objects.filter(codigo="REV-020").exists()
    assert not Recurso.objects.filter(codigo__in=["MT-MALLA"]).exists()
    assert not Recurso.objects.filter(banco__tipo="propio", codigo="MQ-ANDAMIO").exists()
    assert Recurso.objects.filter(pk=banco["oficial"].pk).exists()  # el que ya estaba, sigue
    linea.refresh_from_db()
    assert linea.partida_banco_id is None


def test_descompuesto_para_el_banco_con_codigo_ocupado(banco, gerente):
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco, codigo="REV-010"), None, gerente)
    assert p.presupuesto is None and p.parte_permisos == "banco"
    assert "El código REV-010 ya está en el banco propio: la partida se guardará como REV-010-2." \
        in propuestas.avisos(p)  # fmt: skip
    propuestas.aceptar(p, gerente)
    p.refresh_from_db()
    assert Partida.objects.get(pk=p.resultado["partida"]).codigo == "REV-010-2"
    # si la partida se usa ya en otro sitio, no se deshace
    partida = Partida.objects.get(pk=p.resultado["partida"])
    partida.resumen = "Cambiado a mano"
    partida.save()
    assert "se han cambiado después" in propuestas.motivo_para_no_deshacer(p)


def test_rechazar(banco, presupuesto, gerente):
    p = _proponer(Propuesta.NOTA, {"texto": "Ojo"}, _linea(presupuesto), gerente)
    propuestas.rechazar(p, gerente, "No aplica")
    p.refresh_from_db()
    assert (p.estado, p.motivo) == ("rechazada", "No aplica") and not NotaLinea.objects.exists()
    with pytest.raises(Exception, match="ya está rechazada"):
        propuestas.aceptar(p, gerente)


# ── Pantallas ──────────────────────────────────────────────────────────────────


def test_lista_del_presupuesto_y_lote(cliente_con_rol, banco, presupuesto, gerente):
    linea = _linea(presupuesto)
    a = _proponer(Propuesta.NOTA, {"texto": "Primera"}, linea, gerente)
    b = _proponer(Propuesta.NOTA, {"texto": "Segunda"}, linea, gerente)
    c = _proponer(Propuesta.PARTIDA, {"partida_id": banco["enlucido"].pk}, linea, gerente)
    cliente = cliente_con_rol("Oficina técnica")
    ficha = cliente.get(f"/presupuestos/{presupuesto.pk}/").content.decode()
    assert "El asistente ha propuesto 3 cambios pendientes de revisar." in ficha
    url = f"/presupuestos/{presupuesto.pk}/propuestas/"
    html = cliente.get(url).content.decode()
    assert "Nota: Primera" in html and "Enlazar con REV-010" in html
    assert 'name="propuestas"' in html and "Aceptar las marcadas" in html
    cliente.post(url, {"accion": "aceptar", "propuestas": [a.pk, b.pk]})
    cliente.post(url, {"accion": "rechazar", "propuestas": [c.pk], "motivo": "Otra partida"})
    estados = dict(Propuesta.objects.values_list("pk", "estado"))
    assert estados == {a.pk: "aceptada", b.pk: "aceptada", c.pk: "rechazada"}
    assert NotaLinea.objects.count() == 2
    html = cliente.get(url).content.decode()
    assert "No hay propuestas pendientes." in html and "«Otra partida»" in html


def test_quien_solo_ve_no_resuelve(cliente_con_rol, presupuesto, gerente):
    p = _proponer(Propuesta.NOTA, {"texto": "Ojo"}, _linea(presupuesto), gerente)
    admin = cliente_con_rol("Administración")
    html = admin.get(f"/presupuestos/{presupuesto.pk}/propuestas/").content.decode()
    assert "Nota: Ojo" in html and 'name="propuestas"' not in html
    ficha = admin.get(f"/propuestas/{p.pk}/").content.decode()
    assert "Tu usuario no puede aceptar ni rechazar esta propuesta." in ficha
    assert admin.post(f"/propuestas/{p.pk}/", {"accion": "aceptar"}).status_code == 403
    p.refresh_from_db()
    assert p.pendiente
    assert cliente_con_rol("Encargado").get(f"/propuestas/{p.pk}/").status_code == 403


def test_editar_antes_de_aceptar(cliente_con_rol, banco, gerente):
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco), None, gerente)
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get(f"/propuestas/{p.pk}/").content.decode()
    assert 'name="l-1-precio" value="1,20"' in html and "Recurso nuevo" in html
    assert "/banco/propuestas/" in html
    formulario = {"codigo": "REV-030", "unidad": "m2", "resumen": "Enlucido con malla",
                  "texto": "", "l-0-rendimiento": "0,35", "l-0-factor": "1", "l-0-merma_pct": "0",
                  "l-1-codigo": "MT-MALLA", "l-1-tipo": "material", "l-1-unidad": "m2",
                  "l-1-resumen": "Malla", "l-1-precio": "1,35", "l-1-fecha_precio": "2026-11-20",
                  "l-1-fuente_precio": "Otra tarifa", "l-1-rendimiento": "0,15",
                  "l-1-factor": "1", "l-1-merma_pct": "10"}  # fmt: skip
    # con un número que no se entiende, se vuelve a enseñar lo escrito y no cambia nada
    respuesta = cliente.post(f"/propuestas/{p.pk}/", {**formulario, "l-0-rendimiento": "1.250",
                                                      "accion": "guardar"})  # fmt: skip
    assert respuesta.status_code == 422 and "En la línea 1:" in respuesta.content.decode()
    assert 'value="1.250"' in respuesta.content.decode()
    cliente.post(f"/propuestas/{p.pk}/", {**formulario, "accion": "guardar"})
    p.refresh_from_db()
    assert p.pendiente and p.datos["codigo"] == "REV-030"
    assert p.datos["lineas"][0]["rendimiento"] == "0.35"
    # aceptar quitando la línea del recurso nuevo
    cliente.post(f"/propuestas/{p.pk}/", {**formulario, "l-1-quitar": "1", "accion": "aceptar"})
    p.refresh_from_db()
    partida = Partida.objects.get(pk=p.resultado["partida"])
    assert p.estado == "aceptada" and [ld.recurso.codigo for ld in partida.lineas.all()] == [
        "MO-OF"]  # fmt: skip
    assert not Recurso.objects.filter(codigo="MT-MALLA").exists()
    html = cliente.get(f"/propuestas/{p.pk}/").content.decode()
    assert "Deshacer" in html and "se borran la partida y los recursos creados" in html
    cliente.post(f"/propuestas/{p.pk}/", {"accion": "deshacer"})
    p.refresh_from_db()
    assert p.estado == "deshecha" and not Partida.objects.filter(codigo="REV-030").exists()


def test_partida_editada_con_el_selector(cliente_con_rol, banco, presupuesto, gerente):
    linea = _linea(presupuesto)
    p = _proponer(Propuesta.PARTIDA, {"partida_id": banco["pintura"].pk}, linea, gerente)
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get(f"/propuestas/{p.pk}/").content.decode()
    assert 'name="partida_id" value="' in html and "PIN-100" in html
    assert "La línea va en m² y la partida en m2." not in html  # la misma unidad
    cliente.post(f"/propuestas/{p.pk}/", {"partida_id": banco["enlucido"].pk, "accion": "aceptar"})
    linea.refresh_from_db()
    assert linea.partida_banco == banco["enlucido"]


def test_recurso_con_fuente_y_fecha_del_precio(cliente_con_rol, banco):
    recurso = banco["yeso"]
    recurso.fuente_precio = "Tarifa del proveedor"
    recurso.save()
    html = cliente_con_rol("Gerencia").get(f"/banco/recursos/{recurso.pk}/").content.decode()
    assert "Fuente del precio" in html and "Tarifa del proveedor" in html
    assert "Fecha del precio" in html


# ── Por MCP ────────────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("mcp_con_la_conexion_del_test")
def test_proponer_por_mcp_y_registro(token_de, banco, presupuesto):
    usuario, texto = token_de("Gerencia")
    linea = _linea(presupuesto)  # fuera del bucle asíncrono (el ORM es síncrono)
    argumentos = {**_descompuesto(banco), "linea_id": linea.pk,
                  "explicacion": "El cliente pide malla en los encuentros."}  # fmt: skip

    async def proponer():
        async with Client(crear_servidor(texto)) as cliente:
            herramientas = {t.name: t for t in (await cliente.list_tools()).tools}
            resultado = await cliente.call_tool("proponer_descompuesto", argumentos)
            return herramientas, resultado

    herramientas, resultado = anyio.run(proponer)
    assert not herramientas["proponer_nota"].annotations.read_only_hint
    assert "lineas" in herramientas["proponer_descompuesto"].input_schema["properties"]
    assert not resultado.is_error, resultado.content
    datos = json.loads(resultado.content[0].text)
    p = Propuesta.objects.get(pk=datos["id"])
    assert (p.token, p.creado_por, p.linea) == (tokens.comprobar(texto), usuario, linea)
    assert p.history.first().history_user == usuario
    llamada = LlamadaMCP.objects.get()
    assert (llamada.herramienta, llamada.resultado) == ("proponer_descompuesto", "bien")
