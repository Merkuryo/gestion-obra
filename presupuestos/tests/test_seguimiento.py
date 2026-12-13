"""Seguimiento comercial: próximo seguimiento al enviar (7 días en obra en firme, 15 en
estudio) y al pasar a obra en firme; registro de contactos; «Ofertas por seguir»; las llamadas
del día en el inicio; y la lista con búsqueda en las partidas, filtros combinables y rápidos,
agrupación con totales, vista por estado y filtros favoritos."""

import datetime
import io
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from presupuestos import estados, filtros, seguimiento, servicios, valoracion
from presupuestos.models import ContactoSeguimiento, FiltroGuardado, Presupuesto, Version

pytestmark = pytest.mark.django_db
D = Decimal
HOY = timezone.localdate


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("23.6250"), "calculado"))


@pytest.fixture
def valorado(nuevo_presupuesto, gerente, empresa):
    def crear(texto="Tabique de ladrillo hueco doble", precio="10", **datos):
        p = nuevo_presupuesto(**datos)
        linea = servicios.nueva_linea(p.version_actual, gerente, resumen=texto, unidad="m2",
                                      medicion_cliente=D("100"))  # fmt: skip
        linea.precio_fijado = D(precio)
        valoracion.guardar_valoracion(linea, gerente)
        return p

    return crear


def _enviado_hace(p, gerente, dias):
    """Envía y lo deja como si se hubiera enviado hace `dias` días."""
    estados.enviar(p, gerente)
    hace = timezone.now() - datetime.timedelta(days=dias)
    Version.objects.filter(presupuesto=p).update(fecha_envio=hace)
    Presupuesto.objects.filter(pk=p.pk).update(
        fecha_proximo_seguimiento=seguimiento.proponer_fecha(p, timezone.localdate(hace))
    )
    p.refresh_from_db()
    return p


def test_al_enviar_el_seguimiento_es_7_dias_en_firme_y_15_en_estudio(valorado, gerente):
    estudio = estados.enviar(valorado(), gerente)
    firme = estados.enviar(valorado(tipo=Presupuesto.FIRME), gerente)
    assert estudio.fecha_proximo_seguimiento == HOY() + datetime.timedelta(days=15)
    assert firme.fecha_proximo_seguimiento == HOY() + datetime.timedelta(days=7)
    assert estudio.responsable == gerente


def test_los_dias_se_cambian_en_la_empresa_y_obra_en_firme_recalcula(valorado, gerente,
                                                                      empresa):  # fmt: skip
    empresa.dias_seguimiento_estudio, empresa.dias_seguimiento_firme = 20, 3
    empresa.save()
    p = estados.enviar(valorado(), gerente)
    assert p.fecha_proximo_seguimiento == HOY() + datetime.timedelta(days=20)
    estados.pasar_a_firme(p, gerente)
    p.refresh_from_db()
    assert p.fecha_proximo_seguimiento == HOY() + datetime.timedelta(days=3)
    assert "Obra en firme" in p.history.first().history_change_reason


def test_registrar_un_contacto_pone_el_proximo_seguimiento(valorado, gerente, nuevo_contacto,
                                                           cliente):  # fmt: skip
    p = estados.enviar(valorado(), gerente)
    eva = nuevo_contacto("Eva Prueba", tercero=cliente, telefono="600000001")
    proxima = HOY() + datetime.timedelta(days=30)
    registro = seguimiento.registrar_contacto(
        p, gerente, medio=ContactoSeguimiento.LLAMADA, contacto=eva,
        resultado="La licitación se resuelve en noviembre", proxima_fecha=proxima,
    )  # fmt: skip
    p.refresh_from_db()
    assert p.fecha_proximo_seguimiento == proxima and registro.usuario == gerente
    assert registro.history.count() == 1
    assert p.history.first().history_change_reason.startswith("Seguimiento: llamada")
    # Sin próximo seguimiento, se queda sin fecha
    seguimiento.registrar_contacto(p, gerente, medio=ContactoSeguimiento.CORREO)
    p.refresh_from_db()
    assert p.fecha_proximo_seguimiento is None


