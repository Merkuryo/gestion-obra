"""Pantallas de presupuestos: lista, alta, ficha, cabecera con cliente y contacto, editor de
capítulos y líneas, fichas de tercero y contacto, y permisos."""

import json
import re
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError

from presupuestos import servicios
from presupuestos.models import Capitulo, Linea, Presupuesto
from presupuestos.views import presupuestos_con_lineas
from terceros.models import Contacto, Tercero

pytestmark = pytest.mark.django_db


@pytest.fixture
def gerencia(cliente_con_rol, empresa):
    return cliente_con_rol("Gerencia")


# ── Permisos ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("rol, ver, editar", [
    ("Gerencia", 200, 200), ("Oficina técnica", 200, 200), ("Administración", 200, 403),
    ("Jefe de obra", 200, 403), ("Encargado", 403, 403), (None, 403, 403),
])  # fmt: skip
def test_permisos_por_rol(cliente_con_rol, empresa, nuevo_presupuesto, rol, ver, editar):
    p = nuevo_presupuesto()
    cliente = cliente_con_rol(rol)
    assert cliente.get("/presupuestos/").status_code == ver
    assert cliente.get(f"/presupuestos/{p.pk}/").status_code == ver
    assert cliente.get("/presupuestos/nuevo/").status_code == editar
    respuesta = cliente.post(f"/presupuestos/{p.pk}/nodos/nuevo/", {"tipo": "linea"})
    assert respuesta.status_code == editar
    lanzador = cliente.get("/").content.decode()
    assert ('href="/presupuestos/"' in lanzador) == (ver == 200)


def test_solo_lectura_sin_editor(cliente_con_rol, empresa, nuevo_presupuesto, gerente):
    p = nuevo_presupuesto()
    servicios.nueva_linea(p.version_actual, gerente, resumen="Tabique")
    html = cliente_con_rol("Administración").get(f"/presupuestos/{p.pk}/").content.decode()
    assert "Tabique" in html and "Solo lectura" not in html  # la cabecera, deshabilitada
    assert 'id="barra-fila"' not in html and 'data-raiz="linea"' not in html


# ── Lista ──────────────────────────────────────────────────────────────────────


def test_lista_con_filtros_y_busqueda(gerencia, nuevo_presupuesto, nuevo_tercero, nuevo_contacto,
                                      gerente):  # fmt: skip
    otro = nuevo_tercero("Reformas Peñalara")
    ana = nuevo_contacto("Ana Ruiz", tercero=otro)
    a = nuevo_presupuesto(obra_prevista_nombre="Nave industrial", obra_prevista_poblacion="Tudela")
    b = nuevo_presupuesto(cliente=otro, contacto=ana, tipo=Presupuesto.FIRME,
                          obra_prevista_nombre="Colegio")  # fmt: skip
    for clase in ("incluida", "incluida", "excluida"):
        servicios.nueva_linea(a.version_actual, gerente, clase=clase)

    def numeros(url):
        html = gerencia.get(url).content.decode()
        return set(re.findall(r">\s*(\d{8}(?:-\d+)?)\s*<", html))

    html = gerencia.get("/presupuestos/").content.decode()
    assert numeros("/presupuestos/") == {a.numero, b.numero}
    assert "Nave industrial, Tudela" in html and "Ana Ruiz" in html and "Obra en firme" in html
    cuentas = {x.numero: (x.num_incluidas, x.num_lineas) for x in presupuestos_con_lineas()}
    assert cuentas == {a.numero: (2, 3), b.numero: (0, 0)}
    assert "Líneas (incluidas / total)" in html and "2 / 3" in html
    assert numeros(f"/presupuestos/?cliente={a.cliente_id}") == {a.numero}
    assert numeros("/presupuestos/?tipo=firme") == {b.numero}
    assert numeros("/presupuestos/?q=tudela") == {a.numero}
    assert numeros("/presupuestos/?q=penalara") == {b.numero}  # sin tildes


# ── Alta y cabecera ────────────────────────────────────────────────────────────


