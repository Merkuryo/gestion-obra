"""Trabajadores de las subcontratas con su documentación y máquinas en obra: la misma
comprobación al entrar en obra que con el personal propio."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from cae import servicios
from cae.models import DocumentoCAE, Maquina, TipoDocumentoCAE, TrabajadorSubcontrata
from core.tests.test_anchura import _comprobar_pantalla
from core.tests.test_idioma import EN, _sin_ingles
from personal import servicios as personal
from personal.models import AsignacionMaquina, AsignacionTrabajadorSubcontrata

pytestmark = pytest.mark.django_db
f = datetime.date


@pytest.fixture
def revision(tipos):
    T = TipoDocumentoCAE
    return T.objects.create(nombre="Revisión Prueba", aplica_a=T.MAQUINA, bloquea_entrada=True,
                            meses_validez=12)  # fmt: skip


CADUCA = f(2027, 12, 31)


def _doc(tipo, actor, caducidad=CADUCA, **datos):
    if tipo.solo_apto:
        datos.setdefault("apto", True)
    return servicios.guardar_documento(DocumentoCAE(tipo=tipo, fecha_caducidad=caducidad,
                                                    **datos), actor)  # fmt: skip


def _contrato_aprobado(obra, subcontrata, actor):
    from subcontratacion.models import ContratoSubcontrata

    return ContratoSubcontrata.objects.create(obra=obra, subcontrata=subcontrata,
                                              estado="aprobado", pct_retencion=0,
                                              plazo_pago_dias=30, creado_por=actor)  # fmt: skip


@pytest.fixture
def subcontrata(nuevo_tercero):
    return nuevo_tercero("Montajes Prueba SL", es_subcontrata=True, nif="B12345674")


@pytest.fixture
def trabajador(subcontrata, gerente):
    return servicios.guardar_trabajador(TrabajadorSubcontrata(
        subcontrata=subcontrata, nombre="Pablo Ejemplo", nif="12345678Z"), gerente)  # fmt: skip


def test_semaforo_del_trabajador_de_una_subcontrata(tipos, trabajador, gerente):
    s = servicios.semaforo(trabajador, f(2026, 6, 1))
    assert s.color == servicios.ROJO and "Formación Prueba (bloquea)" in s.faltan
    _doc(tipos["formacion"], gerente, trabajador_subcontrata=trabajador)
    _doc(tipos["aptitud"], gerente, caducidad=None, trabajador_subcontrata=trabajador)
    s = servicios.semaforo(trabajador, f(2026, 6, 1))
    # Lo suyo en regla, pero su empresa no tiene un documento que bloquea: rojo
    de_empresa = "Registro Prueba de Montajes Prueba SL (bloquea)"
    assert s.color == servicios.ROJO and s.de_empresa == [de_empresa]
    assert s.propios == ["Entrega de EPI Prueba (falta)"]
    _doc(tipos["rea"], gerente, tercero=trabajador.subcontrata)
    s = servicios.semaforo(trabajador, f(2026, 6, 1))
    assert s.color == servicios.AMBAR and s.faltan == ["Entrega de EPI Prueba (falta)"]
    # El tipo de empresa no se le puede poner a un trabajador
    with pytest.raises(ValidationError):
        _doc(tipos["rea"], gerente, trabajador_subcontrata=trabajador)
    # El mismo NIF dos veces en la misma subcontrata, no
    with pytest.raises(ValidationError):
        otro = TrabajadorSubcontrata(subcontrata=trabajador.subcontrata, nombre="Otro",
                                     nif="12345678z")  # fmt: skip
        servicios.guardar_trabajador(otro, gerente)


def test_entrada_en_obra_mira_su_documentacion_y_la_de_su_empresa(
        tipos, trabajador, subcontrata, nueva_obra, gerente, usuario_con_rol):  # fmt: skip
    obra = nueva_obra()
    _doc(tipos["formacion"], gerente, trabajador_subcontrata=trabajador)
    _doc(tipos["aptitud"], gerente, caducidad=None, trabajador_subcontrata=trabajador)
    with pytest.raises(personal.FaltaDocumentacion) as error:  # falta la de la empresa
        personal.asignar_otro(trabajador, obra, f(2026, 6, 1), None, gerente)
    assert error.value.faltan[1:] == ["Registro Prueba de Montajes Prueba SL"]
    administracion = usuario_con_rol("Administración")
    with pytest.raises(PermissionDenied):  # con motivo, solo quien aprueba
        personal.asignar_otro(trabajador, obra, f(2026, 6, 1), None, administracion,
                              motivo_sin_cae="La traen mañana")  # fmt: skip
    _doc(tipos["rea"], gerente, tercero=subcontrata)
    # Sin contrato aprobado de su subcontrata en la obra, también bloquea
    with pytest.raises(personal.FaltaDocumentacion) as error:
        personal.asignar_otro(trabajador, obra, f(2026, 6, 1), None, administracion)
    assert error.value.faltan == [
        f"contrato de subcontrata aprobado de Montajes Prueba SL en {obra.codigo}"
    ]
    asignacion, avisos = personal.asignar_otro(trabajador, obra, f(2026, 6, 1), None, gerente,
                                               motivo_sin_cae="Contrato en firma")  # fmt: skip
    assert asignacion.sin_cae_confirmada_por == gerente and avisos == []
    asignacion.delete()
    _contrato_aprobado(obra, subcontrata, gerente)
    asignacion, avisos = personal.asignar_otro(trabajador, obra, f(2026, 6, 1), None,
                                               administracion)  # fmt: skip
    assert asignacion.sin_cae_motivo == "" and avisos == []
    # Una obra por trabajador y día
    with pytest.raises(ValidationError, match="se solapan"):
        personal.asignar_otro(trabajador, nueva_obra(), f(2026, 7, 1), None, gerente)
    personal.cambiar_otra(asignacion, f(2026, 6, 1), f(2026, 6, 30), "", gerente)
    otra = nueva_obra()
    _contrato_aprobado(otra, subcontrata, gerente)
    personal.asignar_otro(trabajador, otra, f(2026, 7, 1), None, gerente)
    assert AsignacionTrabajadorSubcontrata.objects.count() == 2


def test_maquina_en_obra_con_su_revision(revision, nueva_obra, gerente):
    obra = nueva_obra()
    grua = servicios.guardar(Maquina(nombre="Grúa Prueba", identificador="GR-1"), gerente)
    with pytest.raises(personal.FaltaDocumentacion) as error:
        personal.asignar_otro(grua, obra, f(2026, 6, 1), None, gerente)
    assert error.value.faltan == ["Revisión Prueba"]
    asignacion, avisos = personal.asignar_otro(
        grua, obra, f(2026, 6, 1), None, gerente, motivo_sin_cae="Revisada ayer, falta el papel"
    )
    assert asignacion.sin_cae_confirmada_por == gerente and avisos == []
    assert asignacion.sin_cae_faltaba == ["Revisión Prueba"]
    # Adelantar la entrada sin documentación ya confirmada sí deja (lo confirmó Gerencia)
    personal.cambiar_otra(asignacion, f(2026, 5, 25), None, "", gerente)
    personal.quitar_otra(asignacion, gerente)
    assert not AsignacionMaquina.objects.exists()
    grua.activa = False
    servicios.guardar(grua, gerente)
    with pytest.raises(ValidationError, match="de baja"):
        personal.asignar_otro(grua, obra, f(2026, 6, 1), None, gerente, motivo_sin_cae="x")


def test_pantallas_de_subcontratas_y_maquinas_en_obra(
        tipos, revision, subcontrata, nueva_obra, gerente, client):  # fmt: skip
    obra = nueva_obra()
    client.force_login(gerente)
    # Alta del trabajador desde la documentación de su subcontrata
    url = f"/cae/subcontratas/{subcontrata.pk}/"
    html = client.get(url, **EN).content.decode()
    assert "Sus trabajadores" in html and "Añadir un trabajador" in html
    _sin_ingles(html, "subcontrata CAE")
    _comprobar_pantalla(html, "subcontrata CAE")
    respuesta = client.post(f"{url}trabajadores/nuevo/", {
        "trabajador-nombre": "Pablo Ejemplo", "trabajador-nif": "12345678Z",
        "trabajador-categoria": "Oficial", "trabajador-notas": ""})  # fmt: skip
    trabajador = TrabajadorSubcontrata.objects.get()
    assert respuesta.url == f"/cae/trabajadores/{trabajador.pk}/"
    html = client.get(respuesta.url, **EN).content.decode()
    assert "Trabajador de" in html and "Montajes Prueba SL" in html
    assert "Documentación de la empresa que falta" in html
    _sin_ingles(html, "trabajador de subcontrata CAE")
    _comprobar_pantalla(html, "trabajador de subcontrata CAE")
    assert client.get(f"/cae/trabajadores/{trabajador.pk}/datos/").status_code == 200
    assert "Pablo Ejemplo" in client.get("/cae/").content.decode()
    # Entrada en obra: sin documentación, se pide el motivo
    base = f"/obras/{obra.pk}/personal/trabajadores/entrada/"
    datos = {"trabajadores-trabajador": str(trabajador.pk), "trabajadores-desde": "2026-06-01",
             "trabajadores-hasta": "", "trabajadores-nota": ""}  # fmt: skip
    html = client.post(base, datos).content.decode()
    assert "Motivo para dejarle entrar" in html
    assert not AsignacionTrabajadorSubcontrata.objects.exists()
    client.post(base, {**datos, "trabajadores-motivo_sin_cae": "Urgencia de prueba"})
    entrada = AsignacionTrabajadorSubcontrata.objects.get()
    assert entrada.sin_cae_motivo == "Urgencia de prueba"
    grua = servicios.guardar(Maquina(nombre="Grúa Prueba", identificador="GR-1"), gerente)
    _doc(revision, gerente, maquina=grua)
    respuesta = client.post(f"/obras/{obra.pk}/personal/maquinas/entrada/", {
        "maquinas-maquina": str(grua.pk), "maquinas-desde": "2026-06-01", "maquinas-hasta": "",
        "maquinas-nota": "Para la cubierta"})  # fmt: skip
    assert respuesta.status_code == 302 and AsignacionMaquina.objects.get().nota
    html = client.get(f"/obras/{obra.pk}/?pestana=personal", **EN).content.decode()
    assert "Trabajadores de subcontratas" in html and "Pablo Ejemplo" in html
    assert "Entró sin la documentación" in html and "Grúa Prueba" in html
    _sin_ingles(html, "pestaña Personal con subcontratas y máquinas")
    _comprobar_pantalla(html, "pestaña Personal con subcontratas y máquinas")
    # Cambiar la fecha de fin y quitar
    maquina = AsignacionMaquina.objects.get()
    client.post(f"/entradas/maquinas/{maquina.pk}/", {"accion": "cambiar",
                f"m{maquina.pk}-desde": "2026-06-01", f"m{maquina.pk}-hasta": "2026-06-30",
                f"m{maquina.pk}-nota": ""})  # fmt: skip
    maquina.refresh_from_db()
    assert maquina.hasta == f(2026, 6, 30)
    client.post(f"/entradas/trabajadores/{entrada.pk}/", {"accion": "quitar"})
    assert not AsignacionTrabajadorSubcontrata.objects.exists()
    assert client.post(f"/obras/{obra.pk}/personal/otra/entrada/", {}).status_code == 404


def test_el_encargado_ve_los_trabajadores_de_subcontrata_de_sus_obras(
        tipos, trabajador, nueva_obra, gerente, usuario_con_rol, client):  # fmt: skip
    encargado = usuario_con_rol("Encargado")
    obra, otra = nueva_obra(), nueva_obra()
    obra.asignados.add(encargado)
    otro = servicios.guardar_trabajador(TrabajadorSubcontrata(
        subcontrata=trabajador.subcontrata, nombre="Luis Prueba"), gerente)  # fmt: skip
    personal.asignar_otro(trabajador, obra, f(2026, 6, 1), None, gerente, motivo_sin_cae="x")
    personal.asignar_otro(otro, otra, f(2026, 6, 1), None, gerente, motivo_sin_cae="x")
    client.force_login(encargado)
    html = client.get("/cae/").content.decode()
    assert "Pablo Ejemplo" in html and "Luis Prueba" not in html
    assert client.get(f"/cae/trabajadores/{trabajador.pk}/").status_code == 200
    assert client.get(f"/cae/trabajadores/{otro.pk}/").status_code == 403
    assert client.get(f"/cae/trabajadores/{trabajador.pk}/datos/").status_code == 403
    assert client.post(f"/obras/{obra.pk}/personal/trabajadores/entrada/", {}).status_code == 403


def test_coste_de_la_maquina_en_obra_entra_en_el_resultado(revision, nueva_obra, gerente,
                                                           usuario_con_rol, client):  # fmt: skip
    from decimal import Decimal as D

    from obras.resultado import resultado

    obra = nueva_obra()
    grua = Maquina(nombre="Grúa Prueba", identificador="GR-1", coste=D("120"))
    servicios.guardar(grua, gerente)
    _doc(revision, gerente, maquina=grua)
    asignacion, _ = personal.asignar_otro(grua, obra, f(2026, 6, 1), f(2026, 6, 10), gerente)
    assert (asignacion.coste, asignacion.coste_por) == (D("120"), "dia")  # copiado de la máquina
    # Por día: los días naturales en obra hasta hoy
    [fila] = personal.coste_maquinas(obra, hoy=f(2026, 6, 5))
    assert (fila.unidades, fila.importe) == (D("5"), D("600.00"))
    assert personal.coste_maquinas(obra, hoy=f(2026, 7, 1))[0].importe == D("1200.00")
    assert personal.coste_maquinas(obra, hoy=f(2026, 5, 31)) == []
    r = resultado(obra, hoy=f(2026, 6, 5))
    assert r.maquinaria == D("600.00") and r.margen == -D("600.00")
    # Por hora: las horas de uso; sin horas, cuenta 0 y lo dice
    personal.guardar_coste_maquina(asignacion, D("35"), "hora", None, gerente)
    assert personal.coste_maquinas(obra, hoy=f(2026, 6, 5))[0].aviso == "sin horas de uso"
    personal.guardar_coste_maquina(asignacion, D("35"), "hora", D("12"), gerente)
    assert personal.coste_maquinas(obra, hoy=f(2026, 6, 5))[0].importe == D("420.00")
    # Sin ver importes de la obra, no se cambia
    jefe = usuario_con_rol("Encargado")
    obra.asignados.add(jefe)
    with pytest.raises(PermissionDenied):
        personal.guardar_coste_maquina(asignacion, D("1"), "dia", None, jefe)
    # Desde la pestaña Personal
    client.force_login(gerente)
    html = client.get(f"/obras/{obra.pk}/?pestana=personal", **EN).content.decode()
    assert f'name="m{asignacion.pk}-coste"' in html
    _comprobar_pantalla(html, "pestaña Personal con el coste de la máquina")
    client.post(f"/entradas/maquinas/{asignacion.pk}/", {
        "accion": "cambiar", f"m{asignacion.pk}-desde": "2026-06-01",
        f"m{asignacion.pk}-hasta": "2026-06-10", f"m{asignacion.pk}-nota": "",
        f"m{asignacion.pk}-coste": "95,5", f"m{asignacion.pk}-coste_por": "dia",
        f"m{asignacion.pk}-horas_uso": ""})  # fmt: skip
    asignacion.refresh_from_db()
    assert (asignacion.coste, asignacion.coste_por) == (D("95.50"), "dia")
    html = client.get(f"/obras/{obra.pk}/?pestana=resultado", **EN).content.decode()
    assert "Maquinaria (máquinas en obra)" in html and "Grúa Prueba (GR-1): 10 días" in html
    _sin_ingles(html, "resultado con maquinaria")


def test_rojo_por_su_empresa_en_el_panel_la_obra_y_su_ficha(
        tipos, trabajador, subcontrata, nueva_obra, gerente, usuario_con_rol, client):  # fmt: skip
    """Con su documentación en regla, el trabajador sale en rojo si su empresa tiene en rojo un
    documento que bloquea; no entra en obra sin que Gerencia lo apruebe con motivo."""
    obra = nueva_obra()
    _contrato_aprobado(obra, subcontrata, gerente)
    hoy = datetime.date.today()
    _doc(tipos["formacion"], gerente, caducidad=f(2099, 12, 31), trabajador_subcontrata=trabajador)
    _doc(tipos["aptitud"], gerente, caducidad=None, trabajador_subcontrata=trabajador)
    _doc(tipos["epi"], gerente, caducidad=f(2099, 12, 31), trabajador_subcontrata=trabajador)
    _doc(tipos["rea"], gerente, caducidad=hoy - datetime.timedelta(days=3), tercero=subcontrata)
    fila = next(x for x in servicios.panel(gerente) if x.titular == trabajador)
    assert fila.semaforo.color == servicios.ROJO
    with pytest.raises(PermissionDenied):  # Administración no lo aprueba
        personal.asignar_otro(trabajador, obra, hoy, None, usuario_con_rol("Administración"),
                              motivo_sin_cae="Lo traen mañana")  # fmt: skip
    with pytest.raises(personal.FaltaDocumentacion):
        personal.asignar_otro(trabajador, obra, hoy, None, gerente)
    entrada, _ = personal.asignar_otro(trabajador, obra, hoy, None, gerente,
                                       motivo_sin_cae="Renovación presentada")  # fmt: skip
    assert entrada.sin_cae_faltaba == ["Registro Prueba de Montajes Prueba SL"]
    client.force_login(gerente)
    texto = "Registro Prueba de Montajes Prueba SL (bloquea)"
    html = client.get(f"/obras/{obra.pk}/?pestana=personal").content.decode()
    assert texto in html and html.count("Registro Prueba de Montajes") == 2  # y en «entró sin»
    html = client.get(f"/cae/trabajadores/{trabajador.pk}/", **EN).content.decode()
    assert "Documentación de la empresa que falta" in html and "Falta o ha caducado" not in html
    _sin_ingles(html, "trabajador en rojo por su empresa")
    assert "Pablo Ejemplo" in client.get("/cae/?color=rojo").content.decode()


def test_el_contrato_de_trabajo_no_se_pide_al_de_una_subcontrata(tipos, trabajador, gerente,
                                                                 nueva_persona):  # fmt: skip
    """Un tipo de trabajador desmarcado «también a los trabajadores de subcontratas» (el
    contrato de trabajo de serie) se pide a los propios y no a los de las subcontratas."""
    contrato = TipoDocumentoCAE.objects.create(nombre="Contrato Prueba", bloquea_entrada=True,
                                               para_subcontratas=False)  # fmt: skip
    _doc(tipos["rea"], gerente, tercero=trabajador.subcontrata)
    for tipo in ("formacion", "epi"):
        _doc(tipos[tipo], gerente, trabajador_subcontrata=trabajador)
    _doc(tipos["aptitud"], gerente, caducidad=None, trabajador_subcontrata=trabajador)
    assert servicios.semaforo(trabajador, f(2026, 6, 1)).color == servicios.VERDE
    assert servicios.faltan_para_entrar(trabajador, f(2026, 6, 1)) == []
    propia = nueva_persona("Lia Ejemplo")
    assert "Contrato Prueba (bloquea)" in servicios.semaforo(propia, f(2026, 6, 1),
                                                             con_obra=True).faltan  # fmt: skip
    assert contrato in servicios.requeridos_persona(propia, con_obra=True)
    de_serie = TipoDocumentoCAE.objects.get(nombre="Contrato de trabajo")
    assert de_serie.para_subcontratas is False  # la migración lo desmarca
