"""Permisos por rol y parte de la app. Única capa que decide permisos.

Las vistas no comprueban roles por su cuenta: usan `ConPermiso` o estas funciones.
Los permisos de cada rol se guardan en la base de datos (core.models.Rol y PermisoRol) y se
editan en Ajustes → Roles; los de un usuario concreto (PermisoUsuario y PermisosPropiosUsuario)
sustituyen a los de sus roles y se editan en Ajustes → Usuarios. Los roles de serie son solo la
plantilla por defecto: ningún permiso depende del nombre de un rol. Lo que es fijo es la lista
de PARTES: cada módulo nuevo añade aquí su parte y, con una migración de datos, los permisos
por defecto de las plantillas.

Niveles de `nivel()`: "E" crear/editar (incluye ver) · "V" solo ver · None = sin acceso.
"""

from django.contrib.auth.mixins import AccessMixin
from django.core.exceptions import PermissionDenied

EDITAR = "E"
VER = "V"

# Partes de la app sobre las que se dan permisos (clave → nombre en pantalla)
PARTES = {
    "ajustes": "Empresa, secciones y ajustes",
    "roles": "Usuarios y roles",
    "estructura": "Estructura de costes y gastos",
    "personal": "Personal (altas, bajas, tipo)",
    "cierre": "Cierre mensual y coste hora",
    "analisis": "Análisis del coste hora y simulador",
    "banco": "Banco de precios, artículos y tarifas",
    "terceros": "Terceros y contactos",
    "presupuestos": "Presupuestos (crear, versionar, enviar)",
    "clausulas": "Cláusulas de la oferta (biblioteca)",
    "aceptacion": "Aceptar presupuesto → alta de obra",
    "obras": "Obras (ficha, estado)",
    "valoradas": "Mediciones y valoradas propias (crear = medir, editar = revisar)",
    "subcontratas": "Contratos de subcontrata (aprobar = aprobar y anular)",
    "valoradas_subcontrata": "Valoradas de subcontrata (crear = medir, editar = revisar)",
    "proformas_emitidas": "Proformas emitidas a subcontratas (aprobar = emitir y anular)",
    "proformas_recibidas": "Proformas recibidas de clientes, cruce y cobros",
    "asignaciones": "Asignación de personal a obra (aprobar = asignar sin la documentación CAE)",
    "partes": "Partes de trabajo: horas por operario y obra",
    "jornada": "Registro de jornada (entradas y salidas)",
    "cae": "Documentación CAE de trabajadores, subcontratas y máquinas",
    "mi_jornada": "Mi jornada: fichar, mis partes y mi calendario (solo lo de su persona)",
    "compras": "Compras: pedidos a proveedores y albaranes por obra",
    "facturas_proveedor": "Facturas de proveedor y cuadre (aprobar = aceptar diferencias)",
    "tesoreria": "Tesorería: vencimientos, retenciones y previsión (aprobar = levantar el "
    "bloqueo de un pago por documentación)",
    "informes": "Informes y cuadro de mando (cada número sale solo si se ve en su parte)",
    "certificacion": "Certificación final y precios contradictorios (aprobar = aprobarlos y "
    "anular una certificación aprobada)",
}

ACCIONES = {
    "ver": "Ver",
    "crear": "Crear",
    "editar": "Editar",
    "aprobar": "Aprobar",
    "ver_importes": "Ver importes",
}

PARTE_ROLES = "roles"  # quien puede editarla gestiona los roles y los usuarios
_CACHE = "_permisos_efectivos"
TODAS, ASIGNADAS = "todas", "asignadas"


class _Efectivos:
    """Lo que de verdad puede un usuario, sacado de la base de datos una vez por petición.

    - `partes`: {parte: [permisos]}: los de sus roles activos o, si el usuario tiene permisos
      propios en esa parte (Ajustes → Usuarios), solo esos (sustituyen a los de los roles);
    - `margenes`: ámbitos con los que ve márgenes y beneficio (vacío = no los ve);
    - `nominas`: si ve las nóminas individuales.
    Nada depende del nombre de los roles: todo sale de la plantilla guardada.
    """

    def __init__(self, usuario):
        from .models import PermisosPropiosUsuario, PermisoUsuario, Rol

        roles = list(
            Rol.objects.filter(activo=True, grupo__user=usuario).prefetch_related("permisos")
        )
        propios = {p.parte: p for p in PermisoUsuario.objects.filter(usuario=usuario)}
        self.partes = {}
        for rol in roles:
            for permiso in rol.permisos.all():
                if permiso.parte not in propios:
                    self.partes.setdefault(permiso.parte, []).append(permiso)
        for parte, permiso in propios.items():
            self.partes[parte] = [permiso]
        ajuste = PermisosPropiosUsuario.objects.filter(usuario=usuario).first()
        si, no = PermisosPropiosUsuario.SI, PermisosPropiosUsuario.NO
        if ajuste and ajuste.ver_margenes == si:
            self.margenes = {ajuste.ambito_margenes}
        elif ajuste and ajuste.ver_margenes == no:
            self.margenes = set()
        else:
            self.margenes = {r.ambito_margenes for r in roles if r.ver_margenes}
        if ajuste and ajuste.ver_nominas in (si, no):
            self.nominas = ajuste.ver_nominas == si
        else:
            self.nominas = any(r.ver_nominas for r in roles)


