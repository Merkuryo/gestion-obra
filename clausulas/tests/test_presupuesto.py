"""Cláusulas del presupuesto: las por defecto según sección y tipo, copia editable que no toca
la biblioteca, propias, quitar y reordenar, solo con la versión abierta, y la copia en la
versión nueva y en el duplicado."""

import pytest
from django.core.exceptions import ValidationError

from clausulas import presupuesto as clausulas
from clausulas import servicios
from clausulas.models import CategoriaClausula, Clausula, ClausulaPresupuesto
from empresa.models import Seccion
from presupuestos import estados
from presupuestos.models import Presupuesto

pytestmark = pytest.mark.django_db


def categoria(clave):
    return CategoriaClausula.objects.get(clave=clave)


@pytest.fixture
def biblioteca(gerente):
    pintura = Seccion.objects.create(codigo="PT", nombre="Pintura")
    pladur = Seccion.objects.create(codigo="PYL", nombre="Pladur")

    def nueva(texto, clave="generales", **datos):
        datos.setdefault("por_defecto", True)
        return servicios.guardar_clausula(Clausula(categoria=categoria(clave), texto=texto,
                                                   **datos), gerente)  # fmt: skip

    return {
        "general": nueva("Jornada de {jornada_horas} horas."),
        "pintura": nueva("Paredes porosas y sin polvo.", "tecnicas", seccion=pintura),
        "pladur": nueva("Juntas lijadas.", "tecnicas", seccion=pladur),
        "firme": nueva("Solo en obra en firme.", tipo_presupuesto="firme"),
        "no_defecto": nueva("No va por defecto.", por_defecto=False),
        "desactivada": nueva("Desactivada.", activa=False),
        "lluvia": nueva("Los días de lluvia no se trabaja en fachada.", "coletillas"),
        "esperas": nueva("Las esperas por otros oficios se pagan aparte.", "coletillas"),
        "pintura_seccion": pintura,
    }


def textos(version):
    return [c.texto for _, cs in clausulas.de_la_version(version) for c in cs]


def test_por_defecto_segun_seccion_y_tipo(biblioteca, nuevo_presupuesto):
    p = nuevo_presupuesto(seccion=biblioteca["pintura_seccion"])
    assert textos(p.version_actual) == [
        "Jornada de {jornada_horas} horas.", "Paredes porosas y sin polvo.",
        "Los días de lluvia no se trabaja en fachada.",
        "Las esperas por otros oficios se pagan aparte."]  # fmt: skip
    firme = nuevo_presupuesto(tipo=Presupuesto.FIRME)
    assert "Solo en obra en firme." in textos(firme.version_actual)
    assert "Paredes porosas y sin polvo." not in textos(firme.version_actual)


def test_quitar_editar_y_anadir_sin_tocar_la_biblioteca(biblioteca, nuevo_presupuesto, gerente):
    """Aceptación: dos coletillas por defecto; se quita una, se edita la otra y se añade una
    tercera; la biblioteca no cambia."""
    version = nuevo_presupuesto().version_actual
    de = {c.clausula_id: c for c in ClausulaPresupuesto.objects.filter(version=version)}
    clausulas.quitar(de[biblioteca["lluvia"].pk], gerente)
    esperas = de[biblioteca["esperas"].pk]
    esperas.texto = "Las esperas por otros oficios se pagan por horas."
    clausulas.guardar(esperas, gerente)
    clausulas.anadir(version, gerente, categoria=categoria("coletillas"),
                     texto="Con viento fuerte no se trabaja en andamio.")  # fmt: skip
    coletillas = [c.texto for c in ClausulaPresupuesto.objects.filter(
        version=version, categoria__clave="coletillas")]  # fmt: skip
    assert coletillas == ["Las esperas por otros oficios se pagan por horas.",
                          "Con viento fuerte no se trabaja en andamio."]  # fmt: skip
    biblioteca["esperas"].refresh_from_db()
    assert biblioteca["esperas"].texto == "Las esperas por otros oficios se pagan aparte."
    assert Clausula.objects.filter(categoria__clave="coletillas").count() == 2
    assert esperas.history.first().history_change_reason == "Editada en el presupuesto"


def test_validaciones_y_desactivadas(biblioteca, nuevo_presupuesto, gerente):
    version = nuevo_presupuesto().version_actual
    with pytest.raises(ValidationError, match="sin variables"):
        clausulas.anadir(version, gerente, categoria=categoria("coletillas"),
                         texto="Paradas a {precio_hora_administracion} €/h.")  # fmt: skip
    with pytest.raises(ValidationError, match="desactivada"):
        clausulas.anadir(version, gerente, clausula=biblioteca["desactivada"])
    cp = clausulas.anadir(version, gerente, clausula=biblioteca["no_defecto"])
    assert cp.clausula == biblioteca["no_defecto"]
    assert clausulas.proponer(version, gerente) == 0  # ya las lleva todas