def test_registrar_contacto_comprueba_estado_fechas_persona_y_permiso(
    valorado, gerente, nuevo_contacto, nuevo_tercero, usuario_con_rol
):
    borrador = valorado()
    with pytest.raises(ValidationError, match="enviados o caducados"):
        seguimiento.registrar_contacto(borrador, gerente, medio="llamada")
    p = estados.enviar(valorado(), gerente)
    manana = HOY() + datetime.timedelta(days=1)
    with pytest.raises(ValidationError, match="futura"):
        seguimiento.registrar_contacto(p, gerente, medio="llamada", fecha=manana)
    with pytest.raises(ValidationError, match="anterior"):
        seguimiento.registrar_contacto(
            p, gerente, medio="llamada", proxima_fecha=HOY() - datetime.timedelta(days=1)
        )
    otro = nuevo_contacto("Luis Demo", tercero=nuevo_tercero("Otra Ejemplo SL", es_cliente=True))
    with pytest.raises(ValidationError, match="del cliente"):
        seguimiento.registrar_contacto(p, gerente, medio="llamada", contacto=otro)
    with pytest.raises(PermissionDenied):
        seguimiento.registrar_contacto(p, usuario_con_rol("Administración"), medio="llamada")


def test_ofertas_por_seguir(valorado, gerente):
    """Enviado hace 8 días, obra en firme, sin contacto → aparece (prueba de aceptación 12)."""
    hace_8 = _enviado_hace(valorado(tipo=Presupuesto.FIRME), gerente, 8)
    reciente = estados.enviar(valorado(tipo=Presupuesto.FIRME), gerente)
    estudio_hace_8 = _enviado_hace(valorado(), gerente, 8)  # seguimiento a los 15 días
    estudio_hace_20 = _enviado_hace(valorado(), gerente, 20)
    llamado = _enviado_hace(valorado(), gerente, 20)
    seguimiento.registrar_contacto(
        llamado, gerente, medio="llamada", proxima_fecha=HOY() + datetime.timedelta(days=10)
    )
    borrador = valorado()
    por_seguir = set(seguimiento.por_seguir())
    assert hace_8 in por_seguir and estudio_hace_20 in por_seguir
    assert reciente not in por_seguir and estudio_hace_8 not in por_seguir
    assert llamado not in por_seguir and borrador not in por_seguir
    # Uno con contacto hace más de 15 días y la fecha de seguimiento en el futuro: también
    viejo = _enviado_hace(valorado(), gerente, 40)
    ContactoSeguimiento.objects.create(presupuesto=viejo, fecha=HOY() - datetime.timedelta(
        days=20), medio="llamada")  # fmt: skip
    Presupuesto.objects.filter(pk=viejo.pk).update(
        fecha_proximo_seguimiento=HOY() + datetime.timedelta(days=5)
    )
    assert viejo in set(seguimiento.por_seguir())


def test_buscar_en_el_texto_de_las_partidas_con_filtros(valorado, gerente, nuevo_tercero):
    """«tabique de ladrillo» + obra en firme + cliente → solo los que cumplen (prueba 11)."""
    otro = nuevo_tercero("Promociones Demo SL", es_cliente=True)
    si = valorado(tipo=Presupuesto.FIRME)
    estudio = valorado()
    de_otro = valorado(tipo=Presupuesto.FIRME, cliente=otro)
    pintura = valorado("Pintura plástica en paredes", tipo=Presupuesto.FIRME)
    # Texto completo: sin mayúsculas, «de» no cuenta y «ladrillos» encuentra «ladrillo»
    f = filtros.Filtros.desde({"q": "TABIQUE de ladrillos", "tipo": "firme",
                               "cliente": str(si.cliente_id)})  # fmt: skip
    assert list(f.aplicar(Presupuesto.objects.all(), gerente, True)) == [si]
    todos = filtros.Filtros.desde({"q": "tabique"}).aplicar(Presupuesto.objects.all(), gerente,
                                                             True)  # fmt: skip
    assert set(todos) == {si, estudio, de_otro} and pintura not in todos
    # Una palabra que solo está en los datos del presupuesto (la obra prevista) también vale
    assert filtros.buscar(Presupuesto.objects.all(), "oficinas plástica").get() == pintura


