"""Roles y permisos configurables desde Ajustes → Usuarios y roles: por rol y por usuario
concreto, con el ámbito de importes y de márgenes, sin que nada dependa del nombre del rol."""

import re
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import Client

from core import servicios
from core.models import PermisosPropiosUsuario, PermisoUsuario, Rol
from core.permisos import (
    ACCIONES,
    PARTES,
    gestiona_roles,
    olvidar_permisos,
    puede,
    puede_ver_margenes,
)
from core.roles import ROLES
from presupuestos import estados, valoracion
from presupuestos import servicios as presupuestos
from presupuestos.tests.conftest import cliente, nuevo_presupuesto  # noqa: F401

pytestmark = pytest.mark.django_db
D = Decimal
MARCA_MARGEN = "sobre el coste"  # la fila «Margen» de los resultados


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    monkeypatch.setattr(valoracion, "coste_hora_vigente", lambda: (D("23.6250"), "calculado"))


@pytest.fixture
def gerente(usuario_con_rol):
    return usuario_con_rol("Gerencia")


def _entrar(usuario):
    c = Client()
    c.force_login(usuario)
    return c


def _con_obra(nuevo_presupuesto, gerente, nombre):  # noqa: F811
    from obras import servicios as obras

    p = nuevo_presupuesto()
    linea = presupuestos.nueva_linea(p.version_actual, gerente, resumen="Paredes", unidad="ud",
                                     medicion_cliente=D("10"))  # fmt: skip
    linea.precio_mo_ud = D("2.00")
    valoracion.guardar_valoracion(linea, gerente, [valoracion.DatosRecurso(
        tipo="material", descripcion="Material", consumo=D("1"), precio=D("3.00"),
        unidad="ud")])  # fmt: skip
    estados.enviar(p, gerente)
    return p, obras.aceptar_presupuesto(p, obras.DatosAlta(nombre=nombre), gerente)


def _ve_margen(cliente_http, presupuesto):
    respuesta = cliente_http.get(f"/presupuestos/{presupuesto.pk}/resultados/")
    return respuesta.status_code == 200 and MARCA_MARGEN in respuesta.content.decode()


def _datos_rol(rol, **cambios):
    """POST de la ficha del rol tal como está, con `cambios` en sus campos."""
    datos = {"nombre": rol.nombre, "descripcion": rol.descripcion,
             "usuarios": list(rol.grupo.user_set.values_list("pk", flat=True)),
             "ambito_margenes": rol.ambito_margenes}  # fmt: skip
    for campo in ("activo", "ver_nominas", "ver_margenes"):
        if getattr(rol, campo):
            datos[campo] = "on"
    for parte, permiso in servicios.permisos_de(rol).items():
        for accion in ACCIONES:
            if permiso[accion]:
                datos[f"{parte}__{accion}"] = "on"
        datos[f"{parte}__ambito"] = permiso["ambito"]
        datos[f"{parte}__ambito_importes"] = permiso["ambito_importes"]
    for parte in PARTES:
        datos.setdefault(f"{parte}__ambito", "todas")
        datos.setdefault(f"{parte}__ambito_importes", "todas")
    for campo, valor in cambios.items():
        if valor is False:
            datos.pop(campo, None)
        else:
            datos[campo] = "on" if valor is True else valor
    return datos


def _datos_usuario(usuario, roles=None, partes=None, **propios):
    """POST de la ficha del usuario: sus roles, márgenes y nóminas, y las partes personalizadas
    (`partes`: {parte: ([acciones], ámbito, ámbito de importes)})."""
    roles = roles if roles is not None else Rol.objects.filter(grupo__user=usuario)
    datos = {"roles": [r.pk for r in roles], "ver_margenes": "", "ambito_margenes": "todas",
             "ver_nominas": "", **propios}  # fmt: skip
    for parte in PARTES:
        datos[f"{parte}__ambito"] = "todas"
        datos[f"{parte}__ambito_importes"] = "todas"
    for parte, (acciones, ambito, ambito_importes) in (partes or {}).items():
        datos[f"{parte}__personalizar"] = "on"
        datos[f"{parte}__ambito"] = ambito
        datos[f"{parte}__ambito_importes"] = ambito_importes
        for accion in acciones:
            datos[f"{parte}__{accion}"] = "on"
    return datos


