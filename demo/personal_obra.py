"""Personal en obra de la demostración: toda la plantilla con su documentación CAE en regla
(solo un DNI a punto de caducar), seis operarios asignados a la obra aceptada y a otra obra
nueva, con ausencias y vacaciones. En la obra aceptada, los partes llevan a cada partida las
horas del presupuesto de lo producido en cada mes (un poco más); en la nueva, igual: los del
mes pasado (su valorada, aprobada) y los de este mes desde el lunes de la semana pasada (su
valorada, en borrador), con entrada y salida en el registro de jornada. Uno de ellos tiene
usuario (rol Operario) para fichar desde el móvil. Las subcontratas tienen su documentación en
regla; la de techos, dos trabajadores (uno sin la formación). Una máquina pasa unos días en la
obra aceptada. Todo con los servicios de la aplicación y datos inventados."""

from datetime import timedelta
from decimal import Decimal

from cae import servicios as cae
from cae.models import DocumentoCAE, Maquina, TipoDocumentoCAE, TrabajadorSubcontrata
from estructura.models import Personal
from estructura.nombres import partir_nombre
from obras import servicios as obras
from personal import servicios as personal
from personal.models import Ausencia
from presupuestos import servicios as servicios_presupuestos
from presupuestos.models import Presupuesto
from terceros.models import Tercero

from . import costes_obras, datos

# Los seis operarios: (nombre en PERSONAL, obra: "aceptada" o "nueva", NIF inventado)
OPERARIOS = [
    ("Pau Ejemplo Font", "aceptada", "00000001R"),
    ("Raúl Demo Vidal", "aceptada", "00000002W"),
    ("Iván Prueba Roca", "aceptada", "00000003A"),
    ("Óscar Ejemplo Gil", "nueva", "00000004G"),
    ("Joan Demo Serra", "nueva", "00000005M"),
    ("David Prueba Pons", "nueva", "00000006Y"),
]
OBRA_NUEVA = "Reforma de la planta baja del centro de formación"
LINEAS_NUEVA = [("01.01", "PYL-001", "320.00"), ("01.02", "PYL-003", "120.00")]
DIAS_NUEVA_ALTA, DIAS_NUEVA_ENVIO, DIAS_NUEVA_ACEPTADA = 46, 44, 40
# Su primera valorada (el mes pasado), aprobada, y la de este mes, en borrador: el techo pasa
# de lo contratado en más de un 10 % (aviso). Mediciones a origen
VALORADA_NUEVA_1 = [("01.01", "300.00"), ("01.02", "100.00")]
VALORADA_NUEVA = [("01.01", "300.00"), ("01.02", "135.00")]

# Documentos de cada trabajador: (tipo, meses desde la expedición hasta hoy)
DOCUMENTOS = [("DNI o NIE", 30), ("Aptitud médica", 4), ("Contrato de trabajo", 14),
              ("Alta en la Seguridad Social", 14), ("Formación en prevención del puesto", 10),
              ("Entrega de equipos de protección individual", 6),
              ("Tarjeta profesional del sector", 24)]  # fmt: skip
POR_CADUCAR = ("Raúl Demo Vidal", "DNI o NIE", 12)  # caduca en 12 días
OPERARIO_CON_USUARIO = "Raúl Demo Vidal"  # el usuario «operario»
# Trabajadores de la subcontrata: (nombre, NIF inventado, sin la formación, entra en la obra)
TRABAJADORES_SUBCONTRATA = [("Iker Demo Ferrer", "00000007F", False, True),
                            ("Marc Prueba Riera", "00000008P", True, False)]  # fmt: skip
MAQUINA = ("Plataforma elevadora Demo", "PE-DEMO-1")
COSTE_MAQUINA_DIA = "85"  # alquiler por día
DIAS_MAQUINA = 4  # la plataforma, unos días para los techos altos del vestíbulo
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
    for persona in Personal.objects.order_by("pk"):  # toda la plantilla, lo que se le pide
        requeridos = set(cae.requeridos_persona(persona, con_obra=True))
        for tipo, meses in DOCUMENTOS:
            if tipos[tipo] in requeridos:
                _documento(tipos[tipo], hoy, meses, admin, personal=persona,
                           caduca_en=_caduca_en(persona, tipo))  # fmt: skip
    for tercero in Tercero.objects.filter(es_subcontrata=True).order_by("pk"):
        for tipo in DOCUMENTOS_SUBCONTRATA:
            _documento(tipos[tipo], hoy, 1, admin, tercero=tercero)
    subcontrata = carga.tercero["techos"]
    trabajadores = []
    for nombre, nif, sin_formacion, entra in TRABAJADORES_SUBCONTRATA:
        trabajador = TrabajadorSubcontrata(subcontrata=subcontrata, nombre=nombre, nif=nif,
                                           categoria="Oficial")  # fmt: skip
        cae.guardar_trabajador(trabajador, admin)
        for tipo, meses in DOCUMENTOS:
            if tipos[tipo].para_subcontratas and not (
                    sin_formacion and tipo == "Formación en prevención del puesto"):  # fmt: skip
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
        personal.asignar_otro(maquina, carga.obra, desde, desde + timedelta(days=DIAS_MAQUINA - 1),
                              carga.actor, nota="Para los techos altos del vestíbulo")  # fmt: skip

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

    # Obra aceptada: las horas de lo producido cada mes, en los últimos días de cada periodo
    _partes_por_produccion(carga, hace, [personas[n] for n, o, _ in OPERARIOS if o == "aceptada"],
                           inicio["aceptada"], encargado)  # fmt: skip
    # Obra nueva: la valorada del mes pasado, aprobada, y la de este mes en borrador; los partes
    # con las horas del presupuesto de lo producido en cada una y su material
    _valoradas_nueva(carga, hace, nueva, [personas[n] for n, o, _ in OPERARIOS if o == "nueva"],
                     inicio["nueva"])  # fmt: skip
    return nueva


