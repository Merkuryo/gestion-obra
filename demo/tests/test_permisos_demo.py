"""Permisos con los usuarios de la demostración: se recorren todas las páginas de la app que
enlaza Gerencia (que lo ve todo) y cada usuario de la demo entra o no según la tabla de permisos
por rol; el Encargado no ve importes en ninguna página de obra.

La demo se carga una sola vez para todo el módulo (en una transacción que se deshace al final).
"""

import datetime
import re

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import transaction
from django.test import Client
from django.urls import Resolver404, resolve
from django.utils.formats import number_format

CONTRASENA = "contrasena-de-prueba"
USUARIOS = {"gerencia": "G", "administracion": "A", "tecnico": "OT", "jefe": "JO",
            "encargado": "EN", "operario": "OP"}  # fmt: skip

# Quién entra en cada parte (la tabla de permisos por rol). «*»: solo en sus obras asignadas.
# En las pantallas generales (sin una obra), las obras y las valoradas se ven filtradas a las
# suyas; los presupuestos no (solo se abren los de sus obras, desde la obra).
ACCESO = {
    "ajustes": "G A OT",
    "roles": "G",
    "estructura": "G A",
    "personal": "G A",
    "cierre": "G A OT JO",
    "analisis": "G A",
    "banco": "G A OT JO",
    "terceros": "G A OT JO*",
    "clausulas": "G A OT",
    "presupuestos": "G A OT JO*",
    "aceptacion": "G A",
    "obras": "G A OT JO* EN*",
    "valoradas": "G A OT JO* EN*",
    "subcontratas": "G A OT JO*",
    "valoradas_subcontrata": "G A OT JO*",
    "proformas_emitidas": "G A OT",
    "proformas_recibidas": "G A OT",
    "proformas_lista": "G A OT",  # quien ve las recibidas o las emitidas
    "asignaciones": "G A OT JO* EN*",
    # El calendario de una persona: quien lleva el personal o ve todas las asignaciones
    "calendario_persona": "G A OT",
    "partes": "G A OT JO* EN*",
    "jornada": "G A JO* EN*",
    # CAE: el semáforo y la de las personas de sus obras; la configuración, quien ve todo
    "cae": "G A OT JO* EN*",
    "cae_config": "G A OT",
    # Importar el Excel de estados de la plataforma: quien edita la CAE y la ve toda
    "cae_importar": "G A",
    # Mi jornada: quien tiene una persona de la plantilla enlazada (en la demo, el operario)
    "mi_jornada": "OP",
    # Compras: pedidos y albaranes por obra; las facturas de proveedor, quien las lleva
    "compras": "G A OT JO* EN*",
    "facturas_proveedor": "G A OT",
    "tesoreria": "G A",
    "certificacion": "G A OT JO*",
    # Comparativos: de subcontratas o de proveedores; la lista de la obra, quien ve uno de los dos
    "comparativos": "G A OT JO* EN*",
    "comparativos_subcontratas": "G A OT JO*",  # un comparativo: según su tipo
    "comparativos_compras": "G A OT JO* EN*",
    # Evaluar un pedido: quien edita las compras de la obra
    "compras_evaluar": "G A JO*",
    # Evaluar un contrato de subcontrata: quien edita las subcontratas
    "subcontratas_evaluar": "G OT",
    "informes": "G A OT JO*",
}
# Pantallas para crear o cambiar: solo quien edita la parte («E» en la tabla)
EDITAN = {
    "ajustes": "G", "estructura": "G A", "analisis": "G", "personal": "G A", "banco": "G OT",
    "terceros": "G A", "clausulas": "G OT", "presupuestos": "G OT",
    "cae_config": "G A", "compras": "G A JO", "facturas_proveedor": "G A",
    "comparativos": "G A OT JO",
}  # fmt: skip
# Altas que también puede hacer quien solo «crea» (contactos y clientes potenciales)
CREAN = {"terceros/contactos/nuevo/": "G A OT", "terceros/contactos/importar/": "G A OT",
         "terceros/nuevo/": "G A OT"}  # fmt: skip
