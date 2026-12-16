"""Informes: cada número sale de lo que ya calcula la app y solo si el usuario lo ve en su
parte (importes, márgenes y obras asignadas); totales y exportación a Excel."""

import io
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group
from django.utils import timezone

from core.models import PermisoUsuario
from informes import servicios, tablas
from informes.servicios import Filtros
from obras.resultado import resultado

pytestmark = pytest.mark.django_db
D = Decimal


def _usuario(django_user_model, nombre, rol=None, obra=None):
    usuario = django_user_model.objects.create_user(nombre, password="x")
    if rol:
        usuario.groups.add(Group.objects.get(name=rol))
    if obra is not None:
        obra.asignados.add(usuario)
    return usuario


def _contratado(obra):
    return sum((x.importe for x in obra.lineas.all()), D("0"))


def test_resultado_por_obra_con_cartera_y_totales(obra, valorada_propia, gerente):
    tabla = servicios.resultado_por_obra(gerente, Filtros())
    (fila,) = tabla.filas
    r = resultado(obra)
    valores = fila.valores
    assert valores["contratado"] == _contratado(obra)
    assert (valores["venta"], valores["margen"]) == (r.venta, r.margen)
    assert valores["coste"] == r.venta - r.margen
    assert valores["cartera"] == _contratado(obra) - r.venta
    assert tabla.totales["venta"] == r.venta
    assert tabla.totales["pct"] == tablas.pct(r.margen, r.venta)


def test_jefe_de_obra_solo_sus_obras_y_sin_importes_sin_permiso(obra, valorada_propia,
                                                                 django_user_model):  # fmt: skip
    ajeno = _usuario(django_user_model, "jo_ajeno", "Jefe de obra")
    assert servicios.resultado_por_obra(ajeno, Filtros()).filas == []
    suyo = _usuario(django_user_model, "jo_suyo", "Jefe de obra", obra)
    assert len(servicios.resultado_por_obra(suyo, Filtros()).filas) == 1
    # Ve la obra pero no sus importes: ni columnas de importes ni márgenes
    sin = _usuario(django_user_model, "sin_importes", "Oficina técnica")
    PermisoUsuario.objects.create(usuario=sin, parte="obras", ver=True)
    tabla = servicios.resultado_por_obra(sin, Filtros())
    claves = [c.clave for c in tabla.columnas]
    assert claves == ["obra", "cliente", "estado"]
    assert "venta" not in tabla.filas[0].valores or tabla.filas[0].valores["venta"] is None


def test_encargado_no_entra(client, django_user_model):
    usuario = _usuario(django_user_model, "enc_inf", "Encargado")
    assert not servicios.entra(usuario) and servicios.informes_de(usuario) == []
    client.force_login(usuario)
    assert client.get("/informes/").status_code == 404
    assert client.get("/informes/obras/").status_code == 404


def test_por_subcontrata_venta_frente_a_pactado(obra, contrato, gerente):
    tabla = servicios.por_subcontrata(gerente, Filtros())
    filas = {f.valores["partida"][:5]: f.valores for f in tabla.filas}
    lineas = {x.codigo: x for x in obra.lineas.all()}
    paredes = filas["01.01"]
    assert (paredes["medicion"], paredes["pactado"]) == (D("1000.000"), D("2.0000"))
    assert paredes["importe_pactado"] == D("2000.00")
    assert paredes["importe_venta"] == (D("1000") * lineas["01.01"].precio).quantize(D("0.01"))
    assert paredes["margen"] == paredes["importe_venta"] - D("2000.00")
    assert filas["01.02"]["importe_pactado"] == D("250.00")
    assert tabla.totales["importe_pactado"] == D("2250.00")


def test_presupuestos_por_estado_y_por_mes(obra, gerente):
    tabla = servicios.presupuestos_por_estado(gerente, Filtros())
    (fila,) = tabla.filas
    assert (fila.valores["estado"], fila.valores["numero"]) == ("Aceptado", 1)
    assert fila.valores["importe"] == servicios.importe_presupuesto(obra.presupuesto_alta)
    assert fila.valores["importe"] > 0
    meses = servicios.presupuestos_por_mes(gerente, timezone.localdate())
    assert len(meses) == 12
    assert (meses[-1].enviados, meses[-1].aceptados, meses[-1].tasa) == (1, 1, D("100.00"))
    total = servicios.total_meses(meses)
    assert (total.enviados, total.pendientes, total.tasa) == (1, 0, D("100.00"))
    total = servicios.total_meses([servicios.Mes(meses[0].inicio, 4, 1, 1, 2)])
    assert (total.tasa, total.pendientes) == (D("50.00"), 2)  # 1 de 2 decididos; 2 sin respuesta


def test_compras_por_proveedor(pedido, gerente):
    tabla = servicios.compras_por_proveedor(gerente, Filtros())
    (fila,) = tabla.filas
    assert fila.valores["proveedor"] == "Materiales Ejemplo SL"
    assert (fila.valores["pedidos"], fila.valores["pedido"], fila.valores["recibido"]) == (
        1, D("750.00"), D("0"))  # fmt: skip
    assert fila.valores["diferencias"] == 0


def test_horas_y_por_cliente(obra, valorada_propia, gerente):
    tabla = servicios.horas(gerente, Filtros(obra=obra))
    assert all(f.valores["reales"] == 0 for f in tabla.filas)
    clientes = servicios.por_cliente(gerente, Filtros())
    (fila,) = clientes.filas
    assert (fila.valores["obras"], fila.valores["presupuestos"], fila.valores["aceptados"]) == (
        1, 1, 1)  # fmt: skip
    assert fila.valores["venta"] == resultado(obra).venta


def test_excel_con_cabecera_filas_y_total(obra, valorada_propia, gerente):
    from openpyxl import load_workbook

    tabla = servicios.resultado_por_obra(gerente, Filtros())
    hoja = load_workbook(io.BytesIO(tablas.a_excel(tabla, "Construcciones Ejemplo SL"))).active
    filas = [[c for c in fila] for fila in hoja.iter_rows(values_only=True)]
    assert filas[0][0] == "Resultado por obra"
    cabecera = next(f for f in filas if f[0] == "Obra")
    assert "Venta a origen (€)" in cabecera
    assert filas[-1][0] == "Total"
    venta = cabecera.index("Venta a origen (€)")
    assert filas[-1][venta] == pytest.approx(float(resultado(obra).venta))


def test_cuadro_de_mando(obra, valorada_propia, pedido, gerente):
    cuadro = servicios.cuadro(gerente)
    assert len(cuadro.obras.filas) == 1
    assert cuadro.cartera == _contratado(obra) - resultado(obra).venta
    assert cuadro.presupuestos[-1].enviados == 1
    assert len(cuadro.coste_hora) == 12
    assert len(cuadro.tesoreria) == 10  # vencido, 8 semanas y después
    assert cuadro.cae_rojo is not None and cuadro.facturas_diferencias == []
