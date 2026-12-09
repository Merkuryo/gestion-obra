"""Las seis categorías de cláusulas de partida y los permisos de las plantillas de rol.

- Cláusulas (biblioteca): Gerencia y Oficina técnica editan; Administración ve; Jefe de obra y
  Encargado, sin acceso.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

CATEGORIAS = [
    ("generales", "Condiciones generales de obra"),
    ("tecnicas", "Condiciones técnicas de las unidades ofertadas"),
    ("cliente", "Por cuenta del cliente"),
    ("pago", "Facturación y forma de pago"),
    ("facturacion", "Criterio de facturación"),
    ("coletillas", "Cláusulas adicionales"),
]
E = {"ver": True, "crear": True, "editar": True, "ver_importes": True}
V = {"ver": True, "ver_importes": True}
PERMISOS = {"Gerencia": E, "Oficina técnica": E, "Administración": V}
PARTE = "clausulas"


def adelante(apps, schema_editor):
    Categoria = apps.get_model("clausulas", "CategoriaClausula")
    for orden, (clave, nombre) in enumerate(CATEGORIAS, 1):
        Categoria.objects.get_or_create(clave=clave, defaults={"nombre": nombre, "orden": orden})
    Rol = apps.get_model("core", "Rol")
    PermisoRol = apps.get_model("core", "PermisoRol")
    for rol in Rol.objects.filter(es_plantilla=True, nombre__in=PERMISOS):
        if not PermisoRol.objects.filter(rol=rol, parte=PARTE).exists():
            PermisoRol.objects.create(rol=rol, parte=PARTE, **PERMISOS[rol.nombre])


def atras(apps, schema_editor):
    apps.get_model("core", "PermisoRol").objects.filter(parte=PARTE).delete()
    apps.get_model("clausulas", "CategoriaClausula").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("clausulas", "0001_inicial"),
        ("core", "0009_importar_bc3_cliente"),
    ]

    operations = [migrations.RunPython(adelante, atras)]
