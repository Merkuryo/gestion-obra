import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.models import PermisoRol, Rol
from terceros.models import Contacto, Tercero

pytestmark = pytest.mark.django_db


# ── Permisos ───────────────────────────────────────────────────────────────────


def test_permisos_de_las_plantillas_de_rol():
    permisos = {
        p.rol.nombre: (p.ver, p.crear, p.editar, p.ambito)
        for p in PermisoRol.objects.filter(parte="terceros", rol__es_plantilla=True)
    }
    assert permisos == {
        "Gerencia": (True, True, True, "todas"),
        "Administración": (True, True, True, "todas"),
        "Oficina técnica": (True, True, False, "todas"),
        "Jefe de obra": (True, False, False, "asignadas"),
    }
    assert Rol.objects.filter(nombre="Encargado").exists()  # sin permisos en terceros


@pytest.mark.parametrize("rol, lista, alta_tercero, alta_contacto", [
    ("Gerencia", 200, 200, 200),
    ("Administración", 200, 200, 200),
    ("Oficina técnica", 200, 200, 200),  # clientes potenciales
    ("Jefe de obra", 200, 403, 403),  # solo ve los de sus obras
    ("Encargado", 403, 403, 403),
])  # fmt: skip
def test_quien_ve_y_quien_crea(empresa, cliente_con_rol, rol, lista, alta_tercero, alta_contacto):
    cliente = cliente_con_rol(rol)
    assert cliente.get("/terceros/").status_code == lista
    assert cliente.get("/terceros/contactos/").status_code == lista
    assert cliente.get("/terceros/nuevo/").status_code == alta_tercero
    assert cliente.get("/terceros/contactos/nuevo/").status_code == alta_contacto
    assert cliente.get("/terceros/contactos/importar/").status_code == alta_contacto


def test_lanzador(empresa, cliente_con_rol):
    assert 'href="/terceros/"' in cliente_con_rol("Oficina técnica").get("/").content.decode()


def test_oficina_tecnica_clientes_potenciales_y_contactos(
    empresa, cliente_con_rol, nuevo_tercero, nuevo_contacto
):
    tercero = nuevo_tercero("Subcontrata SL", es_cliente=False, es_subcontrata=True)
    ana = nuevo_contacto(tercero=tercero)
    cliente = cliente_con_rol("Oficina técnica")
    # Una subcontrata: solo lectura
    html = cliente.get(f"/terceros/{tercero.pk}/").content.decode()
    assert "Solo lectura" in html and "Archivar" not in html and "Nuevo contacto" in html
    datos = {"razon_social": "Cambiado", "es_cliente": "on"}
    assert cliente.post(f"/terceros/{tercero.pk}/", datos).status_code == 403
    assert cliente.post(f"/terceros/{tercero.pk}/archivar/").status_code == 403

    # Clientes potenciales: alta y corrección, con el papel fijo en cliente
    html = cliente.get("/terceros/").content.decode()
    assert "Nuevo cliente potencial" in html
    html = cliente.get("/terceros/nuevo/").content.decode()
    assert "Puedes dar de alta y corregir clientes potenciales" in html
    datos = {"razon_social": "Cliente Nuevo SL", "es_subcontrata": "on", "poblacion": "Toledo"}
    respuesta = cliente.post("/terceros/nuevo/", datos)
    nuevo = Tercero.objects.get(razon_social="Cliente Nuevo SL")
    assert respuesta.status_code == 302
    assert (nuevo.es_cliente, nuevo.es_subcontrata, nuevo.codigo_subcontrata) == (True, False, "")
    datos = {"razon_social": "Cliente Nuevo SA", "poblacion": "Toledo"}
    assert cliente.post(f"/terceros/{nuevo.pk}/", datos).status_code == 302
    nuevo.refresh_from_db()
    assert nuevo.razon_social == "Cliente Nuevo SA"
    html = cliente.get(f"/terceros/{nuevo.pk}/").content.decode()
    assert "Solo lectura" not in html and "Archivar" not in html
    datos = {"nombre": "Ana Ruiz", "tercero": tercero.pk, "cargo": "Jefa de obra"}
    respuesta = cliente.post(f"/terceros/contactos/{ana.pk}/", datos)
    assert respuesta.status_code == 302
    assert Contacto.objects.get(pk=ana.pk).cargo == "Jefa de obra"
    assert cliente.post(f"/terceros/contactos/{ana.pk}/archivar/").status_code == 403


# ── Terceros ───────────────────────────────────────────────────────────────────


