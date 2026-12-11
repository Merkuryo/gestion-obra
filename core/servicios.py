"""Lógica de roles y permisos, y de la sección de trabajo de cada usuario. Las vistas llaman
aquí; nunca cambian roles ni la sección elegida por su cuenta.

Salvaguardas (se comprueban al final de cada cambio, dentro de la transacción; si fallan,
no se guarda nada):
- siempre queda al menos un rol activo que gestiona los roles;
- no se puede dejar la empresa sin ningún usuario activo (sin contar superusuarios) que gestione
  usuarios y roles;
- quien hace el cambio no puede quitarse a sí mismo la gestión de roles.

Los permisos de un usuario concreto (`guardar_permisos_usuario`) sustituyen a los de sus roles
en cada parte que se personaliza; márgenes y nóminas, «según sus roles», «sí» o «no».
"""

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import PermisoRol, PermisosPropiosUsuario, PermisoUsuario, Rol
from .permisos import (
    ACCIONES,
    PARTE_ROLES,
    PARTES,
    gestiona_roles,
    olvidar_permisos,
    usuarios_que_pueden,
)


def _gestores():
    """Usuarios activos, sin contar superusuarios, que gestionan usuarios y roles."""
    return set(
        usuarios_que_pueden(PARTE_ROLES, "editar").filter(is_superuser=False).values_list(
            "pk", flat=True)
    )  # fmt: skip


def _comprobar_salvaguardas(actor, gestores_antes):
    con_gestion = Rol.objects.filter(
        activo=True, permisos__parte=PARTE_ROLES, permisos__editar=True
    )
    if not con_gestion.exists():
        raise ValidationError("Debe quedar al menos un rol activo que gestione los roles.")
    olvidar_permisos(actor)
    if not gestiona_roles(actor):
        raise ValidationError(
            "No puedes quitarte a ti mismo la gestión de roles. Pide a otra persona con ese "
            "permiso que haga el cambio."
        )
    if gestores_antes and not _gestores():
        raise ValidationError(
            "Debe quedar al menos un usuario activo que gestione usuarios y roles."
        )


def _registrar(objeto, actor, motivo=None):
    if objeto._state.adding:
        objeto.creado_por = actor
    objeto.modificado_por = actor
    # Siempre se fija (también a None): si no, el motivo anterior se repetiría en el historial
    objeto._change_reason = motivo
    objeto.save()


def _guardar_permisos(rol, permisos, actor):
    """`permisos`: {parte: {accion: bool, ..., "ambito": str}}. Partes no incluidas: sin acceso."""
    for parte in PARTES:
        datos = permisos.get(parte, {})
        acciones = {a: bool(datos.get(a)) for a in ACCIONES}
        existente = PermisoRol.objects.filter(rol=rol, parte=parte).first()
        if not any(acciones.values()):
            if existente:
                existente.delete()  # sin ninguna acción, la fila sobra (queda en el historial)
            continue
        permiso = existente or PermisoRol(rol=rol, parte=parte)
        for accion, valor in acciones.items():
            setattr(permiso, accion, valor)
        permiso.ambito = datos.get("ambito") or PermisoRol.TODAS
        permiso.ambito_importes = datos.get("ambito_importes") or PermisoRol.TODAS
        _registrar(permiso, actor)


def _resumen_usuarios(antes, despues):
    entran = sorted(u.get_username() for u in despues - antes)
    salen = sorted(u.get_username() for u in antes - despues)
    partes = []
    if entran:
        partes.append("entran " + ", ".join(entran))
    if salen:
        partes.append("salen " + ", ".join(salen))
    return "Usuarios: " + "; ".join(partes) if partes else None


@transaction.atomic
def guardar_rol(rol, permisos, usuarios, actor):
    """Alta o edición de un rol: datos (ya puestos en `rol`), permisos por parte y usuarios.

    `usuarios`: conjunto de usuarios que deben tener el rol, o None para no tocarlos.
    """
    gestores_antes = _gestores()
    if rol.es_plantilla and rol.pk:
        original = Rol.objects.get(pk=rol.pk).nombre
        if rol.nombre != original:
            raise ValidationError({"nombre": "Los roles de serie no se pueden renombrar."})
    if rol.pk is None:
        rol.grupo = Group.objects.create(name=rol.nombre)
    elif rol.grupo.name != rol.nombre:
        rol.grupo.name = rol.nombre
        rol.grupo.save()

    motivo = None
    if usuarios is not None:
        antes = set(rol.grupo.user_set.all())
        rol.grupo.user_set.set(usuarios)
        motivo = _resumen_usuarios(antes, set(usuarios))
    _registrar(rol, actor, motivo)
    _guardar_permisos(rol, permisos, actor)
    _comprobar_salvaguardas(actor, gestores_antes)
    return rol


def permisos_de(rol):
    """Permisos de un rol en el formato de `guardar_rol`."""
    return {
        p.parte: {**{a: getattr(p, a) for a in ACCIONES}, "ambito": p.ambito,
                  "ambito_importes": p.ambito_importes}
        for p in rol.permisos.all()
    }  # fmt: skip


def _nombre_libre(base):
    nombre, n = base, 2
    while Rol.objects.filter(nombre=nombre).exists() or Group.objects.filter(name=nombre).exists():
        nombre, n = f"{base} ({n})", n + 1
    return nombre


