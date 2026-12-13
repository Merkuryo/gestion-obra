"""Altas, bajas y contraseñas de los usuarios desde Ajustes → Usuarios, y la salvaguarda de
quien gestiona usuarios y roles (también fuera de la app)."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import Client

from core import usuarios
from core.models import Rol

pytestmark = pytest.mark.django_db
Usuario = get_user_model()


@pytest.fixture
def gerente(usuario_con_rol):
    return usuario_con_rol("Gerencia")


@pytest.fixture
def http(gerente):
    c = Client()
    c.force_login(gerente)
    return c


def _alta(http, **datos):
    jefe = Rol.objects.get(nombre="Jefe de obra")
    return http.post("/ajustes/usuarios/nuevo/", {
        "first_name": "Ana", "last_name": "Prueba Demo", "username": "ana.prueba",
        "email": "ana@ejemplo.es", "is_active": "on", "roles": [jefe.pk], **datos})  # fmt: skip


def _enlace(texto):
    return re.search(r"https?://\S+/cuentas/reset/\S+/\S+/", texto)[0]


# ── Alta ───────────────────────────────────────────────────────────────────────


def test_alta_con_correo_manda_el_enlace_y_el_usuario_pone_su_contrasena(http, gerente):
    r = _alta(http)
    ana = Usuario.objects.get(username="ana.prueba")
    assert r.status_code == 302 and r["Location"] == f"/ajustes/usuarios/{ana.pk}/"
    assert ana.is_active and not ana.has_usable_password()
    assert ana.get_full_name() == "Ana Prueba Demo" and ana.email == "ana@ejemplo.es"
    assert ana.groups.filter(name="Jefe de obra").exists()
    assert ana.history.first().history_user == gerente
    (correo,) = mail.outbox
    assert correo.to == ["ana@ejemplo.es"] and "contraseña" in correo.subject
    assert "Tu usuario es: ana.prueba" in correo.body and "3 días" in correo.body

    anonimo = Client()
    url = _enlace(correo.body).split("testserver", 1)[1]
    r = anonimo.get(url, follow=True)
    html = r.content.decode()
    assert "Poner la contraseña" in html and "ana.prueba" in html
    clave = {"new_password1": "Obra-Demo-2026", "new_password2": "Obra-Demo-2026"}
    r = anonimo.post(r.redirect_chain[-1][0], clave, follow=True)
    assert "Contraseña guardada" in r.content.decode()
    assert anonimo.login(username="ana.prueba", password="Obra-Demo-2026")
    # el enlace ya no vale
    assert "El enlace no vale" in Client().get(url, follow=True).content.decode()


def test_alta_sin_correo_ensena_el_enlace_una_sola_vez(http):
    _alta(http, email="")
    ana = Usuario.objects.get(username="ana.prueba")
    assert mail.outbox == []
    html = http.get(f"/ajustes/usuarios/{ana.pk}/").content.decode()
    assert "El usuario no tiene correo." in html and "/cuentas/reset/" in html
    assert "/cuentas/reset/" not in http.get(f"/ajustes/usuarios/{ana.pk}/").content.decode()


def test_sin_correo_configurado_ensena_el_enlace(http, settings):
    settings.CORREO_CONFIGURADO = False
    _alta(http)
    ana = Usuario.objects.get(username="ana.prueba")
    assert mail.outbox == []
    html = http.get(f"/ajustes/usuarios/{ana.pk}/").content.decode()
    assert "No hay correo configurado." in html and "/cuentas/reset/" in html


def test_si_falla_el_envio_ensena_el_enlace(gerente, settings, rf):
    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    settings.EMAIL_HOST, settings.EMAIL_PORT = "127.0.0.1", 9  # nadie escucha
    ana = Usuario.objects.create_user("ana.prueba", email="ana@ejemplo.es")
    envio = usuarios.enviar_enlace(ana, rf.get("/"))
    assert not envio.enviado and "/cuentas/reset/" in envio.url
    assert envio.motivo == "No se ha podido enviar el correo."


def test_alta_inactiva_no_manda_enlace(http):
    _alta(http, is_active="")
    ana = Usuario.objects.get(username="ana.prueba")
    assert not ana.is_active and mail.outbox == []


def test_alta_con_usuario_repetido(http):
    _alta(http)
    r = _alta(http, first_name="Otra")
    assert r.status_code == 200 and Usuario.objects.filter(username="ana.prueba").count() == 1


def test_alta_pide_nombre(http):
    r = _alta(http, first_name="")
    assert r.status_code == 200 and not Usuario.objects.filter(username="ana.prueba").exists()


def test_cambiar_nombre_y_correo_desde_la_ficha(http, gerente):
    from core.tests.test_permisos_usuario import _datos_usuario

    ana = Usuario.objects.create_user("ana.prueba", first_name="Ana")
    datos = {**_datos_usuario(ana), "first_name": "Ana María", "last_name": "Demo",
             "email": "anamaria@ejemplo.es"}  # fmt: skip
    assert http.post(f"/ajustes/usuarios/{ana.pk}/", datos).status_code == 302
    ana.refresh_from_db()
    assert (ana.get_full_name(), ana.email) == ("Ana María Demo", "anamaria@ejemplo.es")


# ── Baja y reactivar ───────────────────────────────────────────────────────────


def test_baja_y_reactivar_sin_borrar(http, gerente):
    ana = Usuario.objects.create_user("ana.prueba", password="Obra-Demo-2026")
    r = http.post(f"/ajustes/usuarios/{ana.pk}/baja/")
    assert r.status_code == 302
    ana.refresh_from_db()
    assert not ana.is_active
    assert not Client().login(username="ana.prueba", password="Obra-Demo-2026")
    baja = ana.history.first()
    assert baja.history_change_reason == "Baja" and baja.history_user == gerente
    html = http.get("/ajustes/usuarios/").content.decode()
    assert "ana.prueba" in html and "De baja" in html
    assert "Reactivar" in http.get(f"/ajustes/usuarios/{ana.pk}/").content.decode()

    http.post(f"/ajustes/usuarios/{ana.pk}/reactivar/")
    ana.refresh_from_db()
    assert ana.is_active and Client().login(username="ana.prueba", password="Obra-Demo-2026")
    assert ana.history.first().history_change_reason == "Reactivado"


def test_nadie_se_da_de_baja_a_si_mismo(http, gerente):
    r = http.post(f"/ajustes/usuarios/{gerente.pk}/baja/", follow=True)
    assert "No puedes darte de baja a ti mismo." in r.content.decode()
    gerente.refresh_from_db()
    assert gerente.is_active


def test_no_se_da_de_baja_al_ultimo_que_gestiona(gerente, django_user_model):
    """Aunque quede un superusuario, no se deja la empresa sin un usuario que gestione."""
    root = django_user_model.objects.create_superuser("root_prueba", password="x")
    with pytest.raises(ValidationError, match="al menos un usuario activo"):
        usuarios.desactivar(gerente, root)
    gerente.refresh_from_db()
    assert gerente.is_active
    c = Client()
    c.force_login(root)
    r = c.post(f"/ajustes/usuarios/{gerente.pk}/baja/", follow=True)
    assert "al menos un usuario activo" in r.content.decode()


def test_baja_de_un_gestor_si_queda_otro(gerente, django_user_model):
    otro = django_user_model.objects.create_user("otra_gerente", password="x")
    otro.groups.add(Rol.objects.get(nombre="Gerencia").grupo)
    usuarios.desactivar(gerente, otro)
    gerente.refresh_from_db()
    assert not gerente.is_active


# ── Enlace para cambiar la contraseña ──────────────────────────────────────────


def test_enviar_enlace_para_cambiar_la_contrasena(http):
    ana = Usuario.objects.create_user("ana.prueba", email="ana@ejemplo.es", password="x")
    r = http.post(f"/ajustes/usuarios/{ana.pk}/enlace/", follow=True)
    assert "Enlace para la contraseña enviado a ana@ejemplo.es" in r.content.decode()
    assert len(mail.outbox) == 1 and "/cuentas/reset/" in mail.outbox[0].body


def test_no_se_manda_enlace_a_quien_esta_de_baja(http):
    ana = Usuario.objects.create_user("ana.prueba", email="ana@ejemplo.es", is_active=False)
    r = http.post(f"/ajustes/usuarios/{ana.pk}/enlace/", follow=True)
    assert "reactívalo antes" in r.content.decode() and mail.outbox == []


def test_enlace_que_no_vale():
    html = Client().get("/cuentas/reset/Mg/x-y/", follow=True).content.decode()
    assert "El enlace no vale" in html


def test_acciones_solo_por_post_y_accion_desconocida(http, gerente):
    ana = Usuario.objects.create_user("ana.prueba")
    assert http.get(f"/ajustes/usuarios/{ana.pk}/baja/").status_code == 405
    assert http.post(f"/ajustes/usuarios/{ana.pk}/borrar/").status_code == 404


@pytest.mark.parametrize("rol", ["Administración", "Oficina técnica", "Jefe de obra", "Encargado"])
def test_solo_quien_gestiona_usuarios_y_roles(usuario_con_rol, rol):
    ana = Usuario.objects.create_user("ana.prueba")
    c = Client()
    c.force_login(usuario_con_rol(rol))
    assert c.get("/ajustes/usuarios/nuevo/").status_code == 403
    for accion in ("baja", "reactivar", "enlace"):
        assert c.post(f"/ajustes/usuarios/{ana.pk}/{accion}/").status_code == 403
    ana.refresh_from_db()
    assert ana.is_active


# ── Salvaguarda fuera de la app (panel de Django, superusuarios) ───────────────


def test_salvaguarda_en_el_modelo_tambien_para_superusuarios(django_user_model):
    root = django_user_model.objects.create_superuser("root_prueba", password="x")
    root.is_active = False
    with pytest.raises(ValidationError, match="último usuario activo"):
        root.full_clean()
    with pytest.raises(ValidationError, match="último usuario activo"):
        root.save()
    root.refresh_from_db()
    root.is_superuser = False
    with pytest.raises(ValidationError, match="último usuario activo"):
        root.save()
    # con otro que gestiona (por su rol), sí
    otra = django_user_model.objects.create_user("otra_gerente", password="x")
    otra.groups.add(Rol.objects.get(nombre="Gerencia").grupo)
    root.save()
    assert not django_user_model.objects.get(pk=root.pk).is_superuser


def test_salvaguarda_en_el_modelo_para_quien_gestiona_por_su_rol(gerente):
    gerente.is_active = False
    with pytest.raises(ValidationError, match="último usuario activo"):
        gerente.save()


def test_en_el_panel_de_django_no_se_borran_usuarios(django_user_model):
    from django.contrib import admin

    root = django_user_model.objects.create_superuser("root_prueba", password="x")
    modelo_admin = admin.site._registry[django_user_model]
    assert not modelo_admin.has_delete_permission(type("R", (), {"user": root})(), root)


def test_el_panel_de_django_muestra_el_error_al_desactivar_al_ultimo(django_user_model):
    root = django_user_model.objects.create_superuser("root_prueba", password="x",
                                                      email="root@ejemplo.es")  # fmt: skip
    c = Client()
    c.force_login(root)
    url = f"/admin/core/usuario/{root.pk}/change/"
    datos = {
        "username": "root_prueba",
        "first_name": "",
        "last_name": "",
        "email": "root@ejemplo.es",
        "is_staff": "on",
        "is_superuser": "on",
        "date_joined_0": "01/12/2026",
        "date_joined_1": "10:00:00",
        "telefono": "",
        "cargo": "",
    }  # fmt: skip (sin «is_active»: lo desactiva)
    r = c.post(url, datos)
    assert r.status_code == 200 and "último usuario activo" in r.content.decode()
    root.refresh_from_db()
    assert root.is_active


# ── Remitente de los correos ───────────────────────────────────────────────────


def test_el_correo_sale_con_el_nombre_y_el_correo_de_la_empresa(http, empresa):
    empresa.email = "oficina@ejemplo.es"
    empresa.save()
    _alta(http)
    assert mail.outbox[0].from_email == f"{empresa} <oficina@ejemplo.es>"


def test_sin_correo_de_empresa_sale_del_de_la_configuracion(http, empresa, settings):
    settings.DEFAULT_FROM_EMAIL = "avisos@ejemplo.es"
    empresa.email = ""
    empresa.save()
    _alta(http)
    assert mail.outbox[0].from_email == f"{empresa} <avisos@ejemplo.es>"


def test_el_selector_de_roles_no_dice_ningun_resultado_sin_buscar(http):
    html = http.get("/ajustes/usuarios/nuevo/").content.decode()
    assert "Ningún resultado" not in html
    aviso = html.index("Ninguna opción contiene")
    assert html.rfind("<template x-if=", 0, aviso) > html.rfind("</template>", 0, aviso)