def _caduca_en(persona, tipo):
    quien, que, dias = POR_CADUCAR
    return dias if (persona == buscar_persona(quien) and que == tipo) else None


def _partes_por_produccion(carga, hace, quienes, inicio, encargado):
    """Partes de la obra aceptada: por cada periodo (el mes pasado y este), las horas de cada
    partida propia (no subcontratada) = horas por unidad × lo producido en el periodo × un
    poco más, repartidas en jornadas de 8 h de los operarios asignados, del último día
    laborable del periodo hacia atrás."""
    obra, hoy = carga.obra, carga.hoy
    lineas = {ln.codigo: ln for ln in obra.lineas.select_related("partida_origen")}
    subcontratadas = set(datos.LINEAS_SUBCONTRATA)
    factor = Decimal(datos.FACTOR_HORAS)
    fin_mes_pasado = hoy.replace(day=1) - timedelta(days=1)
    anterior = {}
    periodos = []
    for medicion, desde, hasta in ((datos.VALORADA_1, inicio, fin_mes_pasado),
                                   (datos.VALORADA_2, hoy.replace(day=1),
                                    hoy - timedelta(days=1))):  # fmt: skip
        pendientes = []
        for codigo, origen in medicion:
            producido = Decimal(origen) - anterior.get(codigo, Decimal("0"))
            anterior[codigo] = Decimal(origen)
            linea = lineas[codigo]
            if codigo in subcontratadas or producido <= 0 or not linea.partida_origen:
                continue
            horas = (producido * linea.partida_origen.horas_ud * factor * 2).to_integral_value() / 2
            pendientes.append([linea, horas])
        periodos.append((desde, hasta, pendientes))
    for desde, hasta, pendientes in periodos:
        costes_obras.repartir(carga, hace, obra, quienes, desde, hasta, pendientes)


def _valoradas_nueva(carga, hace, obra, quienes, desde):
    """La valorada del mes pasado (aprobada), con sus partes del último día laborable hacia
    atrás, y la de este mes (en borrador, con el aviso de exceso del techo), con sus partes
    desde el lunes de la semana pasada (o desde el día 1) hacia delante; el material de todo
    lo producido, recibido al empezar."""
    from obras import produccion

    from .informes import _valorada

    hoy, jefe = carga.hoy, carga.por_usuario["jefe"]
    fin_mes_pasado = hoy.replace(day=1) - timedelta(days=1)
    primera = dict(VALORADA_NUEVA_1)
    valorada, medir = _valorada(carga, hace, obra, (hoy - fin_mes_pasado).days,
                                lambda linea: Decimal(primera[linea.codigo]))  # fmt: skip
    valorada = medir()
    with hace(0, hora=18):
        borrador = produccion.abrir_valorada(obra, carga.seccion["PYL"], jefe)
        medidas = {lv.linea.codigo: lv.pk for lv in borrador.lineas.select_related("linea")}
        produccion.medir(borrador, {medidas[c]: Decimal(m) for c, m in VALORADA_NUEVA}, jefe)
    lineas = {ln.codigo: ln for ln in obra.lineas.select_related("partida_origen")}
    lunes = personal.lunes_de(hoy) - timedelta(days=7)
    anterior = {}
    for actual, origenes, hacia_atras in ((valorada, VALORADA_NUEVA_1, True),
                                          (borrador, VALORADA_NUEVA, False)):  # fmt: skip
        pendientes = []
        for codigo, origen in origenes:
            hecho = Decimal(origen) - anterior.get(codigo, Decimal("0"))
            anterior[codigo] = Decimal(origen)
            if hecho > 0:
                pendientes.append([lineas[codigo], costes_obras.horas(lineas[codigo], hecho)])
        periodo = actual.periodo
        if hacia_atras:
            inicio, fin = max(periodo.desde, desde), periodo.hasta
        else:
            inicio, fin = max(periodo.desde, lunes), hoy - timedelta(days=1)
        costes_obras.repartir(carga, hace, obra, quienes, inicio, fin, pendientes, hacia_atras)
    producido = {lineas[c]: Decimal(m) for c, m in VALORADA_NUEVA}
    dias = (hoy - desde).days
    costes_obras.comprar(carga, hace, obra, dias - 1, costes_obras.materiales(producido),
                         dias - 3)  # fmt: skip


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
        # empieza el día siguiente a aceptarla, cuando entra su gente
        presupuesto.fecha_inicio_prevista = datos.laborable(
            carga.hoy - timedelta(days=DIAS_NUEVA_ACEPTADA - 1))  # fmt: skip
        servicios_presupuestos.guardar_cabecera(presupuesto, carga.actor)
    carga._enviado_hace(presupuesto, DIAS_NUEVA_ENVIO)
    with hace(DIAS_NUEVA_ACEPTADA, hora=13):
        obra = obras.aceptar_presupuesto(presupuesto, obras.DatosAlta(
            nombre=OBRA_NUEVA, direccion="Plaza Demo, 3", poblacion="Villaejemplo",
            provincia="madrid"),
            carga.actor)  # fmt: skip
        obra.asignados.add(carga.por_usuario["jefe"], carga.por_usuario["encargado"])
    return obra