# Terceros con «solo las asignadas» (Jefe de obra): las listas, filtradas; las fichas, solo del
# cliente y de las personas de contacto de sus obras; las importaciones de contactos, no.
LISTAS_TERCEROS = ("terceros/", "terceros/contactos/")
PARA_EDITAR = re.compile(
    r"(^|/)(nuevo|nueva|importar|eliminar|archivar|duplicar)(/|$)"
    r"|^presupuestos/<int:pk>/documentos/<int:doc>/$"
)  # importar
# Solo con «ver importes»: el PDF de la valorada (el Encargado no lo tiene)
CON_IMPORTES = {
    "valoradas/<int:pk>/valorada.pdf": "G A OT JO",
    "valoradas-subcontrata/<int:pk>/valorada.pdf": "G A OT JO",
}

PREFIJOS = [
    ("presupuestos/<int:pk>/clausulas", "clausulas"),
    ("presupuestos/<int:pk>/aceptar", "aceptacion"),
    ("ajustes/roles", "roles"),
    ("ajustes/usuarios", "roles"),
    ("ajustes/conexiones", "roles"),
    ("ajustes/", "ajustes"),
    ("costes/cierres", "cierre"),
    ("costes/personal", "personal"),
    ("costes/gastos", "estructura"),
    ("costes/calendario", "estructura"),
    ("costes/festivos", "estructura"),
    ("costes/analisis", "analisis"),
    ("costes/simulador", "analisis"),
    ("costes/", "cierre"),
    ("banco/", "banco"),
    ("terceros/", "terceros"),
    ("presupuestos/", "presupuestos"),
    ("clausulas/", "clausulas"),
    ("obras/<int:pk>/partes", "partes"),
    ("obras/<int:pk>/libro-subcontratacion", "subcontratas"),
    ("obras/<int:pk>/certificacion", "certificacion"),
    ("obras/<int:pk>/contradictorios", "certificacion"),
    ("obras/<int:pk>/retenciones", "certificacion"),
    ("obras/<int:pk>/comparativos", "comparativos"),
    ("certificaciones/", "certificacion"),
    ("contradictorios/", "certificacion"),
    ("comparativos/", "comparativos"),
    ("informes/", "informes"),
    ("obras/", "obras"),
    ("valoradas/", "valoradas"),
    ("subcontratas/<int:pk>/evaluar", "subcontratas_evaluar"),
    ("subcontratas/", "subcontratas"),
    ("valoradas-subcontrata/", "valoradas_subcontrata"),
    ("proformas/emitidas/", "proformas_emitidas"),
    ("proformas/recibidas/", "proformas_recibidas"),
    ("proformas/", "proformas_lista"),
    ("personal/<int:pk>/calendario", "calendario_persona"),
    ("jornada/", "jornada"),
    ("personal/", "asignaciones"),
    ("cae/configuracion", "cae_config"),
    ("cae/tipos", "cae_config"),
    ("cae/maquinas", "cae_config"),
    ("cae/plantillas", "cae_config"),
    ("cae/exportar", "cae_config"),
    ("cae/trabajadores/<int:pk>/datos", "cae_config"),
    ("cae/importar", "cae_importar"),
    ("cae/", "cae"),
    ("mi-jornada/", "mi_jornada"),
    ("compras/pedidos/<int:pk>/evaluar", "compras_evaluar"),
    ("compras/articulos", "banco"),
    ("compras/facturas", "facturas_proveedor"),
    ("compras/", "compras"),
    ("tesoreria/", "tesoreria"),
]
NO_RECORRER = ("/cuentas/", "/admin/", "/static/", "/media/", "/seccion/")


@pytest.fixture(scope="module")
def demo(django_db_setup, django_db_blocker):
    with django_db_blocker.unblock(), transaction.atomic():
        call_command("cargar_demo", contrasena=CONTRASENA)
        yield
        transaction.set_rollback(True)


def _cliente(usuario):
    cliente = Client()
    cliente.force_login(get_user_model().objects.get(username=usuario))
    return cliente


def _ruta(url):
    try:
        return resolve(url.split("?")[0]).route
    except Resolver404:
        return None