def test_filtros_rapidos_fechas_importe_y_agrupar(valorado, gerente, usuario_con_rol):
    from presupuestos.views import presupuestos_con_lineas

    barato = estados.enviar(valorado(precio="1", tipo=Presupuesto.FIRME), gerente)
    caro = valorado(precio="100")
    tecnico = usuario_con_rol("Oficina técnica")
    Presupuesto.objects.filter(pk=caro.pk).update(responsable=tecnico)

    def aplicar(datos, ve_importes=True, usuario=gerente):
        return list(filtros.Filtros.desde(datos).aplicar(presupuestos_con_lineas(), usuario,
                                                         ve_importes))  # fmt: skip

    assert aplicar({"rapido": "firme_sin_respuesta"}) == [barato]
    assert aplicar({"rapido": "mios"}, usuario=tecnico) == [caro]
    assert aplicar({"rapido": "enviados_mes"}) == [barato]
    assert aplicar({"envio_desde": HOY().isoformat()}) == [barato]
    assert aplicar({"creado_hasta": (HOY() - datetime.timedelta(days=1)).isoformat()}) == []
    assert aplicar({"importe_desde": "1000"}) == [caro]  # 100 m² × 100 €
    assert len(aplicar({"importe_desde": "1000"}, ve_importes=False)) == 2  # no se aplica
    assert aplicar({"estado": "no-existe", "cliente": "x"}) != []  # lo que no vale se ignora
    filas = [{"objeto": p} for p in presupuestos_con_lineas()]
    grupos = filtros.agrupar(filas, "estado")
    assert [(g.titulo, g.num, g.importe) for g in grupos] == [
        ("Borrador", 1, D("10000.00")), ("Enviado", 1, D("100.00"))]  # fmt: skip


def test_pantalla_de_lista_con_filtros_vistas_y_favoritos(valorado, gerente, cliente_con_rol):
    p = estados.enviar(valorado(tipo=Presupuesto.FIRME), gerente)
    valorado("Pintura plástica")
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get("/presupuestos/?q=ladrillo&tipo=firme").content.decode()
    assert p.numero in html and "1 registro" in html and "Más filtros" in html
    html = cliente.get("/presupuestos/?agrupar=estado").content.decode()
    assert "Enviado" in html and "· 1 presupuesto" in html and "Total:" in html
    html = cliente.get("/presupuestos/?vista=kanban").content.decode()
    assert 'id="kanban-enviado"' in html and p.numero in html
    # Favoritos: cada uno guarda y ve los suyos
    respuesta = cliente.post(
        "/presupuestos/filtros/guardar/",
        {"nombre": "Firmes", "parametros": "tipo=firme&orden=numero&x=1"},
    )
    assert respuesta.status_code == 302
    favorito = FiltroGuardado.objects.get(nombre="Firmes")
    assert favorito.parametros == "tipo=firme"
    assert "?tipo=firme" in cliente.get("/presupuestos/").content.decode()
    otro = cliente_con_rol("Oficina técnica")
    assert "Firmes" not in otro.get("/presupuestos/").content.decode()
    assert otro.post(f"/presupuestos/filtros/{favorito.pk}/borrar/").status_code == 404


def test_pantalla_de_seguimiento_y_llamadas_del_dia(valorado, gerente, cliente_con_rol,
                                                    nuevo_contacto, cliente):  # fmt: skip
    eva = nuevo_contacto("Eva Prueba", tercero=cliente, telefono="600000001")
    p = _enviado_hace(valorado(tipo=Presupuesto.FIRME, contacto=eva), gerente, 8)
    web = cliente_con_rol("Gerencia")
    inicio = web.get("/").content.decode()
    assert "Llamadas de hoy" in inicio and p.numero in inicio and 'href="tel:600000001"' in inicio
    url = f"/presupuestos/{p.pk}/seguimiento/"
    html = web.get(url).content.decode()
    assert "Registrar un contacto" in html
    proxima = (HOY() + datetime.timedelta(days=7)).isoformat()
    assert f'value="{proxima}"' in html  # propuesta: hoy + 7 días (obra en firme)
    respuesta = web.post(url, {"fecha": HOY().isoformat(), "medio": "llamada",
                               "contacto": str(eva.pk), "resultado": "Llamar la semana que viene",
                               "nota": "", "proxima_fecha": proxima}, follow=True)  # fmt: skip
    assert "Contacto registrado" in respuesta.content.decode()
    assert "Llamar la semana que viene" in respuesta.content.decode()
    assert p.numero not in web.get("/").content.decode().split("Llamadas de hoy")[1].split(
        "Ver todas")[0]  # fmt: skip
    # Administración ve el seguimiento pero no registra ni tiene llamadas en el inicio
    admin = cliente_con_rol("Administración")
    assert "Registrar un contacto" not in admin.get(url).content.decode()
    assert admin.post(url, {"medio": "llamada"}).status_code == 403
    assert "Llamadas de hoy" not in admin.get("/").content.decode()