def _alta(**extra):
    return {"tipo": "estudio", "obra_prevista_nombre": "Reforma de oficinas", **extra}


def test_alta_de_presupuesto(gerencia, cliente, empresa):
    html = gerencia.get("/presupuestos/nuevo/").content.decode()
    assert "Elige: estudio u obra en firme" in html and "Nuevo cliente potencial" in html
    respuesta = gerencia.post("/presupuestos/nuevo/", _alta(tipo=""))
    assert "Este campo es obligatorio" in respuesta.content.decode()
    datos = _alta(cliente=cliente.pk, forma_pago="pagare")
    respuesta = gerencia.post("/presupuestos/nuevo/", datos, follow=True)
    p = Presupuesto.objects.get()
    assert respuesta.redirect_chain[-1][0] == f"/presupuestos/{p.pk}/"
    html = respuesta.content.decode()
    assert f"Presupuesto {p.numero} creado" in html
    assert (p.validez_dias, p.pct_financiero, p.forma_pago) == (30, D("0.00"), "pagare")
    assert "Pagaré" in html and "especial de la obra" in html  # condición efectiva y su origen


def test_alta_rapida_de_cliente_y_contacto(gerencia, empresa):
    respuesta = gerencia.post("/presupuestos/clientes/nuevo/", {"razon_social": "Obras Nuevas SL",
                                                                "nif": ""})  # fmt: skip
    nuevo = Tercero.objects.get(razon_social="Obras Nuevas SL")
    assert nuevo.cliente_potencial and not nuevo.es_subcontrata
    assert respuesta["HX-Retarget"] == "#id_cliente"
    assert f'value="{nuevo.pk}" selected' in respuesta.content.decode()
    assert "cliente-cambiado" in respuesta["HX-Trigger"]
    # Con errores, vuelve el formulario de la ventana
    respuesta = gerencia.post("/presupuestos/clientes/nuevo/", {"razon_social": ""})
    assert "HX-Retarget" not in respuesta and "obligatorio" in respuesta.content.decode()
    # Persona de contacto del cliente elegido
    respuesta = gerencia.post("/presupuestos/contactos/nuevo/", {"nombre": "Eva Sanz",
                                                                 "cliente": nuevo.pk})  # fmt: skip
    eva = Contacto.objects.get(nombre="Eva Sanz")
    assert eva.tercero == nuevo and respuesta["HX-Retarget"] == "#selector-contacto"
    assert f'value="{eva.pk}" selected' in respuesta.content.decode()


def test_selector_de_contacto_con_los_sin_empresa(gerencia, cliente, nuevo_contacto,
                                                  nuevo_tercero, nuevo_presupuesto):  # fmt: skip
    nuevo_contacto("Ana Ruiz", tercero=cliente)
    libre = nuevo_contacto("Luis Gil", cargo="Jefe de obra")
    nuevo_contacto("Eva Sanz", tercero=nuevo_tercero("Otra Empresa SL"))
    html = gerencia.get(f"/presupuestos/contactos/?cliente={cliente.pk}").content.decode()
    assert f"De {cliente}" in html and "Ana Ruiz" in html and "Luis Gil" in html
    assert "Eva Sanz" not in html  # de otra empresa
    html = gerencia.get(
        f"/presupuestos/contactos/?cliente={cliente.pk}&contacto_q=luis"
    ).content.decode()
    assert "Luis Gil" in html and "«luis»" in html
    # Al elegir uno sin empresa, ofrece asignarlo
    html = gerencia.get(
        f"/presupuestos/contactos/?cliente={cliente.pk}&contacto={libre.pk}"
    ).content.decode()
    assert "asignarlo a Obras del Norte SL" in html
    p = nuevo_presupuesto()
    datos = {"tipo": "estudio", "cliente": cliente.pk, "contacto": libre.pk,
             "obra_prevista_nombre": "Reforma", "validez_dias": "30", "pct_financiero": "0",
             "asignar_contacto": "on"}  # fmt: skip
    respuesta = gerencia.post(f"/presupuestos/{p.pk}/", datos)
    assert respuesta.status_code == 302
    libre.refresh_from_db()
    p.refresh_from_db()
    assert libre.tercero == cliente and p.contacto == libre
    # Uno de otra empresa no vale
    eva = Contacto.objects.get(nombre="Eva Sanz")
    respuesta = gerencia.post(f"/presupuestos/{p.pk}/", {**datos, "contacto": eva.pk})
    assert "es de Otra Empresa SL" in respuesta.content.decode()


