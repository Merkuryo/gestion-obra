"""Cláusulas en la oferta: un anexo en página aparte con todas las del presupuesto, por categoría,
con las variables resueltas (o el texto guardado al enviar); sin cláusulas, la tabla de
condiciones de siempre."""

from decimal import Decimal

import pytest

from clausulas import presupuesto as clausulas
from clausulas import servicios
from clausulas.models import CategoriaClausula, Clausula, ClausulaPresupuesto
from presupuestos import estados, salidas, valoracion
from presupuestos import servicios as presupuestos

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("30.0000"), "calculado"))


def categoria(clave):
    return CategoriaClausula.objects.get(clave=clave)


def en_biblioteca(gerente, texto, clave, **datos):
    return servicios.guardar_clausula(Clausula(categoria=categoria(clave), texto=texto, **datos),
                                      gerente)  # fmt: skip


@pytest.fixture
def biblioteca(empresa, gerente):
    empresa.forma_pago, empresa.plazo_pago_dias = "transferencia", 60
    empresa.base_computo = "factura"
    empresa.save()
    en_biblioteca(gerente, "Forma de pago: **{forma_pago}**.", "pago", por_defecto=True)
    uno = en_biblioteca(gerente, "Ningún sobrecoste sin orden escrita.", "coletillas",
                        por_defecto=True)  # fmt: skip
    dos = en_biblioteca(gerente, "Trabajos con continuidad.", "coletillas", por_defecto=True)
    return uno, dos


def _presupuesto(nuevo_presupuesto, gerente):
    p = nuevo_presupuesto()
    linea = presupuestos.nueva_linea(p.version_actual, gerente, resumen="Paredes", unidad="m2",
                                     medicion_cliente=D("10"))  # fmt: skip
    linea.precio_fijado = D("5")
    valoracion.guardar_valoracion(linea, gerente)
    return p


def test_anexo_con_las_condiciones_y_las_dos_coletillas(nuevo_presupuesto, gerente, biblioteca,
                                                        cliente_con_rol):  # fmt: skip
    uno, dos = biblioteca
    p = _presupuesto(nuevo_presupuesto, gerente)
    v = p.version_actual
    # Se quita una coletilla, se edita la otra y se añade una tercera
    clausulas.quitar(ClausulaPresupuesto.objects.get(version=v, clausula=uno), gerente)
    cp = ClausulaPresupuesto.objects.get(version=v, clausula=dos)
    cp.texto = "Trabajos con continuidad y sin paradas."
    clausulas.guardar(cp, gerente)
    clausulas.anadir(v, gerente, categoria=categoria("coletillas"), texto="Huecos a descontar.")
    anexo = clausulas.para_la_oferta(v)
    assert [(c.clave, textos) for c, textos in anexo] == [
        ("pago", ["Forma de pago: **transferencia a 60 días desde la fecha de la factura**."]),
        ("coletillas", ["Trabajos con continuidad y sin paradas.", "Huecos a descontar."]),
    ]
    html = cliente_con_rol("Gerencia").get(f"/presupuestos/{p.pk}/oferta.pdf?html=1")
    html = html.content.decode()
    assert '<div class="anexo">' in html and "Anexo de cláusulas" in html
    assert "<strong>transferencia a 60 días" in html and "Huecos a descontar." in html
    assert "Ningún sobrecoste" not in html
    assert "están en el anexo de cláusulas" in html
    # La biblioteca no cambia
    uno.refresh_from_db(), dos.refresh_from_db()
    assert uno.texto == "Ningún sobrecoste sin orden escrita." and uno.activa
    assert dos.texto == "Trabajos con continuidad."


def test_enviada_usa_el_texto_guardado(nuevo_presupuesto, gerente, biblioteca, empresa):
    p = _presupuesto(nuevo_presupuesto, gerente)
    empresa.mes_revision_precios = 1
    empresa.save()
    estados.enviar(p, gerente)
    v = type(p).objects.get(pk=p.pk).version_actual
    empresa.plazo_pago_dias = 90
    empresa.save()
    textos = dict((c.clave, t) for c, t in clausulas.para_la_oferta(v))
    assert "60 días" in textos["pago"][0]


def test_sin_clausulas_la_tabla_de_condiciones(nuevo_presupuesto, gerente, empresa):
    p = _presupuesto(nuevo_presupuesto, gerente)
    assert clausulas.para_la_oferta(p.version_actual) == []
    html = salidas.html_oferta(p.version_actual, gerente)
    assert "Anexo de cláusulas" not in html and "<h2>Condiciones</h2>" in html
