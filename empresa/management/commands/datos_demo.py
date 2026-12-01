"""Datos de demostración, claramente ficticios, para enseñar la aplicación y hacer capturas.

Se puede lanzar las veces que haga falta: deja siempre el mismo resultado.
Sobrescribe los datos de la empresa, así que solo se ejecuta con DEBUG activado.
"""

from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.roles import GERENCIA
from empresa.models import Empresa, Seccion
from empresa.servicios import (
    archivar_seccion,
    guardar_empresa,
    guardar_seccion,
    reactivar_seccion,
)
from presupuestos.models import Presupuesto
from presupuestos.servicios import crear_presupuesto, nueva_linea, nuevo_capitulo
from terceros.models import Contacto, Tercero
from terceros.servicios import guardar_contacto, guardar_tercero

LOGO_DEMO = Path(settings.BASE_DIR) / "static" / "demo" / "logo-ce.png"
NOMBRE_LOGO = "empresa/demo-logo-ce.png"

EMPRESA = {
    "razon_social": "Construcciones Ejemplo SL",
    "nombre_comercial": "Construcciones Ejemplo",
    "cif": "B12345674",  # ficticio, con dígito de control válido
    "direccion": "Calle de Ejemplo, 1",
    "cp": "08001",
    "poblacion": "Barcelona",
    "provincia": "Barcelona",
    "telefono": "930000000",
    "email": "demo@example.com",
    "web": "https://example.com",
    "color_primario": "#C2410C",
}

# (código, nombre, % beneficio objetivo, fases de avance, activa)
SECCIONES = [
    ("ALB", "Albañilería", "15.00", [], True),
    (
        "INS",
        "Instalaciones",
        "18.00",
        [
            {"nombre": "Preinstalación", "pct": 40},
            {"nombre": "Instalación", "pct": 40},
            {"nombre": "Pruebas y puesta en marcha", "pct": 20},
        ],
        True,
    ),
    ("CAR", "Carpintería", "12.00", [], False),
    ("PYL", "Pladur", "20.00", [], True),
    (
        "PT",
        "Pintura",
        "22.00",
        [
            {"nombre": "Imprimación", "pct": 30},
            {"nombre": "Primera mano", "pct": 35},
            {"nombre": "Acabado", "pct": 35},
        ],
        True,
    ),
]

# Clientes ficticios: (razón social, NIF, población, condiciones especiales, contactos)
CLIENTES = [
    ("Constructora Demo Norte SL", "B00000000", "Barcelona", {"forma_pago": "confirming",
     "plazo_pago_dias": 60, "pct_retencion_garantia": Decimal("5.00")},
     [("Laura Ejemplo", "Jefa de obra", "600000001"),
      ("Marcos Prueba", "Técnico de estudios", "600000002")]),
    ("Promociones Ejemplo Sur SL", "", "Sabadell", {},  # cliente potencial, sin NIF aún
     [("Irene Ficticia", "Jefa de producción", "600000003")]),
]  # fmt: skip

# Presupuestos ficticios: (cliente, contacto, tipo, sección, obra, población, capítulos)
# Capítulos: (código, título, [(código, ud, resumen, medición, clase)])
PRESUPUESTOS = [
    ("Constructora Demo Norte SL", "Laura Ejemplo", "firme", "PYL", "Oficinas en planta 3",
     "Barcelona", [
         ("01", "Tabiquería", [
             ("01.01", "m2", "Tabique de placa de yeso laminado 15+48+15", "245.500", "incluida"),
             ("01.02", "m2", "Trasdosado autoportante con aislamiento", "118.200", "incluida"),
             ("01.03", "ud", "Limpieza final de obra", "1", "excluida")]),
         ("02", "Techos", [
             ("02.01", "m2", "Falso techo continuo de placa", "310.000", "incluida"),
             ("02.02", "m2", "Falso techo registrable", "95.000", "opcional")]),
     ]),
    ("Constructora Demo Norte SL", "Marcos Prueba", "estudio", "PT", "Nave logística",
     "Terrassa", [
         ("01", "Pintura", [
             ("01.01", "m2", "Pintura plástica en paramentos verticales", "1830.000", "incluida"),
             ("01.02", "ml", "Señalización de líneas de parking", "420.000", "in_situ")]),
     ]),
    ("Promociones Ejemplo Sur SL", "Irene Ficticia", "estudio", "ALB", "Edificio de 12 viviendas",
     "Sabadell", [
         ("01", "Albañilería", [
             ("01.01", "m2", "Fábrica de ladrillo cerámico", "640.000", "incluida"),
             ("01.02", "pa", "Ayudas a instalaciones", "1", "alzada")]),
     ]),
]  # fmt: skip

USUARIO = {"username": "demo", "first_name": "Usuario", "last_name": "Demo"}
CONTRASENA_DEMO = "demo-capturas-2026"  # solo para la demo local; nunca en producción


