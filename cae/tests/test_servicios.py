"""Documentación CAE: lo que se pide a cada uno, el semáforo, la caducidad propuesta, la
aptitud médica sin datos de salud, la asignación a obra y los avisos de caducidad."""

import datetime
import io

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from openpyxl import load_workbook

from cae import exportar, servicios
from cae.models import DocumentoCAE, PlantillaExportacionCAE, TipoDocumentoCAE
from estructura.models import Personal
from personal import servicios as personal

pytestmark = pytest.mark.django_db
f = datetime.date
HOY = f(2026, 12, 1)


def _doc(titular, tipo, actor, caduca=None, **datos):
    campo = {"trabajador": "personal", "empresa": "tercero", "maquina": "maquina"}[tipo.aplica_a]
    datos.setdefault("fecha_caducidad", caduca)
    return servicios.guardar_documento(DocumentoCAE(tipo=tipo, **{campo: titular}, **datos), actor)


def test_tipos_de_serie_y_plantilla_generica():
    nombres = set(TipoDocumentoCAE.objects.values_list("aplica_a", "nombre"))
    assert ("trabajador", "Aptitud médica") in nombres
    assert ("empresa", "Seguro de responsabilidad civil") in nombres
    assert ("maquina", "Revisión o inspección técnica") in nombres
    aptitud = TipoDocumentoCAE.objects.get(nombre="Aptitud médica")
    assert aptitud.solo_apto and aptitud.para_estructura and aptitud.bloquea_entrada
    plantilla = PlantillaExportacionCAE.objects.get(por_defecto=True)
    assert exportar.datos_desconocidos(exportar.leer_columnas(plantilla.columnas)) == []


def test_semaforo_de_un_trabajador(tipos, nueva_persona, gerente):
    """Sin nada, rojo (faltan dos que bloquean); con ellos, ámbar (falta el EPI, que no
    bloquea); con el EPI que caduca en 20 días, ámbar con aviso; a 60 días, verde."""
    ana = nueva_persona("Ana Ejemplo")
    s = servicios.semaforo(ana, HOY)
    assert s.color == "rojo"
    assert s.faltan == ["Formación Prueba (bloquea)", "Entrega de EPI Prueba (falta)",
                        "Aptitud Prueba (bloquea)"]  # fmt: skip
    _doc(ana, tipos["formacion"], gerente, fecha_expedicion=f(2026, 3, 15))
    _doc(ana, tipos["aptitud"], gerente, apto=True, fecha_expedicion=f(2026, 2, 1))
    assert servicios.semaforo(ana, HOY).color == "ambar"
    epi = _doc(ana, tipos["epi"], gerente, caduca=f(2026, 12, 21))
    s = servicios.semaforo(ana, HOY)
    aviso = "Entrega de EPI Prueba caduca el 21/12/2026"
    assert (s.color, s.faltan, s.avisos) == ("ambar", [], [aviso])
    assert servicios.estado_documento(epi, HOY) == "ambar"
    epi.fecha_caducidad = f(2027, 1, 30)
    servicios.guardar_documento(epi, gerente)
    assert servicios.semaforo(ana, HOY).color == "verde"
    # La formación caduca el 15/03/2027 (12 meses): ese día ya no vale
    assert servicios.faltan_para_obra(ana, None, f(2027, 3, 16)) == ["Formación Prueba"]
    assert servicios.semaforo(ana, f(2027, 3, 16)).color == "rojo"


def test_estructura_y_mixto_solo_la_aptitud_sin_obra(tipos, nueva_persona, gerente):
    eva = nueva_persona("Eva Prueba", tipo=Personal.ESTRUCTURA)
    assert servicios.semaforo(eva, HOY).faltan == ["Aptitud Prueba (bloquea)"]
    _doc(eva, tipos["aptitud"], gerente, apto=True)
    assert servicios.semaforo(eva, HOY).color == "verde"
    mixto = nueva_persona("Mario Prueba", tipo=Personal.MIXTO, pct_obra=50)
    _doc(mixto, tipos["aptitud"], gerente, apto=True)
    assert servicios.semaforo(mixto, HOY).color == "verde"
    assert servicios.semaforo(mixto, HOY, con_obra=True).color == "rojo"


