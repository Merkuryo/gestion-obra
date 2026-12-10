"""Actualizar las mediciones con el proyecto modificado en una versión nueva: subir con el modo
«actualizar», comparar con la versión (casado por código y por resumen, cada tipo de cambio),
desmarcar, crear la versión nueva conservando lo propio de cada línea, eliminadas fuera del
total y recuperables, comparar versiones, notas, deshacer y permisos
(presupuestos/versiones.py y sus pantallas). Los BC3 se generan en el test con datos
inventados (importadores/tests/bc3_muestra.py)."""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core.models import Importacion, Rol
from importadores.tests import bc3_muestra as m
from presupuestos import servicios, versiones
from presupuestos.models import (
    Capitulo,
    DocumentoCliente,
    Linea,
    LineaMedicion,
    NotaLinea,
    Presupuesto,
    Version,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def gerencia(cliente_con_rol, empresa):
    return cliente_con_rol("Gerencia")


def _subir(cliente, presupuesto, contenido=None, **datos):
    fichero = SimpleUploadedFile("proyecto.bc3", m.presupuesto() if contenido is None
                                 else contenido, "application/octet-stream")  # fmt: skip
    cliente.post(f"/presupuestos/{presupuesto.pk}/documentos/", {"fichero": fichero, **datos})
    return DocumentoCliente.objects.order_by("-pk").first()


def _url(documento, resto=""):
    return f"/presupuestos/{documento.version.presupuesto_id}/documentos/{documento.pk}/{resto}"


def _importar(cliente, documento):
    return cliente.post(_url(documento, "revisar/"), {"filas": json.dumps({}),
                                                      "accion": "importar"})  # fmt: skip


def modificado():
    """El proyecto modificado: DEM010 cambia de medición (y de líneas), DEM020 desaparece,
    ALB010 cambia de texto y de unidad, ALB020 solo de precio, y llegan ALB030 (en 02.01) y
    PIN010 en un capítulo 03 nuevo."""
    arbol = m.arbol_base()
    demoliciones, albanileria = arbol
    dem010 = demoliciones["hijos"][0]
    dem010.update(medicion="15", lineas=[("", "Todo", "5", "3", "", "")])
    demoliciones["hijos"] = [dem010]
    tabiques = albanileria["hijos"][0]
    tabiques["hijos"][0].update(resumen="Tabique de ladrillo hueco doble", unidad="m3")
    tabiques["hijos"].append({"codigo": "ALB030", "unidad": "m2", "resumen": "Trasdosado",
                              "precio": "22", "medicion": "10"})  # fmt: skip
    albanileria["hijos"][1]["precio"] = "12"
    arbol.append({"capitulo": "03", "titulo": "Pintura", "hijos": [
        {"codigo": "PIN010", "unidad": "m2", "resumen": "Pintura plástica", "precio": "6",
         "medicion": "100"}]})  # fmt: skip
    return m.generar(arbol)


@pytest.fixture
def importado(gerencia, nuevo_presupuesto, gerente):
    """Presupuesto con el BC3 importado y lo propio puesto en DEM010."""
    presupuesto = nuevo_presupuesto()
    _importar(gerencia, _subir(gerencia, presupuesto))
    linea = Linea.objects.get(codigo="DEM010")
    linea.medicion_revisada, linea.descripcion_trabajo = D("13"), "Con martillo eléctrico"
    linea.clase, linea.motivo = Linea.OPCIONAL, "A confirmar con la propiedad"
    servicios.guardar_linea(linea, gerente)
    return presupuesto


def _comparar(cliente, presupuesto, contenido=None):
    documento = _subir(cliente, presupuesto, modificado() if contenido is None else contenido,
                       modo="actualizar")  # fmt: skip
    cliente.post(_url(documento, "revisar/"), {"filas": json.dumps({}), "accion": "comparar"})
    documento.refresh_from_db()
    return documento


def _fila(documento, codigo):
    return next(f for f in documento.comparacion["filas"]
                if (f["ahora"] or f["antes"])["codigo"] == codigo)  # fmt: skip


def _aplicar(cliente, documento, desmarcadas=()):
    filas = {_fila(documento, c)["clave"]: {"aplicar": ""} for c in desmarcadas}
    return cliente.post(_url(documento, "comparar/"), {"filas": json.dumps(filas),
                                                       "accion": "aplicar"})  # fmt: skip


# ── Subir y comparar ───────────────────────────────────────────────────────────


def test_se_ofrece_actualizar_solo_con_lineas_importadas(gerencia, nuevo_presupuesto, gerente):
    presupuesto = nuevo_presupuesto()
    ficha = f"/presupuestos/{presupuesto.pk}/"
    assert 'name="modo"' not in gerencia.get(ficha).content.decode()
    servicios.nueva_linea(presupuesto.version_actual, gerente, resumen="A mano")
    assert 'name="modo"' not in gerencia.get(ficha).content.decode()
    _importar(gerencia, _subir(gerencia, presupuesto))
    html = gerencia.get(ficha).content.decode()
    assert 'name="modo" value="anadir"' in html and 'value="actualizar"' in html
    assert "Actualizar mediciones en una versión nueva" in html


def test_comparar_clasifica_cada_cambio(gerencia, importado):
    documento = _comparar(gerencia, importado)
    assert documento.estado == DocumentoCliente.COMPARAR and documento.actualiza
    filas = documento.comparacion["filas"]
    tipos = {(f["ahora"] or f["antes"])["codigo"]: f["tipos"] for f in filas}
    assert tipos == {"DEM010": ["medicion"], "DEM020": ["eliminada"], "ALB010": ["texto"],
                     "ALB020": ["igual"], "ALB030": ["nueva"], "PIN010": ["nueva"]}  # fmt: skip
    dem = _fila(documento, "DEM010")
    assert (dem["antes"]["medicion"], dem["ahora"]["medicion"], dem["diferencia"]) == (
        "12.500", "15.000", "2.500")  # fmt: skip
    assert "revisa tu medición revisada (13,000)" in dem["avisos"][0]
    assert "Cambia la unidad: de m² a m³" in _fila(documento, "ALB010")["avisos"][0]
    assert _fila(documento, "PIN010")["avisos"] == ["Su capítulo no está en la versión: se crea."]
    assert Version.objects.count() == 1  # comparar no toca el presupuesto
    html = gerencia.get(_url(documento)).content.decode()
    assert "4. Comparar" not in html and "2. Comparar" in html  # BC3: revisión › comparar
    assert 'data-filtros="tabla-comparar"' in html and 'data-filtro="medicion"' in html
    assert "Medición cambiada (1)" in html and "Nueva (2)" in html and "Igual (1)" in html
    assert 'data-tipos="eliminada"' in html and "filtro-cambios.js" in html
    assert f"Crear la versión {importado.numero} R2 con lo marcado" in html
    assert 'name="banco_externo"' not in html


def test_volver_a_la_revision_sin_crear_nada(gerencia, importado):
    documento = _comparar(gerencia, importado)
    gerencia.post(_url(documento, "comparar/"), {"accion": "volver"})
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.REVISAR and documento.comparacion == {}
    html = gerencia.get(_url(documento)).content.decode()
    assert "Comparar con la versión" in html and "Importar lo marcado" not in html
    assert _importar(gerencia, documento).status_code == 302  # no importa: hay que comparar
    assert Linea.objects.count() == 4


# ── Aplicar ────────────────────────────────────────────────────────────────────


def test_aplicar_crea_la_version_nueva_y_cierra_la_anterior(gerencia, importado):
    documento = _comparar(gerencia, importado)
    respuesta = _aplicar(gerencia, documento)
    assert respuesta.status_code == 302
    r1, r2 = importado.versiones.order_by("numero")
    assert (r1.estado, r2.estado, r2.numero) == (Version.CERRADA, Version.ABIERTA, 2)
    assert r2.anterior == r1 and r2.documento_origen_id == documento.pk
    documento.refresh_from_db()
    assert documento.version == r2 and documento.estado == DocumentoCliente.IMPORTADO
    # la versión anterior sigue como estaba
    assert Linea.objects.filter(version=r1).count() == 4
    assert Linea.objects.get(version=r1, codigo="DEM010").medicion_cliente == D("12.5")
    nuevas = {ln.codigo: ln for ln in Linea.objects.filter(version=r2)}
    assert set(nuevas) == {"DEM010", "DEM020", "ALB010", "ALB020", "ALB030", "PIN010"}
    assert nuevas["DEM020"].eliminada_cliente and not nuevas["DEM010"].eliminada_cliente
    alb010 = nuevas["ALB010"]
    assert (alb010.resumen, alb010.unidad) == ("Tabique de ladrillo hueco doble", "m³")
    assert nuevas["ALB020"].precio_referencia == D("12")  # el precio, en silencio
    assert nuevas["ALB030"].capitulo.codigo == "02.01" and nuevas["ALB030"].capitulo.version == r2
    pintura = nuevas["PIN010"].capitulo
    assert (pintura.codigo, pintura.titulo, pintura.padre) == ("03", "Pintura", None)
    assert Capitulo.objects.filter(version=r2).count() == 4
    importacion = Importacion.objects.get(tipo=Importacion.BC3_CLIENTE, deshecha_en=None,
                                          resumen__startswith="Versión")  # fmt: skip
    assert importacion.resumen == (f"Versión {r2}: 1 medición cambiada, 1 texto cambiado, 2 "
                                   "nuevas y 1 eliminada por el cliente")  # fmt: skip
    ficha = gerencia.get(f"/presupuestos/{importado.pk}/").content.decode()
    assert f"Presupuesto {r2}" in ficha and "Eliminada por el cliente" in ficha


def test_al_cambiar_la_medicion_se_conserva_lo_propio_de_la_linea(gerencia, importado):
    _aplicar(gerencia, _comparar(gerencia, importado))
    r2 = importado.version_actual
    antes = Linea.objects.get(version__numero=1, codigo="DEM010")
    linea = Linea.objects.get(version=r2, codigo="DEM010")
    assert linea.medicion_cliente == D("15") and linea.linea_anterior == antes
    propio = (linea.medicion_revisada, linea.descripcion_trabajo, linea.clase, linea.motivo)
    assert propio == (D("13"), "Con martillo eléctrico", Linea.OPCIONAL,
                      "A confirmar con la propiedad")  # fmt: skip
    assert linea.precio_referencia == D("8.5")
    assert [(x.comentario, x.parcial) for x in linea.mediciones.all()] == [("Todo", D("15"))]
    # las líneas de medición que no cambian se copian
    assert antes.mediciones.count() == 2


def test_desmarcar_un_cambio_lo_deja_como_estaba(gerencia, importado):
    documento = _comparar(gerencia, importado)
    _aplicar(gerencia, documento, desmarcadas=["DEM010", "DEM020", "PIN010"])
    r2 = importado.version_actual
    lineas = {ln.codigo: ln for ln in Linea.objects.filter(version=r2)}
    assert lineas["DEM010"].medicion_cliente == D("12.5")
    assert lineas["DEM010"].mediciones.count() == 2
    assert not lineas["DEM020"].eliminada_cliente and "PIN010" not in lineas
    assert not Capitulo.objects.filter(version=r2, codigo="03").exists()


def test_eliminadas_fuera_del_total_y_recuperables(gerencia, importado):
    _aplicar(gerencia, _comparar(gerencia, importado))
    r1, r2 = importado.versiones.order_by("numero")
    comparacion = versiones.comparar_versiones(r1, r2)
    demoliciones = next(g for g in comparacion.grupos if g.titulo == "01 Demoliciones")
    assert (demoliciones.total_a, demoliciones.total_b) == (D("206.25"), D("127.50"))
    dem020 = next(f for f in demoliciones.filas if f["codigo"] == "DEM020")
    assert dem020["tipos"] == ["eliminada"] and dem020["importe_b"] is None
    linea = Linea.objects.get(version=r2, codigo="DEM020")
    url = f"/presupuestos/{importado.pk}/nodos/l{linea.pk}/recuperar/"
    assert gerencia.post(url).status_code == 204
    linea.refresh_from_db()
    assert not linea.eliminada_cliente
    motivo = linea.history.first().history_change_reason
    assert motivo == "Recuperada: el cliente la había eliminado"
    assert gerencia.post(url).status_code == 422  # ya no está eliminada
    otra = Linea.objects.get(version=r2, codigo="DEM010")
    respuesta = gerencia.post(f"/presupuestos/{importado.pk}/nodos/l{otra.pk}/recuperar/")
    assert respuesta.status_code == 422
    demoliciones = next(g for g in versiones.comparar_versiones(r1, r2).grupos
                        if g.titulo == "01 Demoliciones")  # fmt: skip
    assert demoliciones.total_b == D("227.50")


def test_una_eliminada_que_vuelve_a_venir(gerencia, importado):
    _aplicar(gerencia, _comparar(gerencia, importado))
    documento = _comparar(gerencia, importado, m.presupuesto())  # vuelve el proyecto inicial
    fila = _fila(documento, "DEM020")
    assert fila["tipos"] == ["nueva"]
    assert "Estaba eliminada por el cliente: vuelve." in fila["avisos"]
    _aplicar(gerencia, documento)
    r3 = importado.version_actual
    assert r3.numero == 3
    assert not Linea.objects.get(version=r3, codigo="DEM020").eliminada_cliente
    assert Linea.objects.filter(version=r3, codigo="DEM020").count() == 1


def test_casar_por_codigo_repetido_y_por_resumen(gerencia, nuevo_presupuesto, gerente):
    presupuesto = nuevo_presupuesto()
    version = presupuesto.version_actual
    servicios.nueva_linea(version, gerente, codigo="R1", resumen="Uno", orden_cliente=1,
                          medicion_cliente=D("1"))  # fmt: skip
    servicios.nueva_linea(version, gerente, codigo="R1", resumen="Uno bis", orden_cliente=2,
                          medicion_cliente=D("2"))  # fmt: skip
    servicios.nueva_linea(version, gerente, resumen="Zócalo de madera", orden_cliente=3,
                          medicion_cliente=D("5"))  # fmt: skip
    servicios.nueva_linea(version, gerente, resumen="Repetida", orden_cliente=4,
                          medicion_cliente=D("1"))  # fmt: skip
    servicios.nueva_linea(version, gerente, resumen="Repetida", orden_cliente=5,
                          medicion_cliente=D("1"))  # fmt: skip
    servicios.nueva_linea(version, gerente, resumen="Añadida a mano")
    partida = {"tipo": "partida", "incluir": True, "unidad": "", "texto": ""}
    lectura = {"elementos": [
        {**partida, "codigo": "R1", "resumen": "Uno", "medicion": "1"},
        {**partida, "codigo": "R1", "resumen": "Uno bis", "medicion": "3"},
        {**partida, "codigo": "", "resumen": "ZOCALO  de madera.", "medicion": "6"},
        {**partida, "codigo": "", "resumen": "Repetida", "medicion": "1"},
    ]}  # fmt: skip
    documento = DocumentoCliente.objects.create(
        version=version, formato="bc3", nombre="x.bc3", estado=DocumentoCliente.REVISAR,
        modo=DocumentoCliente.ACTUALIZAR, lectura=lectura)  # fmt: skip
    filas = versiones.comparar(documento)["filas"]
    resumen = [((f["ahora"] or f["antes"])["resumen"], f["tipos"]) for f in filas]
    assert resumen == [
        ("Uno", ["igual"]),
        ("Uno bis", ["medicion"]),
        ("ZOCALO  de madera.", ["medicion"]),
        ("Repetida", ["nueva"]),  # el resumen se repite en la versión: no se casa
        ("Repetida", ["eliminada"]),
        ("Repetida", ["eliminada"]),
    ]  # la añadida a mano no sale: no es del cliente
    assert versiones.normalizar("  Zócalo, DE madera. ") == "zocalo de madera"


# ── Comparar versiones, notas y versión anterior ───────────────────────────────


def test_comparar_versiones_por_capitulo(gerencia, importado):
    _aplicar(gerencia, _comparar(gerencia, importado))
    html = gerencia.get(f"/presupuestos/{importado.pk}/versiones/comparar/").content.decode()
    assert "Antes: <a" in html and f"{importado.numero} R2" in html
    assert "1 medición cambiada, 1 texto cambiado, 2 nuevas y 1 eliminada por el cliente" in html
    assert "01 Demoliciones" in html and "206,25" in html and "127,50" in html
    assert "-78,75" in html  # diferencia del capítulo
    assert "12,500" in html and "15,000" in html and "2,500" in html
    assert 'data-filtros="tabla-versiones"' in html and 'data-tipos="medicion"' in html
    assert "proyecto.bc3" in html and "/original/" in html


def test_comparar_versiones_eliminada_tachada_y_texto_antes_y_despues(gerencia, importado):
    _aplicar(gerencia, _comparar(gerencia, importado))
    html = gerencia.get(f"/presupuestos/{importado.pk}/versiones/comparar/").content.decode()
    dem020 = html[html.index("DEM020") : html.index("</tbody>", html.index("DEM020"))]
    assert dem020.count("<del>4,000</del>") == 1  # la medición después, tachada
    alb010 = html[html.index("ALB010") : html.index("</tbody>", html.index("ALB010"))]
    assert '<del class="text-body-secondary">Tabique de ladrillo hueco</del><br>' in alb010
    assert "Tabique de ladrillo hueco doble" in alb010
    assert '<del class="text-body-secondary">m²</del> → m³' in alb010


def test_las_cabeceras_de_capitulo_se_ocultan_con_sus_filas(gerencia, importado):
    """Las dos comparaciones marcan cabecera y filas de cada capítulo; el script oculta la
    cabecera que se queda sin filas (no hay navegador en los tests: se comprueba el marcado)."""
    documento = _comparar(gerencia, importado)
    html = gerencia.get(_url(documento)).content.decode()
    grupos = html.count("data-cabecera=")
    assert grupos >= 3 and 'data-grupo="g1"' in html and f'data-grupo="g{grupos}"' in html
    _aplicar(gerencia, documento)
    html = gerencia.get(f"/presupuestos/{importado.pk}/versiones/comparar/").content.decode()
    grupos = html.count("data-cabecera=")
    assert grupos >= 3 and f'data-grupo="g{grupos}"' in html
    total = html.index(">Total</th>")
    assert "data-cabecera" not in html[total - 200 : total]  # el total no se oculta
    js = (Path(settings.BASE_DIR) / "static/presupuestos/filtro-cambios.js").read_text()
    assert "[data-cabecera]" in js and ":not([hidden])" in js


def test_con_una_sola_version_no_hay_nada_que_comparar(gerencia, nuevo_presupuesto):
    presupuesto = nuevo_presupuesto()
    respuesta = gerencia.get(f"/presupuestos/{presupuesto.pk}/versiones/comparar/", follow=True)
    assert "El presupuesto solo tiene una versión." in respuesta.content.decode()
    assert 'id="versiones"' not in respuesta.content.decode()


def test_sin_ver_importes_no_ve_precios_ni_importes_de_la_comparacion(cliente_con_rol, empresa,
                                                                       importado):  # fmt: skip
    tecnico = cliente_con_rol("Oficina técnica")
    documento = _comparar(tecnico, importado)
    Rol.objects.get(nombre="Oficina técnica").permisos.filter(parte="presupuestos").update(
        ver_importes=False)  # fmt: skip
    html = tecnico.get(_url(documento)).content.decode()
    assert "8,50" not in html and "Importe" not in html
    _aplicar(tecnico, documento)
    html = tecnico.get(f"/presupuestos/{importado.pk}/versiones/comparar/").content.decode()
    assert "Importe" not in html and "206,25" not in html and "127,50" not in html
    assert "12,500" in html and "15,000" in html  # las mediciones sí


def test_versiones_con_fecha_documento_y_nota(gerencia, importado, cliente_con_rol):
    documento = _comparar(gerencia, importado)
    _aplicar(gerencia, documento)
    r1, r2 = importado.versiones.order_by("numero")
    ficha = f"/presupuestos/{importado.pk}/"
    html = gerencia.get(ficha).content.decode()
    assert 'id="versiones"' in html and f"Comparar con la {r1}" in html
    assert f"{_url(documento, 'original/')}" in html and "proyecto.bc3" in html
    # la primera versión enseña el documento importado en ella, con su descarga
    primero = DocumentoCliente.objects.exclude(pk=documento.pk).get()
    inicio = html.index('id="versiones"')
    tarjeta = html[inicio : html.index("</details>", inicio)]
    assert tarjeta.count("proyecto.bc3") == 2 and _url(primero, "original/") in tarjeta
    assert timezone.localtime(r2.creado_en).strftime("%d/%m/%Y") in html
    respuesta = gerencia.post(f"{ficha}versiones/2/nota/", {"nota": " Proyecto modificado nº 2 "})
    assert respuesta.status_code == 302 and respuesta.url == ficha
    r2.refresh_from_db()
    assert r2.nota == "Proyecto modificado nº 2"
    assert "«Proyecto modificado nº 2»" in gerencia.get(ficha).content.decode()
    comparar = gerencia.get(f"{ficha}versiones/comparar/").content.decode()
    assert "«Proyecto modificado nº 2»" in comparar
    # la versión cerrada se ve, sin poder cambiarla, y también se le pone nota
    html = gerencia.get(f"{ficha}?version=1").content.decode()
    assert f"Estás viendo la versión {r1}, cerrada" in html
    assert "Versión cerrada: no se cambia" in html
    assert 'id="barra-fila"' not in html
    assert gerencia.post(f"{ficha}versiones/1/nota/", {"nota": "Proyecto inicial"}).url == (
        f"{ficha}?version=1")  # fmt: skip
    # quien no edita presupuestos no pone notas
    admin = cliente_con_rol("Administración")
    assert 'name="nota"' not in admin.get(ficha).content.decode()
    assert admin.post(f"{ficha}versiones/2/nota/", {"nota": "x"}).status_code == 403


# ── Deshacer ───────────────────────────────────────────────────────────────────


def test_deshacer_borra_la_version_nueva_y_reabre_la_anterior(gerencia, importado):
    documento = _comparar(gerencia, importado)
    _aplicar(gerencia, documento)
    html = gerencia.get(_url(documento)).content.decode()
    assert "se borra la versión" in html and "entera y se abre otra vez la anterior" in html
    respuesta = gerencia.post(_url(documento, "deshacer/"), {"confirmo": "1"}, follow=True)
    numero = importado.numero
    texto = f"versión {numero} R2 borrada y versión {numero} abierta otra vez"
    assert texto in respuesta.content.decode()
    assert list(importado.versiones.values_list("numero", "estado")) == [(1, Version.ABIERTA)]
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.DESHECHO and documento.version.numero == 1
    assert Linea.objects.count() == 4 and not Linea.objects.filter(eliminada_cliente=True).exists()
    assert Importacion.objects.filter(deshecha_en__isnull=False).count() == 1


def test_no_se_deshace_si_la_version_nueva_se_ha_tocado(gerencia, importado, gerente):
    documento = _comparar(gerencia, importado)
    _aplicar(gerencia, documento)
    linea = Linea.objects.get(version=importado.version_actual, codigo="ALB020")
    linea.medicion_revisada = D("79")
    servicios.guardar_linea(linea, gerente)
    documento.refresh_from_db()
    assert "se ha cambiado después de crearla" in versiones.motivo_para_no_deshacer(documento)
    html = gerencia.get(_url(documento)).content.decode()
    assert "No se puede deshacer" in html and 'name="confirmo"' not in html
    gerencia.post(_url(documento, "deshacer/"), {"confirmo": "1"})
    assert importado.versiones.count() == 2


def test_presupuesto_aceptado_no_se_actualiza(gerencia, importado):
    documento = _subir(gerencia, importado, modificado(), modo="actualizar")
    Presupuesto.objects.filter(pk=importado.pk).update(estado=Presupuesto.ACEPTADO)
    datos = {"filas": json.dumps({}), "accion": "comparar"}
    respuesta = gerencia.post(_url(documento, "revisar/"), datos, follow=True)
    assert "El presupuesto está aceptado" in respuesta.content.decode()
    documento.refresh_from_db()
    assert documento.estado == DocumentoCliente.REVISAR


def test_lineas_de_medicion_y_subtotales_se_copian(gerencia, importado):
    _aplicar(gerencia, _comparar(gerencia, importado))
    r2 = importado.version_actual
    assert LineaMedicion.objects.filter(linea__version=r2).count() == 1  # DEM010 cambió
    assert LineaMedicion.objects.filter(linea__version__numero=1).count() == 2


def test_las_notas_de_las_lineas_pasan_a_la_version_nueva(gerencia, importado, gerente):
    linea = Linea.objects.get(codigo="ALB020")
    NotaLinea.objects.create(linea=linea, tipo=NotaLinea.AVISO, texto="Sin huecos",
                             creado_por=gerente)  # fmt: skip
    _aplicar(gerencia, _comparar(gerencia, importado))
    copia = Linea.objects.get(codigo="ALB020", version__numero=2)
    assert [(n.tipo, n.texto) for n in copia.notas.all()] == [("aviso", "Sin huecos")]
    assert linea.notas.count() == 1  # la de la versión cerrada sigue en su sitio


def test_la_valoracion_pasa_a_la_version_nueva_con_el_importe_de_la_medicion_nueva(
    gerencia, importado, gerente, monkeypatch
):
    from presupuestos import valoracion

    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("23.6250"), "calculado"))
    linea = Linea.objects.get(codigo="DEM010")
    linea.precio_mo_ud = D("2.00")
    recurso = valoracion.DatosRecurso(tipo="material", descripcion="Sacos", consumo=D("1"),
                                      precio=D("1"))  # fmt: skip
    valoracion.guardar_valoracion(linea, gerente, [recurso])
    linea.refresh_from_db()
    _aplicar(gerencia, _comparar(gerencia, importado))
    nueva = Linea.objects.get(version__numero=2, codigo="DEM010")
    # Medición 12,5 → 15: precio conservado, importe con la medición nueva
    assert nueva.precio_ud == linea.precio_ud and nueva.descompuesto.count() == 1
    assert nueva.importe == (linea.precio_ud * D("15")).quantize(D("0.01"))