# ── Prueba 10 desde la pantalla, sin tocar código ──────────────────────────────


def test_quitar_y_devolver_los_margenes_al_jefe_de_obra_desde_el_rol(
    nuevo_presupuesto,  # noqa: F811
    gerente,
    usuario_con_rol,
):
    suyo, obra = _con_obra(nuevo_presupuesto, gerente, "Obra Demo Suya")
    jefe = usuario_con_rol("Jefe de obra")
    obra.asignados.add(jefe)
    pantalla, jefe_http = _entrar(gerente), _entrar(jefe)
    rol = Rol.objects.get(nombre="Jefe de obra")
    assert _ve_margen(jefe_http, suyo)

    r = pantalla.post(f"/ajustes/roles/{rol.pk}/", _datos_rol(rol, ver_margenes=False))
    assert r.status_code == 302
    assert not _ve_margen(jefe_http, suyo)
    assert jefe_http.get(f"/presupuestos/{suyo.pk}/resultados/").status_code == 200

    rol.refresh_from_db()
    pantalla.post(f"/ajustes/roles/{rol.pk}/", _datos_rol(rol, ver_margenes=True))
    assert _ve_margen(jefe_http, suyo)


def test_quitar_y_devolver_los_margenes_a_un_jefe_de_obra_concreto(
    nuevo_presupuesto,  # noqa: F811
    gerente,
    usuario_con_rol,
    django_user_model,
):
    suyo, obra = _con_obra(nuevo_presupuesto, gerente, "Obra Demo Suya")
    jefe = usuario_con_rol("Jefe de obra")
    otro = django_user_model.objects.create_user("otro_jefe", password="x")
    otro.groups.add(Rol.objects.get(nombre="Jefe de obra").grupo)
    obra.asignados.add(jefe, otro)
    pantalla = _entrar(gerente)

    r = pantalla.post(f"/ajustes/usuarios/{jefe.pk}/", _datos_usuario(jefe, ver_margenes="no"))
    assert r.status_code == 302
    assert not _ve_margen(_entrar(jefe), suyo)
    assert _ve_margen(_entrar(otro), suyo)  # el rol no cambia: el otro jefe sigue viéndolos
    assert PermisosPropiosUsuario.objects.get(usuario=jefe).history.count() == 1

    pantalla.post(f"/ajustes/usuarios/{jefe.pk}/", _datos_usuario(jefe))  # según sus roles
    assert _ve_margen(_entrar(jefe), suyo)


# ── Ámbitos de márgenes e importes ─────────────────────────────────────────────


def test_margenes_solo_de_las_asignadas_en_un_rol_que_ve_todos_los_presupuestos(
    nuevo_presupuesto,  # noqa: F811
    gerente,
    usuario_con_rol,
):
    suyo, obra = _con_obra(nuevo_presupuesto, gerente, "Obra Demo Suya")
    otro, _ = _con_obra(nuevo_presupuesto, gerente, "Obra Demo Otra")
    sin_obra = nuevo_presupuesto()
    tecnico = usuario_con_rol("Oficina técnica")
    obra.asignados.add(tecnico)
    rol = Rol.objects.get(nombre="Oficina técnica")
    _entrar(gerente).post(f"/ajustes/roles/{rol.pk}/",
                          _datos_rol(rol, ambito_margenes="asignadas"))  # fmt: skip
    http = _entrar(tecnico)
    assert _ve_margen(http, suyo)
    assert not _ve_margen(http, otro)
    assert http.get(f"/presupuestos/{otro.pk}/resultados/").status_code == 200  # lo ve, sin margen
    assert not puede_ver_margenes(tecnico, "presupuestos", obra=None)
    assert not puede_ver_margenes(tecnico, "presupuestos", sin_obra.obra)


