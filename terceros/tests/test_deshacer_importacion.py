"""Deshacer una importación de contactos: lo intacto se borra o vuelve a como estaba; lo que se
ha cambiado o usado después se queda, y se dice por qué."""

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError

from core import importaciones
from core.models import Importacion
from terceros import importar, servicios
from terceros.models import Contacto, Tercero

pytestmark = pytest.mark.django_db

FICHERO = "contactos.csv"
CSV = (
    "Nombre,Apellidos,Empresa,Cargo,Email,Móvil\n"
    "Ana,Ruiz,Obras del Norte,Jefa de obra,ana@obrasnorte.example,600 000 001\n"  # se une
    "Luis,Gil,Reformas Peñalara,Encargado,luis@penalara.example,\n"  # nuevo, empresa nueva
    "Rosa,Vega,Reformas Peñalara,,rosa@penalara.example,\n"  # nueva, misma empresa
    "Teo,Luna,,,teo@x.example,\n"  # nuevo, sin empresa
).encode()


@pytest.fixture
def importada(gerente, nuevo_tercero, nuevo_contacto):
    norte = nuevo_tercero("Obras del Norte SL", nombre_comercial="Obras del Norte")
    ana = nuevo_contacto("Ana Ruiz", email="ana@obrasnorte.example")  # sin empresa ni cargo
    resumen = importar.importar_contactos(CSV, FICHERO, gerente)
    return resumen.importacion, norte, ana


def _motivos(importacion):
    return {s.elemento.texto: s.motivo for s in importaciones.estado(importacion)}


def test_registro_de_la_importacion(importada, gerente):
    importacion, norte, ana = importada
    assert (importacion.tipo, importacion.fichero, importacion.creado_por) == (
        "contactos", FICHERO, gerente)  # fmt: skip
    assert importacion.resumen == ("3 nuevos, 1 unido a los que ya había, 0 omitidos y 1 "
                                   "empresa nueva")  # fmt: skip
    elementos = [(e.accion, e.texto) for e in importacion.elementos.all()]
    assert elementos == [("creado", "Reformas Peñalara"), ("creado", "Luis Gil"),
                         ("creado", "Rosa Vega"), ("creado", "Teo Luna"),
                         ("unido", "Ana Ruiz")]  # fmt: skip
    assert importacion.elementos.get(accion="unido").antes == {
        "cargo": "", "email": "ana@obrasnorte.example", "telefono": "", "movil": "",
        "notas": "", "tercero_id": None}  # fmt: skip
    assert all(m == "" for m in _motivos(importacion).values())


def test_deshacer_todo_lo_intacto(importada, gerente):
    importacion, norte, ana = importada
    resultado = importaciones.deshacer(importacion, gerente)
    assert (resultado.borrados, resultado.revertidos, resultado.quedan) == (4, 1, 0)
    assert resultado.texto() == "4 borrados y 1 devuelto a como estaba"
    assert list(Contacto.objects.values_list("nombre", flat=True)) == ["Ana Ruiz"]
    assert not Tercero.objects.filter(razon_social="Reformas Peñalara").exists()
    ana.refresh_from_db()
    assert (ana.tercero, ana.cargo, ana.movil) == (None, "", "")
    assert ana.history.first().history_change_reason == "Deshecha la importación de contactos.csv"
    borrado = Contacto.history.filter(nombre="Teo Luna").first()
    assert (borrado.history_type, borrado.history_user) == ("-", gerente)
    importacion.refresh_from_db()
    assert importacion.deshecha_por == gerente and not importaciones.se_puede_deshacer(importacion)
    with pytest.raises(ValidationError, match="ya no se puede deshacer"):
        importaciones.deshacer(importacion, gerente)


def test_lo_tocado_despues_se_queda(importada, gerente, nuevo_contacto, monkeypatch):
    importacion, norte, ana = importada
    # Luis se ha corregido a mano: se queda, y con él su empresa
    luis = Contacto.objects.get(nombre="Luis Gil")
    luis.cargo = "Jefe de obra"
    servicios.guardar_contacto(luis, gerente)
    # Ana se ha vuelto a cambiar después de unirla: no se revierte
    ana.refresh_from_db()
    ana.telefono = "910 000 000"
    servicios.guardar_contacto(ana, gerente)
    # Teo lo usa un documento
    monkeypatch.setattr(Contacto, "tiene_documentos", lambda c: c.nombre == "Teo Luna")
    motivos = _motivos(importacion)
    assert motivos == {
        "Reformas Peñalara": "tiene contactos que no son de esta importación",
        "Luis Gil": "se ha cambiado después de importar",
        "Rosa Vega": "",
        "Teo Luna": "lo usa un documento",
        "Ana Ruiz": "se ha cambiado después de importar",
    }
    resultado = importaciones.deshacer(importacion, gerente)
    assert (resultado.borrados, resultado.revertidos, resultado.quedan) == (1, 0, 4)
    assert sorted(Contacto.objects.values_list("nombre", flat=True)) == [
        "Ana Ruiz", "Luis Gil", "Teo Luna"]  # fmt: skip
    assert Tercero.objects.filter(razon_social="Reformas Peñalara").exists()
    ana.refresh_from_db()
    assert ana.movil == "600 000 001"  # lo que puso la importación sigue