def _efectivos(usuario) -> _Efectivos:
    if not hasattr(usuario, _CACHE):
        setattr(usuario, _CACHE, _Efectivos(usuario))
    return getattr(usuario, _CACHE)


def olvidar_permisos(usuario):
    """Descarta la caché del usuario (tras cambiar sus roles en la misma petición)."""
    if hasattr(usuario, _CACHE):
        delattr(usuario, _CACHE)


def _en_ambito(ambito, usuario, obra, sin_obra=True) -> bool:
    """¿Entra `obra` en `ambito`? Sin obra, `sin_obra` decide: True para el permiso de la parte
    (una lista ya filtrada por obra) y, para importes y márgenes con un ámbito más estrecho que
    el de la parte, False (no se sabe de qué obra es: no se enseña)."""
    if ambito != ASIGNADAS:
        return True
    if obra is None:
        return sin_obra
    return bool(obra.esta_asignada(usuario))


def _permite(permiso, accion, usuario, obra) -> bool:
    if not getattr(permiso, accion) or not _en_ambito(permiso.ambito, usuario, obra):
        return False
    if accion == "ver_importes":
        return _en_ambito(permiso.ambito_importes, usuario, obra,
                          sin_obra=permiso.ambito == ASIGNADAS)  # fmt: skip
    return True


def puede(usuario, parte: str, accion: str, obra=None) -> bool:
    """¿Puede `usuario` hacer `accion` en `parte`? Suma los permisos de todos sus roles (o usa
    los suyos propios en esa parte, si los tiene).

    Con ámbito «solo las asignadas», si se indica una obra, exige que esté asignada al usuario.
    Sin obra (p. ej. una lista) basta con tener el permiso; la lista filtrará por obra.
    «Ver importes» tiene además su propio ámbito.
    """
    if accion not in ACCIONES:
        raise ValueError(f"Acción desconocida: {accion}")
    if not usuario.is_authenticated:
        return False
    if usuario.is_superuser:
        return True
    return any(_permite(p, accion, usuario, obra)
               for p in _efectivos(usuario).partes.get(parte, ()))  # fmt: skip


def nivel(usuario, modulo: str) -> str | None:
    """Nivel más alto que el usuario tiene en el módulo (E, V o None)."""
    if puede(usuario, modulo, "crear") or puede(usuario, modulo, "editar"):
        return EDITAR
    return VER if puede(usuario, modulo, "ver") else None


def puede_ver(usuario, modulo: str) -> bool:
    return nivel(usuario, modulo) is not None


def puede_editar(usuario, modulo: str) -> bool:
    return nivel(usuario, modulo) == EDITAR


def edita_terceros(usuario) -> bool:
    """Terceros con cualquier papel, archivar y eliminar (terceros y contactos)."""
    return puede(usuario, "terceros", "editar")


def edita_contactos(usuario) -> bool:
    """Alta, cambios e importación de contactos: «crear» en terceros basta."""
    return puede(usuario, "terceros", "crear") or edita_terceros(usuario)


def edita_tercero(usuario, tercero=None) -> bool:
    """¿Puede dar de alta (`tercero` None) o cambiar este tercero? Con «editar», cualquiera.
    Con solo «crear» (Oficina técnica), clientes potenciales: papel de cliente, sin código y
    sin otros papeles."""
    if edita_terceros(usuario):
        return True
    if not puede(usuario, "terceros", "crear"):
        return False
    return tercero is None or es_cliente_potencial_puro(tercero)


def es_cliente_potencial_puro(tercero) -> bool:
    return bool(
        tercero.es_cliente
        and not tercero.codigo_cliente
        and not tercero.es_subcontrata
        and not tercero.es_proveedor
    )


