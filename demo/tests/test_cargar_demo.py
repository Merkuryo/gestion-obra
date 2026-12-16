"""Datos de demostración: el comando carga una empresa ficticia completa en una base vacía, no
toca una base con datos (ni con --forzar si no es de demostración) y todo lo que carga es
inventado."""

import datetime
import io
import re
from decimal import Decimal as D

import openpyxl
import pytest
from django.contrib.auth import authenticate, get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from catalogos.models import Banco, Partida, Recurso
from conector import propuestas
from conector.models import Propuesta
from core.roles import ROLES, tiene_rol
from empresa.models import Empresa, Seccion
from estructura.servicios import coste_hora_vigente
from importadores import pdf_cliente
from presupuestos import estados, resultados, valoracion, versiones
from presupuestos.models import DocumentoCliente, Linea, LineaMedicion, NotaLinea, Version
from terceros.models import Contacto, Tercero

pytestmark = pytest.mark.django_db

CONTRASENA = "contrasena-de-prueba"
INVENTADO = re.compile(r"\b(Ejemplo|Demo|Prueba)\b")


@pytest.fixture
def demo():
    call_command("cargar_demo", contrasena=CONTRASENA)


def _documento(formato):
    return DocumentoCliente.objects.get(formato=formato, modo=DocumentoCliente.ANADIR)


def _sin_avisos(documento):
    lectura = documento.lectura
    revision = pdf_cliente.revisar(
        lectura["elementos"],
        totales_resumen=lectura.get("totales_resumen"),
        totales_capitulo=lectura.get("totales_capitulo"),
        origen_totales=lectura.get("origen_totales", "total"),
    )
    avisos = {lectura["elementos"][i]["codigo"]: a for i, a in revision.avisos.items() if a}
    assert avisos == {} and lectura.get("avisos", []) == []
    assert all(c.cuadra for c in revision.cuadres)


