"""Personal en obra de la demostración: seis operarios con su documentación CAE (uno con la
aptitud médica caducada y otro con el DNI a punto de caducar), asignados a la obra aceptada y a
otra obra nueva, con ausencias, vacaciones y los partes de la semana pasada (con entrada y
salida en el registro de jornada). Uno de ellos tiene usuario (rol Operario) para fichar desde
el móvil. La subcontrata tiene dos trabajadores (uno sin la formación) y hay una máquina en la
obra aceptada. Todo con los servicios de la aplicación y datos inventados."""

from datetime import time, timedelta
from decimal import Decimal

from cae import servicios as cae
from cae.models import DocumentoCAE, Maquina, TipoDocumentoCAE, TrabajadorSubcontrata
from estructura.models import Personal
from estructura.nombres import partir_nombre
from jornada import servicios as jornada
from obras import servicios as obras
from personal import servicios as personal
from personal.calendario import Calendarios
from personal.models import Ausencia
from presupuestos.models import Presupuesto

from . import datos

# Los seis operarios: (nombre en PERSONAL, obra: "aceptada" o "nueva", NIF inventado)
OPERARIOS = [
    ("Pau Ejemplo Font", "aceptada", "00000001R"),
    ("Raúl Demo Vidal", "aceptada", "00000002W"),
    ("Iván Prueba Roca", "aceptada", "00000003A"),
    ("Óscar Ejemplo Gil", "nueva", "00000004G"),
    ("Joan Demo Serra", "nueva", "00000005M"),
    ("David Prueba Pons", "nueva", "00000006Y"),
]
OBRA_NUEVA = "Reforma de los aseos de la planta baja"
LINEAS_NUEVA = [("01.01", "PYL-001", "64.20"), ("01.02", "PYL-003", "38.50")]
DIAS_NUEVA_ALTA, DIAS_NUEVA_ENVIO, DIAS_NUEVA_ACEPTADA = 24, 22, 18

# Documentos de cada trabajador: (tipo, meses desde la expedición hasta hoy)
DOCUMENTOS = [("DNI o NIE", 30), ("Aptitud médica", 4), ("Contrato de trabajo", 14),
              ("Alta en la Seguridad Social", 14), ("Formación en prevención del puesto", 10),
              ("Entrega de equipos de protección individual", 6),
              ("Tarjeta profesional del sector", 24)]  # fmt: skip
CADUCADO = ("Óscar Ejemplo Gil", "Aptitud médica", -5)  # caducó hace 5 días
POR_CADUCAR = ("Raúl Demo Vidal", "DNI o NIE", 12)  # caduca en 12 días
OPERARIO_CON_USUARIO = "Raúl Demo Vidal"  # el usuario «operario»
# Trabajadores de la subcontrata: (nombre, NIF inventado, sin la formación, entra en la obra)
TRABAJADORES_SUBCONTRATA = [("Iker Demo Ferrer", "00000007F", False, True),
                            ("Marc Prueba Riera", "00000008P", True, False)]  # fmt: skip
MAQUINA = ("Plataforma elevadora Demo", "PE-DEMO-1")
COSTE_MAQUINA_DIA = "85"  # alquiler por día
DOCUMENTOS_MAQUINA = ["Revisión o inspección técnica", "Seguro de la máquina",
                      "Declaración de conformidad"]  # fmt: skip
DOCUMENTOS_SUBCONTRATA = ["Inscripción en el registro de empresas acreditadas",
                          "Certificado de estar al corriente con Hacienda",
                          "Certificado de estar al corriente con la Seguridad Social",
                          "Seguro de responsabilidad civil", "Modalidad preventiva"]  # fmt: skip