def test_importes_solo_de_las_asignadas(nuevo_presupuesto, gerente, usuario_con_rol):  # noqa: F811
    suyo, obra = _con_obra(nuevo_presupuesto, gerente, "Obra Demo Suya")
    otro, otra = _con_obra(nuevo_presupuesto, gerente, "Obra Demo Otra")
    tecnico = usuario_con_rol("Oficina técnica")
    obra.asignados.add(tecnico)
    rol = Rol.objects.get(nombre="Oficina técnica")
    _entrar(gerente).post(f"/ajustes/roles/{rol.pk}/",
                          _datos_rol(rol, presupuestos__ambito_importes="asignadas"))  # fmt: skip
    olvidar_permisos(tecnico)
    assert puede(tecnico, "presupuestos", "ver_importes", obra)
    assert not puede(tecnico, "presupuestos", "ver_importes", otra)
    assert puede(tecnico, "presupuestos", "ver", otra)
    http = _entrar(tecnico)
    assert http.get(f"/presupuestos/{suyo.pk}/parametros/").status_code == 200
    assert http.get(f"/presupuestos/{otro.pk}/parametros/").status_code == 403


# ── Permisos de un usuario concreto ────────────────────────────────────────────


def test_personalizar_una_parte_sustituye_a_sus_roles(gerente, usuario_con_rol):
    tecnico = usuario_con_rol("Oficina técnica")
    assert puede(tecnico, "presupuestos", "editar")
    r = _entrar(gerente).post(f"/ajustes/usuarios/{tecnico.pk}/", _datos_usuario(
        tecnico, partes={"presupuestos": (["ver"], "todas", "todas"),
                         "terceros": ([], "todas", "todas")}))  # fmt: skip
    assert r.status_code == 302
    olvidar_permisos(tecnico)
    assert puede(tecnico, "presupuestos", "ver") and not puede(tecnico, "presupuestos", "editar")
    assert not puede(tecnico, "terceros", "ver")  # personalizada sin casillas = sin acceso
    assert puede(tecnico, "banco", "editar")  # lo demás sigue a su rol
    assert _entrar(tecnico).get("/terceros/").status_code == 403
    # quitar la personalización devuelve lo del rol
    _entrar(gerente).post(f"/ajustes/usuarios/{tecnico.pk}/", _datos_usuario(tecnico))
    olvidar_permisos(tecnico)
    assert puede(tecnico, "presupuestos", "editar") and puede(tecnico, "terceros", "ver")
    assert not PermisoUsuario.objects.filter(usuario=tecnico).exists()


def test_cambiar_los_roles_de_un_usuario_desde_su_ficha(gerente, usuario_con_rol):
    admin = usuario_con_rol("Administración")
    roles = Rol.objects.filter(nombre__in=["Administración", "Oficina técnica"])
    _entrar(gerente).post(f"/ajustes/usuarios/{admin.pk}/", _datos_usuario(admin, roles=roles))
    assert set(Rol.objects.filter(grupo__user=admin)) == set(roles)
    rol = Rol.objects.get(nombre="Oficina técnica")
    assert "Usuarios: entran u_Administración" in rol.history.first().history_change_reason


def test_dar_usuarios_y_roles_a_administracion(gerente, usuario_con_rol):
    admin = usuario_con_rol("Administración")
    assert _entrar(admin).get("/ajustes/usuarios/").status_code == 403
    _entrar(gerente).post(f"/ajustes/usuarios/{admin.pk}/", _datos_usuario(
        admin, partes={"roles": (["ver", "editar"], "todas", "todas")}))  # fmt: skip
    olvidar_permisos(admin)
    assert gestiona_roles(admin)
    http = _entrar(admin)
    assert http.get("/ajustes/usuarios/").status_code == 200
    assert http.get(f"/ajustes/usuarios/{gerente.pk}/").status_code == 200


