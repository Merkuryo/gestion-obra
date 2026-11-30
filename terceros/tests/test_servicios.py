import pytest
from django.core.exceptions import ValidationError

from terceros import servicios
from terceros.models import Contacto, ContadorCodigo, Tercero

pytestmark = pytest.mark.django_db


def test_cliente_potencial_sin_codigo(nuevo_tercero):
    cliente = nuevo_tercero(nif="b-1111111 9")
    assert cliente.nif == "B11111119"  # normalizado
    assert cliente.codigo_cliente == "" and cliente.cliente_potencial
    assert cliente.papeles == [("cliente", "Cliente", "")]


def test_codigos_de_subcontrata_y_proveedor_por_papel(nuevo_tercero, gerente):
    sub = nuevo_tercero("Instalaciones Sur SL", es_cliente=False, es_subcontrata=True)
    ambos = nuevo_tercero("Suministros y Montajes SL", es_cliente=False, es_subcontrata=True,
                          es_proveedor=True)  # fmt: skip
    prov = nuevo_tercero("Almacén Central SL", es_cliente=False, es_proveedor=True)
    assert (sub.codigo_subcontrata, sub.codigo_proveedor) == ("S001", "")
    assert (ambos.codigo_subcontrata, ambos.codigo_proveedor) == ("S002", "PV001")
    assert prov.codigo_proveedor == "PV002"
    # Un cliente que pasa a ser también subcontrata recibe su código; el de cliente, no
    cliente = nuevo_tercero()
    cliente.es_subcontrata = True
    servicios.guardar_tercero(cliente, gerente)
    assert (cliente.codigo_subcontrata, cliente.codigo_cliente) == ("S003", "")


def test_los_codigos_no_cambian_nunca(nuevo_tercero, gerente):
    sub = nuevo_tercero("Instalaciones Sur SL", es_subcontrata=True)
    sub.es_subcontrata = False
    servicios.guardar_tercero(sub, gerente)
    sub.es_subcontrata = True
    servicios.guardar_tercero(sub, gerente)
    sub.refresh_from_db()
    assert sub.codigo_subcontrata == "S001"
    assert ContadorCodigo.objects.get(serie="S").ultimo == 1


def test_codigo_de_cliente_preparado_para_al_aceptar(nuevo_tercero, gerente, empresa):
    empresa.ancho_cliente = 4
    empresa.save()
    cliente = nuevo_tercero()
    assert servicios.asignar_codigo_cliente(cliente, gerente) == "0001"
    assert servicios.asignar_codigo_cliente(cliente, gerente) == "0001"  # no cambia
    cliente.refresh_from_db()
    assert not cliente.cliente_potencial
    assert cliente.history.first().history_change_reason.startswith("Código de cliente")
    assert servicios.asignar_codigo_cliente(nuevo_tercero("Otro SL"), gerente) == "0002"


def test_codigos_agotados(nuevo_tercero):
    ContadorCodigo.objects.create(serie="S", ultimo=999)
    with pytest.raises(ValidationError, match="agotado"):
        nuevo_tercero(es_subcontrata=True)


def test_nif_unico_y_papel_obligatorio(nuevo_tercero):
    nuevo_tercero(nif="B11111119")
    with pytest.raises(ValidationError, match="Ya hay un tercero con el NIF/CIF B11111119"):
        nuevo_tercero("Copia SL", nif="b11111119")
    with pytest.raises(ValidationError, match="al menos un papel"):
        nuevo_tercero("Sin papel SL", es_cliente=False)
    # Sin NIF se pueden dar de alta varios (clientes potenciales)
    nuevo_tercero("Uno SL")
    nuevo_tercero("Dos SL")
    assert Tercero.objects.filter(nif="").count() == 2