# ── Editor de capítulos y líneas ───────────────────────────────────────────────


def test_editor_por_htmx(gerencia, nuevo_presupuesto, gerente):
    p = nuevo_presupuesto()
    url = f"/presupuestos/{p.pk}/nodos/"
    html = gerencia.post(f"{url}nuevo/", {"tipo": "capitulo"}).content.decode()
    capitulo = Capitulo.objects.get()
    assert f'id="n-c{capitulo.pk}"' in html and "fila-editando" in html
    respuesta = gerencia.post(f"{url}c{capitulo.pk}/", {"codigo": "01", "titulo": "Albañilería"})
    assert (
        "Albañilería" in respuesta.content.decode()
        and "fila-editando" not in respuesta.content.decode()
    )
    html = gerencia.post(
        f"{url}nuevo/", {"tipo": "linea", "dentro": f"c{capitulo.pk}"}
    ).content.decode()
    linea = Linea.objects.get()
    assert linea.capitulo == capitulo and 'name="partida"' in html  # selector del banco
    datos = {"codigo": "01.01", "unidad": "M2", "resumen": "Tabique", "medicion_cliente": "1.234,5",
             "clase": "incluida", "descripcion_original": "Texto del cliente"}  # fmt: skip
    html = gerencia.post(f"{url}l{linea.pk}/", datos).content.decode()
    linea.refresh_from_db()
    assert (linea.unidad, linea.medicion_cliente) == ("m²", D("1234.500"))
    assert "1.234,5" in html
    # La descripción original ya no se puede cambiar
    html = gerencia.get(f"{url}l{linea.pk}/?editar=1").content.decode()
    campo = html[html.index("<textarea") : html.index("</textarea>")]
    assert 'name="descripcion_original"' in campo and "disabled" in campo
    # Errores de la fila: vuelve el formulario con el mensaje
    html = gerencia.post(
        f"{url}l{linea.pk}/", {**datos, "medicion_cliente": "mucho"}
    ).content.decode()
    assert "No se entiende el número «mucho»" in html
    # Acciones de fila: 204 o 422 con el motivo
    assert gerencia.post(f"{url}l{linea.pk}/arriba/").status_code == 422
    respuesta = gerencia.post(f"{url}l{linea.pk}/sangrar/")
    assert respuesta.status_code == 422 and "capítulo" in respuesta.content.decode()
    assert gerencia.post(f"{url}l{linea.pk}/sacar/").status_code == 204
    assert gerencia.post(f"{url}l{linea.pk}/arriba/").status_code == 204  # sube sobre el capítulo
    assert gerencia.post(f"{url}l{linea.pk}/arriba/").status_code == 422  # ya es la primera
    assert gerencia.post(f"{url}l{linea.pk}/borrar/").status_code == 204
    assert gerencia.post(f"{url}l{linea.pk}/borrar/").status_code == 422  # ya no existe
    assert gerencia.post(f"{url}c{capitulo.pk}/volar/").status_code == 422
    assert gerencia.post(f"{url}x1/").status_code == 422


def test_ficha_con_el_arbol(gerencia, nuevo_presupuesto, gerente):
    p = nuevo_presupuesto()
    version = p.version_actual
    c = servicios.nuevo_capitulo(version, gerente, codigo="01", titulo="Albañilería")
    servicios.nueva_linea(version, gerente, dentro_de=c, codigo="01.01", resumen="Tabique",
                          clase=Linea.IN_SITU, medicion_cliente=D("12.5"))  # fmt: skip
    html = gerencia.get(f"/presupuestos/{p.pk}/").content.decode()
    assert "Albañilería" in html and "Tabique" in html and "A valorar in situ" in html
    assert "12,5" in html and "1 línea" in html and 'id="barra-fila"' in html
    assert "presupuestos/editor.js" in html