def _paginas():
    """Las páginas (GET con 200) que enlaza la app a Gerencia, hasta dos por cada ruta."""
    cliente = _cliente("gerencia")
    pendientes, vistas, por_ruta, paginas = ["/"], set(), {}, []
    while pendientes:
        url = pendientes.pop()
        if url in vistas:
            continue
        vistas.add(url)
        ruta = _ruta(url)
        clave = (ruta, url.partition("?")[2])
        if ruta is None or por_ruta.get(clave, 0) >= 2:
            continue
        por_ruta[clave] = por_ruta.get(clave, 0) + 1
        respuesta = cliente.get(url)
        if respuesta.status_code in (301, 302) and respuesta["Location"].startswith("/"):
            pendientes.append(respuesta["Location"])
        if respuesta.status_code != 200:
            continue
        paginas.append(url)
        if "html" not in respuesta.get("Content-Type", ""):
            continue
        for enlace in re.findall(r'href="([/?][^"#]*)"', respuesta.content.decode()):
            enlace = enlace.replace("&amp;", "&")
            if enlace.startswith("?"):
                enlace = url.partition("?")[0] + enlace
            if "?" in enlace:
                camino, _, consulta = enlace.partition("?")
                pestana = re.search(r"pestana=\w+", consulta)
                enlace = camino + (f"?{pestana.group(0)}" if pestana else "")
            if not enlace.startswith(NO_RECORRER) and enlace not in vistas:
                pendientes.append(enlace)
    return paginas


def _parte(ruta, url=""):
    if ruta == "propuestas/<int:pk>/":  # del asistente: de un presupuesto o del banco
        from conector.models import Propuesta

        propuesta = Propuesta.objects.get(pk=resolve(url).kwargs["pk"])
        return "presupuestos" if propuesta.presupuesto_id else "banco"
    if ruta.startswith("comparativos/<int:pk>"):
        from comparativos.models import Comparativo

        comparativo = Comparativo.objects.get(pk=resolve(url).kwargs["pk"])
        return f"comparativos_{comparativo.parte_permisos}"
    for prefijo, parte in PREFIJOS:
        if ruta.startswith(prefijo):
            return parte
    return None


def _obra_de(url, ruta):
    from obras.models import Obra, Valorada
    from presupuestos.models import Presupuesto

    pk = resolve(url.split("?")[0]).kwargs.get("pk")
    if ruta.startswith("obras/<int:pk>"):
        return Obra.objects.get(pk=pk)
    if ruta.startswith("valoradas/<int:pk>"):
        return Valorada.objects.get(pk=pk).obra
    if ruta.startswith("subcontratas/<int:pk>"):
        from subcontratacion.models import ContratoSubcontrata

        return ContratoSubcontrata.objects.get(pk=pk).obra
    if ruta.startswith("valoradas-subcontrata/<int:pk>"):
        from subcontratacion.models import ValoradaSubcontrata

        return ValoradaSubcontrata.objects.get(pk=pk).contrato.obra
    if ruta.startswith("presupuestos/<int:pk>"):
        return Presupuesto.objects.get(pk=pk).obra or False
    if ruta.startswith("compras/pedidos/<int:pk>"):
        from compras.models import PedidoCompra

        return PedidoCompra.objects.get(pk=pk).obra
    if ruta.startswith("compras/albaranes/<int:pk>"):
        from compras.models import Albaran

        return Albaran.objects.get(pk=pk).pedido.obra
    if ruta.startswith("comparativos/<int:pk>"):
        from comparativos.models import Comparativo

        return Comparativo.objects.get(pk=pk).obra
    if ruta.startswith(("certificaciones/<int:pk>", "contradictorios/<int:pk>")):
        from certificacion.models import CertificacionFinal, PrecioContradictorio

        modelo = CertificacionFinal if ruta.startswith("cert") else PrecioContradictorio
        return modelo.objects.get(pk=pk).obra
    if ruta == "propuestas/<int:pk>/":
        from conector.models import Propuesta

        return Propuesta.objects.get(pk=pk).presupuesto.obra or False
    return None  # pantalla general


def _tercero_suyo(url, ruta, usuario):
    from terceros.models import Contacto, Tercero

    if ruta in LISTAS_TERCEROS:
        return True
    pk = resolve(url.split("?")[0]).kwargs.get("pk")
    if ruta == "terceros/<int:pk>/":
        return Tercero.objects.filter(pk=pk, obras__asignados__username=usuario).exists()
    if ruta == "terceros/contactos/<int:pk>/":
        return Contacto.objects.filter(pk=pk, obras__asignados__username=usuario).exists()
    return False


