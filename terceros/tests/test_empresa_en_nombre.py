"""Empresa dentro del nombre del contacto, cargos, variantes y dominios genéricos, con un CSV
inventado que reproduce lo que pasa en una agenda real."""

import pytest

from importadores import contactos_csv
from terceros import dominios, importar
from terceros.models import Contacto, Tercero

pytestmark = pytest.mark.django_db

FICHERO = "agenda.csv"
CSV = (
    "First Name,Middle Name,Last Name,Organization Name,E-mail 1 - Value\n"
    "David,,López,,\n"  # 2: nombre de pila que se repite: no es empresa
    "David,,Sanz,,\n"  # 3
    "Jordi,,Puig Obrasur,,\n"  # 4: empresa repetida, al final
    "OBRASUR,,Marta Gil,,\n"  # 5: al principio y en mayúsculas
    "Raúl,,Obrasur montador,,\n"  # 6: con el cargo pegado
    "Miguel Ángel,,Ortega,,\n"  # 7: nombre compuesto repetido
    "Miguel Ángel,,Ruiz Ferralla Arcos,,\n"  # 8: una variante…
    "Ferrallas Arcos,,Jefe de obra Toni,,\n"  # 9: …y otra, con cargo de varias palabras
    "Laura,,Prieto,Laura Prieto,\n"  # 10: la organización es su propio nombre
    "Pepe,,Albor Levante,,\n"  # 11: contenida en una que ya existe, con lugar de más
    "ALBOR,,Sonia,,\n"  # 12
    "Albor,encargado,Íñigo,,\n"  # 13: cargo en el segundo nombre
    "José Antonio,,Mora,,\n"  # 14
    "José Antonio,,Pérez,,\n"  # 15
    "Eva,,Mora,,eva@correo-libre.example\n"  # 16: dominio genérico
    "Luis,,Gil,Montajes Albor S.L.,\n"  # 17: organización con forma jurídica
    "Hormigones,,,,\n"  # 18: una palabra que sale una sola vez
    "Obrasur,,,,\n"  # 19: solo la empresa: el contacto no se queda sin nombre
).encode()


@pytest.fixture
def terceros_existentes(nuevo_tercero):
    albor = nuevo_tercero("Montajes Albor SL")
    libre = nuevo_tercero("Proveedor con correo genérico SL", email="info@correo-libre.example")
    nuevo_tercero("Jordi Puig", nif="")  # un autónomo: se llama como una persona
    return albor, libre


@pytest.fixture
def correo_libre_generico(monkeypatch):
    monkeypatch.setattr(dominios, "HUELLAS",
                        dominios.HUELLAS | {dominios.huella("correo-libre.example")})  # fmt: skip


def _filas(vista):
    return {f.indice + 2: f for f in vista.filas}


def _vista(actor, **opciones):
    return importar.preparar_contactos(CSV, FICHERO, actor, **opciones)


# ── Piezas sueltas ─────────────────────────────────────────────────────────────


def test_dominios_genericos(correo_libre_generico):
    assert len(dominios.HUELLAS) > 20  # la lista de serie
    assert dominios.es_generico("correo-libre.example")
    assert dominios.es_generico("CORREO-LIBRE.EXAMPLE")
    assert dominios.es_generico("buzon.correo-libre.example")  # subdominio
    assert not dominios.es_generico("obrasnorte.example")


def test_nombres_apellidos_y_cargos():
    assert contactos_csv.solo_nombres(("miguel", "angel"))
    assert contactos_csv.solo_nombres(("jose", "antonio", "garcia"))
    assert contactos_csv.solo_nombres(("jordi", "puig")) and contactos_csv.solo_nombres(("marc",))
    assert not contactos_csv.solo_nombres(("obrasur",))
    assert contactos_csv.quitar_cargos("Obrasur montador Raúl") == ("Obrasur Raúl", "Montador")
    assert contactos_csv.quitar_cargos("Toni jefe de obra") == ("Toni", "Jefe de obra")
    assert contactos_csv.quitar_cargos("Encargado") == ("Encargado", "")  # nunca sin nombre
    assert contactos_csv.es_la_persona("Laura Prieto", "Laura Prieto")
    assert contactos_csv.es_la_persona("Prieto", "Laura Prieto Mora")
    assert not contactos_csv.es_la_persona("Obrasur", "Laura Prieto")


