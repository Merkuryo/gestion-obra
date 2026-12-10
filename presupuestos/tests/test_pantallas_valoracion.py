"""Pantallas de la valoración: parámetros, valorar una línea con su descompuesto, la previa por
HTMX, copiar del banco, revalorar y quién ve qué (sin «ver importes» no se entra; los márgenes,
solo con «ver márgenes»)."""

from decimal import Decimal

import pytest

from presupuestos import servicios, valoracion
from presupuestos.models import Linea

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    valor = {"actual": D("23.6250")}
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (valor["actual"], "calculado"))
    return valor


@pytest.fixture
def linea(nuevo_presupuesto, empresa, gerente):
    p = nuevo_presupuesto(km_obra=D("31"), operarios_desplazados=2, pct_beneficio=D("10"))
    return servicios.nueva_linea(p.version_actual, gerente, resumen="Pintura plástica",
                                 unidad="m2", medicion_cliente=D("1000"))  # fmt: skip


def _url(linea, accion="valorar"):
    return f"/presupuestos/{linea.version.presupuesto_id}/lineas/{linea.pk}/{accion}/"


def _datos(**cambios):
    datos = {
        "clase": Linea.INCLUIDA, "modo_mo": "precio", "precio_mo_ud": "2,00",
        "recursos-TOTAL_FORMS": "1", "recursos-INITIAL_FORMS": "0",
        "recursos-MIN_NUM_FORMS": "0", "recursos-MAX_NUM_FORMS": "1000",
        "recursos-0-tipo": "material", "recursos-0-descripcion": "Pintura plástica",
        "recursos-0-unidad": "l", "recursos-0-consumo": "0,25", "recursos-0-merma_pct": "10",
        "recursos-0-precio": "3", "recursos-0-precio_origen": "Tarifa de prueba",
    }  # fmt: skip
    datos.update(cambios)
    return datos


def test_valorar_una_linea_desde_la_pantalla(cliente_con_rol, linea):
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get(_url(linea)).content.decode()
    assert "Cálculo" in html and "Copiar una partida del banco" in html
    respuesta = cliente.post(_url(linea), _datos())
    assert respuesta.status_code == 302
    linea.refresh_from_db()
    assert linea.precio_ud == D("3.36") and linea.importe == D("3360.00")
    assert linea.descompuesto.get().precio_origen == "Tarifa de prueba"


def test_la_previa_calcula_sin_guardar(cliente_con_rol, linea):
    cliente = cliente_con_rol("Gerencia")
    html = cliente.post(_url(linea, "previa"), _datos()).content.decode()
    assert "3,36" in html and "3.360,00" in html and "Beneficio" in html
    linea.refresh_from_db()
    assert linea.precio_ud is None
    html = cliente.post(_url(linea, "previa"), _datos(precio_mo_ud="dos")).content.decode()
    assert "Revisa los campos" in html


def test_excluida_pide_motivo(cliente_con_rol, linea):
    cliente = cliente_con_rol("Gerencia")
    respuesta = cliente.post(_url(linea), _datos(clase=Linea.EXCLUIDA))
    assert respuesta.status_code == 200 and "motivo" in respuesta.content.decode().lower()


def test_sin_ver_margenes_no_se_ven_los_margenes(cliente_con_rol, linea):
    from core.models import Rol

    Rol.objects.filter(nombre="Oficina técnica").update(ver_margenes=False)
    cliente = cliente_con_rol("Oficina técnica")
    cliente.post(_url(linea), _datos())
    html = cliente.get(_url(linea)).content.decode()
    assert "<td>Precio" in html and "<td>Beneficio</td>" not in html
    assert "Margen real" not in html and "% de beneficio" not in html
    assert 'name="pct_beneficio" value="(oculto)"' in html


def test_sin_ver_importes_no_se_entra(cliente_con_rol, linea):
    from core.models import PermisoRol

    PermisoRol.objects.filter(rol__nombre="Administración", parte="presupuestos").update(
        ver_importes=False
    )
    cliente = cliente_con_rol("Administración")
    assert cliente.get(_url(linea)).status_code == 403
    assert (
        cliente.get(f"/presupuestos/{linea.version.presupuesto_id}/parametros/").status_code == 403
    )


def test_solo_lectura_para_quien_solo_ve(cliente_con_rol, linea):
    cliente = cliente_con_rol("Administración")
    html = cliente.get(_url(linea)).content.decode()
    assert "Guardar y seguir" not in html and "Copiar una partida" not in html
    assert cliente.post(_url(linea), _datos()).status_code == 403