def test_empresa_creada_con_un_contacto_dado_de_alta_a_mano(importada, gerente, nuevo_contacto):
    importacion, _, _ = importada
    penalara = Tercero.objects.get(razon_social="Reformas Peñalara")
    nuevo_contacto("Pepe Mora", tercero=penalara)
    assert _motivos(importacion)["Reformas Peñalara"] == (
        "tiene contactos que no son de esta importación"
    )
    importaciones.deshacer(importacion, gerente)
    assert sorted(penalara.contactos.values_list("nombre", flat=True)) == ["Pepe Mora"]


def test_pasados_siete_dias_no_se_deshace(importada, gerente):
    importacion, _, _ = importada
    Importacion.objects.filter(pk=importacion.pk).update(
        creado_en=importacion.creado_en - timedelta(days=importaciones.DIAS_PARA_DESHACER, hours=1)
    )
    importacion.refresh_from_db()
    assert not importaciones.se_puede_deshacer(importacion)
    with pytest.raises(ValidationError):
        importaciones.deshacer(importacion, gerente)


# ── Por pantalla ───────────────────────────────────────────────────────────────


def test_historial_y_deshacer_por_pantalla(importada, cliente_con_rol):
    importacion, _, _ = importada
    cliente = cliente_con_rol("Administración")
    html = cliente.get("/terceros/contactos/importaciones/").content.decode()
    assert FICHERO in html and "se puede deshacer" in html
    url = f"/terceros/contactos/importaciones/{importacion.pk}/"
    html = cliente.get(url).content.decode()
    assert "Se borran 4" in html and "Vuelven a como estaban 1" in html
    assert 'name="confirmo"' in html and "Deshacer la importación" in html
    # Sin confirmar no hace nada
    respuesta = cliente.post(url, {}, follow=True)
    assert "Marca la casilla" in respuesta.content.decode()
    assert Contacto.objects.count() == 4
    respuesta = cliente.post(url, {"confirmo": "1"}, follow=True)
    html = respuesta.content.decode()
    assert "Importación deshecha: 4 borrados y 1 devuelto a como estaba." in html
    assert "Deshecha el" in html and 'name="confirmo"' not in html
    assert Contacto.objects.count() == 1


def test_cada_uno_ve_sus_importaciones(importada, cliente_con_rol, client, usuario_con_rol):
    importacion, _, _ = importada
    url = f"/terceros/contactos/importaciones/{importacion.pk}/"
    # Oficina técnica importa contactos, pero no ve ni deshace las de otros
    client.force_login(usuario_con_rol("Oficina técnica"))
    assert client.get(url).status_code == 404
    assert FICHERO not in client.get("/terceros/contactos/importaciones/").content.decode()
    assert client.post(url, {"confirmo": "1"}).status_code == 404
    # Encargado no entra
    client.force_login(usuario_con_rol("Encargado"))
    assert client.get("/terceros/contactos/importaciones/").status_code == 403


def test_al_importar_lleva_a_la_importacion(empresa, cliente_con_rol, settings, tmp_path):
    from django.core.files.uploadedfile import SimpleUploadedFile

    settings.MEDIA_ROOT = tmp_path
    cliente = cliente_con_rol("Oficina técnica")
    url = "/terceros/contactos/importar/"
    cliente.post(url, {"fichero": SimpleUploadedFile(FICHERO, CSV)})
    respuesta = cliente.post(url, {"desde": "contactos", "filas": "{}", "confirmar": ""},
                             follow=True)  # fmt: skip
    html = respuesta.content.decode()
    assert respuesta.redirect_chain[-1][0].startswith("/terceros/contactos/importaciones/")
    assert "puedes deshacer la importación durante 7 días" in html
    assert "Deshacer la importación" in html  # la suya, sí
