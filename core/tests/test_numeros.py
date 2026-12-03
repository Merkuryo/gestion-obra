"""Números escritos a mano en formato de España y campos comunes (números y ficheros), con el
navegador en inglés."""

from decimal import Decimal as D

import pytest
from django import forms

from core.campos import CampoDecimal, CampoEntero, CamposComunes, NumeroInput, SelectorFichero
from core.numeros import guardado_para_editar, leer_numero, para_editar

EN = {"HTTP_ACCEPT_LANGUAGE": "en-US,en;q=0.9"}


@pytest.mark.parametrize("texto, numero", [
    ("12,5", D("12.5")), ("12.5", D("12.5")), ("0,125", D("0.125")), ("0.125", D("0.125")),
    ("2.7100", D("2.7100")), ("1.234,56", D("1234.56")), ("1.234.567", D("1234567")),
    ("1.234.567,8", D("1234567.8")), (" 12,5 % ", D("12.5")), ("1.234,56 €", D("1234.56")),
    ("-3,25", D("-3.25")), ("+7", D("7")), (",5", D("0.5")), ("1234.567", D("1234.567")),
    ("1 234,56", D("1234.56")), ("", None), ("   ", None), (None, None),
])  # fmt: skip
def test_leer_numero(texto, numero):
    assert leer_numero(texto) == numero


@pytest.mark.parametrize("texto, mensaje", [
    ("abc", "No se entiende el número «abc»"), ("1,2,3", "No se entiende"),
    ("12.34.5", "No se entiende"), ("1,234.56", "No se entiende"), ("12a", "No se entiende"),
    ("1.234", "«1.234» puede ser 1,234 o 1234"), ("12.500", "puede ser 12,500 o 12500"),
])  # fmt: skip
def test_leer_numero_no_se_entiende(texto, mensaje):
    with pytest.raises(ValueError, match=mensaje):
        leer_numero(texto)


def test_para_editar():
    assert para_editar(D("1234.5600")) == "1234,5600"
    assert para_editar(30) == "30" and para_editar(None) == "" and para_editar("12,5") == "12,5"


class Formulario(CamposComunes, forms.Form):
    """Como cualquier formulario futuro: campos de Django normales, que se adaptan solos."""

    medicion = forms.DecimalField(max_digits=12, decimal_places=3, min_value=0)
    dias = forms.IntegerField(required=False)
    fichero = forms.FileField(
        required=False, widget=forms.ClearableFileInput(attrs={"accept": ".csv"})
    )


def test_formulario_con_campos_de_django_se_adapta():
    form = Formulario()
    assert isinstance(form.fields["medicion"], CampoDecimal)
    assert isinstance(form.fields["dias"], CampoEntero)
    assert isinstance(form.fields["medicion"].widget, NumeroInput)
    assert isinstance(form.fields["fichero"].widget, SelectorFichero)
    html = str(form)
    assert 'type="number"' not in html and 'inputmode="decimal"' in html
    assert 'inputmode="numeric"' in html and 'accept=".csv"' in html
    assert "Elegir fichero" in html and "Ningún fichero elegido" in html

    form = Formulario({"medicion": "1.234,567", "dias": "30"})
    assert form.is_valid() and form.cleaned_data == {"medicion": D("1234.567"), "dias": 30,
                                                     "fichero": None}  # fmt: skip
    form = Formulario({"medicion": "12,3456", "dias": "3,5"})
    assert not form.is_valid()
    assert "decimales" in form.errors["medicion"][0]  # el límite de decimales sigue
    assert form.errors["dias"] == ["«3,5» no es un número entero."]
    form = Formulario({"medicion": "-1"})
    assert not form.is_valid() and "mayor o igual a 0" in form.errors["medicion"][0]
    # Al volver a pintarlo, lo escrito tal cual; con un valor guardado, con coma
    assert 'value="12,3456"' in str(Formulario({"medicion": "12,3456"})["medicion"])
    assert 'value="2,500"' in str(Formulario(initial={"medicion": D("2.500")})["medicion"])


@pytest.mark.django_db
def test_precio_por_pantalla_con_el_navegador_en_ingles(cliente_con_rol, empresa):
    from catalogos.models import Recurso

    cliente = cliente_con_rol("Gerencia")
    html = cliente.get("/banco/recursos/nuevo/", **EN).content.decode()
    assert 'name="precio"' in html and 'inputmode="decimal"' in html and 'type="number"' not in html
    datos = {"codigo": "OF", "tipo": "mano_obra", "unidad": "h", "resumen": "Oficial"}
    html = cliente.post("/banco/recursos/nuevo/", {**datos, "precio": "veinte"}, **EN)
    assert "No se entiende el número «veinte»" in html.content.decode()
    html = cliente.post("/banco/recursos/nuevo/", {**datos, "precio": "1.234"}, **EN)
    assert "«1.234» puede ser 1,234 o 1234" in html.content.decode()
    respuesta = cliente.post("/banco/recursos/nuevo/", {**datos, "precio": "1.234,56"}, **EN)
    assert respuesta.status_code == 302
    recurso = Recurso.objects.get(codigo="OF")
    assert recurso.precio == D("1234.56")
    html = cliente.get(f"/banco/recursos/{recurso.pk}/", **EN).content.decode()
    assert 'value="1234,56"' in html


@pytest.mark.django_db
def test_porcentaje_y_entero_de_la_empresa(cliente_con_rol, empresa):
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get("/ajustes/empresa/", **EN).content.decode()
    assert 'type="number"' not in html and 'inputmode="numeric"' in html
    assert "Elegir fichero" in html  # el logo


@pytest.mark.django_db
@pytest.mark.parametrize("url", ["/terceros/contactos/importar/", "/banco/importar/",
                                 "/banco/importar/plantilla/"])  # fmt: skip
def test_selector_de_fichero_en_los_importadores(cliente_con_rol, empresa, url):
    html = cliente_con_rol("Gerencia").get(url, **EN).content.decode()
    assert "Elegir fichero" in html and "Ningún fichero elegido" in html
    assert 'type="file"' in html and 'class="visually-hidden"' in html


def test_guardado_para_editar():
    assert guardado_para_editar("572.54") == "572,54" and guardado_para_editar("6.00") == "6,00"
    assert guardado_para_editar("1234.5") == "1234,5" and guardado_para_editar(D("3")) == "3"
    assert guardado_para_editar(None) == "" and guardado_para_editar("") == ""
