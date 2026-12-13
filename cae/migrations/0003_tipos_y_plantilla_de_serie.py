"""Tipos de documento CAE de serie (se cambian, desactivan o amplían en Configuración) y una
plantilla genérica para el Excel de carga. Copiado aquí para que la migración no cambie si el
código cambia. Reversible: borra solo los de serie sin documentos."""

from django.db import migrations

# (nombre, de, caduca, meses, obligatorio, bloquea, también estructura, solo apto)
TIPOS = [
    ("DNI o NIE", "trabajador", True, None, True, False, False, False),
    ("Aptitud médica", "trabajador", True, 12, True, True, True, True),
    ("Contrato de trabajo", "trabajador", False, None, True, False, False, False),
    ("Alta en la Seguridad Social", "trabajador", False, None, True, True, False, False),
    ("Formación en prevención del puesto", "trabajador", False, None, True, True, False, False),
    ("Tarjeta profesional del sector", "trabajador", True, None, False, False, False, False),
    ("Entrega de equipos de protección individual", "trabajador", False, None, True, False,
     False, False),
    ("Autorización de uso de maquinaria", "trabajador", False, None, False, False, False, False),
    ("Inscripción en el registro de empresas acreditadas", "empresa", True, None, True, True,
     False, False),
    ("Certificado de estar al corriente con Hacienda", "empresa", True, 12, True, True, False,
     False),
    ("Certificado de estar al corriente con la Seguridad Social", "empresa", True, 3, True, True,
     False, False),
    ("Seguro de responsabilidad civil", "empresa", True, 12, True, True, False, False),
    ("Modalidad preventiva", "empresa", True, 12, True, False, False, False),
    ("Revisión o inspección técnica", "maquina", True, 12, True, True, False, False),
    ("Seguro de la máquina", "maquina", True, 12, True, False, False, False),
    ("Declaración de conformidad", "maquina", False, None, True, False, False, False),
]  # fmt: skip

COLUMNAS = """Nombre = nombre_pila
Apellidos = apellidos
DNI/NIE = nif
Puesto = categoria
Empresa = empresa
CIF empresa = empresa_cif
Fecha de alta = fecha_alta
Aptitud médica = estado:Aptitud médica
Caducidad aptitud = caducidad:Aptitud médica
Formación en prevención = estado:Formación en prevención del puesto"""


def adelante(apps, schema_editor):
    Tipo = apps.get_model("cae", "TipoDocumentoCAE")
    Plantilla = apps.get_model("cae", "PlantillaExportacionCAE")
    for orden, (nombre, de, caduca, meses, obligatorio, bloquea, estructura, apto) in enumerate(
            TIPOS, start=1):  # fmt: skip
        Tipo.objects.get_or_create(nombre=nombre, aplica_a=de, defaults={
            "caduca": caduca, "meses_validez": meses, "obligatorio": obligatorio,
            "bloquea_entrada": bloquea, "para_estructura": estructura, "solo_apto": apto,
            "orden": orden * 10})  # fmt: skip
    Plantilla.objects.get_or_create(nombre="Genérica", defaults={"columnas": COLUMNAS,
                                                                  "por_defecto": True})  # fmt: skip


def atras(apps, schema_editor):
    Tipo = apps.get_model("cae", "TipoDocumentoCAE")
    Tipo.objects.filter(nombre__in=[t[0] for t in TIPOS], documentos__isnull=True).delete()
    apps.get_model("cae", "PlantillaExportacionCAE").objects.filter(nombre="Genérica").delete()


class Migration(migrations.Migration):
    dependencies = [("cae", "0002_permisos")]

    operations = [migrations.RunPython(adelante, atras)]