def test_variantes():
    pesos = {("ferralla", "arcos"): 1, ("ferrallas", "arcos"): 1, ("obrasur",): 3,
             ("obra", "sur"): 1, ("albor",): 2, ("albor", "levante"): 1,
             ("obras", "levante"): 2, ("obras", "norte"): 2, ("obras",): 4}  # fmt: skip
    grupo = contactos_csv.unir_variantes(pesos)
    assert grupo[("ferralla", "arcos")] == grupo[("ferrallas", "arcos")]  # parecidas
    assert grupo[("obrasur",)] == grupo[("obra", "sur")]  # sin espacios, iguales
    assert grupo[("albor",)] == grupo[("albor", "levante")]  # contenida, con lugar de más
    # Una palabra genérica no junta empresas distintas
    assert grupo[("obras", "levante")] != grupo[("obras", "norte")]


def test_deteccion_en_todo_el_fichero():
    nombres = ["David López", "David Sanz", "Ana Ruiz Tecnisol", "TECNISOL Pau Vidal",
               "Tecnisol"]  # fmt: skip
    detectadas, textos = contactos_csv.detectar_empresas([(n, "") for n in nombres])
    resumen = [(d.nombre, textos.get(d.clave, "")) for d in detectadas]
    assert resumen == [("David López", ""), ("David Sanz", ""), ("Ana Ruiz", "Tecnisol"),
                       ("Pau Vidal", "Tecnisol"), ("Tecnisol", "Tecnisol")]  # fmt: skip


# ── Vista previa con el CSV ────────────────────────────────────────────────────


def test_nombres_y_apellidos_repetidos_nunca_son_empresa(terceros_existentes, gerente,
                                                         correo_libre_generico):  # fmt: skip
    filas = _filas(_vista(gerente))
    for n, nombre in [(2, "David López"), (3, "David Sanz"), (7, "Miguel Ángel Ortega"),
                      (14, "José Antonio Mora"), (15, "José Antonio Pérez")]:  # fmt: skip
        assert (filas[n].datos["nombre"], filas[n].datos["empresa"], filas[n].empresa) == (
            nombre,
            "",
            "ninguna",
        ), n


def test_empresa_al_principio_al_final_en_mayusculas_y_con_cargo(terceros_existentes, gerente,
                                                                correo_libre_generico):  # fmt: skip
    filas = _filas(_vista(gerente))
    for n, nombre, quitado in [(4, "Jordi Puig", "Obrasur"), (5, "Marta Gil", "OBRASUR"),
                               (6, "Raúl", "Obrasur")]:  # fmt: skip
        d = filas[n].datos
        assert (d["nombre"], d["quitado"], d["empresa"], filas[n].empresa) == (
            nombre,
            quitado,
            "Obrasur",
            "nueva",
        ), n
    assert (filas[6].datos["cargo"], filas[6].datos["cargo_sacado"]) == ("Montador", "Montador")
    # El autónomo «Jordi Puig» se llama como una persona: no se busca en los nombres
    assert filas[4].tercero is None


def test_variantes_unidas_y_cargos_de_varias_palabras(terceros_existentes, gerente,
                                                     correo_libre_generico):  # fmt: skip
    albor, _ = terceros_existentes
    filas = _filas(_vista(gerente))
    assert (filas[8].datos["nombre"], filas[8].datos["empresa"]) == (
        "Miguel Ángel Ruiz",
        "Ferrallas Arcos",
    )
    assert (filas[9].datos["nombre"], filas[9].datos["cargo"]) == ("Toni", "Jefe de obra")
    assert filas[9].datos["empresa"] == "Ferrallas Arcos"
    # Contenidas en la que ya existe, con palabras de lugar o cargo sobrantes
    for n, nombre in [(11, "Pepe"), (12, "Sonia"), (13, "Íñigo"), (17, "Luis Gil")]:
        assert (filas[n].datos["nombre"], filas[n].tercero) == (nombre, albor), n
    assert filas[13].datos["cargo"] == "Encargado"


def test_organizacion_que_es_la_persona_y_casos_limite(terceros_existentes, gerente,
                                                      correo_libre_generico):  # fmt: skip
    filas = _filas(_vista(gerente))
    assert (filas[10].datos["empresa"], filas[10].empresa) == ("", "ninguna")
    assert filas[10].datos["organizacion_descartada"] == "Laura Prieto"
    assert filas[16].empresa == "ninguna"  # correo genérico
    assert (filas[18].datos["nombre"], filas[18].datos["empresa"]) == ("Hormigones", "")
    # Solo la empresa: se propone, pero el contacto conserva su nombre
    assert (filas[19].datos["nombre"], filas[19].datos["quitado"], filas[19].datos["empresa"]) == (
        "Obrasur",
        "",
        "Obrasur",
    )
    assert all(f.datos["nombre"] for f in filas.values())