def test_mediciones_del_arbol_con_los_mismos_decimales(gerencia, nuevo_presupuesto, gerente):
    p = nuevo_presupuesto()
    for codigo, medicion in (("01", "60.11"), ("02", "452"), ("03", "1234.5")):
        servicios.nueva_linea(p.version_actual, gerente, codigo=codigo, resumen="Partida",
                              medicion_cliente=D(medicion))  # fmt: skip
    html = gerencia.get(f"/presupuestos/{p.pk}/").content.decode()
    medidas = re.findall(r'title="Medición del cliente">([^<]*)<', html)
    assert medidas == ["60,110", "452,000", "1.234,500"]


# ── Fichas de tercero y contacto ───────────────────────────────────────────────


def test_presupuestos_en_las_fichas_de_tercero_y_contacto(
    gerencia, cliente, nuevo_contacto, nuevo_presupuesto, cliente_con_rol
):
    ana = nuevo_contacto("Ana Ruiz", tercero=cliente)
    p = nuevo_presupuesto(contacto=ana, obra_prevista_nombre="Colegio público")
    html = gerencia.get(f"/terceros/{cliente.pk}/").content.decode()
    assert p.numero in html and "Colegio público" in html and "Nuevo presupuesto" in html
    html = gerencia.get(f"/terceros/contactos/{ana.pk}/").content.decode()
    assert p.numero in html
    # Filtro de contactos por presupuesto u obra prevista
    nuevo_contacto("Luis Gil", tercero=cliente)
    html = gerencia.get("/terceros/contactos/?obra=colegio").content.decode()
    assert "Ana Ruiz" in html and "Luis Gil" not in html
    html = gerencia.get(f"/terceros/contactos/?obra={p.numero}").content.decode()
    assert "Ana Ruiz" in html
    # Sin permiso de presupuestos, no se ven
    html = cliente_con_rol("Encargado").get("/").content.decode()
    assert 'href="/presupuestos/"' not in html


def test_condiciones_en_tercero_y_empresa(gerencia, cliente, empresa):
    empresa.forma_pago = "transferencia"
    empresa.save()
    html = gerencia.get(f"/terceros/{cliente.pk}/").content.decode()
    assert "Hereda: Transferencia, de la empresa" in html and "Notas de condiciones" in html
    html = gerencia.get("/ajustes/empresa/").content.decode()
    assert "Condiciones por defecto" in html and "Validez de los presupuestos" in html
    assert json.dumps("x")  # json en uso


# ── Eliminar un borrador ───────────────────────────────────────────────────────


def test_eliminar_un_borrador_que_no_se_ha_enviado(gerencia, nuevo_presupuesto, gerente):
    p = nuevo_presupuesto()
    linea = servicios.nueva_linea(p.version_actual, gerente)
    url = f"/presupuestos/{p.pk}/"
    html = gerencia.get(url).content.decode()
    assert "Eliminar el presupuesto" in html and 'name="confirmo"' in html
    # Sin confirmar, nada
    respuesta = gerencia.post(f"{url}eliminar/", {}, follow=True)
    assert "Marca la casilla" in respuesta.content.decode()
    assert Presupuesto.objects.filter(pk=p.pk).exists()
    respuesta = gerencia.post(f"{url}eliminar/", {"confirmo": "1"}, follow=True)
    assert respuesta.redirect_chain[-1][0] == "/presupuestos/"
    assert f"Presupuesto {p.numero} eliminado" in respuesta.content.decode()
    assert not Presupuesto.objects.filter(pk=p.pk).exists()
    assert not Linea.objects.filter(pk=linea.pk).exists()
    # Queda en el historial quién y cuándo
    borrado = Presupuesto.history.filter(id=p.pk, history_type="-").get()
    assert borrado.history_user.username == "u_Gerencia" and borrado.history_date
    assert borrado.history_change_reason == "Eliminado"
    # El número no se reutiliza
    assert nuevo_presupuesto().numero != p.numero