def test_carga_una_empresa_completa_en_una_base_vacia(demo):
    empresa = Empresa.actual()
    assert empresa.razon_social == "Construcciones Ejemplo SL" and empresa.logo
    assert set(Seccion.objects.values_list("codigo", flat=True)) == {"ALB", "INS", "CAR",
                                                                      "PYL", "PT"}  # fmt: skip
    # Un usuario por rol, que entra con la contraseña indicada
    usuarios = get_user_model().objects.all()
    assert usuarios.count() == len(ROLES)
    for rol in ROLES:
        usuario = next(u for u in usuarios if tiene_rol(u, rol))
        assert authenticate(username=usuario.username, password=CONTRASENA) == usuario
        assert not usuario.is_superuser
    # Clientes, subcontratas y proveedores con sus contactos
    assert Tercero.objects.filter(es_cliente=True).count() == 3
    assert Tercero.objects.filter(es_subcontrata=True).exclude(codigo_subcontrata="").count() == 3
    assert Tercero.objects.filter(es_proveedor=True).exclude(codigo_proveedor="").count() == 3
    assert Contacto.objects.filter(tercero__isnull=False).count() >= 12

    # Banco: el externo de BC3 y el propio con descompuestos, la plantilla de pintura y copias
    externo = Banco.objects.get(tipo=Banco.EXTERNO)
    assert externo.partidas.count() == 9
    propias = Partida.objects.filter(banco__tipo=Banco.PROPIO)
    assert all(p.lineas.exists() for p in propias)
    assert propias.filter(seccion__codigo="PT").count() == 4
    assert propias.exclude(origen="").filter(codigo__in=["PYL.TH48", "ELE.PL"]).count() == 2
    assert all(p.precio for p in propias.filter(codigo__startswith="ALB-"))

    # 1) El libro del proyecto en PDF: encuentra sola las secciones del final
    pdf = _documento(DocumentoCliente.PDF)
    assert pdf.estado == DocumentoCliente.IMPORTADO and pdf.paginas == 250
    assert [(s["titulo"], s["desde"]) for s in pdf.secciones] == [
        ("MEDICIONES", 240), ("CUADRO DE PRECIOS N1", 246), ("PRESUPUESTO", 248),
        ("RESUMEN DE PRESUPUESTO", 250)]  # fmt: skip
    assert pdf.paginas_rango == "240-245, 248-250"
    _sin_avisos(pdf)
    lineas = Linea.objects.filter(version=pdf.version)
    assert lineas.count() == 26 and not lineas.filter(precio_referencia__isnull=True).exists()
    zanja = lineas.get(codigo="02.01")
    assert zanja.medicion_cliente == D("3.940")  # 12,50 × 0,40 × 0,50 + 7,20 × 0,40 × 0,50
    assert [(m.largo, m.ancho, m.alto) for m in zanja.mediciones.order_by("orden")] == [
        (D("12.500"), D("0.400"), D("0.500")),
        (D("7.200"), D("0.400"), D("0.500")),
    ]

    # 2) Las mediciones del promotor en Excel, con excluidas, opcionales e in situ
    excel = _documento(DocumentoCliente.EXCEL)
    assert excel.estado == DocumentoCliente.IMPORTADO
    _sin_avisos(excel)
    lineas = Linea.objects.filter(version=excel.version)
    assert lineas.count() == 13
    assert set(lineas.values_list("clase", flat=True)) == {"incluida", "excluida", "opcional",
                                                            "in_situ"}  # fmt: skip
    assert lineas.exclude(partida_banco=None).count() == 3
    assert lineas.get(codigo="05.01").medicion_cliente == D("1920.880")  # 8 × 32,40 × 2,60 + …
    # … valorado entero con el coste hora calculado de la plantilla, el calendario y los gastos
    coste = coste_hora_vigente()
    assert coste.origen == "calculado" and coste.coste_hora and coste.avisos == []
    mano_obra = Recurso.objects.filter(banco__tipo=Banco.PROPIO, tipo=Recurso.MANO_OBRA)
    assert set(mano_obra.values_list("usa_coste_hora", "precio")) == {(True, coste.coste_hora)}
    assert estados.lineas_sin_valorar(excel.version).count() == 0
    con_precio = lineas.filter(clase__in=["incluida", "opcional"])
    assert set(con_precio.values_list("coste_hora_usado", flat=True)) == {coste.coste_hora}
    assert not con_precio.filter(precio_ud=None).exists()
    assert not lineas.filter(clase__in=["excluida", "in_situ"]).exclude(precio_ud=None).exists()
    assert valoracion.aviso_coste_hora(excel.version) is None
    assert valoracion.aviso_parametros(excel.version) is None
    resultado = resultados.calcular(excel.version)
    assert resultado.precio > resultado.coste_total > 0 and resultado.horas_total > 0
    # El despiece con unidades de compra (placas de 3 m², barras de 3 m…), peso y volumen
    placa = next(m for m in resultado.despiece if m.codigo == "MT-PLACA")
    assert placa.unidad_compra == "placa de 2,50 × 1,20"
    assert placa.unidades_compra == (placa.cantidad / 3).to_integral_value(rounding="ROUND_CEILING")
    assert all(m.unidades_compra for m in resultado.despiece if m.codigo != "MT-PERF"
               and m.codigo != "MT-TRAMP")  # fmt: skip
    assert all(m.peso_total for m in resultado.despiece if m.codigo != "MT-PERF")
    # Las cláusulas por defecto: generales y de su sección (Pladur), sin las de Pintura ni la
    # de huecos (opcional), con las coletillas; todas las variables con valor
    from clausulas import resolver
    from clausulas.models import Clausula, ClausulaPresupuesto
    from presupuestos import salidas

    assert Clausula.objects.filter(categoria__clave="coletillas").count() == 4
    textos = list(ClausulaPresupuesto.objects.filter(version=excel.version)
                  .values_list("texto", flat=True))  # fmt: skip
    assert any("orden escrita" in t for t in textos)
    assert any("1.000 m² de tabique" in t for t in textos)
    assert not any("manos aplicadas" in t or "Huecos de 0 a 4" in t for t in textos)
    assert resolver.faltan_en(excel.version) == []
    html = salidas.html_oferta(excel.version, None)
    assert "Anexo de cláusulas" in html and "transferencia a 60 días" in html

    # 3) El BC3 de la reforma y el modificado en una R2 con su comparación
    bc3 = _documento(DocumentoCliente.BC3)
    _sin_avisos(bc3)
    r1, r2 = Version.objects.filter(presupuesto=bc3.version.presupuesto).order_by("numero")
    assert r1.estado == Version.CERRADA and r2.estado == Version.ABIERTA
    assert r2.documento_origen.modo == DocumentoCliente.ACTUALIZAR
    eliminadas = Linea.objects.filter(version=r2, eliminada_cliente=True)
    assert list(eliminadas.values_list("codigo", flat=True)) == ["CAR020"]
    comparacion = versiones.comparar_versiones(r1, r2)
    assert comparacion.diferencia
    assert LineaMedicion.objects.filter(linea__version=r2, linea__codigo="DEM010").count() == 3

    # Propuestas del asistente pendientes en la R2: el descompuesto cuesta más del doble que
    # el precio del proyectista y cada precio de fuera lleva su fuente y su fecha
    pendientes = Propuesta.objects.filter(estado=Propuesta.PENDIENTE, linea__version=r2)
    assert set(pendientes.values_list("tipo", flat=True)) == {"descompuesto", "nota", "partida"}
    descompuesto = pendientes.get(tipo=Propuesta.DESCOMPUESTO)
    coste, sin_precio = propuestas.coste_por_unidad(descompuesto.datos["lineas"])
    assert sin_precio == [] and coste > 2 * descompuesto.linea.precio_referencia
    nuevos = [ln for ln in descompuesto.datos["lineas"] if not ln["recurso_id"]]
    assert nuevos and all(ln["fuente_precio"] and ln["fecha_precio"] for ln in nuevos)
    assert pendientes.get(tipo=Propuesta.NOTA).datos["tipo"] == NotaLinea.AVISO
    assert propuestas.avisos(descompuesto) == []


