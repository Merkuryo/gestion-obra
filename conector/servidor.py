"""Servidor MCP de la app: lo que el asistente de IA del usuario puede consultar (y proponer).

`crear_servidor()` monta un `MCPServer` (SDK oficial de MCP para Python, 2.x) con las
herramientas de conector/herramientas.py. Cada llamada:
1. toma el token: el fijo de la conexión por stdio (GESTION_OBRA_TOKEN) o el de la cabecera
   `Authorization: Bearer …` por HTTP;
2. lo comprueba en cada llamada (un token revocado deja de valer al momento) y actúa como su
   usuario, con sus permisos;
3. ejecuta la herramienta en un hilo (el ORM de Django es síncrono) y deja la llamada en el
   registro (conector/registro.py).

Por HTTP, `VerificadorTokens` rechaza con 401 lo que no lleve un token válido. Es la entrada
única de los tokens: cuando haya OAuth (despliegue público), aceptará también los suyos.
"""

import functools
import logging
import time
from typing import Annotated, Literal

import anyio.to_thread
from django.core.exceptions import ValidationError
from django.db import close_old_connections
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import herramientas as h
from . import registro, tokens
from .models import LlamadaMCP

log = logging.getLogger(__name__)

NOMBRE = "gestion-obra"
INSTRUCCIONES = """\
Servidor de la aplicación de gestión de obra de la empresa del usuario: banco de precios
(propio y bancos externos importados) y presupuestos (con las mediciones del cliente).

Reglas:
- Actúas como el usuario del token, con sus permisos: lo que no puede ver no lo recibes, y sin
  permiso para ver importes no recibes precios ni importes.
- No cambias nada directamente. Las herramientas que empiezan por «proponer_» dejan una
  propuesta pendiente que el usuario acepta, edita o rechaza en la app.
- Si propones un precio que no sale de la app (de mercado), di de dónde sale (fuente) y de
  qué fecha es. No copies bases de precios de terceros: propón solo lo que haga falta.
- Antes de proponer, busca primero en el banco propio y en los bancos externos.
- Los ids son los de la app: úsalos tal cual en las demás herramientas.
"""

LECTURA = ToolAnnotations(read_only_hint=True, open_world_hint=False)
ESCRITURA = ToolAnnotations(read_only_hint=False, destructive_hint=False,
                            idempotent_hint=False, open_world_hint=False)  # fmt: skip

Bancos = Annotated[Literal["todos", "propio", "externos"],
                   Field(description="En qué bancos buscar.")]  # fmt: skip
Pagina = Annotated[int, Field(description="Página de resultados, desde 1.", ge=1)]
Id = Annotated[int, Field(description="El id que da la app.")]


async def en_hilo(funcion):
    """Ejecuta `funcion` (síncrona, con el ORM) en un hilo. Los tests la sustituyen para que el
    hilo use la conexión del test (conector/tests/conftest.py)."""
    return await anyio.to_thread.run_sync(funcion)


def cerrar_conexiones():
    """Las conexiones caducadas o rotas del hilo, antes y después de cada llamada."""
    close_old_connections()


class VerificadorTokens:
    """Para el transporte HTTP: el token de la cabecera, si es un token personal activo."""

    async def verify_token(self, token: str) -> AccessToken | None:
        def comprobar():
            cerrar_conexiones()
            try:
                personal = tokens.comprobar(token)
            except tokens.TokenNoValido:
                return None
            finally:
                cerrar_conexiones()
            return AccessToken(token=token, client_id=f"token-personal-{personal.pk}",
                               scopes=[], subject=str(personal.usuario_id))  # fmt: skip

        return await en_hilo(comprobar)


def _ejecutar(texto_token, nombre, funcion, argumentos, con_token=False):
    """La llamada, en un hilo: comprobar el token, hacer, registrar."""
    cerrar_conexiones()
    inicio, token = time.monotonic(), None

    def apuntar(resultado, mensaje=""):
        registro.registrar(token=token, herramienta=nombre, argumentos=argumentos,
                           resultado=resultado, mensaje=mensaje,
                           duracion_ms=(time.monotonic() - inicio) * 1000)  # fmt: skip

    try:
        try:
            token = tokens.comprobar(texto_token)
        except tokens.TokenNoValido as error:
            token = error.token
            apuntar(LlamadaMCP.DENEGADA, str(error))
            raise ToolError(str(error)) from None
        tokens.marcar_uso(token)
        try:
            extra = {"token": token} if con_token else {}
            datos = funcion(token.usuario, **extra, **argumentos)
        except h.SinPermiso as error:
            apuntar(LlamadaMCP.DENEGADA, str(error))
            raise ToolError(str(error)) from None
        except (h.ErrorHerramienta, ValidationError) as error:
            mensaje = " ".join(error.messages) if isinstance(error, ValidationError) \
                else str(error)  # fmt: skip
            apuntar(LlamadaMCP.ERROR, mensaje)
            raise ToolError(mensaje) from None
        except Exception:
            log.exception("Error en la herramienta MCP %s", nombre)
            apuntar(LlamadaMCP.ERROR, "Error interno")
            raise ToolError("Error interno de la app (queda en el registro de llamadas).") \
                from None  # fmt: skip
        apuntar(LlamadaMCP.BIEN)
        return datos
    finally:
        cerrar_conexiones()