def test_lista_por_papel_y_busqueda_sin_tildes(empresa, cliente_con_rol, nuevo_tercero,
                                              nuevo_contacto):  # fmt: skip
    norte = nuevo_tercero("Construcciones Peñalara SL", poblacion="Ávila", telefono="910 000 000")
    nuevo_contacto("José Gómez", tercero=norte)
    nuevo_tercero("Instalaciones Sur SL", es_cliente=False, es_subcontrata=True)
    nuevo_tercero("Almacén Central SL", es_cliente=False, es_proveedor=True)
    cliente = cliente_con_rol("Administración")
    html = cliente.get("/terceros/").content.decode()
    assert all(n in html for n in ("Peñalara", "Instalaciones Sur", "Almacén Central"))
    html = cliente.get("/terceros/?papel=subcontratas").content.decode()
    assert "Instalaciones Sur" in html and "Peñalara" not in html and "Subcontrata S001" in html
    html = cliente.get("/terceros/?papel=clientes").content.decode()
    assert "Cliente potencial" in html and "Almacén" not in html
    assert 'href="tel:910000000"' in html
    for q in ("penalara", "avila", "gomez"):
        html = cliente.get(f"/terceros/?q={q}").content.decode()
        assert "Peñalara" in html and "Instalaciones" not in html, q


def test_alta_de_tercero_con_nif_validado_y_duplicado(empresa, cliente_con_rol, nuevo_tercero):
    existente = nuevo_tercero("Obras del Norte SL", nif="B11111119")
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get("/terceros/nuevo/?papel=subcontrata").content.decode()
    assert 'name="es_subcontrata" checked' in html or 'es_subcontrata" checked' in html
    datos = {"razon_social": "Nuevo SL", "nif": "B11111118", "es_cliente": "on"}
    assert "NIF/CIF no válido" in cliente.post("/terceros/nuevo/", datos).content.decode()
    datos["nif"] = "b-11111119"
    html = cliente.post("/terceros/nuevo/", datos).content.decode()
    assert f"Ya está dado de alta: {existente}" in html
    datos = {"razon_social": "Nuevo SL", "nif": "A22222228"}
    assert "al menos un papel" in cliente.post("/terceros/nuevo/", datos).content.decode()
    datos |= {"es_subcontrata": "on", "es_proveedor": "on"}
    respuesta = cliente.post("/terceros/nuevo/", datos)
    nuevo = Tercero.objects.get(razon_social="Nuevo SL")
    assert respuesta.status_code == 302 and respuesta.url == f"/terceros/{nuevo.pk}/"
    html = cliente.get(respuesta.url).content.decode()
    assert "Subcontrata S001" in html and "Proveedor PV001" in html and "Historial" in html


def test_archivar_recuperar_y_eliminar(empresa, cliente_con_rol, nuevo_tercero, nuevo_contacto):
    con_contacto = nuevo_tercero("Con contacto SL")
    nuevo_contacto(tercero=con_contacto)
    sin_nada = nuevo_tercero("Sin nada SL")
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get(f"/terceros/{con_contacto.pk}/").content.decode()
    assert "Archivar" in html and "Eliminar" not in html
    assert "Eliminar" in cliente.get(f"/terceros/{sin_nada.pk}/").content.decode()

    cliente.post(f"/terceros/{con_contacto.pk}/archivar/")
    fila = f'href="/terceros/{con_contacto.pk}/"'
    assert fila not in cliente.get("/terceros/").content.decode()
    assert fila in cliente.get("/terceros/?archivados=1").content.decode()
    cliente.post(f"/terceros/{con_contacto.pk}/archivar/")  # recuperar
    assert Tercero.objects.get(pk=con_contacto.pk).activo
    respuesta = cliente.post(f"/terceros/{con_contacto.pk}/eliminar/", follow=True)
    assert "archívalo" in respuesta.content.decode()
    cliente.post(f"/terceros/{sin_nada.pk}/eliminar/")
    assert not Tercero.objects.filter(pk=sin_nada.pk).exists()


# ── Contactos ──────────────────────────────────────────────────────────────────


def test_ficha_de_contacto_con_llamar_escribir_y_empresas(empresa, cliente_con_rol, nuevo_tercero,
                                                          nuevo_contacto, gerente):  # fmt: skip
    from terceros import servicios

    norte = nuevo_tercero("Obras del Norte SL")
    ana = nuevo_contacto(tercero=norte, movil="600 000 001", email="ana@ejemplo.example")
    ana.tercero = nuevo_tercero("Obras del Sur SL")
    servicios.guardar_contacto(ana, gerente)
    html = cliente_con_rol("Oficina técnica").get(f"/terceros/contactos/{ana.pk}/").content.decode()
    assert 'href="tel:600000001"' in html and 'href="mailto:ana@ejemplo.example"' in html
    assert "Empresas en las que ha estado" in html and "Obras del Norte SL" in html
    assert "(actual)" in html and 'list="cargos-sugeridos"' in html