def test_presupuesto_aceptado_con_su_obra(demo, client):
    from obras.models import Obra
    from presupuestos.models import Presupuesto

    obra = Obra.objects.get(codigo="0010001")
    presupuesto = Presupuesto.objects.get(estado=Presupuesto.ACEPTADO, obra__codigo="0010001")
    assert presupuesto.obra == obra and obra.presupuesto_alta == presupuesto
    assert obra.cliente.codigo_cliente == "001" and obra.codigo == "0010001"
    assert obra.estado == Obra.EN_PRODUCCION and obra.lineas.count() == 3  # por la 1.ª valorada
    assert INVENTADO.search(obra.cliente.razon_social)
    total = sum(linea.importe for linea in obra.lineas.all())
    assert str(total) == presupuesto.versiones.get().snapshot_totales["importe"]
    # El jefe de obra la tiene asignada y la ve; el encargado no ve obras
    client.login(username="jefe", password=CONTRASENA)
    assert "0010001" in client.get("/obras/").content.decode()
    assert client.get(f"/obras/{obra.pk}/").status_code == 200


def test_seguimiento_rechazado_y_valoradas(demo, client):
    from obras.models import Obra, Valorada
    from presupuestos.models import ContactoSeguimiento, Presupuesto

    seguido = (
        Presupuesto.objects.filter(seguimientos__isnull=False, responsable__username="tecnico")
        .distinct()
        .get()
    )
    assert ContactoSeguimiento.objects.filter(presupuesto=seguido).count() == 2
    assert seguido.fecha_proximo_seguimiento == timezone.localdate()
    from demo import datos

    rechazado = Presupuesto.objects.get(estado=Presupuesto.RECHAZADO,
                                        obra_prevista_nombre=datos.OBRA_RECHAZADA)  # fmt: skip
    assert rechazado.motivo_rechazo == Presupuesto.PRECIO and rechazado.adjudicado_a
    obra = Obra.objects.get(codigo="0010001")
    assert obra.estado == Obra.EN_PRODUCCION
    assert list(obra.valoradas.order_by("numero").values_list("estado", flat=True)) == [
        Valorada.APROBADA, Valorada.APROBADA]  # fmt: skip
    primera, segunda = obra.valoradas.order_by("numero")
    assert primera.importe_periodo > 0 and primera.periodo.estado == "cerrado"
    # La de este mes corrige el trasdosado medido de más en la primera
    client.login(username="jefe", password=CONTRASENA)
    html = client.get(f"/valoradas/{segunda.pk}/").content.decode()
    assert "Medición negativa en el periodo: corrige un exceso anterior" in html
    # La obra nueva tiene la valorada de este mes en borrador, con el aviso de exceso del techo
    borrador = Valorada.objects.get(obra__codigo="0010002", estado=Valorada.BORRADOR)
    html = client.get(f"/valoradas/{borrador.pk}/").content.decode()
    assert "Supera lo contratado" in html and "Guardar mediciones" in html
    # El encargado, asignado, la ve en solo lectura y sin importes
    client.login(username="encargado", password=CONTRASENA)
    html = client.get(f"/valoradas/{borrador.pk}/").content.decode()
    assert "Supera lo contratado" in html and "Guardar mediciones" not in html
    assert "Importe" not in html


def test_subcontrata_y_proformas_de_la_obra(demo, client):
    from obras.models import Obra
    from proformas.models import ProformaEmitida, ProformaRecibida
    from subcontratacion.models import ContratoSubcontrata, ValoradaSubcontrata

    obra = Obra.objects.get(codigo="0010001")
    contrato = ContratoSubcontrata.objects.get(obra=obra)
    assert contrato.estado == ContratoSubcontrata.APROBADO
    assert [ls.linea.codigo for ls in contrato.lineas.all()] == ["01.03"]  # solo los techos
    assert INVENTADO.search(contrato.subcontrata.razon_social)
    valorada, de_este_mes = ValoradaSubcontrata.objects.filter(contrato=contrato).order_by(
        "numero")  # fmt: skip
    assert valorada.estado == ValoradaSubcontrata.APROBADA and valorada.importe_periodo > 0
    assert de_este_mes.estado == ValoradaSubcontrata.APROBADA
    emitida = ProformaEmitida.objects.get(valorada=valorada)
    assert emitida.estado == ProformaEmitida.FACTURADA and emitida.numero.startswith("PF-001-")
    assert ProformaEmitida.objects.get(valorada=de_este_mes).estado == ProformaEmitida.EMITIDA
    recibida = ProformaRecibida.objects.get(obra=obra)
    assert recibida.estado == ProformaRecibida.CRUZADA
    assert recibida.estado_cruce == ProformaRecibida.DISCUSION
    assert 0 < recibida.base < recibida.valorada.importe_periodo  # reconoce menos
    client.login(username="gerencia", password=CONTRASENA)
    html = client.get(f"/obras/{obra.pk}/?pestana=resultado").content.decode()
    assert "Coste de subcontratas" in html and "Margen" in html
    html = client.get(f"/proformas/recibidas/{recibida.pk}/").content.decode()
    assert "Desviación del mes" in html and "En discusión" in html


