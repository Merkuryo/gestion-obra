"""«Mi perfil» (crear y revocar tokens) y Ajustes → Conexiones del asistente (tokens de todos y
registro de llamadas), con sus permisos; y el registro resumido y su limpieza."""

from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from conector import registro, tokens
from conector.models import LlamadaMCP, TokenPersonal

pytestmark = pytest.mark.django_db


def test_crear_un_token_lo_ensena_una_vez_y_guarda_solo_su_huella(cliente_con_rol, empresa):
    cliente = cliente_con_rol("Jefe de obra")
    html = cliente.get("/perfil/").content.decode()
    assert "Todavía no tienes ningún token." in html and 'href="/perfil/"' in html  # menú
    respuesta = cliente.post("/perfil/", {"nombre": "Portátil", "dias": "90"})
    html = respuesta.content.decode()
    token = TokenPersonal.objects.get()
    texto = html.split('id="token-nuevo" value="')[1].split('"')[0]
    assert texto.startswith("go_") and len(texto) > 40 and token.prefijo == texto[:11]
    assert token.huella == tokens.huella(texto) and texto not in str(token.__dict__)
    assert "no se vuelve a enseñar" in html
    assert (token.caduca_en - timezone.now()).days in (89, 90)
    # al volver a la página, el token ya no sale
    html = cliente.get("/perfil/").content.decode()
    assert texto not in html and f"{token.prefijo}…" in html and "Activo" in html
    assert tokens.comprobar(texto).usuario.username == "u_Jefe_de_obra"


def test_token_sin_nombre_o_con_caducidad_inventada(cliente_con_rol, empresa):
    cliente = cliente_con_rol("Jefe de obra")
    assert cliente.post("/perfil/", {"nombre": "", "dias": "90"}).status_code == 422
    assert cliente.post("/perfil/", {"nombre": "X", "dias": "7"}).status_code == 422
    cliente.post("/perfil/", {"nombre": "Siempre", "dias": "0"})
    assert TokenPersonal.objects.get().caduca_en is None


def test_revocar_el_propio_y_no_el_de_otro(cliente_con_rol, usuario, empresa):
    cliente = cliente_con_rol("Jefe de obra")
    cliente.post("/perfil/", {"nombre": "Portátil", "dias": "30"})
    propio = TokenPersonal.objects.get()
    respuesta = cliente.post(f"/perfil/tokens/{propio.pk}/revocar/")
    assert respuesta.status_code == 302 and respuesta.url == "/perfil/"
    propio.refresh_from_db()
    assert propio.estado == "revocado"
    assert "Revocado" in cliente.get("/perfil/").content.decode()
    ajeno, _ = tokens.crear(usuario("Gerencia"), "Otro", 90, None)
    assert cliente.post(f"/perfil/tokens/{ajeno.pk}/revocar/").status_code == 403


def test_conexiones_solo_para_quien_gestiona_roles(cliente_con_rol, usuario, empresa):
    otro = usuario("Oficina técnica")
    token, _ = tokens.crear(otro, "Sobremesa", 90, otro)
    registro.registrar(token=token, herramienta="buscar_partidas",
                       argumentos={"texto": "yeso", "pagina": 1, "unidad": ""},
                       resultado=LlamadaMCP.BIEN, duracion_ms=12)  # fmt: skip
    registro.registrar(
        token=token,
        herramienta="ver_linea",
        argumentos={"id": 3},
        resultado=LlamadaMCP.DENEGADA,
        mensaje="Tu usuario no puede ver …",
    )
    assert cliente_con_rol("Administración").get("/ajustes/conexiones/").status_code == 403
    gerencia = cliente_con_rol("Gerencia")
    html = gerencia.get("/ajustes/conexiones/").content.decode()
    assert (
        "Conexiones del asistente" in html and "Sobremesa" in html and f"{token.prefijo}…" in html
    )
    assert "{&quot;texto&quot;: &quot;yeso&quot;, &quot;pagina&quot;: 1}" in html
    assert "Denegada" in html
    filtrado = gerencia.get("/ajustes/conexiones/?resultado=denegada").content.decode()
    assert "ver_linea" in filtrado and "buscar_partidas</td>" not in filtrado
    # Gerencia revoca el de otro y vuelve a Conexiones
    respuesta = gerencia.post(f"/perfil/tokens/{token.pk}/revocar/", {"desde": "ajustes"})
    assert respuesta.url == "/ajustes/conexiones/"
    token.refresh_from_db()
    assert token.revocado_por.username == "u_Gerencia"
    assert "Nadie tiene un token activo." in gerencia.get("/ajustes/conexiones/").content.decode()


def test_registro_resumido_sin_secretos_y_limpieza(usuario):
    largo = registro.resumir({"texto": "x" * 900, "token": "go_secreto", "vacio": ""})
    assert len(largo) == registro.LARGO_ARGUMENTOS and largo.endswith("…")
    assert "go_secreto" not in largo and '"token": "(oculto)"' in registro.resumir({"token": "a"})
    vieja = registro.registrar(token=None, herramienta="quien_soy", argumentos={},
                               resultado=LlamadaMCP.DENEGADA)  # fmt: skip
    LlamadaMCP.objects.filter(pk=vieja.pk).update(creado_en=timezone.now() - timedelta(days=400))
    registro.registrar(token=None, herramienta="quien_soy", argumentos={},
                       resultado=LlamadaMCP.DENEGADA)  # fmt: skip
    call_command("limpiar_registro_mcp")
    assert LlamadaMCP.objects.count() == 1
