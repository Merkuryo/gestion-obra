"""Permisos de las plantillas de rol para la tesorería.

- Gerencia: todo; «aprobar» = levantar el bloqueo del pago a una subcontrata con la
  documentación en rojo (con motivo).
- Administración: ve los vencimientos, las retenciones y la previsión.
- Los demás roles: sin acceso.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

PERMISOS = {
    "tesoreria": {
        "Gerencia": {"ver": True, "crear": True, "editar": True, "aprobar": True,
                     "ver_importes": True},
        "Administración": {"ver": True, "ver_importes": True},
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
    dependencies = [("tesoreria", "0001_inicial"), ("core", "0012_historial_de_usuarios")]

    operations = [migrations.RunPython(adelante, atras)]