def test_todo_es_inventado(demo):
    """Empresas y personas con «Ejemplo», «Demo» o «Prueba»; correos en el dominio reservado
    «.example»; teléfonos 600 000 0NN o 930 000 0NN."""
    nombres = [*Tercero.objects.values_list("razon_social", flat=True),
               *Contacto.objects.values_list("nombre", flat=True),
               *(u.get_full_name() for u in get_user_model().objects.all()),
               Empresa.actual().razon_social]  # fmt: skip
    assert nombres and [n for n in nombres if not INVENTADO.search(n)] == []
    correos = [*Tercero.objects.values_list("email", flat=True),
               *Contacto.objects.values_list("email", flat=True),
               *get_user_model().objects.values_list("email", flat=True),
               Empresa.actual().email]  # fmt: skip
    assert [c for c in correos if c and not c.endswith(".example")] == []
    telefonos = [
        *Tercero.objects.values_list("telefono", flat=True),
        *Contacto.objects.values_list("telefono", flat=True),
        *Contacto.objects.values_list("movil", flat=True),
        Empresa.actual().telefono,
    ]
    assert [t for t in telefonos if t and not re.fullmatch(r"(600|930)0000\d\d", t)] == []
    assert not Tercero.objects.exclude(nif="").exists()  # sin NIF: uno válido podría ser real
    for recurso in Recurso.objects.filter(banco__tipo=Banco.PROPIO).exclude(fuente_precio=""):
        assert "http" not in recurso.fuente_precio


def test_no_toca_una_base_con_datos(empresa, gerente):
    terceros = Tercero.objects.count()
    with pytest.raises(CommandError, match="no está vacía"):
        call_command("cargar_demo", contrasena=CONTRASENA)
    assert Empresa.objects.get().razon_social == empresa.razon_social
    assert list(get_user_model().objects.all()) == [gerente]
    assert Tercero.objects.count() == terceros and not Seccion.objects.exists()


def test_forzar_solo_vacia_una_base_de_demostracion(empresa, gerente):
    with pytest.raises(CommandError, match="solo vacía una base de demostración"):
        call_command("cargar_demo", contrasena=CONTRASENA, forzar=True)
    assert Empresa.objects.get() == empresa and list(get_user_model().objects.all()) == [gerente]


def test_sin_contrasena_no_carga_nada(monkeypatch):
    monkeypatch.delenv("DEMO_CONTRASENA", raising=False)
    with pytest.raises(CommandError, match="DEMO_CONTRASENA"):
        call_command("cargar_demo")
    with pytest.raises(CommandError, match="8 caracteres"):
        call_command("cargar_demo", contrasena="corta")
    assert not Empresa.objects.exists() and not get_user_model().objects.exists()


def test_la_base_de_demostracion_no_puede_ser_otra(db):
    for nombre in ("gestion_obra", "Gestion_Demo", "demo; DROP"):
        with pytest.raises(CommandError):
            call_command("base_demo", nombre)


def test_documentos_de_la_demo_para_subirlos_a_mano(demo, tmp_path):
    """Los mismos documentos que importa la demo, completos, en una carpeta."""
    import pypdfium2

    call_command("documentos_demo", str(tmp_path / "documentos"), stdout=io.StringIO())
    carpeta = tmp_path / "documentos"
    assert sorted(f.name for f in carpeta.iterdir()) == [
        "estados-plataforma-cae.xlsx", "mediciones-tabiqueria-y-techos.xlsx",
        "proyecto-instalaciones-clinica-dental.pdf", "reforma-vivienda-modificado.bc3",
        "reforma-vivienda.bc3"]  # fmt: skip
    assert len(pypdfium2.PdfDocument(carpeta / "proyecto-instalaciones-clinica-dental.pdf")) == 250
    assert openpyxl.load_workbook(carpeta / "mediciones-tabiqueria-y-techos.xlsx").sheetnames == [
        "Mediciones"]  # fmt: skip
    # Los BC3, idénticos a los importados (el original y el de la versión nueva)
    for documento in DocumentoCliente.objects.filter(formato=DocumentoCliente.BC3):
        with documento.original.open("rb") as importado:
            assert (carpeta / documento.nombre).read_bytes() == importado.read()