def test_alta_de_contacto_desde_su_tercero(empresa, cliente_con_rol, nuevo_tercero):
    norte = nuevo_tercero()
    cliente = cliente_con_rol("Oficina técnica")
    html = cliente.get(f"/terceros/contactos/nuevo/?tercero={norte.pk}").content.decode()
    assert f'<option value="{norte.pk}" selected>' in html
    respuesta = cliente.post("/terceros/contactos/nuevo/",
                             {"nombre": "Luis Gil", "tercero": norte.pk, "cargo": "Encargado",
                              "telefono": "910 000 002"})  # fmt: skip
    luis = Contacto.objects.get(nombre="Luis Gil")
    assert respuesta.status_code == 302 and luis.tercero == norte and luis.creado_por is not None
    assert "Luis Gil" in cliente.get(f"/terceros/{norte.pk}/").content.decode()


def test_lista_de_contactos_con_filtros(empresa, cliente_con_rol, nuevo_tercero, nuevo_contacto):
    norte = nuevo_tercero("Obras del Norte SL")
    nuevo_contacto("Ana Ruiz", tercero=norte, cargo="Jefa de obra", email="ana@x.example")
    nuevo_contacto("Luis Gil", tercero=norte, cargo="Técnico de estudios")
    nuevo_contacto("Eva Sanz", cargo="Gerencia")
    cliente = cliente_con_rol("Administración")
    html = cliente.get("/terceros/contactos/").content.decode()
    assert all(n in html for n in ("Ana Ruiz", "Luis Gil", "Eva Sanz", "Sin empresa"))
    assert 'href="mailto:ana@x.example"' in html

    def nombres(consulta):
        html = cliente.get(f"/terceros/contactos/?{consulta}").content.decode()
        return [n for n in ("Ana Ruiz", "Luis Gil", "Eva Sanz") if n in html]

    assert nombres(f"tercero={norte.pk}") == ["Ana Ruiz", "Luis Gil"]
    assert nombres("tercero=sin") == ["Eva Sanz"]
    assert nombres("cargo=tecnico") == ["Luis Gil"]
    assert nombres("q=norte ruiz") == ["Ana Ruiz"]


# ── Importar contactos ─────────────────────────────────────────────────────────

CSV = (
    "Nombre;Empresa;Cargo;Correo electrónico;Móvil\n"
    "Ana Ruiz;Obras del Norte SL;Jefa de obra;ana@x.example;600 000 001\n"
    "Luis Gil;Reformas Nuevas;;luis@y.example;\n"
).encode()


def test_importar_contactos_por_pantalla(empresa, cliente_con_rol, nuevo_tercero, nuevo_contacto,
                                         settings, tmp_path):  # fmt: skip
    settings.MEDIA_ROOT = tmp_path
    norte = nuevo_tercero("Obras del Norte SL")
    nuevo_contacto("Ana R.", tercero=norte, email="ana@x.example")
    cliente = cliente_con_rol("Administración")
    subida = {"fichero": SimpleUploadedFile("agenda.csv", CSV)}
    html = cliente.post("/terceros/contactos/importar/", subida).content.decode()
    assert 'aria-current="step">1. Columnas' in html and "Reformas Nuevas" in html
    columnas = {"col_nombre": "0", "col_empresa": "1", "col_cargo": "2", "col_email": "3",
                "col_movil": "4"}  # fmt: skip
    datos = {**columnas, "desde": "columnas", "paso": "contactos"}
    html = cliente.post("/terceros/contactos/importar/", datos).content.decode()
    assert "Resumen antes de importar" in html
    assert "1 contacto nuevo, 1 unido a los que ya había, 0 omitidos y 1 empresa nueva" in html
    assert "Unir con Ana R." in html and "Nueva: «Reformas Nuevas»" in html
    # Sin el script de envío por filas, llegan todos los campos sueltos
    datos = {"desde": "contactos", "num_filas": "2", "accion_0": "omitir", "accion_1": "crear",
             "empresa_1": "nueva", "confirmar": ""}  # fmt: skip
    respuesta = cliente.post("/terceros/contactos/importar/", datos, follow=True)
    html = respuesta.content.decode()
    assert ("Contactos importados: 1 nuevo, 0 unidos a los que ya había, 1 omitido y 1 empresa "
            "nueva.") in html  # fmt: skip
    assert Contacto.objects.get(nombre="Luis Gil").tercero.razon_social == "Reformas Nuevas"
    assert list((tmp_path / "importaciones" / "contactos").iterdir()) == []


