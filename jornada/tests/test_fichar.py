"""Fichaje desde el móvil: el operario ficha la entrada y la salida en su obra del día y ve sus
fichajes, sus partes y su calendario con las vacaciones, y nada más."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from estructura import servicios as servicios_estructura
from jornada import fichar, servicios
from jornada.models import Fichaje
from personal import servicios as personal
from personal.models import Ausencia

pytestmark = pytest.mark.django_db
D = Decimal
f = datetime.date


def _momento(dia, hora, minuto=0):
    return timezone.make_aware(datetime.datetime(dia.year, dia.month, dia.day, hora, minuto, 27))


@pytest.fixture
def operario(usuario_con_rol, nueva_persona, gerente):
    usuario = usuario_con_rol("Operario")
    persona = nueva_persona("Raúl Ejemplo")
    persona.usuario = usuario
    servicios_estructura.guardar_personal(persona, gerente)
    return usuario, persona


def test_fichar_entrada_y_salida_en_la_obra_del_dia(operario, nueva_obra, gerente):
    usuario, persona = operario
    obra = nueva_obra()
    hoy = timezone.localdate()
    personal.asignar(persona, obra, hoy - datetime.timedelta(days=3), None, gerente)
    fichaje, avisos = fichar.fichar_entrada(usuario, _momento(hoy, 7, 58))
    assert (fichaje.obra, fichaje.entrada, fichaje.por_el_trabajador) == (
        obra, datetime.time(7, 58), True)  # fmt: skip
    assert avisos == [] and fichaje.history.first().history_user == usuario
    with pytest.raises(ValidationError, match="Ya fichaste la entrada a las 07:58"):
        fichar.fichar_entrada(usuario, _momento(hoy, 8, 5))
    with pytest.raises(ValidationError, match="menos de un minuto"):
        fichar.fichar_salida(usuario, _momento(hoy, 7, 58))
    fichaje = fichar.fichar_salida(usuario, _momento(hoy, 14, 0))
    assert fichaje.salida == datetime.time(14, 0) and fichaje.horas == D("6.03")
    with pytest.raises(ValidationError, match="ninguna entrada abierta"):
        fichar.fichar_salida(usuario, _momento(hoy, 14, 5))
    # Por la tarde, otro tramo; el día suma los dos
    fichar.fichar_entrada(usuario, _momento(hoy, 15, 0))
    fichar.fichar_salida(usuario, _momento(hoy, 17, 0))
    assert fichar.dia(persona, _momento(hoy, 18, 0)).total == D("8.03")
    # Sale en el registro de jornada como cualquier tramo
    registro = servicios.registro_mes([persona], hoy.year, hoy.month)[0]
    assert registro.total == D("8.03")


def test_sin_obra_con_ausencia_o_sin_documentacion_ficha_y_avisa(operario, nueva_obra, gerente):
    usuario, persona = operario
    hoy = timezone.localdate()
    personal.guardar_ausencia(Ausencia(personal=persona, tipo=Ausencia.PERMISO, desde=hoy,
                                       hasta=hoy), gerente)  # fmt: skip
    fichaje, avisos = fichar.fichar_entrada(usuario, _momento(hoy, 8))
    assert fichaje.obra is None
    assert avisos == [
        "Hoy no tienes obra asignada: queda la entrada sin obra. Díselo a tu encargado.",
        "Hoy tienes una ausencia registrada: díselo a tu encargado.",
    ]
    # Un tramo abierto de otro día no lo cierra él: se le avisa
    ayer = hoy - datetime.timedelta(days=1)
    Fichaje.objects.create(personal=persona, fecha=ayer, entrada=datetime.time(8))
    assert fichar.dia(persona, _momento(hoy, 9)).abierto_otro_dia.fecha == ayer


def test_sin_persona_enlazada_o_sin_permiso_no_ficha(usuario_con_rol, operario):
    sin_persona = usuario_con_rol("Encargado")
    with pytest.raises(PermissionDenied):
        fichar.fichar_entrada(sin_persona)
    assert not fichar.ve_mi_jornada(sin_persona)
    sin_rol = usuario_con_rol()
    _, persona = operario
    persona.usuario = sin_rol
    persona.save()
    with pytest.raises(PermissionDenied):
        fichar.fichar_entrada(sin_rol)


def test_el_operario_solo_ve_su_jornada(operario, nueva_obra, gerente, client, calendario):
    from jornada.models import ParteTrabajo

    usuario, persona = operario
    obra = nueva_obra()
    hoy = timezone.localdate()
    personal.asignar(persona, obra, hoy - datetime.timedelta(days=10), None, gerente)
    servicios.guardar_parte(obra, hoy, [servicios.FilaParte(persona, D("8"))], gerente)
    client.force_login(usuario)
    # El inicio le lleva a fichar
    assert client.get("/").url == "/mi-jornada/"
    html = client.get("/mi-jornada/", **EN).content.decode()
    assert "Fichar la entrada" in html and obra.nombre in html
    _sin_ingles(html, "mi jornada")
    respuesta = client.post("/mi-jornada/", {"accion": "entrada"})
    assert respuesta.url == "/mi-jornada/" and Fichaje.objects.filter(personal=persona).exists()
    html = client.get("/mi-jornada/", **EN).content.decode()
    assert "Fichar la salida" in html
    for url, texto in (("/mi-jornada/fichajes/", "Mis fichajes"),
                       ("/mi-jornada/partes/", "Total del mes"),
                       ("/mi-jornada/calendario/", "Vacaciones de")):  # fmt: skip
        html = client.get(url, **EN).content.decode()
        assert texto in html, url
        _sin_ingles(html, url)
        _comprobar_pantalla(html, url)
    assert "8,00" in client.get("/mi-jornada/partes/").content.decode()
    assert ParteTrabajo.objects.count() == 1
    # Nada más: ni la obra, ni el parte, ni el registro de los demás, ni el personal, ni la CAE
    for url in (f"/obras/{obra.pk}/", f"/obras/{obra.pk}/partes/{hoy:%Y-%m-%d}/", "/jornada/",
                "/personal/", f"/personal/{persona.pk}/calendario/", "/cae/", "/obras/",
                "/presupuestos/", f"/costes/personal/{persona.pk}/"):  # fmt: skip
        assert client.get(url).status_code in (403, 404), url
    # Quien no tiene persona enlazada no ve Mi jornada
    client.force_login(gerente)
    assert client.get("/mi-jornada/").status_code == 403
    assert "Mi jornada" not in client.get("/").content.decode()


def test_enlazar_el_usuario_desde_la_ficha_de_la_persona(nueva_persona, usuario_con_rol, client,
                                                         gerente):  # fmt: skip
    persona = nueva_persona("Óscar Ejemplo", nif="87654321X")
    usuario = usuario_con_rol("Operario")
    client.force_login(gerente)
    url = f"/costes/personal/{persona.pk}/"
    html = client.get(url).content.decode()
    assert "Usuario de la app" in html and "u_Operario" in html
    assert f'<option value="{usuario.pk}">' in html
    # Uno ya enlazado con otra persona no se ofrece
    otra = nueva_persona("Inés Ejemplo")
    otra.usuario = usuario
    servicios_estructura.guardar_personal(otra, gerente)
    assert "u_Operario" not in client.get(url).content.decode()


def test_el_operario_ve_su_documentacion_en_solo_lectura(operario, nueva_persona, gerente,
                                                         client):  # fmt: skip
    from cae import servicios as cae
    from cae.models import DocumentoCAE, TipoDocumentoCAE

    usuario, persona = operario
    T = TipoDocumentoCAE
    formacion = T.objects.create(nombre="Formación Prueba", aplica_a=T.TRABAJADOR,
                                 bloquea_entrada=True, obligatorio=True)  # fmt: skip
    hoy = timezone.localdate()
    cae.guardar_documento(DocumentoCAE(tipo=formacion, personal=persona,
                                       fecha_caducidad=hoy + datetime.timedelta(days=10)),
                          gerente)  # fmt: skip
    otro = nueva_persona("Otro Ejemplo")
    cae.guardar_documento(DocumentoCAE(tipo=formacion, personal=otro, notas="Del otro",
                                       fecha_caducidad=hoy - datetime.timedelta(days=1)),
                          gerente)  # fmt: skip
    client.force_login(usuario)
    html = client.get("/mi-jornada/documentacion/", **EN).content.decode()
    assert "Mi documentación" in html and "Formación Prueba" in html
    assert "Ámbar" in html and "Formación Prueba caduca el" in html
    assert "Del otro" not in html and "Borrar" not in html and "Descargar" not in html
    _sin_ingles(html, "mi documentación")
    _comprobar_pantalla(html, "mi documentación")
    assert client.get(f"/cae/personas/{otro.pk}/").status_code in (403, 404)
    assert client.get(f"/cae/personas/{persona.pk}/").status_code in (403, 404)


def test_el_operario_no_ve_el_selector_de_seccion(client, operario, nueva_obra):
    """Solo ficha: la sección de trabajo no le filtra nada."""
    from empresa.models import Seccion

    Seccion.objects.create(codigo="PYL", nombre="Pladur")
    usuario, _ = operario
    client.force_login(usuario)
    html = client.get("/mi-jornada/").content.decode()
    assert "Mi jornada" in html and 'id="selector-seccion"' not in html
