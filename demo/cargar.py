"""Carga los datos de demostración (demo/datos.py) en una base de datos vacía, con los mismos
servicios que usa la aplicación en pantalla: nada se escribe a mano en la base de datos, así
que todo queda con su historial, como si lo hubiera hecho cada usuario.

Orden: usuarios, empresa y secciones, terceros y contactos, estructura de costes (calendario,
personal con su coste empresa y gastos: dan el coste hora vigente), banco de precios (el externo
de BC3, recursos y partidas propias, con la mano de obra propia al coste hora, la plantilla de
pintura y dos copias del externo), la biblioteca de cláusulas con las coletillas de obra, los
tres presupuestos importados de sus documentos (PDF, Excel y BC3 con su versión R2), el de las
viviendas valorado entero y las propuestas del asistente pendientes en la R2.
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
from estructura import calendario
from estructura import servicios as estructura
from estructura.models import CalendarioLaboral, GastoEstructura, Personal
from obras import produccion
from obras import servicios as obras
from obras.models import Obra
from presupuestos import (
    documentos,
    documentos_bc3,
    documentos_excel,
    estados,
    seguimiento,
    servicios,
    valoracion,
    versiones,
)
from presupuestos.models import DocumentoCliente, Linea, NotaLinea, Presupuesto, Version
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
        (Obra.objects.count(), "obra", "obras"),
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
        self.estructura()
        self.banco()
        self.clausulas()
        self.presupuesto_pdf()
        self.presupuesto_excel()
        self.presupuesto_bc3()
        self.obra_aceptada()
        self.valoradas()
        self.en_seguimiento()
        self.rechazado()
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

    # ── Estructura de costes ──

    def estructura(self):
        anio = self.hoy.year
        lineas = []
        for dia, mes, ambito, lugar, descripcion in datos.FESTIVOS:
            lugar = f"{lugar} | " if lugar else ""
            lineas.append(f"{dia:02d}/{mes:02d}/{anio} {ambito} {lugar}{descripcion}")
        calendario.guardar_festivos(anio, "\n".join(lineas), self.actor)
        vacaciones = "\n".join(
            f"{d1:02d}/{m1:02d}/{anio}-{d2:02d}/{m2:02d}/{anio} {texto}"
            for (d1, m1), (d2, m2), texto in datos.VACACIONES_COLECTIVAS
        )
        estructura.guardar_calendario(CalendarioLaboral(anio=anio), "", self.actor, vacaciones)
        for nombre, categoria, tipo, obra, seccion, anios, coste in datos.PERSONAL:
            persona = Personal(nombre=nombre, categoria=categoria, tipo=tipo,
                               pct_obra=Decimal(obra) if obra else None,
                               seccion=self.seccion[seccion] if seccion else None,
                               fecha_alta=self.hoy.replace(year=anio - anios, day=1))  # fmt: skip
            estructura.guardar_personal(persona, self.actor, coste_mensual=Decimal(coste))
        for categoria, concepto, importe, periodicidad, meses in datos.GASTOS:
            gasto = GastoEstructura(categoria=categoria, concepto=concepto,
                                    importe=Decimal(importe), periodicidad=periodicidad,
                                    prorrateo_meses=meses,
                                    vigente_desde=self.hoy.replace(year=anio - 1, month=1,
                                                                   day=1))  # fmt: skip
            estructura.guardar_gasto(gasto, self.actor)

    # ── Biblioteca de cláusulas (antes de los presupuestos, que toman las de por defecto) ──

    def clausulas(self):
        from clausulas import servicios as clausulas
        from clausulas.models import CategoriaClausula, Clausula

        categorias = {c.clave: c for c in CategoriaClausula.objects.all()}
        for clave, texto, seccion, por_defecto in datos.CLAUSULAS:
            clausulas.guardar_clausula(Clausula(
                categoria=categorias[clave], texto=texto, por_defecto=por_defecto,
                seccion=self.seccion[seccion] if seccion else None,
            ), self.actor)  # fmt: skip

    # ── Banco de precios ──

    def banco(self):
        catalogos.importar_bc3(generar.bc3_banco(self.hoy - timedelta(days=90)),
                               "banco-reforma-y-acabados.bc3", self.actor)  # fmt: skip
        self.recurso = {}
        for codigo, tipo, unidad, resumen, precio, dias, fuente in datos.RECURSOS_PROPIOS:
            recurso = Recurso(codigo=codigo, tipo=tipo, unidad=unidad, resumen=resumen,
                              precio=Decimal(precio), fuente_precio=fuente,
                              fecha_precio=self.hoy - timedelta(days=dias),
                              usa_coste_hora=tipo == Recurso.MANO_OBRA)  # fmt: skip
            compra, contenido, peso, volumen = datos.COMPRA_RECURSOS.get(
                codigo, ("", None, None, None)
            )
            recurso.unidad_compra = compra
            recurso.contenido_compra = Decimal(contenido) if contenido else None
            recurso.peso_kg = Decimal(peso) if peso else None
            recurso.volumen_m3 = Decimal(volumen) if volumen else None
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

    def _fichero(self, nombre, tipo="application/octet-stream"):
        if not hasattr(self, "documentos"):
            self.documentos = generar.de_los_clientes(self.hoy)
        return SimpleUploadedFile(nombre, self.documentos[nombre], tipo)

    def presupuesto_pdf(self):
        presupuesto = self._presupuesto("norte", "Laura Ejemplo Vidal", Presupuesto.ESTUDIO,
                                        "INS", datos.OBRA_CLINICA.capitalize(),
                                        "Barcelona")  # fmt: skip
        fichero = self._fichero(generar.PDF_CLINICA, "application/pdf")
        documento = documentos.subir(presupuesto.version_actual, fichero, self.actor)
        documento = documentos.elegir_tramos(documento, documento.tramos, self.actor)
        documentos.importar(self._revisado(documento), self.actor)

    def presupuesto_excel(self):
        presupuesto = self._presupuesto("levante", "Irene Demo Ferrer", Presupuesto.FIRME,
                                        "PYL", datos.OBRA_VIVIENDAS, "Sabadell")  # fmt: skip
        # Los parámetros antes de enlazar partidas: enlazar ya copia y valora la línea
        for campo, valor in datos.PARAMETROS_VIVIENDAS.items():
            setattr(presupuesto, campo, valor)
        presupuesto.fecha_inicio_prevista = self.hoy + timedelta(days=45)
        servicios.guardar_cabecera(presupuesto, self.actor)
        fichero = self._fichero(generar.EXCEL_VIVIENDAS)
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
        self.valorar_viviendas(presupuesto)

    def valorar_viviendas(self, presupuesto):
        """Valorado entero: las enlazadas al banco se copian y el resto se valora a mano con su
        rendimiento y sus materiales (las opcionales también; la in situ y las excluidas, no)."""
        presupuesto.refresh_from_db()
        version = presupuesto.version_actual
        valoracion.valorar_enlazadas(version, self.actor)
        lineas = {ln.codigo: ln for ln in Linea.objects.filter(version=version)}
        for codigo, rendimiento, categoria, recursos in datos.VALORACION_VIVIENDAS:
            linea = lineas[codigo]
            linea.modo_mo, linea.rendimiento = Linea.RENDIMIENTO, Decimal(rendimiento)
            linea.categoria_mo = categoria
            banco = {r.codigo: r.pk for r in self.recurso.values()}
            valoracion.guardar_valoracion(linea, self.actor, [
                valoracion.DatosRecurso(
                    tipo=tipo, codigo=cod, descripcion=descripcion, unidad=unidad,
                    consumo=Decimal(consumo), merma_pct=Decimal(merma), precio=Decimal(precio),
                    precio_origen=fuente, precio_fecha=self.hoy - timedelta(days=30),
                    recurso_id=banco.get(cod),
                )
                for tipo, cod, descripcion, unidad, consumo, merma, precio, fuente in recursos
            ])  # fmt: skip
        self.viviendas = presupuesto

    def presupuesto_bc3(self):
        presupuesto = self._presupuesto("particular", "Elena Prueba Martín",
                                        Presupuesto.ESTUDIO, "ALB", datos.OBRA_REFORMA,
                                        "Sant Cugat del Vallès")  # fmt: skip
        fichero = self._fichero(generar.BC3_REFORMA)
        documento = documentos_bc3.subir(presupuesto.version_actual, fichero, self.actor)
        documentos.importar(self._revisado(documento), self.actor)
        fichero = self._fichero(generar.BC3_MODIFICADO)
        presupuesto.refresh_from_db()
        documento = documentos_bc3.subir(presupuesto.version_actual, fichero, self.actor,
                                         modo=DocumentoCliente.ACTUALIZAR)  # fmt: skip
        documento = versiones.preparar(self._revisado(documento), self.actor)
        versiones.aplicar(documento, self.actor)
        presupuesto.refresh_from_db()
        servicios.guardar_nota(presupuesto.version_actual, "Proyecto modificado tras la visita",
                               self.actor)  # fmt: skip
        self.reforma = presupuesto

    def _desde_el_banco(self, cliente, contacto, tipo, obra, poblacion, lineas):
        """Presupuesto de pladur con líneas copiadas (y valoradas) de partidas del banco."""
        presupuesto = self._presupuesto(cliente, contacto, tipo, "PYL", obra, poblacion)
        for codigo, partida, medicion in lineas:
            linea = servicios.nueva_linea(presupuesto.version_actual, self.actor, codigo=codigo,
                                          resumen=self.partida[partida].resumen, unidad="m2",
                                          medicion_cliente=Decimal(medicion))  # fmt: skip
            servicios.guardar_linea(linea, self.actor, partida=self.partida[partida])
        presupuesto.refresh_from_db()
        return presupuesto

    def _enviado_hace(self, presupuesto, dias):
        """Enviado y fechado como si se hubiera enviado hace `dias` días."""
        estados.enviar(presupuesto, self.actor)
        hace = timezone.now() - timedelta(days=dias)
        Version.objects.filter(presupuesto=presupuesto).update(fecha_envio=hace)
        proxima = seguimiento.proponer_fecha(presupuesto, timezone.localdate(hace))
        Presupuesto.objects.filter(pk=presupuesto.pk).update(fecha_proximo_seguimiento=proxima)
        presupuesto.refresh_from_db()
        return presupuesto

    def obra_aceptada(self):
        """Un presupuesto pequeño de pladur valorado desde el banco, enviado y aceptado: el
        cliente recibe su código y la obra se da de alta con sus líneas de contrato, asignada
        al jefe de obra."""
        presupuesto = self._desde_el_banco("norte", "Marcos Prueba Roca", Presupuesto.FIRME,
                                           datos.OBRA_ACEPTADA, "Terrassa",
                                           datos.LINEAS_ACEPTADA)  # fmt: skip
        presupuesto.obra_prevista_direccion = datos.DIRECCION_ACEPTADA
        presupuesto.fecha_inicio_prevista = self.hoy + timedelta(days=20)
        servicios.guardar_cabecera(presupuesto, self.actor)
        estados.enviar(presupuesto, self.actor)
        obra = obras.aceptar_presupuesto(presupuesto, obras.DatosAlta(
            nombre=datos.OBRA_ACEPTADA, direccion=datos.DIRECCION_ACEPTADA,
            poblacion="Terrassa"), self.actor)  # fmt: skip
        obra.asignados.add(self.por_usuario["jefe"], self.por_usuario["encargado"])
        self.aceptado, self.obra = presupuesto, obra

    def valoradas(self):
        """La obra con la valorada del mes pasado aprobada y la de este mes en borrador (medida
        por el jefe de obra)."""
        seccion = self.seccion["PYL"]
        jefe = self.por_usuario["jefe"]
        mes_pasado = self.hoy.replace(day=1) - timedelta(days=1)
        primera = produccion.abrir_valorada(self.obra, seccion, jefe, hoy=mes_pasado)
        lineas = {lv.linea.codigo: lv.pk for lv in primera.lineas.select_related("linea")}
        produccion.medir(primera, {lineas[c]: Decimal(m) for c, m in datos.VALORADA_1}, jefe)
        produccion.revisar(primera, self.por_usuario["tecnico"])
        produccion.aprobar(primera, self.actor)
        segunda = produccion.abrir_valorada(self.obra, seccion, jefe)
        lineas = {lv.linea.codigo: lv.pk for lv in segunda.lineas.select_related("linea")}
        produccion.medir(segunda, {lineas[c]: Decimal(m) for c, m in datos.VALORADA_2}, jefe)

    def en_seguimiento(self):
        """Obra en firme enviada hace 10 días, con dos contactos registrados."""
        presupuesto = self._desde_el_banco("levante", "Pablo Ejemplo Gil", Presupuesto.FIRME,
                                           datos.OBRA_SEGUIMIENTO, "Sabadell",
                                           datos.LINEAS_SEGUIMIENTO)  # fmt: skip
        self._enviado_hace(presupuesto, 10)
        tecnico = self.por_usuario["tecnico"]
        Presupuesto.objects.filter(pk=presupuesto.pk).update(responsable=tecnico)
        for dias, medio, resultado, nota, proxima in datos.CONTACTOS_SEGUIMIENTO:
            seguimiento.registrar_contacto(
                presupuesto, tecnico, medio=medio, resultado=resultado, nota=nota,
                contacto=self.contacto["Pablo Ejemplo Gil"],
                fecha=self.hoy - timedelta(days=dias),
                proxima_fecha=self.hoy + timedelta(days=proxima) if proxima is not None
                else None,
            )  # fmt: skip

    def rechazado(self):
        """Estudio enviado hace un mes y rechazado por precio, con a quién se adjudicó."""
        presupuesto = self._desde_el_banco("norte", "Laura Ejemplo Vidal", Presupuesto.ESTUDIO,
                                           datos.OBRA_RECHAZADA, "Badalona",
                                           datos.LINEAS_RECHAZADA)  # fmt: skip
        self._enviado_hace(presupuesto, 30)
        estados.rechazar(presupuesto, self.actor, Presupuesto.PRECIO, **datos.RECHAZO)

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