def _cae_suya(url, ruta, usuario):
    """Con «solo las asignadas»: el semáforo y los documentos de las personas (propias o de
    subcontratas) de sus obras."""
    from django.db.models import Q
    from django.utils import timezone

    from personal.models import AsignacionObra, AsignacionTrabajadorSubcontrata

    if ruta == "cae/":
        return True
    argumentos = resolve(url.split("?")[0]).kwargs
    vigente = Q(hasta__isnull=True) | Q(hasta__gte=timezone.localdate())
    if argumentos.get("clase") == "trabajadores":
        return AsignacionTrabajadorSubcontrata.objects.filter(
            vigente, trabajador_id=argumentos["pk"], obra__asignados__username=usuario
        ).exists()
    if argumentos.get("clase") != "personal":
        return False
    return AsignacionObra.objects.filter(
        vigente, personal_id=argumentos["pk"], obra__asignados__username=usuario
    ).exists()


def _esperado(url, usuario):
    ruta = _ruta(url)
    parte = _parte(ruta, url.split("?")[0])
    if parte is None:
        return True  # comunes: inicio, perfil, propuestas…
    rol = USUARIOS[usuario]
    quienes = ACCESO[parte].split()
    if rol not in quienes and f"{rol}*" not in quienes:
        return False
    if ruta in CON_IMPORTES and rol not in CON_IMPORTES[ruta].split():
        return False
    if PARA_EDITAR.search(ruta):
        editan = CREAN.get(ruta, EDITAN.get(parte, ACCESO[parte])).split()
        if rol not in editan:
            return False
    if rol in quienes:
        return True
    if parte == "terceros":
        return _tercero_suyo(url, ruta, usuario)
    if parte == "cae":
        return _cae_suya(url, ruta, usuario)
    obra = _obra_de(url, ruta)
    if obra is None:
        return parte != "presupuestos"
    return bool(obra) and obra.asignados.filter(username=usuario).exists()


@pytest.mark.django_db
def test_cada_usuario_de_la_demo_entra_donde_dice_la_tabla(demo):
    paginas = _paginas()
    assert len(paginas) > 60
    for prefijo in ("/presupuestos/", "/obras/", "/valoradas/", "/costes/", "/banco/",
                    "/terceros/", "/clausulas/", "/ajustes/", "/subcontratas/",
                    "/valoradas-subcontrata/", "/proformas/emitidas/",
                    "/proformas/recibidas/", "/compras/pedidos/", "/compras/facturas/",
                    "/compras/articulos/", "/tesoreria/"):  # fmt: skip
        assert any(p.startswith(prefijo) for p in paginas), prefijo
    errores = []
    for usuario in USUARIOS:
        cliente = _cliente(usuario)
        for url in paginas:
            codigo = cliente.get(url).status_code
            esperado = _esperado(url, usuario)
            if usuario == "operario" and url == "/":  # el inicio le lleva a fichar
                esperado, codigo = True, 200 if codigo == 302 else codigo
            if esperado and codigo != 200 or not esperado and codigo not in (403, 404):
                errores.append(f"{usuario} {url}: {codigo}, se esperaba "
                               f"{'200' if esperado else '403/404'}")  # fmt: skip
    assert not errores, "\n".join(errores)


@pytest.mark.django_db
def test_el_operario_de_la_demo_solo_ve_su_jornada(demo):
    cliente = _cliente("operario")
    assert cliente.get("/").url == "/mi-jornada/"
    html = cliente.get("/mi-jornada/").content.decode()
    assert "Hola, Raúl Demo Vidal" in html and "0010001" in html
    partes = cliente.get("/mi-jornada/partes/?mes=" + _mes_pasado()).content.decode()
    hoy = cliente.get("/mi-jornada/partes/").content.decode()
    assert "Total del mes" in partes + hoy
    assert "Vacaciones de" in cliente.get("/mi-jornada/calendario/").content.decode()
    for otro in ("gerencia", "encargado"):
        assert _cliente(otro).get("/mi-jornada/").status_code == 403


def _mes_pasado():
    from django.utils import timezone

    hoy = timezone.localdate()
    return f"{hoy.replace(day=1) - datetime.timedelta(days=1):%Y-%m}"