class Command(BaseCommand):
    help = (
        "Carga datos ficticios de demostración (empresa, secciones, clientes, contactos, "
        "presupuestos y usuario demo)."
    )

    def handle(self, *args, **opciones):
        if not settings.DEBUG:
            raise CommandError(
                "Los datos de demostración solo se cargan con DEBUG activado: "
                "sobrescriben la empresa y crean un usuario con contraseña conocida."
            )
        with transaction.atomic():
            usuario = self.usuario_demo()
            self.empresa_demo(usuario)
            self.secciones_demo(usuario)
            self.clientes_demo(usuario)
            self.presupuestos_demo(usuario)
        self.stdout.write(
            self.style.SUCCESS(
                f"Datos de demostración listos. Usuario: {USUARIO['username']} "
                f"/ {CONTRASENA_DEMO} (Gerencia)."
            )
        )

    def usuario_demo(self):
        Usuario = get_user_model()
        usuario, _ = Usuario.objects.get_or_create(username=USUARIO["username"])
        usuario.first_name = USUARIO["first_name"]
        usuario.last_name = USUARIO["last_name"]
        usuario.is_active = True
        usuario.set_password(CONTRASENA_DEMO)
        usuario.save()
        usuario.groups.set([Group.objects.get(name=GERENCIA)])
        return usuario

    def empresa_demo(self, usuario):
        empresa = Empresa.actual() or Empresa()
        for campo, valor in EMPRESA.items():
            setattr(empresa, campo, valor)
        if empresa.logo.name != NOMBRE_LOGO:
            anterior = empresa.logo.name
            almacen = empresa.logo.storage
            if almacen.exists(NOMBRE_LOGO):
                almacen.delete(NOMBRE_LOGO)
            with LOGO_DEMO.open("rb") as fichero:
                empresa.logo.save(Path(NOMBRE_LOGO).name, File(fichero), save=False)
            if anterior and anterior != empresa.logo.name and almacen.exists(anterior):
                almacen.delete(anterior)
        empresa.full_clean()
        guardar_empresa(empresa, usuario)

    def secciones_demo(self, usuario):
        for codigo, nombre, beneficio, fases, activa in SECCIONES:
            seccion = Seccion.objects.filter(codigo=codigo).first() or Seccion(codigo=codigo)
            seccion.nombre = nombre
            seccion.pct_beneficio_defecto = Decimal(beneficio)
            seccion.plantilla_fases = fases
            if seccion.pk is None:
                seccion.activa = True
            seccion.full_clean()
            guardar_seccion(seccion, usuario)
            if seccion.activa != activa:
                if activa:
                    reactivar_seccion(seccion, usuario)
                else:
                    archivar_seccion(seccion, usuario)

    def clientes_demo(self, usuario):
        for razon_social, nif, poblacion, condiciones, contactos in CLIENTES:
            tercero = Tercero.objects.filter(razon_social=razon_social).first() or Tercero(
                razon_social=razon_social
            )
            tercero.nif, tercero.poblacion, tercero.es_cliente = nif, poblacion, True
            for campo, valor in condiciones.items():
                setattr(tercero, campo, valor)
            guardar_tercero(tercero, usuario)
            for nombre, cargo, movil in contactos:
                contacto = Contacto.objects.filter(nombre=nombre).first() or Contacto(nombre=nombre)
                contacto.tercero, contacto.cargo, contacto.movil = tercero, cargo, movil
                guardar_contacto(contacto, usuario)

    def presupuestos_demo(self, usuario):
        for cliente, contacto, tipo, seccion, obra, poblacion, capitulos in PRESUPUESTOS:
            tercero = Tercero.objects.get(razon_social=cliente)
            if Presupuesto.objects.filter(cliente=tercero, obra_prevista_nombre=obra).exists():
                continue
            presupuesto = crear_presupuesto(Presupuesto(
                cliente=tercero, contacto=Contacto.objects.get(nombre=contacto), tipo=tipo,
                seccion=Seccion.objects.filter(codigo=seccion).first(),
                obra_prevista_nombre=obra, obra_prevista_poblacion=poblacion,
            ), usuario)  # fmt: skip
            version = presupuesto.version_actual
            for codigo, titulo, lineas in capitulos:
                capitulo = nuevo_capitulo(version, usuario, codigo=codigo, titulo=titulo)
                for codigo_linea, ud, resumen, medicion, clase in lineas:
                    motivo = "Lo hace la constructora" if clase == "excluida" else ""
                    nueva_linea(version, usuario, dentro_de=capitulo, codigo=codigo_linea,
                                unidad=ud, resumen=resumen, descripcion_original=resumen,
                                medicion_cliente=Decimal(medicion), clase=clase,
                                motivo=motivo)  # fmt: skip
