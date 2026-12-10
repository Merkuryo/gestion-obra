"""Resultados del presupuesto con números concretos: horas (total, capítulo, partida y
categoría), plazo según el equipo, despiece con merma y unidades de compra, costes separados,
coste total, precio y margen; lo excluido, lo eliminado por el cliente y lo opcional no suma."""

from decimal import Decimal

import pytest

from presupuestos import resultados, servicios, valoracion
from presupuestos.models import Linea

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("23.6250"), "calculado"))


@pytest.fixture
def version(nuevo_presupuesto, empresa, gerente):
    from catalogos import servicios as catalogos
    from catalogos.models import Recurso

    p = nuevo_presupuesto(km_obra=D("31"), operarios_desplazados=2, pct_beneficio=D("10"))
    version = p.version_actual
    bote = Recurso.objects.create(banco=catalogos.banco_propio(), codigo="MT-PINTURA",
                                  resumen="Pintura plástica", unidad="l", precio=D("3"),
                                  unidad_compra="bote", contenido_compra=D("15"),
                                  peso_kg=D("1.3"))  # fmt: skip
    pintura = valoracion.DatosRecurso(tipo="material", descripcion="Pintura plástica",
                                      consumo=D("0.25"), merma_pct=D("10"), precio=D("3"),
                                      unidad="l", recurso_id=bote.pk)  # fmt: skip
    capitulo = servicios.nuevo_capitulo(version, gerente, titulo="Pinturas", codigo="01")

    def linea(resumen, medicion, clase=Linea.INCLUIDA, **valores):
        nueva = servicios.nueva_linea(version, gerente, resumen=resumen, unidad="m2",
                                      medicion_cliente=D(medicion), dentro_de=capitulo)  # fmt: skip
        nueva.precio_mo_ud = D("2.00")
        nueva.categoria_mo = valores.pop("categoria", "Oficial pintor")
        nueva.clase, nueva.motivo = clase, "Prueba"
        valoracion.guardar_valoracion(nueva, gerente, [pintura])
        for campo, valor in valores.items():
            setattr(nueva, campo, valor)
        if valores:
            nueva.save()
        return nueva

    linea("Paredes", "1000")
    linea("Techos", "500", categoria="Ayudante")
    linea("Fachada (excluida)", "300", clase=Linea.EXCLUIDA)
    linea("Rejas (opcional)", "100", clase=Linea.OPCIONAL)
    linea("Garaje (eliminada)", "200", eliminada_cliente=True)
    return version


def test_horas_por_partida_capitulo_y_categoria(version):
    res = resultados.calcular(version)
    # 0,0847 h/m² (2,00 € a 189 €/día y 8 h): 1000 m² → 84,70 h; 500 m² → 42,35 h
    assert [(f.nombre, f.horas) for f in res.por_partida] == [
        ("Paredes", D("84.70")),
        ("Techos", D("42.35")),
    ]
    assert res.horas_total == D("127.05")
    assert [(f.nombre, f.horas) for f in res.por_capitulo] == [("Pinturas", D("127.05"))]
    assert [(f.nombre, f.horas) for f in res.por_categoria] == [
        ("Oficial pintor", D("84.70")),
        ("Ayudante", D("42.35")),
    ]
    assert res.lineas == 2 and not res.sin_valorar


def test_plazo_segun_el_equipo(version):
    res = resultados.calcular(version)
    # 127,05 h ÷ (2 × 8 h) = 7,94 → 8 días; con 3 operarios, 5,29 → 5,5 días
    assert res.plazo() == {"operarios": 2, "dias": D("8"), "semanas": D("1.6")}
    assert res.plazo(3)["dias"] == D("5.5")


def test_despiece_con_merma_y_unidades_de_compra(version):
    material = resultados.calcular(version).despiece[0]
    # 1500 m² × 0,25 l × 1,10 = 412,5 l; botes de 15 l → 27,5 → 28; 412,5 × 1,3 kg
    assert (material.cantidad, material.unidades_compra) == (D("412.500"), D("28"))
    assert material.coste == D("1237.50") and material.peso_total == D("536.25")
    assert material.unidad_compra == "bote"


def test_costes_precio_y_margen(version):
    res = resultados.calcular(version)
    # Por m²: MO 2,00 · materiales 0,83 · desplazamiento 0,16 → coste directo 2,99;
    # desvío 0,06 → coste total 3,05; precio 3,36
    assert res.costes["mano_obra"] == D("3000.00") and res.costes["materiales"] == D("1245.00")
    assert res.costes["desvio"] == D("90.00")
    assert res.coste_total == D("4575.00") and res.precio == D("5040.00")
    assert res.margen == D("465.00") and res.pct_margen_coste == D("10.16")
    assert res.opcionales == D("336.00")  # aparte, fuera del total


def test_lineas_sin_valorar_se_avisan(version, gerente):
    servicios.nueva_linea(version, gerente, resumen="Sin precio", unidad="m2",
                          medicion_cliente=D("10"))  # fmt: skip
    res = resultados.calcular(version)
    assert [linea.resumen for linea in res.sin_valorar] == ["Sin precio"]