def test_pantallas_de_usuarios(gerente, usuario_con_rol):
    jefe = usuario_con_rol("Jefe de obra")
    http = _entrar(gerente)
    html = http.get("/ajustes/usuarios/").content.decode()
    assert jefe.username in html and "Jefe de obra" in html
    html = http.get(f"/ajustes/usuarios/{jefe.pk}/").content.decode()
    for texto in (
        "Personalizar",
        "Por sus roles",
        "Ámbito de importes",
        "Ver márgenes y beneficio",
        "Ámbito de los márgenes",
        "Ver nóminas individuales",
        "solo las asignadas",
    ):
        assert texto in html, texto
    assert 'href="/ajustes/usuarios/"' in http.get("/ajustes/empresa/").content.decode()
    for rol in ("Administración", "Oficina técnica", "Encargado"):
        assert _entrar(usuario_con_rol(rol)).get("/ajustes/usuarios/").status_code == 403
    assert _entrar(jefe).get("/ajustes/usuarios/").status_code == 403


# ── Salvaguarda ────────────────────────────────────────────────────────────────


def test_nadie_se_quita_a_si_mismo_usuarios_y_roles_desde_su_ficha(gerente):
    r = _entrar(gerente).post(f"/ajustes/usuarios/{gerente.pk}/", _datos_usuario(
        gerente, partes={"roles": ([], "todas", "todas")}))  # fmt: skip
    assert r.status_code == 200 and "a ti mismo" in r.content.decode()
    assert not PermisoUsuario.objects.filter(usuario=gerente).exists()
    olvidar_permisos(gerente)
    assert gestiona_roles(gerente)


def test_no_se_deja_la_empresa_sin_nadie_que_gestione(gerente, django_user_model):
    root = django_user_model.objects.create_superuser("root_prueba", password="x")
    with pytest.raises(ValidationError, match="al menos un usuario activo"):
        servicios.guardar_permisos_usuario(gerente, set(), {}, {}, root)
    assert gerente.groups.filter(name="Gerencia").exists()
    with pytest.raises(ValidationError, match="al menos un usuario activo"):
        gerencia = Rol.objects.get(nombre="Gerencia")
        servicios.guardar_rol(gerencia, servicios.permisos_de(gerencia), set(), root)
    # con otro gestor, sí
    otro = django_user_model.objects.create_user("otra_gerente", password="x")
    servicios.guardar_permisos_usuario(otro, {Rol.objects.get(nombre="Gerencia")}, {}, {}, root)
    servicios.guardar_permisos_usuario(gerente, set(), {}, {}, root)
    olvidar_permisos(gerente)
    assert not gestiona_roles(gerente)


# ── Ningún permiso depende del nombre del rol ──────────────────────────────────


def test_ningun_permiso_depende_del_nombre_del_rol():
    """Fuera de las plantillas (core/roles.py), las migraciones, la demo y los tests, ningún
    código de la app escribe el nombre de un rol de serie: todo sale de la plantilla guardada."""
    raiz = Path(settings.BASE_DIR)
    # terceros: cargos sugeridos (texto); presupuestos: la pestaña «Administración» (horas por
    # administración en la oferta), no el rol
    permitidos = {"core/roles.py", "terceros/models.py", "presupuestos/formularios.py"}
    nombres = "|".join(re.escape(n) for n in ROLES)
    patron = re.compile(rf"[\"']({nombres})[\"']")
    encontrados = []
    for fichero in raiz.rglob("*.py"):
        relativo = fichero.relative_to(raiz).as_posix()
        partes = relativo.split("/")
        if (partes[0].startswith(".") or partes[0] in {"demo", "config", "node_modules"}
                or "tests" in partes or "migrations" in partes or relativo in permitidos
                or relativo == "conftest.py"):  # fmt: skip
            continue
        if patron.search(fichero.read_text(encoding="utf-8")):
            encontrados.append(relativo)
    assert encontrados == []
