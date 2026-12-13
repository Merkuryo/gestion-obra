"""Toda la aplicación en español de España, aunque el navegador pida otro idioma: textos de
pantalla, errores de Django y formatos de fecha y número."""

import datetime
import re
from decimal import Decimal
from html import unescape

import pytest
from django.template import Context, Template
from django.utils import formats

pytestmark = pytest.mark.django_db

INGLES = re.compile(
    r"\b(the|this|that|field|required|enter|valid|invalid|please|ensure|characters|save|"
    r"cancel|search|next|previous|page|delete|edit|submit|close|loading|choose|select|"
    r"password|username|login|logout|log in|log out|sign|yes|show|hide|more|less|home|back|"
    r"settings|value|label|phone|mobile|notes|first|last|name|company|title|organization|"
    r"number|date|user|users|groups|history|changed|added|deleted|none|unknown|currently|"
    r"clear|change|file|files|no file chosen|browse|breadcrumb|toggle|navigation|dismiss|"
    r"step|steps|view|filter|actions|options|status|progress|warning|success|read only)\b",
    re.IGNORECASE,
)
EN = {"HTTP_ACCEPT_LANGUAGE": "en-US,en;q=0.9"}


def _textos(html: str) -> str:
    """Lo que ve el usuario: el texto y los atributos que se leen (placeholder, title,
    aria-label, alt, value de botones)."""
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
    atributos = re.findall(r'\b(?:placeholder|title|aria-label|alt)="([^"]*)"', html)
    botones = re.findall(r'<input[^>]*type="(?:submit|button)"[^>]*value="([^"]*)"', html)
    texto = re.sub(r"<[^>]+>", " ", html)
    return unescape(" ".join([texto, *atributos, *botones]))


def _sin_ingles(html, donde):
    hallado = INGLES.findall(_textos(html))
    assert not hallado, f"{donde}: {sorted(set(hallado))}"