def test_aptitud_medica_solo_apto_sin_archivo(tipos, nueva_persona, gerente):
    ana = nueva_persona("Ana Ejemplo")
    with pytest.raises(ValidationError, match="apto o no apto"):
        _doc(ana, tipos["aptitud"], gerente)
    with pytest.raises(ValidationError, match="sin archivo"):
        _doc(ana, tipos["aptitud"], gerente, apto=True,
             archivo=SimpleUploadedFile("informe.pdf", b"%PDF-1.4"))  # fmt: skip
    no_apto = _doc(ana, tipos["aptitud"], gerente, apto=False)
    assert servicios.estado_documento(no_apto, HOY) == "rojo"
    assert "Aptitud Prueba" in servicios.faltan_para_obra(ana, None, HOY)
    with pytest.raises(ValidationError, match="caduca"):  # caduca y no hay meses: a mano
        _doc(ana, tipos["epi"], gerente)
    with pytest.raises(ValidationError, match="es de empresa"):
        servicios.guardar_documento(DocumentoCAE(tipo=tipos["rea"], personal=ana,
                                                 fecha_caducidad=HOY), gerente)  # fmt: skip
    assert servicios.sumar_meses(f(2027, 1, 31), 1) == f(2027, 2, 28)


def test_asignar_sin_documentacion_pide_quien_aprueba(tipos, nueva_persona, nueva_obra, gerente,
                                                      usuario_con_rol):  # fmt: skip
    ana = nueva_persona("Ana Ejemplo")
    obra = nueva_obra()
    admin = usuario_con_rol("Administración")
    with pytest.raises(personal.FaltaDocumentacion) as error:
        personal.asignar(ana, obra, HOY, None, admin)
    assert error.value.faltan == ["Formación Prueba", "Aptitud Prueba"]
    with pytest.raises(PermissionDenied):
        personal.asignar(ana, obra, HOY, None, admin, motivo_sin_cae="Urgente")
    asignacion = personal.asignar(ana, obra, HOY, None, gerente, motivo_sin_cae="Urgente")
    assert asignacion.sin_cae_faltaba == ["Formación Prueba", "Aptitud Prueba"]
    assert asignacion.sin_cae_confirmada_por == gerente
    # Con los documentos en regla, cualquiera que asigna
    luis = nueva_persona("Luis Prueba")
    _doc(luis, tipos["formacion"], gerente, fecha_expedicion=f(2026, 6, 1))
    _doc(luis, tipos["aptitud"], gerente, apto=True)
    assert personal.asignar(luis, obra, HOY, None, admin).sin_cae_motivo == ""


def test_avisos_de_caducidad_a_30_15_y_7_dias(tipos, nueva_persona, nueva_obra, gerente,
                                              usuario_con_rol, mailoutbox, empresa):  # fmt: skip
    ana, luis = nueva_persona("Ana Ejemplo"), nueva_persona("Luis Prueba")
    for dias in (30, 15, 7, 0, 10):
        _doc(ana, tipos["epi"], gerente, caduca=HOY + datetime.timedelta(days=dias),
             notas=str(dias))  # fmt: skip
    _doc(luis, tipos["epi"], gerente, caduca=HOY + datetime.timedelta(days=7))
    assert sorted(int(d.notas or 7) for d in servicios.caducan(HOY)) == [0, 7, 7, 15, 30]
    # El encargado, solo los de quien está en sus obras
    obra = nueva_obra()
    encargado = usuario_con_rol("Encargado")
    encargado.email, gerente.email = "encargado@ejemplo.es", "gerencia@ejemplo.es"
    encargado.save()
    gerente.save()
    obra.asignados.add(encargado)
    tecnica = usuario_con_rol("Oficina técnica")  # ve toda la CAE, pero no recibe los avisos
    tecnica.email = "tecnica@ejemplo.es"
    tecnica.save()
    personal.asignar(luis, obra, HOY, None, gerente, motivo_sin_cae="Prueba")
    avisos = servicios.avisos_por_usuario(HOY)
    assert len(avisos[gerente]) == 5 and [d.personal for d in avisos[encargado]] == [luis]
    assert tecnica not in avisos
    # Días configurables en Empresa
    empresa.dias_aviso_cae = servicios.leer_dias_aviso("7; 30")
    empresa.save()
    assert empresa.dias_aviso_cae == "30,7"
    assert len(servicios.caducan(HOY)) == 4
    with pytest.raises(ValidationError):
        servicios.leer_dias_aviso("treinta")
    # Las tareas diarias los mandan (o los cuentan)
    salida = io.StringIO()
    call_command("tareas_diarias", "--sin-correo", stdout=salida)
    assert "Avisos de documentación CAE sin mandar:" in salida.getvalue()
    assert mailoutbox == []
    assert servicios.enviar_avisos(HOY) == 2
    correo = next(c for c in mailoutbox if c.to == ["encargado@ejemplo.es"])
    assert correo.subject == "CAE: 1 documento por caducar"
    assert "Entrega de EPI Prueba de Luis Prueba: caduca en 7 días (08/12/2026)" in correo.body