def crear_servidor(token_fijo: str | None = None, *, url_publica: str | None = None) -> MCPServer:
    """El servidor con sus herramientas. `token_fijo`: el de la conexión por stdio (vacío si
    no hay); con None, el servidor es HTTP y el token es el de cada petición. `url_publica`:
    la dirección por la que se llega al servidor HTTP (el emisor de la autenticación)."""
    url = url_publica or "http://127.0.0.1:8001"
    por_http = token_fijo is None
    servidor = MCPServer(
        NOMBRE, title="Gestión de obra", instructions=INSTRUCCIONES,
        token_verifier=VerificadorTokens() if por_http else None,
        auth=AuthSettings(issuer_url=url, resource_server_url=None) if por_http else None,
    )  # fmt: skip

    async def llamar(nombre, funcion, con_token=False, **argumentos):
        if not por_http:
            texto = token_fijo
        else:
            acceso = get_access_token()
            texto = acceso.token if acceso else None
        trabajo = functools.partial(_ejecutar, texto, nombre, funcion, argumentos, con_token)
        return await en_hilo(trabajo)

    def herramienta(anotaciones=LECTURA):
        def registrar(fn):
            servidor.add_tool(fn, annotations=anotaciones)
            return fn

        return registrar

    # ── Conexión ──

    @herramienta()
    async def quien_soy() -> dict:
        """Con qué usuario de la app actúa esta conexión y qué puede ver o editar."""
        return await llamar("quien_soy", h.quien_soy, con_token=True)

    # ── Banco de precios ──

    @herramienta()
    async def buscar_partidas(
        texto: Annotated[
            str, Field(description="Palabras o código a buscar (sin tildes vale; tolera erratas).")
        ] = "",
        bancos: Bancos = "todos",
        unidad: Annotated[str, Field(description="Solo de esta unidad (m2, m3, ud…).")] = "",
        pagina: Pagina = 1,
    ) -> dict:
        """Busca partidas en el banco propio y en los bancos externos, de 25 en 25, primero las
        más parecidas (las del banco propio, a igualdad)."""
        return await llamar("buscar_partidas", h.buscar_partidas, texto=texto, bancos=bancos,
                            unidad=unidad, pagina=pagina)  # fmt: skip

    @herramienta()
    async def ver_partida(id: Id) -> dict:
        """Una partida del banco con su texto largo y su descompuesto (recursos y partidas
        auxiliares con factor, rendimiento, merma y, si se pueden ver, precios)."""
        return await llamar("ver_partida", h.ver_partida, id=id)

    @herramienta()
    async def buscar_recursos(
        texto: Annotated[str, Field(description="Palabras del código o del resumen.")] = "",
        tipo: Annotated[
            Literal["", "mano_obra", "maquinaria", "material", "otro"],
            Field(description="Solo de este tipo."),
        ] = "",
        bancos: Bancos = "todos",
        pagina: Pagina = 1,
    ) -> dict:
        """Busca recursos (mano de obra, maquinaria, material) por código o resumen."""
        return await llamar("buscar_recursos", h.buscar_recursos, texto=texto, tipo=tipo,
                            bancos=bancos, pagina=pagina)  # fmt: skip

    @herramienta()
    async def ver_recurso(id: Id) -> dict:
        """Un recurso con su precio (si se puede ver), su fecha y de dónde viene."""
        return await llamar("ver_recurso", h.ver_recurso, id=id)

    # ── Presupuestos ──

    @herramienta()
    async def listar_presupuestos(
        texto: Annotated[str, Field(description="Número, cliente u obra prevista.")] = "",
        estado: Annotated[
            Literal["", "borrador", "enviado", "aceptado", "rechazado", "caducado"],
            Field(description="Solo en este estado."),
        ] = "",
        pagina: Pagina = 1,
    ) -> dict:
        """Los presupuestos, del más nuevo al más viejo, de 25 en 25."""
        return await llamar("listar_presupuestos", h.listar_presupuestos, texto=texto,
                            estado=estado, pagina=pagina)  # fmt: skip

    @herramienta()
    async def ver_presupuesto(
        id: Id,
        version: Annotated[
            int | None, Field(description="Número de versión (1 = la primera); sin él, la actual.")
        ] = None,
    ) -> dict:
        """Cabecera, versiones (con el documento del cliente que originó cada una), documentos
        del cliente y capítulos de una versión con cuántas líneas tiene cada uno."""
        return await llamar("ver_presupuesto", h.ver_presupuesto, id=id, version=version)

    @herramienta()
    async def ver_lineas(
        presupuesto_id: Id,
        version: Annotated[
            int | None, Field(description="Número de versión; sin él, la actual.")
        ] = None,
        capitulo_id: Annotated[
            int | None, Field(description="Solo las de este capítulo (y sus subcapítulos).")
        ] = None,
        pagina: Pagina = 1,
    ) -> dict:
        """Las líneas del presupuesto en su orden, de 100 en 100: código, unidad, resumen,
        medición del cliente y revisada, clase y partida del banco enlazada."""
        return await llamar("ver_lineas", h.ver_lineas, presupuesto_id=presupuesto_id,
                            version=version, capitulo_id=capitulo_id, pagina=pagina)  # fmt: skip

    @herramienta()
    async def ver_linea(id: Id) -> dict:
        """Una línea del presupuesto con la descripción original del cliente, la descripción
        de trabajo y las líneas de medición del cliente."""
        return await llamar("ver_linea", h.ver_linea, id=id)

    @herramienta()
    async def ver_parametros_coste(
        presupuesto_id: Annotated[
            int | None, Field(description="Para ver también los del presupuesto.")
        ] = None,
    ) -> dict:
        """El coste hora de la empresa (si existe ya), la jornada, los recargos y, con un
        presupuesto, su validez, su gasto financiero y sus condiciones efectivas."""
        return await llamar("ver_parametros_coste", h.ver_parametros_coste,
                            presupuesto_id=presupuesto_id)  # fmt: skip

    return servidor
