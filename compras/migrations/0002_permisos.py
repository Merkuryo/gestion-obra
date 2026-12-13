"""Permisos de las plantillas de rol para las compras.

Pedidos y albaranes («compras», por obra):
- Gerencia: todo. Administración: crea, cambia y ve importes. Oficina técnica: ve.
- Jefe de obra: pide y recibe en sus obras, con importes. Encargado: ve los pedidos de sus obras
  y registra sus albaranes (lo que llega), sin importes; pedir es «editar».
Facturas de proveedor («facturas_proveedor»; aprobar = aceptar diferencias):
- Gerencia: todo. Administración: registra y corrige, sin aceptar diferencias.
- Oficina técnica: ve. Jefe de obra y Encargado: sin acceso (las facturas no van por obra; el
  jefe ve lo facturado en el cuadre de los pedidos de sus obras).
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PERMISOS = {
    "compras": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True,
                     "ver_importes": True},
        "Administración": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
        "Oficina técnica": {"ver": True, "ver_importes": True},
        "Jefe de obra": {"ver": True, "crear": True, "editar": True, "ver_importes": True,
                         "ambito": "asignadas", "ambito_importes": "asignadas"},
        "Encargado": {"ver": True, "crear": True, "ambito": "asignadas"},
    },
    "facturas_proveedor": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True,
                     "ver_importes": True},
        "Administración": {"ver": True, "crear": True, "editar": True, "ver_importes": True},
        "Oficina técnica": {"ver": True, "ver_importes": True},
    },
}  # fmt: skip


def adelante(apps, schema_editor):
    Rol = apps.get_model("core", "Rol")
    PermisoRol = apps.get_model("core", "PermisoRol")
    for parte, por_rol in PERMISOS.items():
        for rol in Rol.objects.filter(es_plantilla=True, nombre__in=por_rol):
            if not PermisoRol.objects.filter(rol=rol, parte=parte).exists():
                PermisoRol.objects.create(rol=rol, parte=parte, **por_rol[rol.nombre])


def atras(apps, schema_editor):
    apps.get_model("core", "PermisoRol").objects.filter(parte__in=PERMISOS).delete()


class Migration(migrations.Migration):
    dependencies = [("compras", "0001_inicial"), ("core", "0012_historial_de_usuarios")]

    operations = [migrations.RunPython(adelante, atras)]
