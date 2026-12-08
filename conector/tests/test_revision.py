"""Revisión de las propuestas en la app: coste por unidad del descompuesto frente al precio del
proyectista, enlaces a la partida del banco, aviso del código solo mientras está pendiente,
volver a pendiente después de deshacer o rechazar e historial legible."""

from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError

from catalogos.models import Partida, Recurso
from conector import propuestas
from conector.models import Propuesta
from presupuestos.models import Linea, Version

pytestmark = pytest.mark.django_db


def _linea(presupuesto, codigo="E01"):
    return Linea.objects.get(version__presupuesto=presupuesto, codigo=codigo)


def _descompuesto(banco, **cambios):
    datos = {"codigo": "REV-020", "unidad": "m2", "resumen": "Enlucido de yeso con malla",
             "lineas": [
                 {"recurso_id": banco["oficial"].pk, "rendimiento": "0.3"},
                 {"codigo": "MT-MALLA", "tipo": "material", "unidad": "m2",
                  "resumen": "Malla de fibra de vidrio", "precio": "1.20",
                  "fecha_precio": "2026-11-15", "fuente_precio": "Tarifa de un almacén local",
                  "rendimiento": "0.15", "merma_pct": "10"},
             ]}  # fmt: skip
    return {**datos, **cambios}


def _proponer(tipo, datos, linea, quien):
    return propuestas.crear(quien, tipo, datos, linea=linea)


# ── Coste por unidad ───────────────────────────────────────────────────────────


def test_coste_por_unidad_con_la_formula_del_banco(banco):
    lineas = _descompuesto(banco)["lineas"]
    # 0,3 × 21,50 = 6,45; 0,15 × 1,10 × 1,20 = 0,198
    assert propuestas.coste_por_unidad(lineas) == (D("6.6480"), [])
    # quitada, no cuenta; con factor 2, el doble
    lineas[1]["quitar"] = True
    assert propuestas.coste_por_unidad(lineas) == (D("6.4500"), [])
    lineas[0]["factor"] = "2"
    assert propuestas.coste_por_unidad(lineas)[0] == D("12.9000")
    # escrito con coma (formulario devuelto) y un recurso sin precio, que cuenta 0
    sin_precio = Recurso.objects.create(banco=banco["propio"], codigo="MQ-ANDAMIO",
                                        tipo=Recurso.MAQUINARIA, unidad="d",
                                        resumen="Andamio tubular")  # fmt: skip
    otras = [{"codigo": "X", "precio": "2,50", "rendimiento": "2", "merma_pct": "0"},
             {"recurso_id": sin_precio.pk, "codigo": "MQ-ANDAMIO", "rendimiento": "1"}]  # fmt: skip
    assert propuestas.coste_por_unidad(otras) == (D("5.0000"), ["MQ-ANDAMIO"])


def test_pantalla_con_coste_y_precio_del_proyectista(cliente_con_rol, banco, presupuesto, gerente):
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco), _linea(presupuesto), gerente)
    html = cliente_con_rol("Gerencia").get(f"/propuestas/{p.pk}/").content.decode()
    assert "Tu coste <strong data-coste>6,65</strong> €/m²" in html
    assert "Precio del proyectista <strong>9,10</strong> €/m²" in html
    # 6,65 frente a 9,10: por debajo, en verde
    assert 'class="text-success" data-diferencia>−27 %</strong>' in html
    assert 'data-proyectista="9.1000"' in html
    # el precio del recurso existente, a la vista y para el recálculo
    assert 'data-pre="l-0" data-precio="21.5000"' in html
    assert "21,50 <span" in html and "(el del recurso)" in html
    assert "conector/coste-propuesta.js" in html
    assert "data-sin-precio hidden" in html


def test_sin_ver_importes_ni_coste_ni_precio_del_proyectista(
    cliente_con_rol, banco, presupuesto, gerente, sin_importes
):
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco), _linea(presupuesto), gerente)
    html = cliente_con_rol("Oficina técnica").get(f"/propuestas/{p.pk}/").content.decode()
    assert "Malla de fibra de vidrio" in html
    assert "data-coste" not in html and "Precio del proyectista" not in html
    assert "21,50" not in html and "9,10" not in html and "data-precio" not in html
    assert "coste-propuesta.js" not in html