@pytest.fixture
def datos(empresa, gerente_cliente):
    from catalogos import servicios as catalogos
    from catalogos.models import Partida, Recurso
    from empresa.models import Seccion
    from terceros import servicios as terceros
    from terceros.models import Contacto, Tercero

    usuario = gerente_cliente.usuario
    seccion = Seccion.objects.create(codigo="PI", nombre="Pintura")
    tercero = terceros.guardar_tercero(Tercero(razon_social="Obras del Norte SL",
                                               es_cliente=True), usuario)  # fmt: skip
    contacto = terceros.guardar_contacto(Contacto(nombre="Ana Ruiz", tercero=tercero), usuario)
    propio = catalogos.banco_propio()
    recurso = Recurso.objects.create(banco=propio, codigo="MO-1", resumen="Oficial", unidad="h",
                                     tipo=Recurso.MANO_OBRA, precio=Decimal("20"))  # fmt: skip
    partida = Partida.objects.create(banco=propio, codigo="P-1", resumen="Pintura plástica",
                                     unidad="m²")  # fmt: skip
    from presupuestos import servicios as presupuestos
    from presupuestos.models import Presupuesto

    presupuesto = presupuestos.crear_presupuesto(
        Presupuesto(cliente=tercero, tipo="estudio", obra_prevista_nombre="Oficinas",
                    contacto=contacto), usuario)  # fmt: skip
    capitulo = presupuestos.nuevo_capitulo(presupuesto.version_actual, usuario, titulo="Muros")
    linea = presupuestos.nueva_linea(presupuesto.version_actual, usuario, dentro_de=capitulo,
                                     resumen="Tabique", unidad="m2")  # fmt: skip
    # PDF del cliente: uno eligiendo páginas, otro en revisión y otro importado
    from django.core.files.uploadedfile import SimpleUploadedFile

    from importadores.tests.pdf_muestra import libro
    from presupuestos import documentos

    def subir():
        fichero = SimpleUploadedFile("proyecto.pdf", libro(), "application/pdf")
        return documentos.subir(presupuesto.version_actual, fichero, usuario)

    eligiendo, revisando, importado = subir(), subir(), subir()
    for documento in (revisando, importado):
        documentos.elegir_tramos(documento, documento.tramos, usuario)
    importado.refresh_from_db()
    documentos.importar(importado, usuario)
    # Excel del cliente: uno eligiendo columnas, otro en revisión (con el mapeo del cliente)
    # y otro importado
    from importadores.tests.excel_muestra import presupuesto as excel
    from presupuestos import documentos_excel

    def subir_excel():
        fichero = SimpleUploadedFile("partidas.xlsx", excel(), "application/octet-stream")
        return documentos_excel.subir(presupuesto.version_actual, fichero, usuario)

    columnas = subir_excel()
    documentos_excel.confirmar_columnas(columnas, columnas.mapeo, usuario)
    columnas.refresh_from_db()
    documentos.volver_a_elegir(columnas, usuario)
    revision_excel, excel_importado = subir_excel(), subir_excel()
    documentos.importar(excel_importado, usuario)
    # BC3 del cliente: uno en revisión y otro importado
    from importadores.tests.bc3_muestra import presupuesto as bc3
    from presupuestos import documentos_bc3

    def subir_bc3():
        fichero = SimpleUploadedFile("proyecto.bc3", bc3(), "application/octet-stream")
        return documentos_bc3.subir(presupuesto.version_actual, fichero, usuario)

    revision_bc3, bc3_importado = subir_bc3(), subir_bc3()
    documentos.importar(bc3_importado, usuario)
    # Actualizar mediciones: una versión nueva creada y otro documento comparándose con ella
    from presupuestos import versiones

    def actualizar():
        fichero = SimpleUploadedFile("modificado.bc3", bc3(), "application/octet-stream")
        documento = documentos_bc3.subir(presupuesto.version_actual, fichero, usuario,
                                         modo="actualizar")  # fmt: skip
        return versiones.preparar(documento, usuario)

    version_nueva = actualizar()
    versiones.aplicar(version_nueva, usuario)
    comparando = actualizar()
    # la línea y el capítulo que se editan, los de la versión nueva (la R1 queda cerrada)
    from presupuestos.models import Capitulo, Linea

    linea = Linea.objects.get(linea_anterior=linea)
    # Conexión con tu asistente de IA: un token y una llamada en el registro
    from conector import registro, tokens
    from conector.models import LlamadaMCP

    token, _ = tokens.crear(usuario, "Portátil", 90, usuario)
    registro.registrar(token=token, herramienta="buscar_partidas", argumentos={"texto": "yeso"},
                       resultado=LlamadaMCP.BIEN)  # fmt: skip
    # Propuestas del asistente: una nota pendiente, una partida aceptada y un descompuesto del banco
    from conector import propuestas
    from conector.models import Propuesta

    nota = propuestas.crear(usuario, Propuesta.NOTA, {"tipo": "aviso", "texto": "Sin huecos"},
                            linea=linea, explicacion="La medición no los descuenta.")  # fmt: skip
    aceptada = propuestas.aceptar(propuestas.crear(usuario, Propuesta.PARTIDA,
                                                   {"partida_id": partida.pk}, linea=linea),
                                  usuario)  # fmt: skip
    descompuesto = propuestas.crear(usuario, Propuesta.DESCOMPUESTO, {
        "codigo": "P-2", "unidad": "m2", "resumen": "Pintura con imprimación", "lineas": [
            {"recurso_id": recurso.pk, "rendimiento": "0.1"},
            {"codigo": "MT-IMP", "tipo": "material", "unidad": "l", "resumen": "Imprimación",
             "precio": "4.5", "fecha_precio": "2024-01-10", "fuente_precio": "Tarifa",
             "rendimiento": "0.2"}]})  # fmt: skip
    capitulo = Capitulo.objects.get(version=presupuesto.version_actual, titulo="Muros")
    # Costes: calendario, una persona, un gasto y el cierre de septiembre
    import datetime

    from estructura import servicios as estructura
    from estructura.models import CalendarioLaboral, GastoEstructura, Personal

    estructura.guardar_calendario(CalendarioLaboral(anio=2026), "01/01/2026 Año Nuevo", usuario)
    alta = datetime.date(2026, 1, 1)
    persona = estructura.guardar_personal(Personal(nombre="Operario", fecha_alta=alta), usuario,
                                          coste_mensual=Decimal("2500"))  # fmt: skip
    gasto = estructura.guardar_gasto(GastoEstructura(categoria="local", concepto="Alquiler",
                                                     importe=Decimal("900"), vigente_desde=alta),
                                     usuario)  # fmt: skip
    estructura.proponer_cierre(2026, 9, usuario)
    # Biblioteca de cláusulas
    from clausulas import servicios as clausulas
    from clausulas.models import CategoriaClausula, Clausula

    clausula = clausulas.guardar_clausula(Clausula(
        categoria=CategoriaClausula.objects.get(clave="pago"),
        texto="Condiciones de pago: **{forma_pago}**.", por_defecto=True), usuario)  # fmt: skip
    return {"costes": (persona, gasto, CalendarioLaboral.objects.get()), "clausula": clausula,
            "presupuesto": presupuesto, "linea": linea, "capitulo": capitulo,
            "seccion": seccion, "tercero": tercero, "contacto": contacto, "recurso": recurso,
            "partida": partida, "propuestas": (nota, aceptada, descompuesto),
            "documentos": (eligiendo, revisando, importado, columnas, revision_excel,
                           excel_importado, revision_bc3, bc3_importado, version_nueva,
                           comparando)}  # fmt: skip


