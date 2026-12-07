"""Datos inventados para los tests del servidor MCP: un banco propio con un recurso y una
partida con descompuesto, un banco externo y un presupuesto con capítulos y líneas."""

from datetime import date
from decimal import Decimal as D

import pytest
from django.contrib.auth.models import Group

from catalogos import servicios as catalogos
from catalogos.models import Banco, LineaDescompuesto, Partida, Recurso
from conector import tokens
from core.models import Rol
from presupuestos import servicios as presupuestos
from presupuestos.models import Presupuesto


@pytest.fixture
def usuario(django_user_model):
    """Fábrica: usuario("Gerencia") → usuario con ese rol (sin rol con None)."""

    def crear(rol=None, nombre=None):
        u = django_user_model.objects.create_user(nombre or f"mcp_{rol or 'sin_rol'}".replace(
            " ", "_"), password="x", first_name="Eva", last_name=rol or "Sin rol")  # fmt: skip
        if rol:
            u.groups.add(Group.objects.get(name=rol))
        return u

    return crear


@pytest.fixture
def token_de(usuario):
    """Fábrica: token_de("Gerencia") → (usuario, texto del token)."""

    def crear(rol="Gerencia", dias=90):
        u = usuario(rol)
        _, texto = tokens.crear(u, "Portátil", dias, u)
        return u, texto

    return crear


@pytest.fixture
def sin_importes():
    """Quita «ver importes» a Oficina técnica en el banco y en los presupuestos."""
    Rol.objects.get(nombre="Oficina técnica").permisos.filter(
        parte__in=["banco", "presupuestos"]).update(ver_importes=False)  # fmt: skip


@pytest.fixture
def banco(gerente):
    propio = catalogos.banco_propio()
    oficial = Recurso.objects.create(banco=propio, codigo="MO-OF", tipo=Recurso.MANO_OBRA,
                                     unidad="h", resumen="Oficial de primera",
                                     precio=D("21.50"), fecha_precio=date(2026, 1, 1))  # fmt: skip
    yeso = Recurso.objects.create(banco=propio, codigo="MT-YESO", tipo=Recurso.MATERIAL,
                                  unidad="kg", resumen="Yeso de construcción",
                                  precio=D("0.18"))  # fmt: skip
    enlucido = Partida.objects.create(
        banco=propio,
        codigo="REV-010",
        unidad="m2",
        resumen="Enlucido de yeso en paredes",
        texto="Enlucido de yeso a buena vista, maestreado.",
    )
    for orden, (recurso, rendimiento) in enumerate([(oficial, "0.25"), (yeso, "12")]):
        LineaDescompuesto.objects.create(partida=enlucido, orden=orden, recurso=recurso,
                                         rendimiento=D(rendimiento))  # fmt: skip
    catalogos.recalcular_precio(enlucido)
    externo = Banco.objects.create(nombre="Banco externo de ejemplo", clave="ejemplo")
    pintura = Partida.objects.create(
        banco=externo,
        codigo="PIN-100",
        unidad="m2",
        resumen="Pintura plástica en paredes",
        precio=D("7.20"),
    )
    enlucido.refresh_from_db()
    return {"propio": propio, "externo": externo, "oficial": oficial, "yeso": yeso,
            "enlucido": enlucido, "pintura": pintura}  # fmt: skip


@pytest.fixture
def presupuesto(gerente, nuevo_tercero, empresa):
    cliente = nuevo_tercero("Obras del Norte SL", es_cliente=True)
    p = presupuestos.crear_presupuesto(Presupuesto(cliente=cliente, tipo=Presupuesto.ESTUDIO,
                                                   obra_prevista_nombre="Reforma de oficinas"),
                                       gerente)  # fmt: skip
    version = p.version_actual
    revestimientos = presupuestos.nuevo_capitulo(version, gerente, codigo="01",
                                                 titulo="Revestimientos")  # fmt: skip
    presupuestos.nueva_linea(
        version,
        gerente,
        dentro_de=revestimientos,
        codigo="E01",
        resumen="Enlucido de yeso",
        unidad="m2",
        medicion_cliente=D("120.5"),
        precio_referencia=D("9.10"),
        descripcion_original="Enlucido de yeso en paredes interiores.",
    )
    pinturas = presupuestos.nuevo_capitulo(version, gerente, codigo="02", titulo="Pinturas")
    presupuestos.nueva_linea(
        version,
        gerente,
        dentro_de=pinturas,
        codigo="P01",
        resumen="Pintura plástica",
        unidad="m2",
        medicion_cliente=D("300"),
    )
    return p


@pytest.fixture
def mcp_con_la_conexion_del_test(db, monkeypatch):
    """El SDK ejecuta cada herramienta en un hilo, que tendría otra conexión a la base de datos
    y no vería los datos del test (que no se confirman). Aquí el hilo usa la conexión del test
    (como los servidores en vivo de Django) y no la cierra."""
    from django.db import connections

    from conector import servidor

    conexion = connections["default"]  # la del test, tomada en su hilo (no en el del bucle)

    async def en_hilo(funcion):
        import anyio.to_thread

        conexion.inc_thread_sharing()

        def con_la_conexion():
            connections["default"] = conexion
            return funcion()

        try:
            return await anyio.to_thread.run_sync(con_la_conexion)
        finally:
            conexion.dec_thread_sharing()

    monkeypatch.setattr(servidor, "en_hilo", en_hilo)
    monkeypatch.setattr(servidor, "cerrar_conexiones", lambda: None)