def test_documentos_por_defecto_en_la_carpeta_de_ficheros(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    call_command("documentos_demo", stdout=io.StringIO())
    assert len(list((tmp_path / "documentos").iterdir())) == 5


def test_calendario_con_festivos_oficiales_y_vacaciones_colectivas(demo):
    from estructura import calendario
    from estructura.models import CalendarioLaboral, FestivoOficial

    anio = timezone.localdate().year
    cal = CalendarioLaboral.objects.get(anio=anio)
    assert cal.periodos_vacaciones.count() == 2 and cal.dias_vacaciones == 22
    aplican = calendario.festivos_aplicables(anio)
    assert len(aplican) == FestivoOficial.objects.count() - 2  # 2 de otro sitio
    assert not [f for f in aplican if f.fecha.weekday() == 6]  # en domingo no se cargan
    nombres = {f.descripcion for f in aplican}
    assert {"Viernes Santo", "Lunes de Pascua", "Lunes de Pascua Granada", "La Mercè",
            "Diada Nacional de Catalunya"} <= nombres  # fmt: skip
    if anio == 2026:  # el calendario oficial: 12 de Cataluña y 2 locales de Barcelona
        assert sorted(f"{f.fecha:%d/%m}" for f in aplican) == [
            "01/01", "01/05", "03/04", "06/01", "06/04", "08/12", "11/09", "12/10", "15/08",
            "24/06", "24/09", "25/05", "25/12", "26/12"]  # fmt: skip


def test_domingo_de_pascua():
    from datetime import date

    from demo.cargar import domingo_de_pascua

    assert [domingo_de_pascua(a) for a in (2025, 2026, 2027)] == [
        date(2025, 4, 20), date(2026, 4, 5), date(2027, 3, 28)]  # fmt: skip


def test_fechas_coherentes_y_llamadas_de_hoy(demo, client):
    """Todo en el pasado y en orden: alta, envío, contactos y aceptación; la obra empieza antes
    de su primera valorada; hay llamadas para hoy y ofertas por seguir."""
    from datetime import timedelta

    from obras.models import Obra
    from presupuestos import seguimiento
    from presupuestos.models import ContactoSeguimiento, Presupuesto

    hoy = timezone.localdate()
    for p in Presupuesto.objects.all():
        # los de los informes, de hasta 10 meses atrás; el resto, de las últimas semanas
        assert hoy - timedelta(days=310) <= p.fecha <= hoy - timedelta(days=7), p
        assert p.numero.startswith(f"{p.fecha:%Y%m%d}")
        alta = p.history.order_by("history_date").first().history_date
        assert timezone.localdate(alta) == p.fecha
        for version in p.versiones.exclude(fecha_envio=None):
            envio = timezone.localdate(version.fecha_envio)
            assert p.fecha <= envio < hoy
            for c in ContactoSeguimiento.objects.filter(presupuesto=p):
                assert envio <= c.fecha <= hoy
    obra = Obra.objects.get(codigo="0010001")
    aceptado = obra.presupuesto_alta
    aceptacion = timezone.localdate(aceptado.history.filter(
        history_change_reason__startswith="Aceptado").get().history_date)  # fmt: skip
    assert timezone.localdate(aceptado.version_actual.fecha_envio) < aceptacion
    assert aceptacion < obra.fecha_inicio_prevista
    primera = obra.valoradas.order_by("numero").first()
    assert obra.fecha_inicio_prevista <= primera.periodo.hasta < hoy
    assert timezone.localdate(primera.aprobada_en) <= hoy
    # el historial de la obra: un solo alta, con todo
    assert obra.history.filter(history_type="+").count() == 1
    assert obra.history.filter(history_change_reason__startswith="Alta").count() == 1
    # llamadas para hoy de Gerencia y de Oficina técnica, y ofertas por seguir
    for usuario in ("gerencia", "tecnico"):
        client.login(username=usuario, password=CONTRASENA)
        html = client.get("/").content.decode()
        llamadas = seguimiento.llamadas_del_dia(get_user_model().objects.get(username=usuario))
        assert 1 <= len(llamadas) <= 2
        assert all(p.fecha_proximo_seguimiento == hoy for p in llamadas)
        assert all(p.numero in html for p in llamadas)
    assert seguimiento.por_seguir().count() >= 2


def test_cierres_de_la_demo_suman_el_anio_sin_desviacion(demo):
    """La demo tiene 22 días de convenio y 15 en periodos colectivos (en 2026): los 7 que
    faltan se reparten por meses, los 12 cierres suman las horas del año y, sin cambios, todos
    dan desviación 0. Sin contar las ausencias de los operarios (los meses con ausencias
    cuentan las horas persona a persona)."""
    import dataclasses
    from decimal import Decimal

    from estructura import calculos
    from estructura.servicios import Datos

    anio = timezone.localdate().year
    datos = Datos()
    cal = datos.calendarios[anio]
    assert cal.vacaciones_mes_anio + cal.vacaciones_sin_periodo == 22
    if anio == 2026:
        assert (cal.vacaciones_mes_anio, cal.vacaciones_sin_periodo) == (15, 7)
    assert any(p.ausencias for p in datos.personas)
    personas = [dataclasses.replace(p, ausencias=frozenset()) for p in datos.personas]
    cierres = [calculos.cierre(anio, m, datos.calendarios, personas, datos.gastos)
               for m in range(1, 13)]  # fmt: skip
    assert all(c.desviacion_pct == 0 and not c.con_ausencias for c in cierres)
    operarios = cierres[0].operarios_productivos
    horas_anio = cal.horas_productivas_anio * operarios
    assert abs(sum(c.horas_efectivas for c in cierres) - horas_anio) <= Decimal("0.06")


def test_escenarios_del_simulador_y_precio_hora_de_referencia(demo, client):
    from estructura import analisis
    from estructura.models import EscenarioCosteHora

    vigente = coste_hora_vigente().coste_hora
    referencia = analisis.precio_referencia()
    assert referencia.importe > vigente  # inflado sobre el real: se ve la diferencia
    escenarios = {e.nombre: e for e in EscenarioCosteHora.objects.select_related("partida")}
    assert len(escenarios) == 2
    for escenario in escenarios.values():
        r = analisis.simular(analisis.cambios_de(escenario.cambios), escenario.partida)
        assert r.simulacion.vigente.coste_hora == vigente
        assert r.simulacion.simulado.coste_hora < vigente, escenario.nombre
        assert r.partida_simulada.precio_calculado < r.partida_vigente.precio_calculado
    client.force_login(get_user_model().objects.get(username="gerencia"))
    escenario = escenarios["Dos oficiales más"]
    html = client.get(f"/costes/simulador/{escenario.pk}/").content.decode()
    assert "Partida tipo: PYL-001" in html


def test_los_solo_clientes_no_tienen_condiciones_como_subcontrata(demo):
    from condiciones.models import CAMPOS_SUBCONTRATA
    from terceros.models import Tercero

    clientes = Tercero.objects.filter(es_cliente=True, es_subcontrata=False)
    assert clientes.filter(forma_pago="confirming").exists()  # tiene condiciones como cliente
    for tercero in clientes:
        assert all(getattr(tercero, c) in ("", None) for c in CAMPOS_SUBCONTRATA), tercero


def test_personal_en_obra_partes_y_cae(demo):
    """Seis operarios en las dos obras de ahora y otros en la de curso y en la liquidada (en
    sus fechas), con ausencias, partes (con su registro de jornada) y la documentación CAE en
    regla salvo un DNI a punto de caducar."""
    from datetime import timedelta

    from cae import servicios as cae
    from estructura.models import Personal
    from jornada.models import Fichaje, ParteTrabajo
    from obras.models import Obra
    from personal.models import AsignacionObra, Ausencia
    from personal.servicios import lunes_de

    hoy = timezone.localdate()
    obras = Obra.objects.filter(asignaciones_personal__isnull=False).distinct()
    assert sorted(obras.values_list("codigo", flat=True)) == [
        "0010001", "0010002", "0010003", "0020001"]  # fmt: skip
    assert AsignacionObra.objects.filter(obra__codigo__in=["0010001", "0010002"]).count() == 6
    assert all(ParteTrabajo.objects.filter(obra=o).exists() for o in obras)
    assert not AsignacionObra.objects.exclude(sin_cae_motivo="").exists()
    assert Ausencia.objects.filter(tipo=Ausencia.PERMISO).exists()
    lunes = lunes_de(hoy) - timedelta(days=7)
    partes = ParteTrabajo.objects.filter(fecha__range=(lunes, lunes + timedelta(days=4)))
    assert "0010002" in {p.obra.codigo for p in partes}
    assert ParteTrabajo.objects.filter(obra__codigo="0010001").exists()
    partes = ParteTrabajo.objects.filter(fecha__gte=lunes)
    assert Fichaje.objects.filter(fecha__gte=lunes).count() == sum(p.horas.count() for p in partes)
    colores = {str(p): cae.semaforo(p, hoy, con_obra=True).color
               for p in Personal.objects.all()}  # fmt: skip
    assert colores.pop("Raúl Demo Vidal") == "ambar"  # el DNI caduca en menos de 30 días
    assert set(colores.values()) == {"verde"}  # toda la plantilla, también la de estructura


def test_subcontrata_maquina_y_operario_con_usuario(demo):
    """La subcontrata con dos trabajadores (uno sin la formación, en rojo) y uno de ellos en la
    obra; una máquina en la obra con su documentación; el operario enlazado con su usuario; y el
    Excel de estados de la plataforma se lee y casa con la plantilla."""
    from cae import importar
    from cae import servicios as cae
    from cae.models import TipoDocumentoCAE, TrabajadorSubcontrata
    from demo.documentos import estados_cae
    from estructura.models import Personal
    from personal.models import AsignacionMaquina, AsignacionTrabajadorSubcontrata

    hoy = timezone.localdate()
    colores = {t.nombre: cae.semaforo(t, hoy) for t in TrabajadorSubcontrata.objects.all()}
    assert {n: s.color for n, s in colores.items()} == {"Iker Demo Ferrer": "rojo",
                                                       "Marc Prueba Riera": "rojo"}  # fmt: skip
    # Iker, con lo suyo en regla, en rojo por el certificado de Hacienda de su empresa
    assert colores["Iker Demo Ferrer"].propios == [] and colores["Iker Demo Ferrer"].de_empresa
    entrada = AsignacionTrabajadorSubcontrata.objects.get()
    assert entrada.trabajador.nombre == "Iker Demo Ferrer" and entrada.obra.codigo == "0010001"
    maquina = AsignacionMaquina.objects.get()
    assert maquina.obra.codigo == "0010001" and not maquina.sin_cae_motivo
    assert str(Personal.objects.get(usuario__username="operario")) == "Raúl Demo Vidal"
    cabeceras, filas = importar.leer(estados_cae(hoy), "estados.xlsx")
    activos = TipoDocumentoCAE.objects.filter(activo=True)
    columnas = importar.proponer_columnas(cabeceras, activos)
    nombres = importar.nombres_documento(cabeceras, filas, columnas)
    tipos = importar.proponer_tipos(nombres, activos)
    plan = importar.plan(cabeceras, filas, columnas, tipos)
    cuentas = plan.cuentas
    assert cuentas[importar.NO_RECONOCIDA] >= 2  # el NIF desconocido y el curso sin corresponder
    assert cuentas[importar.ACTUALIZAR] + cuentas[importar.CREAR] >= 1


def test_compras_de_la_obra(demo):
    """Dos pedidos de la obra aceptada al almacén, con albaranes y facturas: la primera
    conforme y a punto de vencer, la segunda con una diferencia de precio sin aceptar; los
    materiales entran en el resultado de la obra."""
    from compras import servicios as compras
    from compras.models import FacturaProveedor, PedidoCompra, TarifaProveedor
    from obras.models import Obra

    hoy = timezone.localdate()
    obra = Obra.objects.get(codigo="0010001")
    pedidos = PedidoCompra.objects.filter(obra=obra).order_by("fecha")
    assert [p.estado for p in pedidos] == [PedidoCompra.RECIBIDO, PedidoCompra.RECIBIDO]
    primera, segunda = FacturaProveedor.objects.filter(
        albaranes__pedido__obra=obra).distinct().order_by("fecha")  # fmt: skip
    assert primera.estado == FacturaProveedor.CONFORME
    assert hoy <= primera.vencimiento <= hoy + datetime.timedelta(days=7)
    assert segunda.estado == FacturaProveedor.DIFERENCIAS
    assert any("precio facturado" in d for d in segunda.diferencias)
    assert TarifaProveedor.objects.values("proveedor").distinct().count() == 2
    costes = compras.coste_compras(obra)
    assert costes["material"] > 0 and costes["maquinaria"] == D("180.00")


def test_tesoreria_de_la_demo(demo):
    """Vencimientos de la semana (la primera factura del almacén) y el pago de la subcontrata
    bloqueado por su certificado caducado."""
    from django.contrib.auth import get_user_model

    from tesoreria import servicios as tesoreria

    hoy = timezone.localdate()
    gerencia = get_user_model().objects.get(username="gerencia")
    lista = tesoreria.vencimientos(gerencia, hoy)
    assert any(v.concepto.startswith("Factura") and hoy <= v.fecha <= hoy
               + datetime.timedelta(days=7) for v in lista)  # fmt: skip
    bloqueados = [v for v in lista if v.bloqueo and v.proforma_emitida]
    assert len(bloqueados) == 2  # las dos proformas de la subcontrata de techos
    assert all("Hacienda" in v.bloqueo[0] for v in bloqueados)
    assert any(v.bloqueo and v.concepto.startswith("Factura") for v in lista)


def test_obra_para_el_video(demo):
    """La obra 0010001 cuenta bien: margen del 15 al 20 %, horas de los partes cerca de las del
    presupuesto en las partidas propias, techos subcontratados, materiales en proporción; la
    documentación CAE casi toda en verde (tres casos para enseñar) y el Libro de
    Subcontratación con los datos oficiales."""
    from django.contrib.auth import get_user_model

    from cae import servicios as cae
    from jornada.servicios import horas_objetivo
    from obras.models import Obra
    from obras.resultado import resultado
    from subcontratacion import libro

    obra = Obra.objects.get(codigo="0010001")
    r = resultado(obra)
    assert D("15") <= r.pct_margen <= D("20"), r
    assert r.subcontratas > 0 and r.mano_obra > 0 and r.materiales > 0 and r.maquinaria > 0
    assert r.materiales < r.venta * D("0.3") and r.maquinaria < r.venta * D("0.05")
    horas = {h.linea.codigo: h for h in horas_objetivo(obra) if h.linea}
    assert horas["01.03"].subcontratada
    for codigo in ("01.01", "01.02"):
        h = horas[codigo]
        assert abs(h.diferencia) <= h.objetivo_producido * D("0.08"), (codigo, h)
    gerencia = get_user_model().objects.get(username="gerencia")
    no_verdes = {str(f.titular): f.semaforo.color for f in cae.panel(gerencia)
                 if f.semaforo.color != cae.VERDE}  # fmt: skip
    assert no_verdes == {"Raúl Demo Vidal": "ambar", "Marc Prueba Riera": "rojo",
                         "Iker Demo Ferrer": "rojo",  # por el certificado de su empresa
                         "Pladur y Techos Ejemplo SL": "rojo"}  # fmt: skip
    fila = libro.filas(obra)[0]
    contrato = fila.contrato
    assert contrato.objeto and contrato.responsable_direccion
    assert contrato.representante_trabajadores
    assert contrato.fecha_plan_seguridad <= contrato.fecha_instrucciones_seguridad <= fila.entrada


def test_todas_las_obras_cuentan_bien(demo):
    """Cada obra con su venta, sus partes, su material y sus subcontratas: margen del 5 al
    25 % (la liquidada, del 12 al 20 %), con las horas de los partes cerca de las del
    presupuesto de lo producido por la plantilla propia."""
    from jornada.models import ParteTrabajo
    from jornada.servicios import horas_objetivo
    from obras.models import Obra
    from obras.resultado import resultado
    from proformas.models import ProformaEmitida
    from subcontratacion.models import ContratoSubcontrata

    for obra in Obra.objects.all():
        r = resultado(obra)
        assert r.venta > 0 and r.mano_obra and r.materiales > 0, obra
        assert D("5") <= r.pct_margen <= D("25"), (obra, r)
        # Cada obra con su provincia y su inicio previsto, no después de su primer parte
        assert obra.provincia and obra.fecha_inicio_prevista, obra
        primero = ParteTrabajo.objects.filter(obra=obra).order_by("fecha").first()
        assert primero is None or obra.fecha_inicio_prevista <= primero.fecha, obra
    liquidada = Obra.objects.get(estado=Obra.EN_GARANTIA)
    r = resultado(liquidada)
    assert D("12") <= r.pct_margen <= D("20"), r
    assert r.maquinaria > 0 and r.otras_compras > 0
    for contrato in ContratoSubcontrata.objects.filter(obra=liquidada):
        assert contrato.estado == ContratoSubcontrata.CERRADO
        assert contrato.valoradas.filter(estado="aprobada").exists()
        assert ProformaEmitida.objects.filter(contrato=contrato,
                                              estado=ProformaEmitida.PAGADA).exists()  # fmt: skip
    for h in horas_objetivo(liquidada):
        if h.linea and h.objetivo_producido and not h.subcontratada:
            assert abs(h.diferencia) <= h.objetivo_producido * D("0.08"), h


def test_cuadro_de_mando_e_informes_con_datos(demo, client):
    """Varias obras en curso, una liquidada en garantía con su certificación, presupuestos de
    los últimos meses en todos los estados, subcontratas evaluadas y un comparativo con
    aviso."""
    from certificacion.models import CertificacionFinal, PrecioContradictorio
    from comparativos import servicios as comparativos
    from comparativos.models import Comparativo
    from evaluaciones.models import Evaluacion
    from informes import servicios as informes
    from obras.models import Obra
    from presupuestos.models import Presupuesto

    gerencia = get_user_model().objects.get(username="gerencia")
    liquidada = Obra.objects.get(estado=Obra.EN_GARANTIA)
    cf = CertificacionFinal.objects.get(obra=liquidada)
    assert cf.estado == cf.APROBADA and cf.retencion_cliente > 0
    assert PrecioContradictorio.objects.get(obra=liquidada).estado == PrecioContradictorio.ACEPTADO
    assert Evaluacion.objects.filter(obra=liquidada).count() == 2
    cuadro = informes.cuadro(gerencia)
    assert len(cuadro.obras.filas) >= 3 and cuadro.cartera > 0
    assert sum(m.enviados for m in cuadro.presupuestos) >= 12
    assert sum(1 for m in cuadro.presupuestos if m.enviados) >= 8
    assert any(m.tasa is not None and 0 < m.tasa < 100 for m in cuadro.presupuestos) or any(
        m.tasa == 100 for m in cuadro.presupuestos)  # fmt: skip
    motivos = set(Presupuesto.objects.filter(estado=Presupuesto.RECHAZADO)
                  .values_list("motivo_rechazo", flat=True))  # fmt: skip
    assert {"precio", "plazo", "perdido", "sin_respuesta"} <= motivos
    assert Presupuesto.objects.filter(estado=Presupuesto.CADUCADO).count() == 2
    comparativo = Comparativo.objects.get(estado=Comparativo.ABIERTO)
    filas = comparativos.comparar(comparativo).ofertas
    assert len(filas) == 2 and sum(bool(f.avisos) for f in filas) == 1
    client.login(username="gerencia", password=CONTRASENA)
    for url in ["/informes/", *[f"/informes/{i.clave}/" for i in informes.INFORMES]]:
        assert client.get(url).status_code == 200, url
