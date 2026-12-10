"""El editor va fluido con un presupuesto grande (1.000 líneas en 20 capítulos): la ficha se
carga con pocas consultas y las acciones de fila no dependen del tamaño del presupuesto."""

import time
from decimal import Decimal as D

import pytest

from presupuestos.models import Capitulo, Linea

pytestmark = pytest.mark.django_db

LINEAS, CAPITULOS = 1000, 20
# Márgenes amplios: la máquina de pruebas es lenta. Lo que importa de verdad son las consultas.
MAX_FICHA_S, MAX_ACCION_S = 3.0, 0.5
# La ficha suma unas 10 fijas por la valoración (coste hora vigente y resumen), no por línea.
MAX_CONSULTAS_FICHA, MAX_CONSULTAS_ACCION = 50, 25


@pytest.fixture
def grande(nuevo_presupuesto, empresa):
    presupuesto = nuevo_presupuesto()
    version = presupuesto.version_actual
    capitulos = Capitulo.objects.bulk_create([
        Capitulo(version=version, orden=i, codigo=f"{i:02d}", titulo=f"Capítulo {i}")
        for i in range(1, CAPITULOS + 1)
    ])  # fmt: skip
    por_capitulo = LINEAS // CAPITULOS
    Linea.objects.bulk_create([
        Linea(version=version, capitulo=c, orden=j, codigo=f"{c.codigo}.{j:02d}", unidad="m²",
              resumen=f"Partida {c.codigo}.{j:02d}", medicion_cliente=D("12.345"))
        for c in capitulos for j in range(1, por_capitulo + 1)
    ])  # fmt: skip
    return presupuesto


def _medir(funcion):
    inicio = time.perf_counter()
    resultado = funcion()
    return resultado, time.perf_counter() - inicio


def test_ficha_de_mil_lineas(grande, cliente_con_rol, django_assert_max_num_queries):
    cliente = cliente_con_rol("Gerencia")
    cliente.get(f"/presupuestos/{grande.pk}/")  # plantillas en caché
    with django_assert_max_num_queries(MAX_CONSULTAS_FICHA):
        respuesta, segundos = _medir(lambda: cliente.get(f"/presupuestos/{grande.pk}/"))
    html = respuesta.content.decode()
    assert respuesta.status_code == 200 and "1.000 líneas" in html
    assert html.count('class="nodo"') == LINEAS and html.count('class="nodo capitulo"') == CAPITULOS
    assert segundos < MAX_FICHA_S, f"la ficha tarda {segundos:.2f} s"
    print(f"\nficha: {segundos:.2f} s, {len(html) // 1024} KB")


@pytest.mark.parametrize("accion", ["arriba", "abajo", "sangrar", "sacar", "borrar"])
def test_acciones_de_fila_en_mil_lineas(grande, cliente_con_rol, django_assert_max_num_queries,
                                        accion):  # fmt: skip
    cliente = cliente_con_rol("Gerencia")
    version = grande.version_actual
    capitulo = Capitulo.objects.get(version=version, codigo="10")
    linea = Linea.objects.get(version=version, codigo="10.25")
    objetivo = {"sangrar": Capitulo.objects.get(version=version, codigo="11")}.get(accion, linea)
    clave = f"{'c' if isinstance(objetivo, Capitulo) else 'l'}{objetivo.pk}"
    url = f"/presupuestos/{grande.pk}/nodos/{clave}/{accion}/"
    with django_assert_max_num_queries(MAX_CONSULTAS_ACCION):
        respuesta, segundos = _medir(lambda: cliente.post(url))
    assert respuesta.status_code == 204, respuesta.content
    assert segundos < MAX_ACCION_S, f"«{accion}» tarda {segundos:.2f} s"
    print(f"\n{accion}: {segundos * 1000:.0f} ms")
    if accion == "sangrar":
        assert Capitulo.objects.get(pk=objetivo.pk).padre == capitulo
    if accion == "borrar":
        assert Linea.objects.filter(version=version).count() == LINEAS - 1


def test_editar_y_anadir_en_mil_lineas(grande, cliente_con_rol, django_assert_max_num_queries):
    cliente = cliente_con_rol("Gerencia")
    linea = Linea.objects.get(version=grande.version_actual, codigo="10.25")
    base = f"/presupuestos/{grande.pk}/nodos/"
    with django_assert_max_num_queries(MAX_CONSULTAS_ACCION):
        respuesta, segundos = _medir(lambda: cliente.get(f"{base}l{linea.pk}/?editar=1"))
    assert respuesta.status_code == 200 and segundos < MAX_ACCION_S
    with django_assert_max_num_queries(MAX_CONSULTAS_ACCION):
        respuesta, segundos = _medir(lambda: cliente.post(f"{base}nuevo/", {
            "tipo": "linea", "despues": f"l{linea.pk}"}))  # fmt: skip
    assert respuesta.status_code == 200 and segundos < MAX_ACCION_S
    datos = {"codigo": "10.25", "unidad": "m2", "resumen": "Otra", "clase": "incluida",
             "medicion_cliente": "1,5"}  # fmt: skip
    with django_assert_max_num_queries(MAX_CONSULTAS_ACCION):
        respuesta, segundos = _medir(lambda: cliente.post(f"{base}l{linea.pk}/", datos))
    assert "Otra" in respuesta.content.decode() and segundos < MAX_ACCION_S