def test_no_se_elimina_si_se_ha_enviado_o_sin_permiso(cliente_con_rol, empresa,
                                                      nuevo_presupuesto, gerente):  # fmt: skip
    from presupuestos.models import Version

    p = nuevo_presupuesto()
    # Sin permiso de editar presupuestos
    administracion = cliente_con_rol("Administración")
    assert (
        "Eliminar el presupuesto"
        not in administracion.get(f"/presupuestos/{p.pk}/").content.decode()
    )
    assert (
        administracion.post(f"/presupuestos/{p.pk}/eliminar/", {"confirmo": "1"}).status_code == 403
    )
    # Enviado alguna vez: ya no
    Version.objects.filter(presupuesto=p).update(estado=Version.ENVIADA)
    assert not servicios.se_puede_eliminar(p)
    with pytest.raises(ValidationError, match="ya se ha enviado"):
        servicios.eliminar_presupuesto(p, gerente)
    Version.objects.filter(presupuesto=p).update(estado=Version.ABIERTA)
    Presupuesto.objects.filter(pk=p.pk).update(estado=Presupuesto.ENVIADO)
    p.refresh_from_db()
    assert not servicios.se_puede_eliminar(p)
    gerencia = cliente_con_rol("Gerencia")
    assert "Eliminar el presupuesto" not in gerencia.get(f"/presupuestos/{p.pk}/").content.decode()
    respuesta = gerencia.post(f"/presupuestos/{p.pk}/eliminar/", {"confirmo": "1"}, follow=True)
    assert "no se puede eliminar" in respuesta.content.decode()
    assert Presupuesto.objects.filter(pk=p.pk).exists()


def test_al_eliminar_el_cliente_vuelve_a_poder_borrarse(nuevo_presupuesto, cliente, gerente):
    p = nuevo_presupuesto()
    assert cliente.tiene_documentos()
    servicios.eliminar_presupuesto(p, gerente)
    assert not cliente.tiene_documentos()


def test_cambiar_cliente_y_contacto_no_toca_los_demas_campos(gerencia, cliente, nuevo_tercero,
                                                              nuevo_contacto):  # fmt: skip
    """Lo que hace la página al cambiar el cliente o el contacto: pide solo el selector de
    contacto, que no trae otros campos; el alta lleva todo lo rellenado."""
    otro = nuevo_tercero("Reformas Peñalara")
    eva = nuevo_contacto("Eva Sanz", tercero=otro)
    html = gerencia.get(f"/presupuestos/nuevo/?cliente={cliente.pk}").content.decode()
    assert f'<option value="{cliente.pk}" selected>' in html
    assert f"De {cliente}" in html  # los contactos del cliente de la dirección
    respuesta = gerencia.get("/presupuestos/contactos/", {"cliente": otro.pk, "contacto": ""})
    fragmento = respuesta.content.decode()
    assert 'id="selector-contacto"' in fragmento and 'name="tipo"' not in fragmento
    assert 'name="obra_prevista_nombre"' not in fragmento and "<form" not in fragmento
    datos = {"tipo": "firme", "cliente": otro.pk, "contacto": eva.pk,
             "obra_prevista_nombre": "Colegio", "obra_prevista_poblacion": "Tudela"}  # fmt: skip
    respuesta = gerencia.post("/presupuestos/nuevo/", datos)
    assert respuesta.status_code == 302
    p = Presupuesto.objects.get(cliente=otro)
    assert (p.tipo, p.contacto, p.obra_prevista_poblacion) == ("firme", eva, "Tudela")
    # Con un error en otro campo, lo elegido sigue elegido
    respuesta = gerencia.post("/presupuestos/nuevo/", {**datos, "obra_prevista_nombre": ""})
    html = respuesta.content.decode()
    assert '<option value="firme" selected>' in html and f'value="{eva.pk}" selected' in html