def test_archivar_y_eliminar(nuevo_tercero, nuevo_contacto, gerente):
    sin_nada = nuevo_tercero("Sin contactos SL")
    assert servicios.se_puede_eliminar(sin_nada)
    servicios.eliminar(sin_nada, gerente)
    assert not Tercero.objects.filter(razon_social="Sin contactos SL").exists()

    con_contacto = nuevo_tercero()
    nuevo_contacto(tercero=con_contacto)
    assert not servicios.se_puede_eliminar(con_contacto)
    with pytest.raises(ValidationError, match="archívalo"):
        servicios.eliminar(con_contacto, gerente)
    servicios.archivar(con_contacto, gerente)
    con_contacto.refresh_from_db()
    assert not con_contacto.activo
    assert con_contacto.history.first().history_change_reason == "Archivado"
    servicios.archivar(con_contacto, gerente, activo=True)
    assert Tercero.objects.get(pk=con_contacto.pk).activo


def test_contacto_que_cambia_de_empresa_conserva_donde_estuvo(nuevo_tercero, nuevo_contacto,
                                                              gerente):  # fmt: skip
    norte = nuevo_tercero("Obras del Norte SL")
    sur = nuevo_tercero("Obras del Sur SL")
    ana = nuevo_contacto(tercero=norte, cargo="Jefa de obra")
    ana.cargo = "Jefa de producción"
    servicios.guardar_contacto(ana, gerente)  # mismo tercero: no es un cambio de empresa
    ana.tercero = sur
    servicios.guardar_contacto(ana, gerente)
    assert ana.history.first().history_change_reason == "Cambia de empresa: Obras del Sur SL"
    ana.tercero = None
    servicios.guardar_contacto(ana, gerente)
    trayectoria = Contacto.objects.get(pk=ana.pk).trayectoria()
    assert [t for t, _, _ in trayectoria] == [None, sur, norte]
    assert trayectoria[0][2] is None  # la actual, sin fin
    assert trayectoria[1][2] == trayectoria[0][1]  # cada tramo acaba cuando empieza el siguiente


def test_busqueda_sin_tildes(nuevo_tercero, nuevo_contacto):
    norte = nuevo_tercero("Construcciones Peñalara SL", poblacion="Ávila", nif="B22222228")
    nuevo_contacto("José Gómez", tercero=norte)
    nuevo_tercero("Reformas Integrales SL", poblacion="Toledo")
    todos = Tercero.objects.all()
    for q in ["penalara", "PEÑALARA", "avila", "b22222228", "jose", "gomez construcciones"]:
        assert list(servicios.buscar_sin_tildes(todos, q, servicios.CAMPOS_TERCERO)) == [norte], q


def test_indice_de_contactos_para_duplicados(nuevo_contacto):
    ana = nuevo_contacto(email="Ana@Ejemplo.es", telefono="+34 600 11 22 33")
    por_email, por_telefono = servicios.indice_contactos()
    assert por_email["ana@ejemplo.es"] == ana
    assert por_telefono["600112233"] == ana
    assert servicios.solo_cifras("0034 600-112-233") == "600112233"


def test_oficina_tecnica_solo_clientes_potenciales(nuevo_tercero, usuario_con_rol, gerente):
    tecnico = usuario_con_rol("Oficina técnica")
    cliente = servicios.guardar_tercero(Tercero(razon_social="Potencial SL", es_cliente=True),
                                        tecnico)  # fmt: skip
    cliente.poblacion = "Toledo"
    servicios.guardar_tercero(cliente, tecnico)  # corregirlo, sí
    cliente.es_subcontrata = True
    with pytest.raises(ValidationError, match="clientes potenciales"):
        servicios.guardar_tercero(cliente, tecnico)
    sub = nuevo_tercero("Subcontrata SL", es_cliente=False, es_subcontrata=True)
    sub.poblacion = "Ávila"
    with pytest.raises(ValidationError, match="clientes potenciales"):
        servicios.guardar_tercero(sub, tecnico)
    # Ni uno que ya tenga código de cliente
    servicios.asignar_codigo_cliente(cliente := Tercero.objects.get(pk=cliente.pk), gerente)
    cliente.refresh_from_db()
    cliente.poblacion = "Cuenca"
    with pytest.raises(ValidationError):
        servicios.guardar_tercero(cliente, tecnico)