def ve_importacion(usuario, importacion) -> bool:
    """Las importaciones de contactos: las suyas quien puede importar; todas, quien edita
    terceros (Gerencia y Administración)."""
    if edita_terceros(usuario):
        return True
    return edita_contactos(usuario) and importacion.creado_por_id == usuario.pk


def deshace_importacion(usuario, importacion) -> bool:
    """Deshacer una importación de contactos: quien la hizo o quien edita terceros."""
    return ve_importacion(usuario, importacion)


def edita_presupuestos(usuario) -> bool:
    """Crear presupuestos y cambiar su cabecera, capítulos y líneas."""
    return puede(usuario, "presupuestos", "editar")


def acepta_presupuestos(usuario) -> bool:
    """Aceptar un presupuesto enviado (alta de la obra) y deshacer la aceptación (Gerencia:
    «aprobar» en la parte de aceptación)."""
    return puede(usuario, "aceptacion", "aprobar")


def prepara_aceptacion(usuario) -> bool:
    """Rellenar el asistente de aceptación sin confirmarlo (Administración: «editar»)."""
    return puede(usuario, "aceptacion", "editar") or acepta_presupuestos(usuario)


def ve_obras(usuario, obra=None) -> bool:
    return puede(usuario, "obras", "ver", obra)


def edita_obra(usuario, obra=None) -> bool:
    return puede(usuario, "obras", "editar", obra)


def usuarios_que_pueden(parte: str, accion: str, incluir=None, superusuarios=True):
    """Usuarios activos con `accion` en `parte` por alguno de sus roles activos (salvo que
    tengan permisos propios en esa parte: entonces cuentan esos), o superusuarios, en una sola
    consulta; `incluir` añade un usuario más (p. ej. el actual)."""
    from django.contrib.auth import get_user_model
    from django.db.models import Q

    from .models import PermisoUsuario

    if accion not in ACCIONES:
        raise ValueError(f"Acción desconocida: {accion}")
    propios = PermisoUsuario.objects.filter(parte=parte)
    por_rol = Q(**{
        "groups__rol__activo": True, "groups__rol__permisos__parte": parte,
        f"groups__rol__permisos__{accion}": True})  # fmt: skip
    por_rol &= ~Q(pk__in=propios.values("usuario"))
    por_usuario = Q(pk__in=propios.filter(**{accion: True}).values("usuario"))
    condicion = por_rol | por_usuario
    if superusuarios:
        condicion |= Q(is_superuser=True)
    if incluir:
        condicion |= Q(pk=incluir)
    return get_user_model().objects.filter(condicion, is_active=True).distinct()


def obras_visibles(usuario, consulta, campo: str = ""):
    """Filtra `consulta` (de obras, o de algo con `campo` hacia la obra) a las que el usuario
    puede ver: todas si algún rol le da «ver» en todas las obras; si solo tiene ámbito «solo las
    asignadas», las que tiene asignadas; si no, ninguna."""
    if not usuario.is_authenticated:
        return consulta.none()
    if usuario.is_superuser:
        return consulta
    ambitos = {p.ambito for p in _efectivos(usuario).partes.get("obras", ()) if p.ver}
    if not ambitos:
        return consulta.none()
    if any(a != "asignadas" for a in ambitos):
        return consulta
    prefijo = f"{campo}__" if campo else ""
    return consulta.filter(**{f"{prefijo}asignados": usuario}).distinct()


def solo_asignadas(usuario, parte: str, accion: str = "ver") -> bool:
    """¿Tiene `accion` en `parte` solo con el ámbito «solo las asignadas» (ningún rol se la da
    en todas las obras)?"""
    if not usuario.is_authenticated or usuario.is_superuser:
        return False
    ambitos = {p.ambito for p in _efectivos(usuario).partes.get(parte, ())
               if getattr(p, accion)}  # fmt: skip
    return bool(ambitos) and all(a == "asignadas" for a in ambitos)


def ve_todos_los_presupuestos(usuario) -> bool:
    """La lista de presupuestos y lo general del módulo (seguimiento, grupos de licitación):
    quien ve presupuestos en todas las obras. Con «solo las asignadas» (Jefe de obra) solo se
    abren los presupuestos de sus obras, desde la obra."""
    return puede(usuario, "presupuestos", "ver") and not solo_asignadas(usuario, "presupuestos")


def presupuestos_visibles(usuario, consulta, campo: str = ""):
    """Filtra `consulta` (de presupuestos, o de algo con `campo` hacia el presupuesto) a los que
    el usuario puede ver: todos, los de sus obras asignadas o ninguno."""
    if not puede(usuario, "presupuestos", "ver"):
        return consulta.none()
    if not solo_asignadas(usuario, "presupuestos"):
        return consulta
    prefijo = f"{campo}__" if campo else ""
    return consulta.filter(**{f"{prefijo}obra__asignados": usuario}).distinct()


