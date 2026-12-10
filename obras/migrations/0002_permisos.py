"""Permisos de las plantillas de rol para las obras y para aceptar presupuestos.

- Aceptar presupuesto → alta de obra: Gerencia aprueba (confirma el alta); Administración
  prepara el asistente sin confirmarlo. Además, cualquier rol que ya aceptaba presupuestos
  («aprobar» en presupuestos) conserva ese poder aquí.
- Obras (ficha, estado): Gerencia y Administración editan (Gerencia también aprueba: los
  retrocesos de estado); Oficina técnica ve; Jefe de obra ve solo las asignadas.
Copiado aquí para que la migración no cambie si el código cambia. Reversible.
"""

from django.db import migrations

TODO = {"ver": True, "crear": True, "editar": True, "ver_importes": True}
ACEPTACION = {
    "Gerencia": {**TODO, "aprobar": True},
    "Administración": TODO,
}
OBRAS = {
    "Gerencia": {**TODO, "aprobar": True},
    "Administración": TODO,
    "Oficina técnica": {"ver": True, "ver_importes": True},
    "Jefe de obra": {"ver": True, "ver_importes": True, "ambito": "asignadas"},
}


def adelante(apps, schema_editor):
    Rol = apps.get_model("core", "Rol")
    PermisoRol = apps.get_model("core", "PermisoRol")
    for parte, permisos in (("aceptacion", ACEPTACION), ("obras", OBRAS)):
        for rol in Rol.objects.filter(es_plantilla=True, nombre__in=permisos):
            if not PermisoRol.objects.filter(rol=rol, parte=parte).exists():
                PermisoRol.objects.create(rol=rol, parte=parte, **permisos[rol.nombre])
    for viejo in PermisoRol.objects.filter(parte="presupuestos", aprobar=True):
        if not PermisoRol.objects.filter(rol=viejo.rol, parte="aceptacion").exists():
            PermisoRol.objects.create(rol=viejo.rol, parte="aceptacion", aprobar=True, **TODO)


def atras(apps, schema_editor):
    apps.get_model("core", "PermisoRol").objects.filter(
        parte__in=("aceptacion", "obras")).delete()  # fmt: skip


class Migration(migrations.Migration):
    dependencies = [
        ("obras", "0001_inicial"),
        ("core", "0009_importar_bc3_cliente"),
        ("presupuestos", "0010_aprobar_presupuestos"),
    ]

    operations = [migrations.RunPython(adelante, atras)]