def test_resumen_de_empresas_detectadas_con_variantes(terceros_existentes, gerente,
                                                      correo_libre_generico):  # fmt: skip
    albor, _ = terceros_existentes
    vista = _vista(gerente)
    resumen = [(g["texto"], g["contactos"], g["variantes"], g["propuesta"])
               for g in vista.empresas_detectadas]  # fmt: skip
    assert resumen == [
        ("Montajes Albor SL", 4, ["Albor", "Albor Levante", "Montajes Albor SL"], f"t{albor.pk}"),
        ("Obrasur", 4, ["Obrasur"], "nueva"),
        ("Ferrallas Arcos", 2, ["Ferralla Arcos", "Ferrallas Arcos"], "nueva"),
    ]


def test_deshacer_la_union_de_variantes(terceros_existentes, gerente, correo_libre_generico):
    vista = _vista(gerente, separar=["ferrallas arcos"])
    filas = _filas(vista)
    assert filas[8].datos["empresa"] == "Ferralla Arcos"
    assert filas[9].datos["empresa"] == "Ferrallas Arcos"
    textos = [g["texto"] for g in vista.empresas_detectadas]
    assert "Ferralla Arcos" in textos and "Ferrallas Arcos" in textos
    assert vista.separados == frozenset({"ferrallas arcos"})


def test_elegir_para_todos_los_contactos_de_una_empresa(terceros_existentes, gerente,
                                                        correo_libre_generico):  # fmt: skip
    albor, _ = terceros_existentes
    ajustes = {2: {"empresa": "ninguna"}}  # la fila de Jordi dice «sin empresa»…
    filas = _filas(_vista(gerente, ajustes=ajustes, grupos={"obrasur": f"t{albor.pk}"}))
    assert filas[4].tercero == albor and filas[5].tercero == albor  # …pero manda el grupo
    filas = _filas(_vista(gerente, ajustes=ajustes, grupos={"obrasur": ""}))
    assert filas[4].empresa == "ninguna" and filas[5].empresa == "nueva"


def test_nombre_corregido_a_mano(terceros_existentes, gerente, correo_libre_generico):
    ajustes = {
        2: {"nombre": "Jordi Puig Obrasur", "nombre_propuesto": "Jordi Puig"},  # cambiado
        3: {"nombre": "Marta Gil", "nombre_propuesto": "Marta Gil"},  # igual: no cuenta
    }
    filas = _filas(_vista(gerente, ajustes=ajustes))
    assert filas[4].datos["nombre"] == "Jordi Puig Obrasur"
    assert filas[5].datos["nombre"] == "Marta Gil"


def test_importar_con_empresas_detectadas(terceros_existentes, gerente, correo_libre_generico):
    albor, _ = terceros_existentes
    resumen = importar.importar_contactos(
        CSV, FICHERO, gerente, nombres_grupo={"obrasur": "Obrasur Construcciones SL"}
    )
    assert (resumen.creados, resumen.empresas) == (18, 2)
    obrasur = Tercero.objects.get(razon_social="Obrasur Construcciones SL")
    assert sorted(obrasur.contactos.values_list("nombre", flat=True)) == [
        "Jordi Puig",
        "Marta Gil",
        "Obrasur",
        "Raúl",
    ]
    assert Contacto.objects.get(nombre="Raúl").cargo == "Montador"
    assert Tercero.objects.get(razon_social="Ferrallas Arcos").contactos.count() == 2
    assert sorted(albor.contactos.values_list("nombre", flat=True)) == [
        "Luis Gil",
        "Pepe",
        "Sonia",
        "Íñigo",
    ]
    assert Contacto.objects.get(nombre="Laura Prieto").tercero is None


def test_pantalla_con_empresas_detectadas(terceros_existentes, cliente_con_rol, settings,
                                          tmp_path, correo_libre_generico):  # fmt: skip
    from django.core.files.uploadedfile import SimpleUploadedFile

    settings.MEDIA_ROOT = tmp_path
    cliente = cliente_con_rol("Administración")
    subida = {"fichero": SimpleUploadedFile(FICHERO, CSV)}
    html = cliente.post("/terceros/contactos/importar/", subida).content.decode()
    assert "Empresas detectadas" in html and 'name="grupo:obrasur"' in html
    assert 'name="separar:ferrallas arcos"' in html and "Ferralla Arcos · Ferrallas Arcos" in html
    assert 'name="nombre_grupo:obrasur" value="Obrasur"' in html
    assert "Quitado del nombre: «OBRASUR»" in html
    assert "Cargo sacado del nombre: «Montador»" in html
    assert "La organización «Laura Prieto» es su propio nombre" in html
    # Separar las variantes y volver a la vista previa: siguen separadas y se puede deshacer
    datos = {"num_filas": "18", "separar:ferrallas arcos": "on", "recalcular": ""}
    html = cliente.post("/terceros/contactos/importar/", datos).content.decode()
    assert "Variantes separadas" in html and 'name="separar:ferrallas arcos"' in html