def ve_presupuesto(usuario, presupuesto) -> bool:
    """¿Puede abrir este presupuesto? Con «solo las asignadas», si es de una obra suya."""
    if not puede(usuario, "presupuestos", "ver"):
        return False
    if not solo_asignadas(usuario, "presupuestos"):
        return True
    return presupuesto.obra_id is not None and puede(usuario, "presupuestos", "ver",
                                                     obra=presupuesto.obra)  # fmt: skip


def ve_todos_los_terceros(usuario) -> bool:
    """Todos los terceros y contactos (y sus altas e importaciones): quien ve terceros sin el
    ámbito «solo las asignadas». El Jefe de obra solo ve los de sus obras."""
    return puede(usuario, "terceros", "ver") and not solo_asignadas(usuario, "terceros")


def terceros_visibles(usuario, consulta, campo: str = ""):
    """Filtra `consulta` (de terceros, o de algo con `campo` hacia el tercero) a los que el
    usuario puede ver: todos o, con «solo las asignadas», los clientes de sus obras (cuando haya
    contratos y pedidos, también las subcontratas y proveedores de sus obras)."""
    if not puede(usuario, "terceros", "ver"):
        return consulta.none()
    if not solo_asignadas(usuario, "terceros"):
        return consulta
    from terceros.models import Tercero

    suyos = Tercero.objects.filter(obras__asignados=usuario).values("pk")
    return consulta.filter(**{f"{campo}__in" if campo else "pk__in": suyos})


def contactos_visibles(usuario, consulta):
    """Filtra una consulta de contactos: todos o, con «solo las asignadas», las personas de
    contacto de sus obras."""
    if not puede(usuario, "terceros", "ver"):
        return consulta.none()
    if not solo_asignadas(usuario, "terceros"):
        return consulta
    from terceros.models import Contacto

    return consulta.filter(pk__in=Contacto.objects.filter(obras__asignados=usuario).values("pk"))


def ve_tercero(usuario, tercero) -> bool:
    from terceros.models import Tercero

    return terceros_visibles(usuario, Tercero.objects.filter(pk=tercero.pk)).exists()


def ve_contacto(usuario, contacto) -> bool:
    from terceros.models import Contacto

    return contactos_visibles(usuario, Contacto.objects.filter(pk=contacto.pk)).exists()


# Partes cuyas pantallas sueltas (sin una obra) no abre quien solo tiene «solo las asignadas»:
# parte → función(request, kwargs) que da la obra de la página (None = no es de una obra).
# Cada app registra la suya en su AppConfig.ready().
OBRA_DE_PAGINA = {}


def obra_de_la_peticion(request, parte: str):
    """La obra de la página (OBRA_DE_PAGINA de la parte) o None; se calcula una vez."""
    cache = request.__dict__.setdefault("_obra_de_pagina", {})
    if parte not in cache:
        resolver = OBRA_DE_PAGINA.get(parte)
        coincidencia = getattr(request, "resolver_match", None)
        kwargs = coincidencia.kwargs if coincidencia else {}
        cache[parte] = resolver(request, kwargs) if resolver else None
    return cache[parte]


def ve_importes_en(request, parte: str) -> bool:
    """«Ver importes» en la página de la petición, con la obra de la página para su ámbito."""
    return puede(request.user, parte, "ver_importes", obra_de_la_peticion(request, parte))


def ve_margenes_en(request, parte: str) -> bool:
    """«Ver márgenes» en la página de la petición, con la obra de la página para su ámbito."""
    return puede_ver_margenes(request.user, parte, obra_de_la_peticion(request, parte))


# Partes que no dependen de la sección de trabajo: a quien solo ve estas no se le enseña el
# selector de sección de la barra (no filtraría nada)
PARTES_SIN_SECCION = {"mi_jornada"}


def usa_secciones(usuario) -> bool:
    """¿Ve alguna parte de la app en la que cuente la sección de trabajo?"""
    return any(puede_ver(usuario, parte) for parte in PARTES if parte not in PARTES_SIN_SECCION)


def gestiona_roles(usuario) -> bool:
    return puede(usuario, PARTE_ROLES, "editar")


def puede_ver_nominas(usuario) -> bool:
    """Nóminas individuales: permiso propio (del rol o del usuario), sin ámbito."""
    if not usuario.is_authenticated:
        return False
    return usuario.is_superuser or _efectivos(usuario).nominas


