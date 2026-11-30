"""Importar contactos de un CSV inventado."""

import pytest
from django.core.exceptions import ValidationError

from core import servicios as servicios_core
from core.models import Rol
from terceros import importar
from terceros.models import Contacto, Tercero

pytestmark = pytest.mark.django_db

FICHERO = "contactos.csv"
CSV = (
    "Nombre,Apellidos,Empresa,Cargo,Email,Teléfono,Móvil,Notas\n"
    "Ana,Ruiz,obras del norte,Jefa de obra,ana@obrasnorte.example,,600 000 001,Nueva nota\n"  # 2
    "Luis,Gil,Reformas Peñalara,Encargado,luis@penalara.example,,,\n"  # 3: empresa nueva
    "Eva,Sanz,,,eva@obrasnorte.example,,,\n"  # 4: empresa por el dominio del correo
    "Pablo,Martín,,,,+34 600 00 00 09,,\n"  # 5: mismo teléfono que uno que ya hay
    "Luis,Gil,Reformas Peñalara,,luis@penalara.example,,,\n"  # 6: repetido en el fichero
    ",,Sin nombre SL,,anon@x.example,,,\n"  # 7: sin nombre
    "Rosa,Vega,Reformas peñalara,,rosa@penalara.example,,,sin notas\n"  # 8
    "Teo,Luna,,,no-es-un-correo,,,\n"  # 9: email no válido
).encode()


@pytest.fixture
def existentes(nuevo_tercero, nuevo_contacto):
    norte = nuevo_tercero("Obras del Norte SL", nombre_comercial="Obras del Norte",
                          email="info@obrasnorte.example")  # fmt: skip
    ana = nuevo_contacto("Ana Ruiz", tercero=norte, email="ANA@obrasnorte.example", cargo="")
    pablo = nuevo_contacto("Pablo Martín", telefono="600000009")
    return norte, ana, pablo


def _vista(actor, **opciones):
    return importar.preparar_contactos(CSV, FICHERO, actor, **opciones)


def test_vista_previa_propone_empresa_y_detecta_duplicados(existentes, gerente):
    norte, ana, pablo = existentes
    vista = _vista(gerente)
    filas = {f.indice + 2: f for f in vista.filas}
    assert (filas[2].accion, filas[2].duplicado, filas[2].motivo) == ("unir", ana, "mismo email")
    assert filas[2].tercero == norte  # por el nombre comercial, sin mayúsculas
    assert (filas[3].accion, filas[3].empresa) == ("crear", "n:reformas penalara")
    assert filas[4].tercero == norte  # por el dominio del correo
    assert (filas[5].accion, filas[5].duplicado, filas[5].motivo) == (
        "unir",
        pablo,
        "mismo teléfono",
    )
    assert (filas[6].accion, filas[6].motivo) == ("omitir", "repetido en la fila 3")
    assert (filas[7].accion, filas[7].motivo) == ("omitir", "sin nombre")
    assert filas[8].empresa == "n:reformas penalara"
    assert filas[9].datos["email"] == "" and "email no válido" in filas[9].avisos[0]
    # Las dos «Reformas Peñalara» son una sola empresa nueva
    assert vista.empresas_nuevas == ["Reformas Peñalara"]
    assert vista.recuento == {"crear": 4, "unir": 2, "omitir": 2, "empresas": 1}
    assert vista.texto_recuento() == ("4 contactos nuevos, 2 unidos a los que ya había, "
                                      "2 omitidos y 1 empresa nueva")  # fmt: skip
    assert not Contacto.objects.filter(nombre="Luis Gil").exists()  # no guarda nada


def test_importar_con_elecciones_por_fila(existentes, gerente):
    norte, ana, pablo = existentes
    ajustes = {3: {"accion": "omitir"}, 7: {"empresa": "ninguna"}}  # Pablo, y Teo sin empresa
    resumen = importar.importar_contactos(CSV, FICHERO, gerente, ajustes=ajustes,
                                          papel_nuevas="subcontrata")  # fmt: skip
    assert (resumen.creados, resumen.unidos, resumen.omitidos, resumen.empresas) == (4, 1, 3, 1)
    # Unir rellena lo que faltaba sin pisar lo que había
    ana.refresh_from_db()
    assert (ana.email, ana.cargo, ana.movil, ana.notas) == (
        "ANA@obrasnorte.example",
        "Jefa de obra",
        "600 000 001",
        "Nueva nota",
    )
    pablo.refresh_from_db()
    assert pablo.nombre == "Pablo Martín" and pablo.tercero is None
    penalara = Tercero.objects.get(razon_social="Reformas Peñalara")
    assert penalara.es_subcontrata and penalara.codigo_subcontrata == "S001"
    assert sorted(penalara.contactos.values_list("nombre", flat=True)) == ["Luis Gil", "Rosa Vega"]
    assert Contacto.objects.get(nombre="Eva Sanz").tercero == norte
    assert Contacto.objects.get(nombre="Teo Luna").email == ""
    luis = Contacto.objects.get(nombre="Luis Gil")
    assert luis.history.first().history_change_reason == "Importado de contactos.csv"


def test_mapeo_cambiado_por_el_usuario(existentes, gerente):
    # La columna de notas pasa a ser el cargo y la de cargo no se usa
    mapeo = importar.contactos_csv.proponer_mapeo(
        importar.contactos_csv.leer_csv(CSV).cabeceras
    ) | {"cargo": [7], "notas": []}
    vista = _vista(gerente, mapeo=mapeo)
    assert vista.filas[0].datos["cargo"] == "Nueva nota"
    assert vista.filas[0].datos["notas"] == ""


def test_quien_solo_crea_contactos_da_de_alta_empresas_como_clientes(existentes, gerente,
                                                                    django_user_model):  # fmt: skip
    permisos = {"terceros": {"ver": True, "crear": True}}  # como Oficina técnica
    rol = servicios_core.guardar_rol(Rol(nombre="Solo contactos"), permisos, None, gerente)
    usuario = django_user_model.objects.create_user("solo_contactos", password="x")
    usuario.groups.add(rol.grupo)
    vista = _vista(usuario, papel_nuevas="subcontrata")
    assert vista.puede_crear_empresas and vista.papel_nuevas == "cliente"
    importar.importar_contactos(CSV, FICHERO, usuario, papel_nuevas="subcontrata")
    penalara = Tercero.objects.get(razon_social="Reformas Peñalara")
    assert (penalara.es_cliente, penalara.es_subcontrata) == (True, False)


def test_sin_permiso_para_crear_contactos(existentes, usuario_con_rol):
    with pytest.raises(ValidationError, match="permiso"):
        importar.importar_contactos(CSV, FICHERO, usuario_con_rol("Encargado"))


def test_fichero_sin_contactos(gerente):
    vista = importar.preparar_contactos(b"Nombre\n", FICHERO, gerente)
    assert not vista.se_puede_importar and vista.errores