def test_importar_cancelar_y_fichero_no_valido(empresa, cliente_con_rol, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    cliente = cliente_con_rol("Oficina técnica")
    subida = {"fichero": SimpleUploadedFile("agenda.xlsx", b"x")}
    html = cliente.post("/terceros/contactos/importar/", subida).content.decode()
    assert "Importar contactos de un CSV" in html and "extensi" in html
    cliente.post("/terceros/contactos/importar/", {"fichero": SimpleUploadedFile("a.csv", CSV)})
    respuesta = cliente.post("/terceros/contactos/importar/", {"cancelar": ""})
    assert respuesta.status_code == 302 and not Contacto.objects.exists()


def test_importar_columnas_traducidas_y_telefonos_por_etiqueta(empresa, cliente_con_rol,
                                                               settings, tmp_path):  # fmt: skip
    settings.MEDIA_ROOT = tmp_path
    agenda = (
        b"First Name,Last Name,Organization Name,Organization Title,E-mail 1 - Value,"
        b"Phone 1 - Label,Phone 1 - Value,Phone 2 - Label,Phone 2 - Value,Notes\n"
        b"Ana,Ruiz,Obras del Norte,Jefa de obra,ana@x.example,Mobile,600 000 001,Work,2302,\n"
    )
    cliente = cliente_con_rol("Gerencia")
    subida = {"fichero": SimpleUploadedFile("google.csv", agenda)}
    html = cliente.post("/terceros/contactos/importar/", subida,
                        HTTP_ACCEPT_LANGUAGE="en").content.decode()  # fmt: skip
    for texto in ("Nombre (First Name)", "Apellidos (Last Name)", "Empresa (Organization Name)",
                  "Cargo (Organization Title)", "Correo 1 (E-mail 1 - Value)",
                  "Teléfono 1 (Phone 1 - Value)", "Notas (Notes)",
                  "Teléfono 2: tipo (Phone 2 - Label)"):  # fmt: skip
        assert texto in html, texto
    # En la muestra: el móvil por su etiqueta y la extensión en notas
    assert "<td>600 000 001</td>" in html and "Ext. 2302" in html


def test_condiciones_como_cliente_y_como_subcontrata(empresa, cliente_con_rol):
    cliente = cliente_con_rol("Gerencia")
    html = cliente.get("/terceros/nuevo/").content.decode()
    assert "Condiciones como cliente" in html and "Condiciones como subcontrata" in html
    datos = {"razon_social": "Yesos Ejemplo SL", "es_subcontrata": "on", "poblacion": "Lleida",
             "pct_retencion_garantia": "3", "sub_pct_retencion_garantia": "5",
             "sub_forma_pago": "transferencia", "sub_plazo_pago_dias": "30"}  # fmt: skip
    assert cliente.post("/terceros/nuevo/", datos).status_code == 302
    t = Tercero.objects.get(razon_social="Yesos Ejemplo SL")
    assert (t.pct_retencion_garantia, t.sub_pct_retencion_garantia) == (3, 5)
    assert (t.forma_pago, t.sub_forma_pago, t.sub_plazo_pago_dias) == ("", "transferencia", 30)


def test_la_migracion_copia_las_condiciones_solo_a_las_subcontratas(empresa, nuevo_tercero):
    import importlib

    from django.apps import apps

    migracion = importlib.import_module("terceros.migrations.0008_condiciones_como_subcontrata")
    t = nuevo_tercero("Obras Prueba SL", forma_pago="confirming", plazo_pago_dias=60,
                      pct_retencion_garantia=5, dias_pago_fijos="10,25",
                      es_subcontrata=True)  # fmt: skip
    solo_cliente = nuevo_tercero("Cliente Prueba SL", forma_pago="pagare", plazo_pago_dias=30)
    migracion.copiar_al_juego_de_subcontrata(apps, None)
    solo_cliente.refresh_from_db()
    assert (solo_cliente.sub_forma_pago, solo_cliente.sub_plazo_pago_dias) == ("", None)
    t.refresh_from_db()
    assert (t.sub_forma_pago, t.sub_plazo_pago_dias, t.sub_pct_retencion_garantia,
            t.sub_dias_pago_fijos) == ("confirming", 60, 5, t.dias_pago_fijos)  # fmt: skip
    from condiciones.models import CAMPOS

    assert set(migracion.CAMPOS) == set(CAMPOS)  # la migración no se deja ninguno
