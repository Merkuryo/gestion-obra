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
from pydantic import BaseModel, Field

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


Numero = float | str  # los decimales, mejor como texto («12.5»)


class LineaDescompuestoPropuesta(BaseModel):
    """Una línea del descompuesto propuesto: un recurso que ya existe (`recurso_id`) o uno nuevo
    con su precio, la fecha del precio y de dónde sale."""

    recurso_id: int | None = Field(
        None,
        description="Recurso que ya existe (banco propio o "
        "externo). Con él no hacen falta los datos de recurso nuevo.",
    )
    codigo: str = Field("", description="Recurso nuevo: código.")
    tipo: Literal["", "mano_obra", "maquinaria", "material", "otro"] = Field(
        "", description="Recurso nuevo: tipo."
    )
    unidad: str = Field("", description="Recurso nuevo: unidad (h, kg, m2…).")
    resumen: str = Field("", description="Recurso nuevo: resumen.")
    precio: Numero | None = Field(None, description="Recurso nuevo: precio por unidad, en euros.")
    fecha_precio: str | None = Field(
        None, description="Recurso nuevo: fecha del precio, AAAA-MM-DD."
    )
    fuente_precio: str = Field(
        "", description="Recurso nuevo: de dónde sale el precio (web, tarifa, consulta…)."
    )
    rendimiento: Numero = Field(description="Cantidad del recurso por unidad de partida.")
    factor: Numero = "1"
    merma_pct: Numero = Field("0", description="Merma en %.")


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

    # ── Propuestas (nunca cambian nada: el usuario las acepta o las rechaza en la app) ──

    Explicacion = Annotated[str, Field(description="Por qué lo propones (lo lee el usuario "
                                       "antes de aceptarlo).")]  # fmt: skip

    @herramienta(ESCRITURA)
    async def proponer_partida_para_linea(
        linea_id: Id, partida_id: Id, explicacion: Explicacion = ""
    ) -> dict:
        """Propone enlazar una línea del presupuesto con una partida del banco (propio o
        externo). Queda pendiente hasta que el usuario la acepta en la app."""
        return await llamar("proponer_partida_para_linea", h.proponer_partida_para_linea,
                            con_token=True, linea_id=linea_id, partida_id=partida_id,
                            explicacion=explicacion)  # fmt: skip

    @herramienta(ESCRITURA)
    async def proponer_descompuesto(
        codigo: Annotated[str, Field(description="Código de la partida nueva.")],
        unidad: Annotated[str, Field(description="Unidad de la partida (m2, m3, ud…).")],
        resumen: Annotated[str, Field(description="Resumen de la partida.")],
        lineas: Annotated[
            list[LineaDescompuestoPropuesta],
            Field(description="El descompuesto, de 1 a 50 líneas."),
        ],
        texto: Annotated[str, Field(description="Texto largo de la partida.")] = "",
        linea_id: Annotated[
            int | None,
            Field(
                description="Línea del presupuesto a la que se "
                "enlaza la partida; sin ella, va solo al banco."
            ),
        ] = None,
        explicacion: Explicacion = "",
    ) -> dict:
        """Propone una partida nueva para el banco propio con su descompuesto: recursos que ya
        existen o recursos nuevos con precio, fecha del precio y fuente. Con `linea_id`, la
        línea del presupuesto queda enlazada a ella al aceptarla. Queda pendiente hasta que el
        usuario la acepta en la app."""
        return await llamar("proponer_descompuesto", h.proponer_descompuesto, con_token=True,
                            codigo=codigo, unidad=unidad, resumen=resumen, texto=texto,
                            lineas=[linea.model_dump() for linea in lineas],
                            linea_id=linea_id, explicacion=explicacion)  # fmt: skip

    @herramienta(ESCRITURA)
    async def proponer_nota(
        linea_id: Id,
        texto: Annotated[
            str,
            Field(description="La nota, p. ej. «La medición del cliente no descuenta los huecos»."),
        ],
        tipo: Annotated[
            Literal["nota", "aviso"], Field(description="«aviso» si hay que revisar algo.")
        ] = "nota",
        explicacion: Explicacion = "",
    ) -> dict:
        """Propone una nota o un aviso sobre una línea del presupuesto."""
        return await llamar("proponer_nota", h.proponer_nota, con_token=True, linea_id=linea_id,
                            texto=texto, tipo=tipo, explicacion=explicacion)  # fmt: skip

    @herramienta()
    async def ver_propuestas(
        presupuesto_id: Annotated[
            int | None, Field(description="Las de este presupuesto; sin él, las del banco.")
        ] = None,
        estado: Annotated[
            Literal["", "pendiente", "aceptada", "rechazada", "deshecha"],
            Field(description="Solo en este estado (vacío: todas)."),
        ] = "pendiente",
    ) -> dict:
        """Las propuestas ya hechas (por defecto, las pendientes), para no repetirlas."""
        return await llamar("ver_propuestas", h.ver_propuestas, presupuesto_id=presupuesto_id,
                            estado=estado)  # fmt: skip

    return servidor