def test_diferencia_con_el_precio_del_proyectista():
    assert propuestas.diferencia_pct(D("16.2228"), D("6.5300")) == 148
    assert propuestas.diferencia_pct(D("6.6480"), D("9.10")) == -27
    assert propuestas.diferencia_pct(D("9.10"), D("9.10")) == 0
    assert propuestas.diferencia_pct(D("5"), None) is None
    assert propuestas.diferencia_pct(None, D("5")) is None
    assert propuestas.diferencia_pct(D("5"), D("0")) is None
    assert [propuestas.texto_diferencia(n) for n in (148, -27, 0)] == ["+148 %", "−27 %", "0 %"]


def test_coste_destacado_debajo_de_la_linea_en_rojo_si_supera_el_precio(
    cliente_con_rol, banco, presupuesto, gerente
):
    linea = _linea(presupuesto)
    Linea.objects.filter(pk=linea.pk).update(precio_referencia=D("3.20"))
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco), linea, gerente)
    html = cliente_con_rol("Gerencia").get(f"/propuestas/{p.pk}/").content.decode()
    tarjeta = html.index("data-coste-propuesta")
    assert html.index("Línea del presupuesto") < tarjeta < html.index("Lo propuesto")
    assert "border-danger" in html[html.rindex("<section", 0, tarjeta) : tarjeta]
    # 6,65 frente a 3,20: +108 %, en rojo
    assert 'class="text-danger" data-diferencia>+108 %</strong>' in html
    assert html.count("data-coste>") == 1  # ya no se repite al pie del descompuesto


def test_coste_sin_precio_del_proyectista_ni_linea(cliente_con_rol, banco, gerente):
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco), None, gerente)
    html = cliente_con_rol("Gerencia").get(f"/propuestas/{p.pk}/").content.decode()
    assert "Tu coste <strong data-coste>6,65</strong> €/m²" in html
    assert "Precio del proyectista" not in html and "data-diferencia" not in html


# ── Aviso del código, enlaces ──────────────────────────────────────────────────


def test_aviso_del_codigo_solo_mientras_esta_pendiente(banco, presupuesto, gerente):
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco), _linea(presupuesto), gerente)
    assert not any("ya está en el banco propio" in a for a in propuestas.avisos(p))
    propuestas.aceptar(p, gerente)
    p.refresh_from_db()
    # ahora REV-020 es la partida que acaba de crear: sin aviso
    assert Partida.objects.filter(codigo="REV-020").exists()
    assert not any("ya está en el banco propio" in a for a in propuestas.avisos(p))
    otra = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco, resumen="Otra"), None, gerente)
    assert any("se guardará como REV-020-2" in a for a in propuestas.avisos(otra))


def test_enlaces_a_la_partida_creada(cliente_con_rol, banco, presupuesto, gerente):
    linea = _linea(presupuesto)
    Partida.objects.create(banco=banco["propio"], codigo="REV-020", unidad="m2", resumen="Ya")
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco), linea, gerente)
    propuestas.aceptar(p, gerente)
    p.refresh_from_db()
    partida = Partida.objects.get(pk=p.resultado["partida"])
    url = f"/banco/partidas/{partida.pk}/"
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get(f"/propuestas/{p.pk}/").content.decode()
    creada = f'Partida creada en el banco propio: <a href="{url}" class="alert-link">REV-020-2'
    assert creada in html
    assert "(propuesta como REV-020; el código ya estaba en el banco)" in html
    assert f'Ahora enlazada a <a href="{url}"><strong>REV-020-2</strong>' in html
    # en la línea del editor, el enlace abre la partida
    ficha = cliente.get(f"/presupuestos/{presupuesto.pk}/").content.decode()
    assert f'<a href="{url}" class="link-secondary text-decoration-none"' in ficha
    assert "Abrir la partida REV-020-2 del banco" in ficha