def test_excel_de_carga_con_columnas_configurables(tipos, nueva_persona, nueva_obra, gerente,
                                                   empresa):  # fmt: skip
    ana = nueva_persona("Ana Ejemplo Prueba", nif="12345678Z", categoria="Oficial")
    _doc(ana, tipos["formacion"], gerente, fecha_expedicion=f(2026, 3, 15))
    _doc(ana, tipos["aptitud"], gerente, apto=False)
    obra = nueva_obra()
    personal.asignar(ana, obra, HOY, None, gerente, motivo_sin_cae="Prueba")
    texto = ("Nombre = nombre_pila\nApellidos = apellidos\nDNI = nif\nObra = obra_codigo\n"
             "Desde = asignado_desde\nFormación = caducidad:formación prueba\n"
             "Aptitud = estado:Aptitud Prueba\nEPI = estado:Entrega de EPI Prueba")  # fmt: skip
    columnas = exportar.leer_columnas(texto)
    assert exportar.datos_desconocidos(columnas) == []
    assert exportar.datos_desconocidos([("X", "sueldo"), ("Y", "estado:Nada")]) == [
        "sueldo", "estado:Nada"]  # fmt: skip
    with pytest.raises(ValidationError, match="Línea 2"):
        exportar.leer_columnas("A = nif\nsin igual")
    plantilla = PlantillaExportacionCAE.objects.create(nombre="Plataforma Prueba", columnas=texto)
    libro = load_workbook(io.BytesIO(exportar.excel(plantilla, [ana], obra, HOY)))
    filas = list(libro.active.values)
    assert filas[0] == ("Nombre", "Apellidos", "DNI", "Obra", "Desde", "Formación", "Aptitud",
                        "EPI")  # fmt: skip
    assert filas[1] == ("Ana", "Ejemplo Prueba", "12345678Z", obra.codigo, "01/12/2026",
                        "15/03/2027", "no apto", "falta")  # fmt: skip


def test_excel_de_carga_con_los_trabajadores_de_subcontratas(tipos, nueva_persona, nueva_obra,
                                                             gerente, empresa,
                                                             nuevo_tercero):  # fmt: skip
    """Detrás de los propios, con su empresa y su entrada en la obra."""
    from cae.models import TrabajadorSubcontrata
    from subcontratacion.models import ContratoSubcontrata

    ana = nueva_persona("Ana Ejemplo Prueba", nif="12345678Z", categoria="Oficial")
    obra = nueva_obra()
    personal.asignar(ana, obra, HOY, None, gerente, motivo_sin_cae="Prueba")
    texto = ("Nombre = nombre_pila\nApellidos = apellidos\nDNI = nif\nObra = obra_codigo\n"
             "Desde = asignado_desde\nFormación = caducidad:formación prueba\n"
             "Aptitud = estado:Aptitud Prueba\nEPI = estado:Entrega de EPI Prueba")  # fmt: skip
    plantilla = PlantillaExportacionCAE.objects.create(nombre="Plataforma Prueba", columnas=texto)
    montajes = nuevo_tercero("Montajes Prueba SL", es_subcontrata=True, nif="B12345674")
    pablo = servicios.guardar_trabajador(TrabajadorSubcontrata(
        subcontrata=montajes, nombre="Pablo de la Prueba Ruiz", nif="87654321X"),
        gerente)  # fmt: skip
    servicios.guardar_documento(DocumentoCAE(
        tipo=tipos["formacion"], trabajador_subcontrata=pablo, fecha_caducidad=f(2027, 1, 31)),
        gerente)  # fmt: skip
    ContratoSubcontrata.objects.create(obra=obra, subcontrata=montajes, estado="aprobado",
                                       pct_retencion=0, creado_por=gerente)  # fmt: skip
    personal.asignar_otro(pablo, obra, HOY, None, gerente, motivo_sin_cae="Prueba")
    texto += "\nEmpresa = empresa\nCIF = empresa_cif\nPrimer apellido = primer_apellido"
    plantilla.columnas = texto
    libro = load_workbook(io.BytesIO(exportar.excel(plantilla, [ana], obra, HOY,
                                                    trabajadores=[pablo])))  # fmt: skip
    filas = list(libro.active.values)
    assert filas[2] == ("Pablo", "de la Prueba Ruiz", "87654321X", obra.codigo, "01/12/2026",
                        "31/01/2027", "falta", "falta", "Montajes Prueba SL", "B12345674",
                        "de la Prueba")  # fmt: skip