@pytest.mark.django_db
def test_lanzador_por_rol(demo):
    lanzador = {
        "gerencia": {"Presupuestos", "Obras", "Costes", "Ajustes", "Terceros"},
        "jefe": {"Obras", "Costes", "Terceros", "Banco de precios"},
        "encargado": {"Obras"},
    }
    for usuario, modulos in lanzador.items():
        html = _cliente(usuario).get("/").content.decode()
        for modulo in modulos:
            assert f">{modulo}<" in html or f"{modulo}</" in html, (usuario, modulo)
    for usuario in ("jefe", "encargado"):
        html = _cliente(usuario).get("/").content.decode()
        assert 'href="/presupuestos/"' not in html, usuario
        assert 'href="/clausulas/"' not in html, usuario


def _importes_de_la_obra(obra):
    from obras import produccion
    from obras.models import Valorada

    cifras = {linea.importe for linea in obra.lineas.all()}
    cifras |= {linea.precio for linea in obra.lineas.all()}
    for valorada in Valorada.objects.filter(obra=obra):
        totales = produccion.calcular(valorada)
        cifras |= {totales.periodo, totales.origen, totales.anterior}
        for fila in totales.filas:
            cifras |= {fila.importe_periodo, fila.importe_origen, fila.importe_anterior}
    textos = {number_format(c, 2, use_l10n=True, force_grouping=True) for c in cifras if c}
    return {t for t in textos if len(t) > 4}  # sin cifras tan cortas que salgan por casualidad


@pytest.mark.django_db
def test_el_encargado_no_ve_importes_en_las_paginas_de_obra(demo):
    from obras.models import Obra, Valorada

    cliente = _cliente("encargado")
    obras = Obra.objects.filter(asignados__username="encargado")
    assert obras.exists()
    for obra in obras:
        importes = _importes_de_la_obra(obra)
        assert importes
        urls = [f"/obras/{obra.pk}/?pestana={p}" for p in ("presupuestos", "produccion",
                                                            "valoradas")]  # fmt: skip
        urls += [f"/valoradas/{v.pk}/" for v in Valorada.objects.filter(obra=obra)]
        urls.append("/obras/")
        for url in urls:
            respuesta = cliente.get(url)
            assert respuesta.status_code == 200, url
            html = respuesta.content.decode()
            assert "€" not in html, url
            assert not [i for i in importes if i in html], url
        # el jefe de obra de la misma obra sí los ve
        html = _cliente("jefe").get(f"/obras/{obra.pk}/").content.decode()
        assert any(i in html for i in importes)


@pytest.mark.django_db
def test_el_jefe_de_obra_solo_ve_los_terceros_de_sus_obras(demo):
    from obras.models import Obra
    from terceros.models import Contacto, Tercero

    jefe = _cliente("jefe")
    suyas = Obra.objects.filter(asignados__username="jefe")
    assert suyas.exists()
    clientes = Tercero.objects.filter(obras__in=suyas).distinct()
    contactos = Contacto.objects.filter(obras__in=suyas).distinct()
    otro_tercero = Tercero.objects.exclude(pk__in=clientes).first()
    otro_contacto = Contacto.objects.exclude(pk__in=contactos).first()
    assert clientes and contactos and otro_tercero and otro_contacto

    lista = jefe.get("/terceros/").content.decode()
    assert all(str(t) in lista for t in clientes)
    assert otro_tercero.razon_social not in lista
    lista = jefe.get("/terceros/contactos/").content.decode()
    assert all(c.nombre in lista for c in contactos)
    assert otro_contacto.nombre not in lista

    for t in clientes:
        assert jefe.get(f"/terceros/{t.pk}/").status_code == 200
        # solo lectura
        assert jefe.post(f"/terceros/{t.pk}/", {"razon_social": "X"}).status_code == 403
    for c in contactos:
        assert jefe.get(f"/terceros/contactos/{c.pk}/").status_code == 200
        assert jefe.post(f"/terceros/contactos/{c.pk}/", {"nombre": "X"}).status_code == 403
    assert jefe.get(f"/terceros/{otro_tercero.pk}/").status_code == 403
    assert jefe.get(f"/terceros/contactos/{otro_contacto.pk}/").status_code == 403
    for url in ("/terceros/nuevo/", "/terceros/contactos/nuevo/", "/terceros/contactos/importar/",
                "/terceros/contactos/importaciones/"):  # fmt: skip
        assert jefe.get(url).status_code == 403, url
    # en el menú de terceros no aparece importar
    assert "Importar contactos" not in lista