@pytest.fixture
def gerente_cliente(client, usuario_con_rol):
    usuario = usuario_con_rol("Gerencia")
    client.force_login(usuario)
    client.usuario = usuario
    return client


def _urls(datos):
    """Las pantallas de la aplicación (y algunos fragmentos HTMX) con datos de ejemplo."""
    from django.contrib.auth import get_user_model

    from core.models import Rol

    rol = Rol.objects.first()
    documentos = f"/presupuestos/{datos['presupuesto'].pk}/documentos/"
    return [
        "/", "/ajustes/empresa/", "/ajustes/secciones/", "/ajustes/secciones/nueva/",
        f"/ajustes/secciones/{datos['seccion'].pk}/", "/ajustes/roles/", "/ajustes/roles/nuevo/",
        f"/ajustes/roles/{rol.pk}/", "/ajustes/usuarios/", "/ajustes/usuarios/nuevo/",
        f"/ajustes/usuarios/{get_user_model().objects.first().pk}/", "/cuentas/reset/Mg/x-y/",
        "/cuentas/reset/done/", "/banco/", "/banco/partidas/nueva/",
        f"/banco/partidas/{datos['partida'].pk}/", "/banco/recursos/", "/banco/recursos/nuevo/",
        f"/banco/recursos/{datos['recurso'].pk}/", "/banco/externos/", "/banco/buscar/",
        "/banco/buscar/?q=pintura", "/banco/importar/", "/banco/importar/plantilla/",
        "/terceros/", "/terceros/nuevo/", f"/terceros/{datos['tercero'].pk}/",
        "/terceros/contactos/", "/terceros/contactos/nuevo/",
        f"/terceros/contactos/{datos['contacto'].pk}/", "/terceros/contactos/importar/",
        "/terceros/contactos/importaciones/",
        "/presupuestos/", "/presupuestos/nuevo/", f"/presupuestos/{datos['presupuesto'].pk}/",
        f"/presupuestos/{datos['presupuesto'].pk}/nodos/l{datos['linea'].pk}/?editar=1",
        f"/presupuestos/{datos['presupuesto'].pk}/nodos/c{datos['capitulo'].pk}/?editar=1",
        f"/presupuestos/contactos/?cliente={datos['tercero'].pk}",
        *[f"{documentos}{d.pk}/" for d in datos["documentos"]],
        f"{documentos}{datos['documentos'][1].pk}/?avisos=1",
        f"{documentos}{datos['documentos'][0].pk}/miniaturas/",
        f"/presupuestos/{datos['presupuesto'].pk}/?version=1",
        f"/presupuestos/{datos['presupuesto'].pk}/versiones/comparar/",
        "/cuentas/password_change/", "/perfil/", "/ajustes/conexiones/",
        f"/presupuestos/{datos['presupuesto'].pk}/propuestas/", "/banco/propuestas/",
        *[f"/propuestas/{p.pk}/" for p in datos["propuestas"]],
        "/costes/", "/costes/?fecha=2026-03-01", "/costes/cierres/", "/costes/cierres/2026/9/",
        "/costes/gastos/", "/costes/gastos/nuevo/", f"/costes/gastos/{datos['costes'][1].pk}/",
        "/costes/personal/", "/costes/personal/nueva/",
        f"/costes/personal/{datos['costes'][0].pk}/", "/costes/calendario/",
        "/costes/calendario/nuevo/", f"/costes/calendario/{datos['costes'][2].pk}/",
        "/costes/festivos/2026/", "/costes/analisis/", "/costes/simulador/",
        f"/presupuestos/{datos['presupuesto'].pk}/parametros/",
        f"/presupuestos/{datos['presupuesto'].pk}/lineas/{datos['linea'].pk}/valorar/",
        f"/presupuestos/{datos['presupuesto'].pk}/resultados/",
        f"/presupuestos/{datos['presupuesto'].pk}/rechazar/",
        f"/presupuestos/{datos['presupuesto'].pk}/duplicar/",
        f"/presupuestos/{datos['presupuesto'].pk}/firme/",
        f"/presupuestos/{datos['presupuesto'].pk}/oferta.pdf?html=1",
        f"/presupuestos/{datos['presupuesto'].pk}/despiece.pdf?html=1",
        "/clausulas/", "/clausulas/?todas=1", "/clausulas/nueva/",
        f"/clausulas/{datos['clausula'].pk}/", "/clausulas/categorias/",
        "/clausulas/categorias/nueva/",
        f"/clausulas/categorias/{datos['clausula'].categoria_id}/",
        f"/presupuestos/{datos['presupuesto'].pk}/clausulas/",
        f"/presupuestos/{datos['presupuesto'].pk}/clausulas/?version=1",
        "/presupuestos/?rapido=por_seguir", "/presupuestos/?agrupar=cliente",
        "/presupuestos/?vista=kanban&tipo=estudio&poblacion=x&creado_desde=2026-01-01",
        f"/presupuestos/{datos['presupuesto'].pk}/seguimiento/",
        "/obras/",
    ]  # fmt: skip


