"""El servidor MCP por el protocolo (cliente del SDK en el mismo proceso): token en cada
llamada, revocado o caducado, permisos, registro de llamadas, el comando de comprobación y
el 401 del transporte HTTP.

El SDK ejecuta cada herramienta en un hilo: aquí ese hilo usa la conexión del test
(`mcp_con_la_conexion_del_test`, en conftest.py)."""

import json
from datetime import timedelta

import anyio
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from mcp import Client

from conector import tokens
from conector.models import LlamadaMCP, TokenPersonal
from conector.servidor import VerificadorTokens, crear_servidor

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("mcp_con_la_conexion_del_test")]


def _llamar(texto, herramienta, argumentos=None):
    async def probar():
        async with Client(crear_servidor(texto)) as cliente:
            return await cliente.call_tool(herramienta, argumentos or {})

    resultado = anyio.run(probar)
    texto_resultado = " ".join(getattr(c, "text", "") for c in resultado.content)
    return resultado.is_error, texto_resultado


def _datos(texto, herramienta, argumentos=None):
    error, salida = _llamar(texto, herramienta, argumentos)
    assert not error, salida
    return json.loads(salida)


def test_lista_de_herramientas_con_descripcion_y_solo_lectura(token_de):
    _, texto = token_de()

    async def listar():
        async with Client(crear_servidor(texto)) as cliente:
            return (await cliente.list_tools()).tools

    herramientas = {t.name: t for t in anyio.run(listar)}
    assert {"quien_soy", "buscar_partidas", "ver_partida", "buscar_recursos", "ver_recurso",
            "listar_presupuestos", "ver_presupuesto", "ver_lineas", "ver_linea",
            "ver_parametros_coste"} <= set(herramientas)  # fmt: skip
    lectura = herramientas["buscar_partidas"]
    assert lectura.annotations.read_only_hint and "banco propio" in lectura.description
    assert "bancos" in lectura.input_schema["properties"]


def test_actua_como_el_usuario_del_token_y_lo_registra(token_de, banco):
    usuario, texto = token_de("Gerencia")
    assert _datos(texto, "quien_soy")["usuario"] == "Eva Gerencia"
    datos = _datos(texto, "buscar_partidas", {"texto": "enlucido"})
    assert [p["codigo"] for p in datos["partidas"]] == ["REV-010"]
    llamadas = list(LlamadaMCP.objects.order_by("pk"))
    assert [(ll.herramienta, ll.resultado, ll.usuario) for ll in llamadas] == [
        ("quien_soy", "bien", usuario), ("buscar_partidas", "bien", usuario)]  # fmt: skip
    assert llamadas[1].argumentos == '{"texto": "enlucido", "bancos": "todos", "pagina": 1}'
    assert texto not in llamadas[1].argumentos
    assert TokenPersonal.objects.get().ultimo_uso is not None


def test_sin_permiso_la_llamada_se_deniega_y_se_registra(token_de, banco):
    _, texto = token_de("Encargado")
    error, mensaje = _llamar(texto, "buscar_partidas", {"texto": "yeso"})
    assert error and "Tu usuario no puede ver el banco de precios." in mensaje
    llamada = LlamadaMCP.objects.get()
    assert (llamada.resultado, llamada.mensaje) == (
        "denegada", "Tu usuario no puede ver el banco de precios.")  # fmt: skip


def test_token_revocado_caducado_o_de_un_usuario_de_baja(token_de, banco):
    usuario, texto = token_de()
    token = TokenPersonal.objects.get()
    tokens.revocar(token, usuario)
    error, mensaje = _llamar(texto, "buscar_partidas")
    assert error and "El token está revocado" in mensaje
    assert LlamadaMCP.objects.get().token == token  # queda en el registro, con su token

    otro, texto = token_de("Oficina técnica")
    TokenPersonal.objects.filter(usuario=otro).update(caduca_en=timezone.now()
                                                      - timedelta(minutes=1))  # fmt: skip
    assert "El token ha caducado" in _llamar(texto, "quien_soy")[1]

    tercero, texto = token_de("Administración")
    tercero.is_active = False
    tercero.save()
    assert "dado de baja" in _llamar(texto, "quien_soy")[1]
    assert "El token no es válido." in _llamar("go_inventado", "quien_soy")[1]
    assert "Falta el token" in _llamar("", "quien_soy")[1]
    assert LlamadaMCP.objects.filter(resultado="denegada").count() == 5


def test_error_de_datos_y_error_interno(token_de, banco, monkeypatch):
    _, texto = token_de()
    error, mensaje = _llamar(texto, "ver_partida", {"id": 999999})
    assert error and "No existe ninguna partida con id 999999." in mensaje

    from conector import herramientas

    def falla(*args, **kwargs):
        raise RuntimeError("detalle interno que no debe salir")

    monkeypatch.setattr(herramientas, "ver_recurso", falla)
    error, mensaje = _llamar(texto, "ver_recurso", {"id": banco["oficial"].pk})
    assert error and "Error interno de la app" in mensaje and "detalle interno" not in mensaje
    assert list(LlamadaMCP.objects.order_by("pk").values_list("resultado", flat=True)) == [
        "error", "error"]  # fmt: skip


def test_comprobar_el_servidor_y_el_token_sin_ensenarlo(token_de, monkeypatch, capsys):
    _, texto = token_de()
    monkeypatch.setenv("GESTION_OBRA_TOKEN", texto)
    call_command("servidor_mcp", "--comprobar")
    salida = capsys.readouterr().out
    assert "Servidor MCP listo: 10 herramientas. Token «Portátil» (go_" in salida
    assert "de mcp_Gerencia" in salida and texto not in salida
    monkeypatch.setenv("GESTION_OBRA_TOKEN", "go_inventado")
    with pytest.raises(CommandError, match="el token no vale: El token no es válido."):
        call_command("servidor_mcp", "--comprobar")


def test_http_sin_token_valido_responde_401(token_de):
    _, texto = token_de()
    app = crear_servidor(None).streamable_http_app(stateless_http=True, json_response=True)

    async def peticion(cabeceras):
        respuesta = {}

        async def recibir():
            return {"type": "http.request", "body": b"{}", "more_body": False}

        async def enviar(mensaje):
            if mensaje["type"] == "http.response.start":
                respuesta["estado"] = mensaje["status"]

        alcance = {"type": "http", "method": "POST", "path": "/mcp", "raw_path": b"/mcp",
                   "query_string": b"", "headers": [(b"host", b"127.0.0.1:8001"),
                                                    (b"content-type", b"application/json"),
                                                    *cabeceras],
                   "scheme": "http", "server": ("127.0.0.1", 8001), "client": ("127.0.0.1", 1),
                   "root_path": "", "http_version": "1.1"}  # fmt: skip
        await app(alcance, recibir, enviar)
        return respuesta["estado"]

    assert anyio.run(peticion, []) == 401
    assert anyio.run(peticion, [(b"authorization", b"Bearer go_inventado")]) == 401
    # con un token válido, el verificador lo da por bueno (con su usuario)
    acceso = anyio.run(VerificadorTokens().verify_token, texto)
    assert acceso is not None and acceso.subject == str(TokenPersonal.objects.get().usuario_id)
    tokens.revocar(TokenPersonal.objects.get(), None)
    assert anyio.run(VerificadorTokens().verify_token, texto) is None