def test_parametros_guardan_y_revaloran(cliente_con_rol, linea, coste_hora):
    cliente = cliente_con_rol("Gerencia")
    cliente.post(_url(linea), _datos())
    url = f"/presupuestos/{linea.version.presupuesto_id}/parametros/"
    html = cliente.get(url).content.decode()
    assert "23,63 €/h" in html
    datos = {"km_obra": "0", "modo_desplazamiento": "km", "importe_km": "0,50",
             "operarios_desplazados": "2", "pct_desvio": "2", "pct_beneficio": "10",
             "pct_comercial": "0", "pct_financiero": "0", "peajes_dia": "0",
             "horas_viaje": "0"}  # fmt: skip
    respuesta = cliente.post(url, datos)
    assert respuesta.status_code == 302, respuesta.content.decode()[:3000]
    linea.refresh_from_db()
    assert linea.calculo["desplazamiento"] == "0.00"
    # Precio hora de administración con su desglose: 23,625 × 1,02 × 1,10 = 26,51
    html = cliente.get(url).content.decode()
    assert "<strong>26,51 €/h</strong>" in html and "(1 + 2 % de desvío)" in html
    # El desglose cuadra a la vista: el coste hora con los decimales que usa el cálculo
    assert "coste hora 23,6250 €/h" in html
    # Cambia el coste hora vigente: aviso con «Revalorar» y revalorar
    coste_hora["actual"] = D("25.0000")
    html = cliente.get(url).content.decode()
    assert "El coste hora ha cambiado desde que valoraste" in html
    cliente.post(f"/presupuestos/{linea.version.presupuesto_id}/revalorar/", {"volver": url})
    linea.refresh_from_db()
    assert linea.coste_hora_usado == D("25.0000")
    assert "ha cambiado" not in cliente.get(url).content.decode()


def test_copiar_del_banco_desde_la_pantalla(cliente_con_rol, linea):
    from catalogos import servicios as catalogos
    from catalogos.models import LineaDescompuesto, Partida, Recurso

    banco = catalogos.banco_propio()
    pintura = Recurso.objects.create(banco=banco, codigo="MT-1", resumen="Pintura", unidad="l",
                                     precio=D("3"))  # fmt: skip
    partida = Partida.objects.create(banco=banco, codigo="P-1", resumen="Pintura dos manos",
                                     unidad="m²")  # fmt: skip
    LineaDescompuesto.objects.create(partida=partida, recurso=pintura, rendimiento=D("0.25"))
    cliente = cliente_con_rol("Gerencia")
    respuesta = cliente.post(_url(linea, "copiar-banco"), {"partida": partida.pk}, follow=True)
    assert "Copiada la partida P-1 del banco." in respuesta.content.decode()
    linea.refresh_from_db()
    assert linea.partida_banco == partida and linea.descompuesto.count() == 1
    respuesta = cliente.post(_url(linea, "copiar-banco"), {"partida": ""}, follow=True)
    assert "Elige una partida del banco." in respuesta.content.decode()


def test_la_ficha_muestra_precio_importe_y_total(cliente_con_rol, linea):
    cliente = cliente_con_rol("Gerencia")
    url = f"/presupuestos/{linea.version.presupuesto_id}/"
    html = cliente.get(url).content.decode()
    assert "1 línea por valorar" in html and "Valorar</a>" in html
    cliente.post(_url(linea), _datos())
    html = cliente.get(url).content.decode()
    assert "3,36" in html and "3.360,00 €" in html and "por valorar" not in html


def test_resultados_segun_permisos(cliente_con_rol, linea):
    from core.models import PermisoRol, Rol

    gerencia = cliente_con_rol("Gerencia")
    gerencia.post(_url(linea), _datos())
    url = f"/presupuestos/{linea.version.presupuesto_id}/resultados/"
    html = gerencia.get(url).content.decode()
    assert "84,70" in html and "Coste total" in html and "3.360,00 €" in html
    assert "Margen" in html and "275 l" in html
    assert "Plazo estimado con 2 operarios" in html
    assert "con 3 operarios" in gerencia.get(url + "?operarios=3").content.decode()
    Rol.objects.filter(nombre="Oficina técnica").update(ver_margenes=False)
    html = cliente_con_rol("Oficina técnica").get(url).content.decode()
    assert "Coste total" in html and "Margen" not in html
    PermisoRol.objects.filter(rol__nombre="Administración", parte="presupuestos").update(
        ver_importes=False
    )
    html = cliente_con_rol("Administración").get(url).content.decode()
    assert "84,70" in html and "Coste total" not in html and "3.360" not in html