def test_enlace_a_una_partida_de_un_banco_externo(cliente_con_rol, banco, presupuesto, gerente):
    linea = _linea(presupuesto, "P01")
    p = _proponer(Propuesta.PARTIDA, {"partida_id": banco["pintura"].pk}, linea, gerente)
    propuestas.aceptar(p, gerente)
    url = f"/banco/externos/{banco['externo'].pk}/partidas/{banco['pintura'].pk}/"
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get(f"/propuestas/{p.pk}/").content.decode()
    assert f'Partida enlazada: <a href="{url}" class="alert-link">PIN-100' in html
    assert f'<a href="{url}" class="link-secondary' in cliente.get(
        f"/presupuestos/{presupuesto.pk}/").content.decode()  # fmt: skip


def test_sin_ver_el_banco_la_linea_no_enlaza(cliente_con_rol, banco, presupuesto, gerente):
    from core.models import Rol

    Rol.objects.get(nombre="Administración").permisos.filter(parte="banco").delete()
    linea = _linea(presupuesto)
    propuestas.aceptar(_proponer(Propuesta.PARTIDA, {"partida_id": banco["enlucido"].pk}, linea,
                                 gerente), gerente)  # fmt: skip
    ficha = cliente_con_rol("Administración").get(f"/presupuestos/{presupuesto.pk}/")
    html = ficha.content.decode()
    assert 'title="Enlazada a una partida del banco"' in html
    assert f"/banco/partidas/{banco['enlucido'].pk}/" not in html


# ── Volver a pendiente ─────────────────────────────────────────────────────────


def test_deshecha_vuelve_a_pendiente_y_se_acepta_otra_vez(
    cliente_con_rol, banco, presupuesto, gerente
):
    linea = _linea(presupuesto)
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco), linea, gerente)
    propuestas.aceptar(p, gerente)
    propuestas.deshacer(p, gerente, "Rendimiento corto")
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get(f"/propuestas/{p.pk}/").content.decode()
    assert 'name="accion" value="pendiente"' in html and "Volver a pendiente" in html
    cliente.post(f"/propuestas/{p.pk}/", {"accion": "pendiente"})
    p.refresh_from_db()
    assert (p.estado, p.resultado, p.resuelta_en, p.resuelta_por, p.motivo) == (
        "pendiente", {}, None, None, "")  # fmt: skip
    html = cliente.get(f"/propuestas/{p.pk}/").content.decode()
    assert 'value="aceptar"' in html and 'value="pendiente"' not in html
    # se corrige y se acepta otra vez, con el mismo código (la de antes se borró al deshacer)
    formulario = {"codigo": "REV-020", "unidad": "m2", "resumen": "Enlucido de yeso con malla",
                  "texto": "", "l-0-rendimiento": "0,4", "l-0-factor": "1", "l-0-merma_pct": "0",
                  "l-1-codigo": "MT-MALLA", "l-1-tipo": "material", "l-1-unidad": "m2",
                  "l-1-resumen": "Malla de fibra de vidrio", "l-1-precio": "1,20",
                  "l-1-fecha_precio": "2026-11-15",
                  "l-1-fuente_precio": "Tarifa de un almacén local", "l-1-rendimiento": "0,15",
                  "l-1-factor": "1", "l-1-merma_pct": "10", "accion": "aceptar"}  # fmt: skip
    cliente.post(f"/propuestas/{p.pk}/", formulario)
    p.refresh_from_db()
    partida = Partida.objects.get(pk=p.resultado["partida"])
    assert (p.estado, partida.codigo) == ("aceptada", "REV-020")
    assert partida.lineas.get(recurso=banco["oficial"]).rendimiento == D("0.4")
    linea.refresh_from_db()
    assert linea.partida_banco == partida


def test_rechazada_tambien_vuelve_a_pendiente(banco, presupuesto, gerente):
    p = _proponer(Propuesta.NOTA, {"texto": "Ojo"}, _linea(presupuesto), gerente)
    propuestas.rechazar(p, gerente, "Ahora no")
    propuestas.volver_a_pendiente(p, gerente)
    p.refresh_from_db()
    assert p.pendiente and p.motivo == ""