def cargar(carga, hace):
    """`carga` es la carga de la demo (usuarios, obra aceptada, terceros…); `hace`, su reloj."""
    hoy = carga.hoy
    admin, encargado = carga.por_usuario["administracion"], carga.por_usuario["encargado"]
    personas = {}
    for nombre, _, nif in OPERARIOS:
        persona = buscar_persona(nombre)
        persona.nif = nif
        persona._history_user = carga.actor
        persona.save(update_fields=["nif"])
        personas[nombre] = persona
    nueva = _obra_nueva(carga, hace)
    obra_de = {"aceptada": carga.obra, "nueva": nueva}

    # Documentación CAE (antes de asignar: se comprueba al asignar)
    tipos = {t.nombre: t for t in TipoDocumentoCAE.objects.all()}
    for nombre, persona in personas.items():
        for tipo, meses in DOCUMENTOS:
            _documento(tipos[tipo], hoy, meses, admin, personal=persona,
                       caduca_en=_caduca_en(nombre, tipo))  # fmt: skip
    subcontrata = carga.tercero["techos"]
    for tipo in DOCUMENTOS_SUBCONTRATA:
        _documento(tipos[tipo], hoy, 1, admin, tercero=subcontrata)
    trabajadores = []
    for nombre, nif, sin_formacion, entra in TRABAJADORES_SUBCONTRATA:
        trabajador = TrabajadorSubcontrata(subcontrata=subcontrata, nombre=nombre, nif=nif,
                                           categoria="Oficial")  # fmt: skip
        cae.guardar_trabajador(trabajador, admin)
        for tipo, meses in DOCUMENTOS:
            if not (sin_formacion and tipo == "Formación en prevención del puesto"):
                _documento(tipos[tipo], hoy, meses, admin, trabajador_subcontrata=trabajador)
        trabajadores.append((trabajador, entra))
    maquina = cae.guardar(Maquina(nombre=MAQUINA[0], identificador=MAQUINA[1],
                                  coste=Decimal(COSTE_MAQUINA_DIA)), admin)  # fmt: skip
    for tipo in DOCUMENTOS_MAQUINA:
        _documento(tipos[tipo], hoy, 2, admin, maquina=maquina)

    # El operario con usuario: ficha desde el móvil y ve sus partes y su calendario
    persona = personas[OPERARIO_CON_USUARIO]
    persona.usuario = carga.por_usuario["operario"]
    persona._history_user = carga.actor
    persona.save(update_fields=["usuario"])

    # Asignaciones: desde el día siguiente a aceptar cada obra, sin fin
    inicio = {"aceptada": hoy - timedelta(days=datos.DIAS_OBRA_ACEPTADA - 1),
              "nueva": hoy - timedelta(days=DIAS_NUEVA_ACEPTADA - 1)}  # fmt: skip
    for nombre, obra, _ in OPERARIOS:
        desde = inicio[obra]
        with hace((hoy - desde).days + 1, hora=8):
            personal.asignar(personas[nombre], obra_de[obra], desde, None, carga.actor)
    desde = inicio["aceptada"] + timedelta(days=7)
    with hace((hoy - desde).days + 1, hora=8):
        for trabajador, entra in trabajadores:
            if entra:
                personal.asignar_otro(trabajador, carga.obra, desde, None, carga.actor)
        personal.asignar_otro(maquina, carga.obra, desde, desde + timedelta(days=20), carga.actor,
                              nota="Para los techos altos del vestíbulo")  # fmt: skip

    # Ausencias: vacaciones disfrutadas, una visita médica la semana pasada y vacaciones
    # planificadas (si caben en el año)
    lunes = personal.lunes_de(hoy) - timedelta(days=7)
    ausencias = [("Raúl Demo Vidal", Ausencia.VACACIONES, hoy - timedelta(days=45), 3, ""),
                 ("Iván Prueba Roca", Ausencia.VACACIONES, hoy - timedelta(days=60), 5, ""),
                 ("David Prueba Pons", Ausencia.PERMISO, lunes + timedelta(days=2), 1,
                  "Visita médica"),
                 ("Pau Ejemplo Font", Ausencia.VACACIONES, hoy + timedelta(days=3), 2,
                  "Asuntos propios a cuenta de vacaciones")]  # fmt: skip
    for nombre, tipo, desde, dias, nota in ausencias:
        hasta = desde + timedelta(days=dias - 1)
        if hasta.year != hoy.year or desde < personas[nombre].fecha_alta:
            continue
        personal.guardar_ausencia(Ausencia(personal=personas[nombre], tipo=tipo, desde=desde,
                                           hasta=hasta, nota=nota), carga.actor)  # fmt: skip

    # Partes de la semana pasada, de lunes a viernes, rellenos por el encargado
    calendarios = Calendarios(lunes, lunes + timedelta(days=4))
    for obra in (carga.obra, nueva):
        lineas = list(obra.lineas.order_by("codigo"))
        quienes = [personas[n] for n, o, _ in OPERARIOS if obra_de[o] == obra]
        dias = {p.pk: {d.fecha: d for d in calendarios.de(p)} for p in quienes}
        for n in range(5):
            fecha = lunes + timedelta(days=n)
            filas = [jornada.FilaParte(p, Decimal("8"), lineas[(i + n) % len(lineas)],
                                       entrada=time(7, 30), salida=time(16, 0))
                     for i, p in enumerate(quienes)
                     if dias[p.pk][fecha].trabaja and dias[p.pk][fecha].obra == obra]  # fmt: skip
            if filas:
                with hace((hoy - fecha).days, hora=17):
                    jornada.guardar_parte(obra, fecha, filas, encargado, hoy=fecha)
    return nueva


def _caduca_en(nombre, tipo):
    for quien, que, dias in (CADUCADO, POR_CADUCAR):
        if (quien, que) == (nombre, tipo):
            return dias
    return None


def buscar_persona(completo):
    """La persona de la demo por su nombre completo."""
    nombre, primero, segundo, _ = partir_nombre(completo)
    return Personal.objects.get(nombre=nombre, primer_apellido=primero,
                                segundo_apellido=segundo)  # fmt: skip


def _documento(tipo, hoy, meses, actor, caduca_en=None, **titular):
    expedicion = hoy - timedelta(days=30 * meses)
    caducidad = None
    if caduca_en is not None:
        caducidad = hoy + timedelta(days=caduca_en)
        expedicion = min(expedicion, caducidad - timedelta(days=365))
    elif tipo.caduca and not tipo.meses_validez:
        caducidad = expedicion + timedelta(days=365 * 5)
    documento = DocumentoCAE(tipo=tipo, fecha_expedicion=expedicion, fecha_caducidad=caducidad,
                             apto=True if tipo.solo_apto else None, **titular)  # fmt: skip
    return cae.guardar_documento(documento, actor)


def _obra_nueva(carga, hace):
    """Otra obra pequeña del mismo cliente, aceptada hace unos días."""
    with hace(DIAS_NUEVA_ALTA):
        presupuesto = carga._desde_el_banco("norte", "Marcos Prueba Roca", Presupuesto.FIRME,
                                            OBRA_NUEVA, "Villaejemplo", LINEAS_NUEVA)  # fmt: skip
    carga._enviado_hace(presupuesto, DIAS_NUEVA_ENVIO)
    with hace(DIAS_NUEVA_ACEPTADA, hora=13):
        obra = obras.aceptar_presupuesto(presupuesto, obras.DatosAlta(
            nombre=OBRA_NUEVA, direccion="Plaza Demo, 3", poblacion="Villaejemplo",
            provincia="madrid"),
            carga.actor)  # fmt: skip
        obra.asignados.add(carga.por_usuario["jefe"], carga.por_usuario["encargado"])
    return obra