def test_subir_y_bajar_en_su_categoria(biblioteca, nuevo_presupuesto, gerente):
    version = nuevo_presupuesto().version_actual
    esperas = ClausulaPresupuesto.objects.get(version=version, clausula=biblioteca["esperas"])
    assert clausulas.mover(esperas, -1)
    assert textos(version)[-2:] == ["Las esperas por otros oficios se pagan aparte.",
                                    "Los días de lluvia no se trabaja en fachada."]  # fmt: skip
    assert not clausulas.mover(esperas, -1)


def test_version_nueva_y_duplicado_copian_las_clausulas(
    biblioteca, nuevo_presupuesto, gerente, empresa, nuevo_tercero, monkeypatch
):
    from decimal import Decimal

    from presupuestos import servicios as ps
    from presupuestos import valoracion

    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (Decimal("20"), "calculado"))
    p = nuevo_presupuesto()
    linea = ps.nueva_linea(p.version_actual, gerente, resumen="Paredes", unidad="m2",
                           medicion_cliente=Decimal("10"))  # fmt: skip
    linea.precio_fijado = Decimal("5")
    valoracion.guardar_valoracion(linea, gerente)
    propia = clausulas.anadir(p.version_actual, gerente, categoria=categoria("pago"),
                              texto="Pago al contado.")  # fmt: skip
    estados.enviar(p, gerente)
    with pytest.raises(ValidationError):  # la enviada no se cambia
        clausulas.quitar(propia, gerente)
    nueva = estados.nueva_version(p, gerente)
    assert textos(nueva) == textos(p.versiones.get(numero=1))
    otro = nuevo_tercero("Constructora Demo Norte SL")
    copia = estados.duplicar_presupuesto(p, otro, None, gerente)
    assert textos(copia.version_actual) == textos(
        nueva
    )  # sus cláusulas, sin repetir las de por defecto


# ── Pantalla ───────────────────────────────────────────────────────────────────


def test_pantalla_de_las_clausulas_del_presupuesto(
    biblioteca, nuevo_presupuesto, empresa, cliente_con_rol, usuario_con_rol
):
    p = nuevo_presupuesto()
    cliente = cliente_con_rol("Oficina técnica")
    url = f"/presupuestos/{p.pk}/clausulas/"
    html = cliente.get(url).content.decode()
    assert "Jornada de 8 horas." in html  # la variable, ya resuelta
    assert "No va por defecto." in html  # en el desplegable de la biblioteca
    cp = ClausulaPresupuesto.objects.get(version=p.version_actual, clausula=biblioteca["general"])
    datos = {"version": "1", "clausula": cp.pk}
    cliente.post(url + "guardar/", {**datos, "texto": "Jornada de **8** horas."})
    html = cliente.get(url).content.decode()
    assert "Jornada de <strong>8</strong> horas." in html and "Editada" in html
    respuesta = cliente.post(url + "guardar/", {**datos, "texto": "{nada}"}, follow=True)
    assert "Variable desconocida" in respuesta.content.decode()
    cliente.post(url + "anadir/", {"version": "1",
                                   "de_biblioteca": biblioteca["no_defecto"].pk})  # fmt: skip
    cliente.post(url + "propia/", {"version": "1", "categoria": categoria("pago").pk,
                                   "texto": "Pago por transferencia."})  # fmt: skip
    cliente.post(url + "quitar/", datos)
    assert set(textos(p.version_actual)) >= {"No va por defecto.", "Pago por transferencia."}
    assert not ClausulaPresupuesto.objects.filter(pk=cp.pk).exists()
    html = cliente.get(url).content.decode()
    assert "Hay 1 cláusula por defecto" in html
    cliente.post(url + "por-defecto/", {"version": "1"})
    assert "Jornada de {jornada_horas} horas." in textos(p.version_actual)
    # Administración la ve, sin botones; no puede cambiar nada
    cliente = cliente_con_rol("Administración")
    html = cliente.get(url).content.decode()
    assert "Pago por transferencia." in html and "Añadir de la biblioteca" not in html
    assert cliente.post(url + "por-defecto/", {"version": "1"}).status_code == 403
    assert cliente.get(url.replace("clausulas/", "")).status_code == 200