@transaction.atomic
def duplicar_rol(origen, actor):
    """Copia un rol (p. ej. una plantilla) con sus permisos, sin usuarios. Devuelve la copia."""
    copia = Rol(
        nombre=_nombre_libre(f"Copia de {origen.nombre}"),
        descripcion=origen.descripcion,
        ver_nominas=origen.ver_nominas,
        ver_margenes=origen.ver_margenes,
        ambito_margenes=origen.ambito_margenes,
    )
    return guardar_rol(copia, permisos_de(origen), usuarios=None, actor=actor)


# ── Permisos de un usuario concreto (Ajustes → Usuarios) ────────────────────────


def permisos_de_usuario(usuario):
    """(propios, partes) en el formato de `guardar_permisos_usuario`."""
    ajuste = PermisosPropiosUsuario.objects.filter(usuario=usuario).first()
    propios = {
        "ver_margenes": ajuste.ver_margenes if ajuste else "",
        "ambito_margenes": ajuste.ambito_margenes if ajuste else PermisoRol.TODAS,
        "ver_nominas": ajuste.ver_nominas if ajuste else "",
    }
    partes = {
        p.parte: {**{a: getattr(p, a) for a in ACCIONES}, "ambito": p.ambito,
                  "ambito_importes": p.ambito_importes}
        for p in PermisoUsuario.objects.filter(usuario=usuario)
    }  # fmt: skip
    return propios, partes


def _resumen_roles(antes, despues):
    entran = sorted(r.nombre for r in despues - antes)
    salen = sorted(r.nombre for r in antes - despues)
    partes = []
    if entran:
        partes.append("entra en " + ", ".join(entran))
    if salen:
        partes.append("sale de " + ", ".join(salen))
    return "Roles: " + "; ".join(partes) if partes else None


@transaction.atomic
def guardar_permisos_usuario(usuario, roles, propios, partes, actor):
    """Roles de un usuario y sus permisos propios, que sustituyen a los de sus roles.

    `roles`: conjunto de roles que debe tener (None = no tocarlos). `propios`: {"ver_margenes":
    ""|"si"|"no", "ambito_margenes", "ver_nominas": ""|"si"|"no"}. `partes`: {parte: {accion:
    bool, "ambito", "ambito_importes"}} solo con las partes personalizadas; las demás vuelven a
    lo que digan sus roles. Una parte personalizada sin acciones es «sin acceso».
    """
    gestores_antes = _gestores()
    if roles is not None:
        antes = set(Rol.objects.filter(grupo__user=usuario))
        despues = set(roles)
        for rol in antes ^ despues:
            if rol in despues:
                rol.grupo.user_set.add(usuario)
            else:
                rol.grupo.user_set.remove(usuario)
            _registrar(
                rol,
                actor,
                _resumen_usuarios(
                    {usuario} if rol in antes else set(), {usuario} if rol in despues else set()
                ),
            )
        motivo_roles = _resumen_roles(antes, despues)
    else:
        motivo_roles = None

    ajuste = PermisosPropiosUsuario.objects.filter(usuario=usuario).first()
    ajuste = ajuste or PermisosPropiosUsuario(usuario=usuario)
    nuevo = {
        "ver_margenes": propios.get("ver_margenes") or "",
        "ambito_margenes": propios.get("ambito_margenes") or PermisoRol.TODAS,
        "ver_nominas": propios.get("ver_nominas") or "",
    }
    cambia = any(getattr(ajuste, campo) != valor for campo, valor in nuevo.items())
    if cambia or motivo_roles or ajuste._state.adding:
        for campo, valor in nuevo.items():
            setattr(ajuste, campo, valor)
        _registrar(ajuste, actor, motivo_roles)

    for parte in PARTES:
        existente = PermisoUsuario.objects.filter(usuario=usuario, parte=parte).first()
        if parte not in partes:
            if existente:
                existente.delete()  # vuelve a lo de sus roles (queda en el historial)
            continue
        datos = partes[parte]
        permiso = existente or PermisoUsuario(usuario=usuario, parte=parte)
        antes = (
            None
            if existente is None
            else tuple(getattr(existente, c) for c in (*ACCIONES, "ambito", "ambito_importes"))
        )
        for accion in ACCIONES:
            setattr(permiso, accion, bool(datos.get(accion)))
        permiso.ambito = datos.get("ambito") or PermisoRol.TODAS
        permiso.ambito_importes = datos.get("ambito_importes") or PermisoRol.TODAS
        despues = tuple(getattr(permiso, c) for c in (*ACCIONES, "ambito", "ambito_importes"))
        if antes != despues:
            _registrar(permiso, actor)  # fmt: skip

    olvidar_permisos(usuario)
    _comprobar_salvaguardas(actor, gestores_antes)
    return usuario


# ── Sección de trabajo (selector de la barra superior) ──────────────────────────


def elegir_seccion(usuario, seccion):
    """Guarda la sección en la que trabaja el usuario (None = «Todas»). Solo secciones activas.
    Filtra lo que el usuario ya puede ver; no cambia sus permisos."""
    if seccion is not None and not seccion.activa:
        raise ValidationError(f"La sección {seccion.codigo} está archivada.")
    usuario.seccion_elegida = seccion
    usuario.save(update_fields=["seccion_elegida"])
    return seccion