def test_pantallas_en_espanol_aunque_el_navegador_pida_ingles(gerente_cliente, datos):
    urls = _urls(datos)
    for url in urls:
        respuesta = gerente_cliente.get(url, **EN)
        assert respuesta.status_code == 200, url
        _sin_ingles(respuesta.content.decode(), url)
    # Errores de los formularios (los mensajes de Django, en español)
    for url in ["/terceros/nuevo/", "/terceros/contactos/nuevo/", "/banco/partidas/nueva/",
                "/ajustes/secciones/nueva/", "/banco/importar/", "/presupuestos/nuevo/",
                "/presupuestos/clientes/nuevo/", "/presupuestos/contactos/nuevo/",
                "/cuentas/password_change/", "/perfil/", "/costes/gastos/nuevo/",
                "/costes/personal/nueva/", "/costes/calendario/nuevo/",
                f"/presupuestos/{datos['presupuesto'].pk}/parametros/",
                f"/presupuestos/{datos['presupuesto'].pk}/lineas/{datos['linea'].pk}/valorar/",
                f"/presupuestos/{datos['presupuesto'].pk}/rechazar/",
                f"/presupuestos/{datos['presupuesto'].pk}/duplicar/",
                "/clausulas/nueva/", "/clausulas/categorias/nueva/",
                ]:  # fmt: skip
        html = gerente_cliente.post(url, {}, **EN).content.decode()
        assert "obligatorio" in html, url
        _sin_ingles(html, f"{url} (errores)")
    html = gerente_cliente.post("/terceros/contactos/nuevo/", {"nombre": "Eva", "email": "x"},
                                **EN).content.decode()  # fmt: skip
    assert "Introduzca una dirección de correo electrónico válida" in html