def puede_ver_margenes(usuario, parte: str, obra=None) -> bool:
    """Márgenes y beneficio de `parte`: hace falta poder ver esa parte (con su ámbito) y el
    permiso «ver márgenes» con un ámbito que admita la obra. Con márgenes «solo de las
    asignadas» y sin obra, solo si la propia parte es «solo las asignadas» (la página ya es de
    una obra suya); si no, no se enseñan."""
    if not usuario.is_authenticated:
        return False
    if usuario.is_superuser:
        return True
    if not puede(usuario, parte, "ver", obra):
        return False
    parte_asignadas = solo_asignadas(usuario, parte)
    return any(_en_ambito(a, usuario, obra, sin_obra=parte_asignadas)
               for a in _efectivos(usuario).margenes)  # fmt: skip


def obra_de(objeto):
    """Obra a la que pertenece `objeto` para aplicar el ámbito: la propia obra (si sabe decir
    a quién está asignada) o su atributo `obra`. None si no va ligado a ninguna."""
    if hasattr(objeto, "esta_asignada"):
        return objeto
    if hasattr(objeto, "obra_para_permisos"):
        return objeto.obra_para_permisos
    return getattr(objeto, "obra", None)


def puede_ver_historial(usuario, objeto) -> bool:
    """El historial de una ficha lo ve quien puede ver su parte (`parte_permisos` del modelo).
    El de los roles, como sus fichas, solo quien gestiona roles."""
    parte = getattr(objeto, "parte_permisos", None)
    if objeto is None or parte is None:
        return False
    if parte == PARTE_ROLES:
        return gestiona_roles(usuario)
    return puede(usuario, parte, "ver", obra=obra_de(objeto))


OCULTO = "(oculto)"


def campos_ocultos(usuario, objeto, modelo=None) -> dict:
    """Campos de `modelo` (por defecto, el de `objeto`) que el usuario no puede ver ni, por
    tanto, editar en `objeto`, con el permiso que le falta: {campo: permiso}.

    Regla general: lo que no puedes ver, no lo puedes editar. Se aplica en listas, fichas,
    formularios e historial (core/listas.py, core/formularios.py, core/historial.py):
    - `campos_importe` (importes y costes, p. ej. el coste hora) sin «ver importes» en su parte;
    - `campos_margen` (márgenes y beneficio) sin «ver márgenes» en su parte;
    - `campos_nominas` sin el permiso de nóminas.
    Sin usuario (p. ej. un formulario creado sin `usuario`) se ocultan todos.
    `objeto` puede ser el propio modelo (sin obra: para cabeceras y columnas de una lista).
    """
    es_modelo = isinstance(objeto, type)
    modelo = modelo or (objeto if es_modelo else type(objeto))
    declarados = [
        (getattr(modelo, "campos_importe", ()), "ver importes"),
        (getattr(modelo, "campos_margen", ()), "ver márgenes"),
        (getattr(modelo, "campos_nominas", ()), "nóminas"),
    ]
    if not any(campos for campos, _ in declarados):
        return {}
    parte = getattr(objeto, "parte_permisos", None)
    obra = None if es_modelo else obra_de(objeto)
    if usuario is None:
        ve = {"ver importes": False, "ver márgenes": False, "nóminas": False}
    else:
        ve = {
            "ver importes": puede(usuario, parte, "ver_importes", obra=obra),
            "ver márgenes": puede_ver_margenes(usuario, parte, obra=obra),
            "nóminas": puede_ver_nominas(usuario),
        }
    return {campo: permiso for campos, permiso in declarados if not ve[permiso] for campo in campos}


class ConPermiso(AccessMixin):
    """Mixin de vistas. `modulo` es obligatorio; `metodos_escritura` exigen nivel E.

    Sin login → pantalla de acceso. Con login pero sin permiso → 403.
    """

    modulo: str
    metodos_escritura = ("POST", "PUT", "PATCH", "DELETE")

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        necesita_editar = request.method in self.metodos_escritura
        permitido = (
            puede_editar(request.user, self.modulo)
            if necesita_editar
            else puede_ver(request.user, self.modulo)
        )
        if not permitido:
            raise PermissionDenied
        resolver = OBRA_DE_PAGINA.get(self.modulo)
        accion = "editar" if necesita_editar else "ver"
        if resolver is not None and solo_asignadas(request.user, self.modulo, accion):
            obra = obra_de_la_peticion(request, self.modulo)
            if obra is None or not puede(request.user, self.modulo, accion, obra=obra):
                raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class ConGestionRoles(AccessMixin):
    """Mixin de las pantallas de roles: solo para quien gestiona roles, también para ver."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not gestiona_roles(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)
