"""Carga los datos de demostración (demo/datos.py) en una base de datos vacía, con los mismos
servicios que usa la aplicación en pantalla: nada se escribe a mano en la base de datos, así
que todo queda con su historial, como si lo hubiera hecho cada usuario.

Orden: usuarios, empresa y secciones, terceros y contactos, banco de precios (el externo de
BC3, recursos y partidas propias, la plantilla de pintura y dos copias del externo), los tres
presupuestos importados de sus documentos (PDF, Excel y BC3 con su versión R2) y las
propuestas del asistente pendientes en la R2.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test.utils import override_settings
from django.utils import timezone

from catalogos import servicios as catalogos
from catalogos.models import Banco, LineaDescompuesto, Partida, Recurso
from conector import propuestas
from conector.models import Propuesta
from empresa.models import Empresa, Seccion
from empresa.servicios import guardar_empresa, guardar_seccion
from presupuestos import documentos, documentos_bc3, documentos_excel, servicios, versiones
from presupuestos.models import DocumentoCliente, Linea, NotaLinea, Presupuesto
from terceros import servicios as terceros
from terceros.models import Contacto, Tercero

from . import datos
from . import documentos as generar

LOGO = Path(settings.BASE_DIR) / "static" / "demo" / "logo-ce.png"
MIN_CONTRASENA = 8


class BaseNoVacia(Exception):
    pass


def ocupada() -> list[str]:
    """Lo que ya hay en la base de datos (los roles que crean las migraciones no cuentan)."""
    cuentas = [
        (Empresa.objects.count(), "empresa", "empresas"),
        (get_user_model().objects.count(), "usuario", "usuarios"),
        (Seccion.objects.count(), "sección", "secciones"),
        (Tercero.objects.count(), "tercero", "terceros"),
        (Contacto.objects.count(), "contacto", "contactos"),
        (Partida.objects.count(), "partida del banco", "partidas del banco"),
        (Recurso.objects.count(), "recurso del banco", "recursos del banco"),
        (Presupuesto.objects.count(), "presupuesto", "presupuestos"),
    ]
    return [f"{n} {uno if n == 1 else varios}" for n, uno, varios in cuentas if n]


@dataclass
class Resumen:
    usuarios: list = field(default_factory=list)
    presupuestos: list = field(default_factory=list)
    propuestas: int = 0


def cargar(contrasena: str) -> Resumen:
    """Carga todo en una transacción: si algo falla, la base de datos queda como estaba."""
    if len(contrasena or "") < MIN_CONTRASENA:
        raise ValidationError(f"La contraseña de los usuarios de demostración necesita al "
                              f"menos {MIN_CONTRASENA} caracteres.")  # fmt: skip
    lo_que_hay = ocupada()
    if lo_que_hay:
        raise BaseNoVacia(", ".join(lo_que_hay))
    with transaction.atomic(), override_settings(PDF_EN_SEGUNDO_PLANO=False):
        return _Carga(contrasena).hacer()


class _Carga:
    def __init__(self, contrasena):
        self.contrasena = contrasena
        self.hoy = timezone.localdate()
        self.resumen = Resumen()

    def hacer(self) -> Resumen:
        self.usuarios()
        self.actor = self.por_usuario["gerencia"]
        self.empresa()
        self.secciones()
        for usuario, *_, seccion in datos.USUARIOS:
            if seccion:
                u = self.por_usuario[usuario]
                u.seccion_elegida = self.seccion[seccion]
                u.save(update_fields=["seccion_elegida"])
        self.terceros()
        self.banco()
        self.presupuesto_pdf()
        self.presupuesto_excel()
        self.presupuesto_bc3()
        self.propuestas()
        return self.resumen

    # ── Usuarios, empresa y secciones ──

    def usuarios(self):
        Usuario = get_user_model()
        self.por_usuario = {}
        for usuario, nombre, apellidos, rol, cargo, _ in datos.USUARIOS:
            u = Usuario.objects.create_user(
                usuario, datos.correo_usuario(usuario), self.contrasena, first_name=nombre,
                last_name=apellidos, cargo=cargo,
            )  # fmt: skip
            u.groups.set([Group.objects.get(name=rol)])
            self.por_usuario[usuario] = u
            self.resumen.usuarios.append((usuario, rol))

    def empresa(self):
        empresa = Empresa(**datos.EMPRESA)
        with LOGO.open("rb") as fichero:
            empresa.logo.save("logo-demo.png", File(fichero), save=False)
        empresa.full_clean()
        guardar_empresa(empresa, self.actor)

    def secciones(self):
        self.seccion = {}
        for codigo, nombre, beneficio, fases in datos.SECCIONES:
            seccion = Seccion(codigo=codigo, nombre=nombre, plantilla_fases=fases,
                              pct_beneficio_defecto=Decimal(beneficio))  # fmt: skip
            seccion.full_clean()
            self.seccion[codigo] = guardar_seccion(seccion, self.actor)

    # ── Terceros ──

    def terceros(self):
        self.tercero, self.contacto = {}, {}
        for t in datos.TERCEROS:
            tercero = Tercero(
                razon_social=t.razon_social, poblacion=t.poblacion, provincia=t.provincia,
                telefono=t.telefono, notas=t.notas, es_cliente="cliente" in t.papeles,
                es_subcontrata="subcontrata" in t.papeles,
                es_proveedor="proveedor" in t.papeles,
                email=datos.correo(t, "oficina") if t.dominio else "",
                web=f"https://{t.dominio}.{datos.DOMINIO}" if t.dominio else "",
                **t.condiciones,
            )  # fmt: skip
            self.tercero[t.clave] = terceros.guardar_tercero(tercero, self.actor)
            for nombre, cargo, movil, correo in t.contactos:
                contacto = Contacto(tercero=self.tercero[t.clave], nombre=nombre, cargo=cargo,
                                    movil=movil, email=datos.correo(t, correo))  # fmt: skip
                self.contacto[nombre] = terceros.guardar_contacto(contacto, self.actor)

    # ── Banco de precios ──

    def banco(self):
        catalogos.importar_bc3(generar.bc3_banco(self.hoy - timedelta(days=90)),
                               "banco-reforma-y-acabados.bc3", self.actor)  # fmt: skip
        self.recurso = {}
        for codigo, tipo, unidad, resumen, precio, dias, fuente in datos.RECURSOS_PROPIOS:
            recurso = Recurso(codigo=codigo, tipo=tipo, unidad=unidad, resumen=resumen,
                              precio=Decimal(precio), fuente_precio=fuente,
                              fecha_precio=self.hoy - timedelta(days=dias))  # fmt: skip
            self.recurso[codigo] = catalogos.guardar_recurso(recurso, self.actor)
        catalogos.importar_plantilla(generar.plantilla_pintura(), "calculo-pintura.xlsx",
                                     self.actor, seccion=self.seccion["PT"])  # fmt: skip
        self.partida = {}
        for codigo, seccion, unidad, resumen, texto, lineas in datos.PARTIDAS_PROPIAS:
            partida = Partida(codigo=codigo, unidad=unidad, resumen=resumen, texto=texto,
                              seccion=self.seccion[seccion])  # fmt: skip
            descompuesto = [LineaDescompuesto(recurso=self.recurso[r], orden=None,
                                              rendimiento=Decimal(x), merma_pct=Decimal(m))
                            for r, x, m in lineas]  # fmt: skip
            self.partida[codigo] = catalogos.guardar_partida(partida, descompuesto, [],
                                                             self.actor)  # fmt: skip
        externo = Banco.objects.get(tipo=Banco.EXTERNO)
        for codigo, seccion in datos.COPIAR_DEL_BANCO:
            catalogos.copiar_al_banco_propio(externo.partidas.get(codigo=codigo), self.actor,
                                             self.seccion[seccion])  # fmt: skip

    # ── Presupuestos ──

    def _presupuesto(self, cliente, contacto, tipo, seccion, obra, poblacion):
        presupuesto = servicios.crear_presupuesto(Presupuesto(
            cliente=self.tercero[cliente], contacto=self.contacto[contacto], tipo=tipo,
            seccion=self.seccion[seccion], obra_prevista_nombre=obra,
            obra_prevista_poblacion=poblacion,
        ), self.actor)  # fmt: skip
        self.resumen.presupuestos.append(presupuesto)
        return presupuesto

    def _revisado(self, documento):
        documento.refresh_from_db()
        if documento.estado != DocumentoCliente.REVISAR:
            raise ValidationError(f"{documento.nombre}: {documento.estado} {documento.error}")
        return documento

    def presupuesto_pdf(self):
        presupuesto = self._presupuesto("norte", "Laura Ejemplo Vidal", Presupuesto.ESTUDIO,
                                        "INS", datos.OBRA_CLINICA.capitalize(),
                                        "Barcelona")  # fmt: skip
        fichero = SimpleUploadedFile(
            "proyecto-instalaciones-clinica-dental.pdf",
            generar.libro_clinica(self.hoy),
            "application/pdf",
        )
        documento = documentos.subir(presupuesto.version_actual, fichero, self.actor)
        documento = documentos.elegir_tramos(documento, documento.tramos, self.actor)
        documentos.importar(self._revisado(documento), self.actor)

    def presupuesto_excel(self):
        presupuesto = self._presupuesto("levante", "Irene Demo Ferrer", Presupuesto.FIRME,
                                        "PYL", datos.OBRA_VIVIENDAS, "Sabadell")  # fmt: skip
        fichero = SimpleUploadedFile("mediciones-tabiqueria-y-techos.xlsx",
                                     generar.excel_viviendas())  # fmt: skip
        documento = documentos_excel.subir(presupuesto.version_actual, fichero, self.actor)
        documentos_excel.confirmar_columnas(documento, documento.mapeo, self.actor)
        documentos.importar(self._revisado(documento), self.actor)
        lineas = {ln.codigo: ln for ln in Linea.objects.filter(version__presupuesto=presupuesto)}
        for codigo, clase, motivo in datos.CLASES_VIVIENDAS:
            linea = lineas[codigo]
            linea.clase, linea.motivo = clase, motivo
            servicios.guardar_linea(linea, self.actor)
        for codigo, partida in (("05.01", "PYL-001"), ("05.04", "PYL-002"), ("06.01", "PYL-003")):
            servicios.guardar_linea(lineas[codigo], self.actor, partida=self.partida[partida])

    def presupuesto_bc3(self):
        presupuesto = self._presupuesto("particular", "Elena Prueba Martín",
                                        Presupuesto.ESTUDIO, "ALB", datos.OBRA_REFORMA,
                                        "Sant Cugat del Vallès")  # fmt: skip
        original = generar.bc3_reforma(self.hoy - timedelta(days=12))
        fichero = SimpleUploadedFile("reforma-vivienda.bc3", original)
        documento = documentos_bc3.subir(presupuesto.version_actual, fichero, self.actor)
        documentos.importar(self._revisado(documento), self.actor)
        modificado = generar.bc3_reforma(self.hoy - timedelta(days=2), modificado=True)
        fichero = SimpleUploadedFile("reforma-vivienda-modificado.bc3", modificado)
        presupuesto.refresh_from_db()
        documento = documentos_bc3.subir(presupuesto.version_actual, fichero, self.actor,
                                         modo=DocumentoCliente.ACTUALIZAR)  # fmt: skip
        documento = versiones.preparar(self._revisado(documento), self.actor)
        versiones.aplicar(documento, self.actor)
        presupuesto.refresh_from_db()
        servicios.guardar_nota(presupuesto.version_actual, "Proyecto modificado tras la visita",
                               self.actor)  # fmt: skip
        self.reforma = presupuesto

    # ── Propuestas del asistente ──

    def propuestas(self):
        version = self.reforma.version_actual
        lineas = {ln.codigo: ln for ln in Linea.objects.filter(version=version)}
        mano_obra = Recurso.objects.get(banco=catalogos.banco_propio(),
                                        codigo=catalogos.CODIGO_MO)  # fmt: skip
        esmalte = lineas["PIN020"]
        nuevos = [{"codigo": codigo, "tipo": tipo, "unidad": unidad, "resumen": resumen,
                   "precio": precio, "fuente_precio": fuente, "rendimiento": rendimiento,
                   "merma_pct": merma,
                   "fecha_precio": (self.hoy - timedelta(days=dias)).isoformat()}
                  for codigo, tipo, unidad, resumen, precio, dias, fuente, rendimiento, merma
                  in datos.RECURSOS_ESMALTE]  # fmt: skip
        creadas = [
            propuestas.crear(self.actor, Propuesta.DESCOMPUESTO, {
                "codigo": "PT-ESM-01", "unidad": esmalte.unidad, "resumen": esmalte.resumen,
                "texto": "Lijado y limpieza del soporte, una mano de imprimación antioxidante "
                         "y dos manos de esmalte sintético brillante.",
                "lineas": [{"recurso_id": mano_obra.pk, "rendimiento": datos.RENDIMIENTO_PINTOR},
                           *nuevos],
            }, linea=esmalte, explicacion=datos.EXPLICACION_ESMALTE),
            propuestas.crear(self.actor, Propuesta.NOTA,
                             {"tipo": NotaLinea.AVISO, "texto": datos.NOTA_ALICATADO},
                             linea=lineas["REV010"],
                             explicacion="Revisando las mediciones del alicatado del baño."),
            propuestas.crear(self.actor, Propuesta.PARTIDA,
                             {"partida_id": self.partida["ALB-001"].pk}, linea=lineas["ALB010"],
                             explicacion="Es la misma unidad de obra que tu partida ALB-001 "
                                         "del banco propio."),
        ]  # fmt: skip
        self.resumen.propuestas = len(creadas)