def test_inicio_de_sesion_en_espanol(client, empresa):
    html = client.get("/cuentas/login/", **EN).content.decode()
    _sin_ingles(html, "login")
    html = client.post("/cuentas/login/", {"username": "nadie", "password": "x"},
                       **EN).content.decode()  # fmt: skip
    assert "correctos" in html
    _sin_ingles(html, "login (error)")
    _sin_ingles(client.get("/cuentas/password_reset/", **EN).content.decode(), "password_reset")


def test_formatos_de_espana():
    assert formats.number_format(Decimal("1234.56"), 2, use_l10n=True, force_grouping=True) == (
        "1.234,56"
    )
    plantilla = Template('{{ n|floatformat:"2g" }} · {{ f|date:"SHORT_DATE_FORMAT" }} · {{ f }}')
    texto = plantilla.render(Context({"n": Decimal("1234567.5"), "f": datetime.date(2026, 3, 5)}))
    assert texto == "1.234.567,50 · 05/03/2026 · 5 de marzo de 2026"
    assert formats.get_format("DATE_INPUT_FORMATS")[0] == "%d/%m/%Y"
    assert formats.get_format("FIRST_DAY_OF_WEEK") == 1


def test_ninguna_pagina_ensena_comentarios_de_plantilla(gerente_cliente, datos, client):
    """Un {# … #} de varias líneas no es un comentario en Django: sale como texto."""
    for url in _urls(datos):
        html = gerente_cliente.get(url).content.decode()
        assert "{#" not in html and "#}" not in html, url
    gerente_cliente.logout()
    html = gerente_cliente.get("/cuentas/login/").content.decode()
    assert "{#" not in html and "#}" not in html


def test_comentarios_de_plantilla_en_una_sola_linea():
    """Los {# … #} abren y cierran en la misma línea; los largos, con {% comment %}."""
    from pathlib import Path

    from django.conf import settings

    abiertos = []
    for ruta in sorted((Path(settings.BASE_DIR) / "templates").rglob("*.html")):
        for numero, linea in enumerate(ruta.read_text().splitlines(), 1):
            resto = linea
            while "{#" in resto:
                resto = resto[resto.index("{#") + 2 :]
                if "#}" not in resto:
                    abiertos.append(f"{ruta.name}:{numero}")
                    break
                resto = resto[resto.index("#}") + 2 :]
    assert abiertos == []


def test_sin_confirm_del_navegador():
    """Las confirmaciones van dentro de la página: el modal de Bootstrap de
    templates/componentes/_confirmar.html, incluido una sola vez en base.html."""
    import re
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[2]
    ficheros = [*raiz.glob("templates/**/*.html"),
                *(f for f in raiz.glob("static/**/*.js") if "vendor" not in f.parts)]  # fmt: skip
    # Ni confirm(), alert() ni prompt() del navegador, ni hx-confirm (que usa confirm())
    patron = re.compile(
        r"(?<![\w.])(confirm|alert|prompt)\(|window\.(confirm|alert|prompt)\b"
        r"|hx-confirm"
    )
    con_confirm = [str(f.relative_to(raiz)) for f in ficheros if patron.search(f.read_text())]
    assert ficheros and con_confirm == []
    base = (raiz / "templates/base.html").read_text()
    assert base.count('{% include "componentes/_confirmar.html" %}') == 1


def test_avisos_de_validacion_del_navegador_en_espanol(client, empresa):
    """Los campos con «required» escritos a mano usan la validación del navegador, que saldría
    en su idioma: base.html carga los mensajes en español para todas las páginas."""
    from django.conf import settings

    html = client.get("/cuentas/login/", **EN).content.decode()
    assert "componentes/validacion.js" in html and " required" in html
    js = (settings.BASE_DIR / "static" / "componentes" / "validacion.js").read_text()
    assert "Este campo es obligatorio." in js and "setCustomValidity" in js
