"""Valoración de las líneas: herencias de porcentajes, clases, copia desde el banco, coste hora
usado y aviso cuando cambia, y que lo enviado no cambia."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from presupuestos import servicios, valoracion
from presupuestos.models import Linea, RecursoLinea, Version

pytestmark = pytest.mark.django_db
D = Decimal
PINTURA = [valoracion.DatosRecurso(tipo="material", descripcion="Pintura plástica",
                                   consumo=D("0.25"), precio=D("3.00"), merma_pct=D("10"),
                                   unidad="l", precio_origen="Tarifa de prueba")]  # fmt: skip


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    """Coste hora vigente de 23,625 €/h (coste día 189 € con 8 h)."""
    valor = {"actual": D("23.6250")}
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (valor["actual"], "calculado"))
    return valor


@pytest.fixture
def presupuesto(nuevo_presupuesto, empresa):
    p = nuevo_presupuesto(km_obra=D("31"), operarios_desplazados=2, pct_beneficio=D("10"))
    return p


def _linea(presupuesto, gerente, **datos):
    datos.setdefault("medicion_cliente", D("1000"))
    datos.setdefault("unidad", "m2")
    return servicios.nueva_linea(presupuesto.version_actual, gerente, resumen="Pintura", **datos)


def _valorar(linea, gerente, recursos=PINTURA, **cambios):
    for campo, valor in cambios.items():
        setattr(linea, campo, valor)
    return valoracion.guardar_valoracion(linea, gerente, recursos)


def test_valorar_una_linea_congela_el_resultado(presupuesto, gerente):
    linea = _valorar(_linea(presupuesto, gerente), gerente, precio_mo_ud=D("2.00"))
    linea.refresh_from_db()
    assert linea.precio_ud == D("3.36") and linea.importe == D("3360.00")
    assert linea.coste_directo_ud == D("2.99") and linea.coste_total_ud == D("3.05")
    assert linea.coste_hora_usado == D("23.6250") and linea.valorada_en is not None
    assert linea.horas_ud == D("0.0847")
    assert linea.calculo["desplazamiento"] == "0.16"
    assert linea.descompuesto.get().precio_origen == "Tarifa de prueba"
    assert linea.history.first().history_change_reason == "Valorada"


def test_beneficio_hereda_del_capitulo_y_del_presupuesto(presupuesto, gerente):
    version = presupuesto.version_actual
    capitulo = servicios.nuevo_capitulo(version, gerente, titulo="Pintura")
    capitulo.pct_beneficio = D("20")
    servicios.guardar_capitulo(capitulo, gerente)
    sub = servicios.nuevo_capitulo(version, gerente, titulo="Interiores", dentro_de=capitulo)
    linea = _linea(presupuesto, gerente, dentro_de=sub)
    linea = _valorar(linea, gerente, precio_mo_ud=D("2.00"))
    assert linea.calculo["beneficio"] == "0.61"  # 20 % de 3,05
    linea.pct_beneficio = D("0")
    assert _valorar(linea, gerente).precio_ud == D("3.05")


def test_beneficio_por_defecto_de_la_seccion(nuevo_presupuesto, empresa):
    from empresa.models import Seccion

    seccion = Seccion.objects.create(codigo="PT", nombre="Pintura", pct_beneficio_defecto=D("15"))
    presupuesto = nuevo_presupuesto(seccion=seccion)
    assert presupuesto.pct_beneficio == D("15") and presupuesto.pct_desvio == D("2.00")


def test_desvio_con_tope(presupuesto, gerente):
    linea = _linea(presupuesto, gerente)
    with pytest.raises(ValidationError):
        _valorar(linea, gerente, pct_desvio=D("5"))
    presupuesto.pct_desvio = D("5")
    with pytest.raises(ValidationError):
        servicios.guardar_cabecera(presupuesto, gerente)


def test_clases_excluida_opcional_alzada_e_in_situ(presupuesto, gerente):
    excluida = _valorar(_linea(presupuesto, gerente), gerente, precio_mo_ud=D("2"),
                        clase=Linea.EXCLUIDA, motivo="La hace otro gremio")  # fmt: skip
    assert excluida.precio_ud == D("0") and excluida.importe == D("0")
    opcional = _valorar(_linea(presupuesto, gerente), gerente, precio_mo_ud=D("2"),
                        clase=Linea.OPCIONAL)  # fmt: skip
    assert opcional.importe == D("3360.00") and not valoracion.cuenta_en_total(opcional)
    alzada = _valorar(_linea(presupuesto, gerente, medicion_cliente=D("1")), gerente,
                      recursos=[], clase=Linea.ALZADA)  # fmt: skip
    assert alzada.calculo["avisos"][0][1] == "Partida alzada: escribe su precio cerrado."
    alzada = _valorar(alzada, gerente, recursos=[], precio_fijado=D("1500"))
    assert alzada.importe == D("1500.00") and valoracion.cuenta_en_total(alzada)
    in_situ = _valorar(_linea(presupuesto, gerente), gerente, precio_mo_ud=D("2"),
                       clase=Linea.IN_SITU)  # fmt: skip
    assert in_situ.precio_ud is None and in_situ.importe is None


def test_al_cambiar_la_medicion_se_revalora(presupuesto, gerente):
    linea = _valorar(_linea(presupuesto, gerente), gerente, precio_mo_ud=D("2.00"))
    linea.medicion_cliente = D("500")
    servicios.guardar_linea(linea, gerente)
    linea.refresh_from_db()
    assert linea.importe == D("1680.00")  # el desplazamiento por m² no cambia: 3,36 × 500


def test_aviso_si_cambia_el_coste_hora_y_revalorar(presupuesto, gerente, coste_hora):
    version = presupuesto.version_actual
    linea = _valorar(_linea(presupuesto, gerente), gerente, precio_mo_ud=D("2.00"))
    assert valoracion.aviso_coste_hora(version) is None
    coste_hora["actual"] = D("25.0000")
    assert valoracion.aviso_coste_hora(version) == (
        "El coste hora ha cambiado desde que valoraste: 23,63 €/h → 25,00 €/h"
    )
    assert valoracion.revalorar(version, gerente) == 1
    linea.refresh_from_db()
    assert linea.coste_hora_usado == D("25.0000")
    assert valoracion.aviso_coste_hora(version) is None
    assert linea.history.first().history_change_reason == "Revalorada con el coste hora 25,00 €/h"


def test_lo_enviado_no_cambia(presupuesto, gerente, coste_hora):
    version = presupuesto.version_actual
    linea = _valorar(_linea(presupuesto, gerente), gerente, precio_mo_ud=D("2.00"))
    Version.objects.filter(pk=version.pk).update(estado=Version.ENVIADA)
    version.refresh_from_db()
    coste_hora["actual"] = D("30")
    assert valoracion.aviso_coste_hora(version) is None
    with pytest.raises(ValidationError):
        valoracion.revalorar(version, gerente)
    linea.refresh_from_db()
    assert linea.precio_ud == D("3.36")


def test_copiar_del_banco(presupuesto, gerente):
    from catalogos import servicios as catalogos
    from catalogos.models import LineaDescompuesto, Partida, Recurso

    banco = catalogos.banco_propio()
    mo = Recurso.objects.create(
        banco=banco,
        codigo="MO-1",
        resumen="Oficial pintor",
        unidad="h",
        tipo=Recurso.MANO_OBRA,
        precio=D("20"),
        usa_coste_hora=True,
    )
    autonomo = Recurso.objects.create(
        banco=banco,
        codigo="MO-2",
        resumen="Autónomo por horas",
        unidad="h",
        tipo=Recurso.MANO_OBRA,
        precio=D("30"),
    )
    pintura = Recurso.objects.create(
        banco=banco,
        codigo="MT-1",
        resumen="Pintura plástica",
        unidad="l",
        precio=D("3"),
        fuente_precio="Tarifa 2026",
    )
    auxiliar = Partida.objects.create(banco=banco, codigo="AUX", resumen="Imprimación",
                                      unidad="m²", auxiliar=True)  # fmt: skip
    LineaDescompuesto.objects.create(partida=auxiliar, recurso=pintura, rendimiento=D("0.1"))
    partida = Partida.objects.create(banco=banco, codigo="P-1", resumen="Pintura dos manos",
                                     unidad="m²")  # fmt: skip
    LineaDescompuesto.objects.create(partida=partida, recurso=mo, rendimiento=D("0.0847"))
    LineaDescompuesto.objects.create(partida=partida, recurso=pintura, rendimiento=D("0.25"),
                                     merma_pct=D("10"))  # fmt: skip
    LineaDescompuesto.objects.create(partida=partida, auxiliar=auxiliar, rendimiento=D("1"))
    LineaDescompuesto.objects.create(partida=partida, recurso=autonomo, rendimiento=D("0.01"))
    linea = _linea(presupuesto, gerente, unidad="ml")
    guardada = servicios.guardar_linea(linea, gerente, partida=partida)
    assert "va en m² y la línea en ml" in guardada.aviso
    linea.refresh_from_db()
    assert linea.modo_mo == Linea.RENDIMIENTO and linea.rendimiento == D("94.4510")
    assert linea.categoria_mo == "Oficial pintor"
    recursos = list(linea.descompuesto.all())
    assert [(r.descripcion, r.consumo, r.merma_pct) for r in recursos] == [
        ("Pintura plástica", D("0.25"), D("10")),
        ("Pintura plástica", D("0.1"), D("0")),
        ("Autónomo por horas", D("0.01"), D("0")),
    ]
    # La mano de obra a precio fijo no va al coste hora: coste directo, como una subcontrata
    assert recursos[2].tipo == RecursoLinea.SUBCONTRATA and recursos[2].precio == D("30")
    assert linea.coste_hora_origen == "calculado"
    assert recursos[0].precio_origen == "Tarifa 2026" and recursos[0].tipo == RecursoLinea.MATERIAL
    assert linea.precio_ud is not None and linea.valorada_en
    # Independiente del banco: cambiar el banco no cambia la línea
    pintura.precio = D("9")
    pintura.save()
    linea.refresh_from_db()
    assert linea.descompuesto.first().precio == D("3")


def test_valorar_las_enlazadas(presupuesto, gerente):
    from catalogos import servicios as catalogos
    from catalogos.models import Partida

    partida = Partida.objects.create(banco=catalogos.banco_propio(), codigo="P-9",
                                     resumen="Partida", unidad="m²")  # fmt: skip
    linea = _linea(presupuesto, gerente)
    Linea.objects.filter(pk=linea.pk).update(partida_banco=partida)
    n, avisos = valoracion.valorar_enlazadas(presupuesto.version_actual, gerente)
    assert n == 1 and avisos == []


def test_la_valoracion_guarda_si_el_coste_hora_era_manual(presupuesto, gerente, coste_hora,
                                                         monkeypatch):  # fmt: skip
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("20.0000"), "manual"))
    linea = _valorar(_linea(presupuesto, gerente), gerente)
    assert (linea.coste_hora_usado, linea.coste_hora_origen) == (D("20.0000"), "manual")
