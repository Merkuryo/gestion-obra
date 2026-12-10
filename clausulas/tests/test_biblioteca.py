"""Biblioteca de cláusulas: categorías de partida, variables conocidas, coletillas sin
variables, orden, activación, historial y permisos."""

import pytest
from django.core.exceptions import ValidationError

from clausulas import servicios
from clausulas.models import CategoriaClausula, Clausula
from empresa.models import Seccion

pytestmark = pytest.mark.django_db


def categoria(clave):
    return CategoriaClausula.objects.get(clave=clave)


def nueva(usuario, texto, clave="generales", **datos):
    return servicios.guardar_clausula(Clausula(categoria=categoria(clave), texto=texto, **datos),
                                      usuario)  # fmt: skip


def test_las_seis_categorias_de_partida_en_orden():
    assert [c.clave for c in CategoriaClausula.objects.all()] == [
        "generales", "tecnicas", "cliente", "pago", "facturacion", "coletillas"]  # fmt: skip
    assert categoria("coletillas").es_coletilla and not categoria("pago").es_coletilla


def test_alta_al_final_de_su_categoria_con_historial(gerente):
    a = nueva(gerente, "Precios revisables en {mes_revision_precios} según IPC.")
    b = nueva(gerente, "Trabajos en festivos con un recargo del {recargo_festivos}.")
    assert a.orden < b.orden
    assert a.history.count() == 1 and a.history.first().history_user == gerente
    assert a.creado_por == gerente


def test_variables_desconocidas_y_negrita_sin_cerrar(gerente):
    with pytest.raises(ValidationError, match=r"Variable desconocida: \{forma_de_pago\}"):
        nueva(gerente, "Pago: {forma_de_pago}.")
    with pytest.raises(ValidationError, match="negrita"):
        nueva(gerente, "**Importante: sin cerrar.")
    with pytest.raises(ValidationError, match="Escribe el texto"):
        nueva(gerente, "   ")
    assert servicios.variables_de("{cliente} y {obra} para {cliente}") == ["cliente", "obra"]


def test_las_coletillas_no_llevan_variables(gerente):
    with pytest.raises(ValidationError, match="sin variables"):
        nueva(gerente, "Paradas por lluvia a {precio_hora_administracion} €/h.", "coletillas")
    assert nueva(gerente, "Los días de lluvia no se trabaja en fachada.", "coletillas").pk


def test_subir_y_bajar_en_su_categoria(gerente):
    a, b, c = (nueva(gerente, t) for t in ("Primera.", "Segunda.", "Tercera."))
    otra = nueva(gerente, "De otra categoría.", "pago")
    assert servicios.mover(c, -1)
    orden = [x.texto for x in Clausula.objects.filter(categoria=a.categoria)]
    assert orden == ["Primera.", "Tercera.", "Segunda."]
    assert not servicios.mover(a, -1)  # ya es la primera
    assert Clausula.objects.get(pk=otra.pk).orden == otra.orden


def test_al_cambiar_de_categoria_va_al_final(gerente):
    nueva(gerente, "Ya estaba.", "pago")
    a = nueva(gerente, "Se mueve.")
    a.categoria = categoria("pago")
    servicios.guardar_clausula(a, gerente)
    assert [x.texto for x in Clausula.objects.filter(categoria__clave="pago")] == [
        "Ya estaba.", "Se mueve."]  # fmt: skip


def test_desactivar_queda_como_baja_en_el_historial(gerente):
    a = nueva(gerente, "Se desactiva.")
    servicios.activar(a, False, gerente)
    assert not Clausula.objects.get(pk=a.pk).activa
    assert a.history.first().history_change_reason == "Desactivada"


def test_biblioteca_por_seccion_con_las_generales(gerente):
    pintura = Seccion.objects.create(codigo="PT", nombre="Pintura")
    pladur = Seccion.objects.create(codigo="PYL", nombre="Pladur")
    nueva(gerente, "General.")
    nueva(gerente, "De pintura.", "tecnicas", seccion=pintura)
    nueva(gerente, "De pladur.", "tecnicas", seccion=pladur)
    textos = [c.texto for _, cs in servicios.biblioteca(pintura) for c in cs]
    assert textos == ["General.", "De pintura."]


def test_mismos_tipos_que_el_presupuesto():
    from presupuestos.models import Presupuesto

    assert {c for c, _ in Clausula.TIPOS if c} == {c for c, _ in Presupuesto.TIPOS}


# ── Pantallas y permisos ───────────────────────────────────────────────────────


def test_oficina_tecnica_da_de_alta_y_edita(cliente_con_rol, empresa):
    cliente = cliente_con_rol("Oficina técnica")
    pago = categoria("pago")
    respuesta = cliente.post("/clausulas/nueva/", {
        "categoria": pago.pk, "texto": "Condiciones de pago: {forma_pago}.",
        "tipo_presupuesto": "", "por_defecto": "on", "activa": "on"})  # fmt: skip
    assert respuesta.status_code == 302
    clausula = Clausula.objects.get()
    assert clausula.por_defecto and clausula.seccion is None
    html = cliente.get("/clausulas/").content.decode()
    assert "<code>{forma_pago}</code>" in html and "Por defecto" in html
    html = cliente.post("/clausulas/nueva/", {"categoria": pago.pk, "texto": "{nada}",
                                              "activa": "on"}).content.decode()  # fmt: skip
    assert "Variable desconocida" in html
    assert cliente.post(f"/clausulas/clausula/{clausula.pk}/bajar/").status_code == 302
    assert cliente.post(f"/clausulas/{clausula.pk}/activar/", {"activa": "0"}).status_code == 302
    assert not Clausula.objects.get().activa
    assert cliente.get(f"/clausulas/{clausula.pk}/").status_code == 200


def test_administracion_solo_ve_y_jefe_de_obra_sin_acceso(cliente_con_rol, gerente, empresa):
    clausula = nueva(gerente, "Una cláusula.")
    cliente = cliente_con_rol("Administración")
    html = cliente.get("/clausulas/").content.decode()
    assert "Una cláusula." in html and "Nueva cláusula" not in html
    assert cliente.get("/clausulas/nueva/").status_code == 403
    assert cliente.post(f"/clausulas/{clausula.pk}/activar/", {"activa": "0"}).status_code == 403
    assert cliente.post(f"/clausulas/clausula/{clausula.pk}/subir/").status_code == 403
    cliente = cliente_con_rol("Jefe de obra")
    assert cliente.get("/clausulas/").status_code == 403


def test_categorias_nuevas_y_orden(cliente_con_rol, empresa):
    cliente = cliente_con_rol("Gerencia")
    assert (
        cliente.post(
            "/clausulas/categorias/nueva/", {"nombre": "Seguridad y salud", "activa": "on"}
        ).status_code
        == 302
    )
    nueva_cat = CategoriaClausula.objects.get(nombre="Seguridad y salud")
    assert nueva_cat.clave == "" and nueva_cat.orden == 7
    cliente.post(f"/clausulas/categoria/{nueva_cat.pk}/subir/")
    assert list(CategoriaClausula.objects.values_list("nombre", flat=True))[5] == (
        "Seguridad y salud")  # fmt: skip
    assert cliente.post(f"/clausulas/otra/{nueva_cat.pk}/subir/").status_code == 404
