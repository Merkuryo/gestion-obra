"""Servidor MCP para el asistente de IA del usuario.

    python manage.py servidor_mcp               # stdio (aplicaciones de escritorio y de terminal)
    python manage.py servidor_mcp --comprobar   # arranca, reconoce el token y sale
    python manage.py servidor_mcp --http        # Streamable HTTP en 127.0.0.1:8001

Por stdio, el token va en la variable de entorno GESTION_OBRA_TOKEN (nunca como argumento:
quedaría en la lista de procesos). La salida estándar es del protocolo: los avisos van a la
salida de errores. Por HTTP, cada petición lleva `Authorization: Bearer <token>`.
"""

import os
import re
import sys

import anyio
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from conector import tokens
from conector.servidor import crear_servidor

VARIABLE = "GESTION_OBRA_TOKEN"


class Command(BaseCommand):
    help = "Servidor MCP para conectar el asistente de IA del usuario (stdio, o HTTP con --http)."

    def add_arguments(self, parser):
        parser.add_argument("--comprobar", action="store_true",
                            help="Arranca el servidor, comprueba el token y sale.")  # fmt: skip
        parser.add_argument("--http", action="store_true", help="Streamable HTTP en vez de stdio.")
        parser.add_argument(
            "--host",
            default="127.0.0.1",
            help="Dirección para HTTP (por defecto, solo este equipo).",
        )
        parser.add_argument("--puerto", type=int, default=8001)
        parser.add_argument(
            "--url-publica",
            default="",
            help="URL por la que se llega al servidor HTTP desde fuera.",
        )

    def handle(self, *args, **opciones):
        if opciones["http"]:
            return self._http(opciones)
        texto = os.environ.get(VARIABLE, "")
        if opciones["comprobar"]:
            return self._comprobar(texto)
        try:
            tokens.comprobar(texto)
        except tokens.TokenNoValido as error:
            # Arranca igual: cada llamada devolverá el motivo al asistente
            sys.stderr.write(f"Aviso: {error}\n")
        crear_servidor(texto).run(transport="stdio")

    def _comprobar(self, texto):
        """Lo mismo que hace el asistente al conectar: arrancar el servidor, pedir las herramientas
        y llamar a quien_soy. No enseña el token."""
        from mcp import Client

        async def probar():
            async with Client(crear_servidor(texto)) as cliente:
                lista = await cliente.list_tools()
                resultado = await cliente.call_tool("quien_soy", {})
                return lista.tools, resultado

        herramientas, resultado = anyio.run(probar)
        if resultado.is_error:
            mensaje = " ".join(getattr(c, "text", "") for c in resultado.content)
            mensaje = re.sub(r"^Error executing tool \w+: ", "", mensaje)
            raise CommandError(f"El servidor arranca ({len(herramientas)} herramientas), pero "
                               f"el token no vale: {mensaje}")  # fmt: skip
        token = tokens.comprobar(texto)
        caduca = (
            timezone.localtime(token.caduca_en).strftime("%d/%m/%Y")
            if token.caduca_en
            else "sin caducidad"
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Servidor MCP listo: {len(herramientas)} herramientas. Token «{token.nombre}» "
                f"({token.prefijo}…) de {token.usuario.get_username()}, válido hasta: {caduca}."
            )
        )

    def _http(self, opciones):
        import uvicorn
        from mcp.server.transport_security import TransportSecuritySettings

        host, puerto = opciones["host"], opciones["puerto"]
        if host not in ("127.0.0.1", "localhost"):
            sys.stderr.write("Aviso: el servidor HTTP escucha fuera de este equipo. Publícalo "
                             "solo detrás de HTTPS.\n")  # fmt: skip
        url = opciones["url_publica"] or f"http://{host}:{puerto}"
        hosts = [f"{host}:{puerto}", f"127.0.0.1:{puerto}", f"localhost:{puerto}"]
        if opciones["url_publica"]:
            hosts.append(url.split("://", 1)[-1].split("/", 1)[0])
        app = crear_servidor(url_publica=url).streamable_http_app(
            stateless_http=True, json_response=True, host=host,
            transport_security=TransportSecuritySettings(allowed_hosts=hosts),
        )  # fmt: skip
        uvicorn.run(app, host=host, port=puerto, log_level="warning")