def test_seguimiento_cabe_en_360_px(valorado, gerente, cliente_con_rol):
    from core.tests.test_anchura import _comprobar_pantalla

    p = estados.enviar(valorado(), gerente)
    seguimiento.registrar_contacto(p, gerente, medio="llamada", resultado="Sin novedades")
    html = cliente_con_rol("Gerencia").get(f"/presupuestos/{p.pk}/seguimiento/").content.decode()
    _comprobar_pantalla(html, "Seguimiento")


def test_lista_en_tarjetas_en_el_movil(valorado, gerente, cliente_con_rol):
    """Por debajo de md, cada presupuesto es una tarjeta con número, cliente, obra prevista,
    tipo, estado, importe y próximo seguimiento; contacto, líneas y responsable, solo en la
    tabla."""
    import re

    from core.tests.test_anchura import _comprobar_pantalla

    estados.enviar(valorado(tipo=Presupuesto.FIRME), gerente)
    html = cliente_con_rol("Gerencia").get("/presupuestos/").content.decode()
    _comprobar_pantalla(html, "Lista de presupuestos")
    assert "tabla-apilada" in html
    en_tarjeta = set(re.findall(r'<td class="[^"]*"\s+data-etiqueta="([^"]+)"', html))
    solo_tabla = set(re.findall(
        r'<td class="[^"]*d-none d-md-table-cell"\s+data-etiqueta="([^"]+)"', html))  # fmt: skip
    assert {"Cliente", "Obra prevista", "Tipo", "Estado", "Importe",
            "Próximo seguimiento"} <= en_tarjeta - solo_tabla  # fmt: skip
    assert solo_tabla == {"Contacto", "Líneas (incluidas / total)", "Responsable"}


def test_tareas_diarias_caducan_y_avisan_por_correo(valorado, gerente, mailoutbox, settings):
    from django.core.management import call_command

    settings.URL_APLICACION = "https://obra.ejemplo.es"
    gerente.email = "gerencia@ejemplo.es"
    gerente.save()
    hoy_toca = estados.enviar(valorado(obra_prevista_nombre="Nave Demo"), gerente)
    Presupuesto.objects.filter(pk=hoy_toca.pk).update(fecha_proximo_seguimiento=HOY(),
                                                      responsable=gerente)  # fmt: skip
    mas_tarde = estados.enviar(valorado(), gerente)
    Presupuesto.objects.filter(pk=mas_tarde.pk).update(
        fecha_proximo_seguimiento=HOY() + datetime.timedelta(days=3), responsable=gerente
    )
    vencido = estados.enviar(valorado(), gerente)
    Version.objects.filter(presupuesto=vencido).update(
        fecha_envio=timezone.now() - datetime.timedelta(days=400)
    )
    Presupuesto.objects.filter(pk=vencido.pk).update(responsable=None)

    salida = io.StringIO()
    call_command("tareas_diarias", "--sin-correo", stdout=salida)
    assert "Caducados: 1 presupuesto." in salida.getvalue() and mailoutbox == []
    assert "1 responsable." in salida.getvalue()
    call_command("tareas_diarias", stdout=salida)
    assert len(mailoutbox) == 1
    correo = mailoutbox[0]
    assert correo.to == ["gerencia@ejemplo.es"]
    assert correo.subject == "Seguimiento de hoy: 1 presupuesto por llamar"
    from empresa.models import Empresa

    assert correo.from_email.startswith(f"{Empresa.objects.first()} <")
    assert hoy_toca.numero in correo.body and "Nave Demo" in correo.body
    assert f"https://obra.ejemplo.es/presupuestos/{hoy_toca.pk}/seguimiento/" in correo.body
    assert mas_tarde.numero not in correo.body
    assert Presupuesto.objects.get(pk=vencido.pk).estado == Presupuesto.CADUCADO