def test_cuando_no_vuelve_a_pendiente(cliente_con_rol, banco, presupuesto, gerente, usuario):
    linea = _linea(presupuesto)
    p = _proponer(Propuesta.NOTA, {"texto": "Ojo"}, linea, gerente)
    with pytest.raises(ValidationError, match="Solo vuelven a pendiente"):
        propuestas.volver_a_pendiente(p, gerente)  # pendiente
    propuestas.aceptar(p, gerente)
    with pytest.raises(ValidationError, match="Solo vuelven a pendiente"):
        propuestas.volver_a_pendiente(p, gerente)  # aceptada: primero se deshace
    propuestas.deshacer(p, gerente)
    with pytest.raises(PermissionError):
        propuestas.volver_a_pendiente(p, usuario("Jefe de obra"))
    # con la versión cerrada, no hay botón ni se puede
    Version.objects.filter(presupuesto=presupuesto).update(estado=Version.CERRADA)
    html = cliente_con_rol("Gerencia").get(f"/propuestas/{p.pk}/").content.decode()
    assert 'value="pendiente"' not in html
    with pytest.raises(ValidationError, match="está cerrada"):
        propuestas.volver_a_pendiente(p, gerente)


# ── Historial ──────────────────────────────────────────────────────────────────


def test_que_cambia_en_palabras_sin_valores(banco):
    antes = propuestas.limpiar(Propuesta.DESCOMPUESTO, _descompuesto(banco))
    despues = propuestas.limpiar(Propuesta.DESCOMPUESTO, _descompuesto(banco))
    assert propuestas.que_cambia(Propuesta.DESCOMPUESTO, antes, despues) == []
    despues["lineas"][0]["rendimiento"] = "0.35"
    despues["lineas"][1]["precio"] = "1.3500"
    despues["lineas"][1]["codigo"] = "MT-MALLA-2"
    despues["resumen"] = "Otro"
    assert propuestas.que_cambia(Propuesta.DESCOMPUESTO, antes, despues) == [
        "resumen",
        "rendimiento de MO-OF",
        "código de MT-MALLA-2",
        "precio de MT-MALLA-2",
    ]
    # el precio con otros ceros es el mismo
    igual = propuestas.limpiar(Propuesta.DESCOMPUESTO, _descompuesto(banco))
    igual["lineas"][1]["precio"] = "1.2"
    assert propuestas.que_cambia(Propuesta.DESCOMPUESTO, antes, igual) == []
    quitada = {**antes, "lineas": antes["lineas"][:1]}
    assert propuestas.que_cambia(Propuesta.DESCOMPUESTO, antes, quitada) == [
        "línea MT-MALLA quitada"]  # fmt: skip
    assert propuestas.que_cambia(Propuesta.NOTA, {"tipo": "nota", "texto": "a"},
                                 {"tipo": "aviso", "texto": "a"}) == ["tipo"]  # fmt: skip


def test_historial_legible(cliente_con_rol, banco, presupuesto, gerente):
    linea = _linea(presupuesto)
    p = _proponer(Propuesta.DESCOMPUESTO, _descompuesto(banco), linea, gerente)
    datos = _descompuesto(banco)
    datos["lineas"][0]["rendimiento"] = "0.35"
    datos["lineas"][1]["precio"] = "1.35"
    propuestas.guardar(p, datos, gerente)
    propuestas.guardar(p, datos, gerente)  # sin cambios: no deja rastro
    assert p.history.count() == 2
    html = cliente_con_rol("Gerencia").get(f"/propuestas/{p.pk}/").content.decode()
    historial = html[html.index("Historial") :]
    assert "Línea · " in historial and "Linea" not in historial
    assert "Lo propuesto" not in historial and "Datos" not in historial
    assert '{"' not in historial and "&quot;" not in historial
    assert "Editada antes de aceptarla: rendimiento de MO-OF, precio de MT-MALLA" in historial
    # aceptada con cambios, también en palabras
    datos["resumen"] = "Enlucido con malla en encuentros"
    propuestas.aceptar(p, gerente, datos)
    assert p.history.first().history_change_reason == "Aceptada con cambios: resumen"


def test_motivo_largo_se_corta(banco):
    cambios = [f"rendimiento de RECURSO-{n:03d}" for n in range(10)]
    motivo = propuestas._motivo("Editada antes de aceptarla", cambios)
    assert len(motivo) == 100 and motivo.endswith("…")
