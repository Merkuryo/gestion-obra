"""Datos para el cuadro de mando y los informes: presupuestos de los últimos meses (aceptados,
rechazados por distintos motivos, caducados y pendientes), una obra de hace unos meses ya
liquidada (precio contradictorio, dos valoradas, proformas del cliente cruzadas, dos
subcontratas con su valorada y su proforma pagada, cerradas y evaluadas, tres operarios con
sus partes, el material y el alquiler comprados y pagados, certificación final aprobada y en
garantía), otra obra en curso con su primera valorada, sus partes y su material, y un
comparativo de ofertas abierto en el que una subcontrata sale con aviso por su evaluación.
Cada obra con un margen creíble (del 12 al 20 %). Todo con los servicios de la app y datos
inventados."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from presupuestos import estados, servicios
from presupuestos.models import Presupuesto

from .datos import laborable

D = Decimal

# Presupuestos de los últimos meses: (días del alta, días del envío, cliente, persona de
# contacto, tipo, obra prevista, población, líneas, qué pasó)
RECHAZADO, CADUCADO, PENDIENTE, LIQUIDADA, EN_CURSO = (
    "rechazado", "caducado", "pendiente", "liquidada", "en_curso")  # fmt: skip
HISTORICO = [
    (300, 297, "norte", "Laura Ejemplo Vidal", Presupuesto.ESTUDIO,
     "Falso techo de la escuela de música", "Terrassa", [("01", "PYL-003", "310.00")],
     (RECHAZADO, Presupuesto.PRECIO, "Techos Prueba Costa SL", "5900.00")),
    (275, 272, "levante", "Irene Demo Ferrer", Presupuesto.FIRME,
     "Tabiquería y techos de 8 viviendas", "Sabadell",
     [("01.01", "PYL-001", "420.00"), ("01.02", "PYL-002", "180.00"),
      ("01.03", "PYL-003", "260.00")], (LIQUIDADA,)),
    (245, 241, "norte", "Laura Ejemplo Vidal", Presupuesto.ESTUDIO,
     "Trasdosados del polideportivo", "Badalona", [("01", "PYL-002", "690.00")],
     (RECHAZADO, Presupuesto.PLAZO, "", "")),
    (215, 212, "particular", "Elena Prueba Martín", Presupuesto.ESTUDIO,
     "Techo del salón y la cocina", "Sant Cugat del Vallès", [("01", "PYL-003", "48.00")],
     (CADUCADO,)),
    (190, 186, "levante", "Pablo Ejemplo Gil", Presupuesto.FIRME,
     "Tabiques del local comercial", "Sabadell", [("01", "PYL-001", "140.00")],
     (RECHAZADO, Presupuesto.PERDIDO, "", "")),
    (160, 155, "norte", "Marcos Prueba Roca", Presupuesto.FIRME,
     "Tabiquería y techos de la clínica veterinaria", "Barcelona",
     [("01.01", "PYL-001", "310.00"), ("01.02", "PYL-003", "275.00")], (EN_CURSO,)),
    (130, 126, "levante", "Irene Demo Ferrer", Presupuesto.ESTUDIO,
     "Falsos techos de la residencia", "Sabadell", [("01", "PYL-003", "880.00")],
     (RECHAZADO, Presupuesto.PRECIO, "Techos Prueba Costa SL", "21400.00")),
    (100, 96, "norte", "Laura Ejemplo Vidal", Presupuesto.ESTUDIO,
     "Tabiquería del centro de día", "Badalona", [("01", "PYL-001", "560.00")],
     (CADUCADO,)),
    (75, 71, "levante", "Pablo Ejemplo Gil", Presupuesto.ESTUDIO,
     "Trasdosados de la promoción de 20 viviendas", "Sabadell",
     [("01", "PYL-002", "1250.00")], (RECHAZADO, Presupuesto.SIN_RESPUESTA, "", "")),
    (55, 52, "norte", "Laura Ejemplo Vidal", Presupuesto.ESTUDIO,
     "Techos del aulario", "Terrassa", [("01", "PYL-003", "430.00")],
     (RECHAZADO, Presupuesto.PRECIO, "", "")),
]  # fmt: skip

# La obra liquidada: aceptada, primera valorada (60 %), precio contradictorio aceptado,
# segunda valorada (todo, con un 3 % de más en el trasdosado), terminada y certificada
DIAS_LIQUIDADA_ACEPTADA = 266
DIAS_VALORADA_1, DIAS_CONTRADICTORIO, DIAS_VALORADA_2 = 230, 214, 200
DIAS_TERMINADA, DIAS_CERTIFICADA = 190, 182
CONTRADICTORIO = {
    "codigo": "PC.01", "unidad": "ml",
    "descripcion": "Refuerzo de perfilería para colgar armarios altos en la cocina",
    "precio": D("18.50"), "medicion_estimada": D("64"),
    "justificacion": "No estaba en el proyecto: lo pide la propiedad al replantear las cocinas.",
}  # fmt: skip
MEDICION_CONTRADICTORIO = D("66")
REFERENCIA_CONTRADICTORIO = "Correo de la dirección facultativa del 12/03"
PRIMERA = D("0.60")
EXCESO = {"01.02": D("1.03")}
# Subcontratas de la obra liquidada y su evaluación al terminar: (subcontrata, línea,
# % del precio de venta, parte de la medición, notas de calidad, plazo, documentación y precio,
# comentario). Techos hace todo el falso techo; la del trasdosado, la planta primera (el 40 %):
# se retrasó y el resto lo hizo la plantilla propia
SUBCONTRATAS_LIQUIDADA = [
    ("techos", "01.03", "72", "1", (5, 4, 5, 4), "Buen acabado y en plazo."),
    ("pinturas", "01.02", "70", "0.40", (2, 1, 3, 3),
     "Retrasó dos semanas el trasdosado y hubo que repasar juntas."),
]  # fmt: skip
# La plantilla propia en la obra liquidada (su documentación de entonces, ya renovada)
OPERARIOS_LIQUIDADA = ["Carlos Ejemplo Ruiz", "Hugo Demo Navarro", "Pau Ejemplo Font"]
HORAS_CONTRADICTORIO = D("0.30")  # h/ml del refuerzo (no tiene partida del presupuesto)
# Material del refuerzo por ml: montante de 48 mm (con su merma)
MATERIAL_CONTRADICTORIO = {"MT-48": D("2.10")}
# Lo que no es material del descompuesto: (descripción, cantidad, precio, tipo de coste)
ALQUILER_ANDAMIO = ("Alquiler de andamio tubular (semana)", "6", "180", "maquinaria")
CONTENEDOR = ("Contenedor de escombros de 6 m³", "2", "195", "otros")
# La obra en curso: primera valorada del mes pasado, hecha por dos operarios
PRIMERA_EN_CURSO = D("0.40")
OPERARIOS_EN_CURSO = ["Carlos Ejemplo Ruiz", "Hugo Demo Navarro"]
# Comparativo abierto en la obra aceptada (la del resultado de la obra): tabique, con las
# ofertas de dos subcontratas (precio por m²); la segunda sale con aviso por su evaluación
COMPARATIVO = "Tabique de las oficinas (01.01)"
OFERTAS = [("techos", "1.00"), ("pinturas", "0.93")]  # × el coste estimado propio


def cargar(carga, hace):
    """Después de la obra aceptada, la nueva y las compras (usa sus partidas y terceros)."""
    for fila in HISTORICO:
        _historico(carga, hace, *fila)
    _comparativo(carga, hace)


def _historico(carga, hace, alta, envio, cliente, contacto, tipo, obra, poblacion, lineas,
               final):  # fmt: skip
    que = final[0]
    with hace(alta):
        presupuesto = carga._desde_el_banco(cliente, contacto, tipo, obra, poblacion, lineas)
        inicio = _inicio_previsto(carga, que)
        if inicio is not None:
            presupuesto.fecha_inicio_prevista = inicio
            servicios.guardar_cabecera(presupuesto, carga.actor)
    carga._enviado_hace(presupuesto, envio)
    if que == RECHAZADO:
        _, motivo, adjudicado, precio = final
        with hace(max(envio - 12, 1), hora=16):
            estados.rechazar(presupuesto, carga.actor, motivo, adjudicado_a=adjudicado,
                             precio_adjudicacion=D(precio) if precio else None)  # fmt: skip
    elif que == CADUCADO:
        dia = carga.hoy - timedelta(days=envio - presupuesto.validez_dias - 1)
        with hace((carga.hoy - dia).days, hora=6):
            estados.caducar_vencidos(dia, solo=presupuesto.pk)
    elif que == LIQUIDADA:
        _liquidada(carga, hace, presupuesto, obra, poblacion)
    elif que == EN_CURSO:
        _en_curso(carga, hace, presupuesto, obra, poblacion, alta - 8)


def _inicio_previsto(carga, que):
    """El día en que empieza la obra que se acepta: la liquidada, cuando entran sus operarios;
    la que está en curso, el día 1 del mes pasado (su primera valorada); un sábado o un
    domingo pasan al lunes."""
    if que == LIQUIDADA:
        return laborable(carga.hoy - timedelta(days=DIAS_LIQUIDADA_ACEPTADA - 3))
    if que == EN_CURSO:
        return laborable((carga.hoy.replace(day=1) - timedelta(days=1)).replace(day=1))
    return None


def _aceptar(carga, hace, presupuesto, nombre, poblacion, dias):
    from obras import servicios as obras

    with hace(dias, hora=13):
        obra = obras.aceptar_presupuesto(presupuesto, obras.DatosAlta(
            nombre=nombre, poblacion=poblacion, provincia="barcelona"),
            carga.actor)  # fmt: skip
        obra._history_user = carga.actor
        obra._change_reason = "Asignada al jefe de obra"
        obra.asignados.add(carga.por_usuario["jefe"])
        del obra._change_reason
    return obra


def _valorada(carga, hace, obra, dias, medir):
    """Abre la valorada del periodo `dias` atrás, mide con `medir(linea_de_contrato)` (la
    medición a origen) y la deja revisada y aprobada."""
    from obras import produccion

    seccion = carga.seccion["PYL"]
    jefe, tecnico = carga.por_usuario["jefe"], carga.por_usuario["tecnico"]
    dia = carga.hoy - timedelta(days=dias)
    with hace(dias, hora=17):
        valorada = produccion.abrir_valorada(obra, seccion, jefe, hoy=dia)
    return valorada, lambda: _medir_y_aprobar(carga, hace, valorada, dias, medir, jefe, tecnico)


def _medir_y_aprobar(carga, hace, valorada, dias, medir, jefe, tecnico):
    from obras import produccion

    with hace(dias, hora=18):
        filas = valorada.lineas.select_related("linea")
        produccion.medir(valorada, {lv.pk: medir(lv.linea) for lv in filas}, jefe)
    with hace(max(dias - 2, 0), hora=9):
        produccion.revisar(valorada, tecnico)
        produccion.aprobar(valorada, carga.actor)
    valorada.refresh_from_db()
    return valorada


def _proforma_del_cliente(carga, hace, obra, valorada, numero, dias):
    from proformas import servicios as proformas
    from proformas.models import ProformaRecibida

    administracion = carga.por_usuario["administracion"]
    with hace(dias, hora=11):
        regimen = "general" if obra.sin_isp else "isp"
        recibida = ProformaRecibida(
            obra=obra, seccion=valorada.seccion, numero_cliente=numero,
            fecha=carga.hoy - timedelta(days=dias), desde=valorada.periodo.desde,
            hasta=valorada.periodo.hasta, base=valorada.importe_periodo, pct_retencion=D("5"),
            regimen_iva=regimen, pct_iva=proformas.pct_iva(regimen, obra))  # fmt: skip
        recibida = proformas.registrar_recibida(recibida, administracion)
        proformas.cruzar(recibida, valorada, ProformaRecibida.CONFORME, administracion,
                         hoy=carga.hoy - timedelta(days=dias))  # fmt: skip
    # Facturada a los dos días y cobrada a los 60 (lo que no se retiene)
    with hace(dias - 2, hora=10):
        proformas.marcar_facturada_recibida(recibida, administracion, f"F-{numero}",
                                            carga.hoy - timedelta(days=dias - 2))  # fmt: skip
    with hace(dias - 60, hora=10):
        recibida.refresh_from_db()
        proformas.registrar_cobro(
            recibida,
            recibida.total - proformas.cobrado(recibida),
            administracion,
            carga.hoy - timedelta(days=dias - 60),
        )


def _liquidada(carga, hace, presupuesto, nombre, poblacion):
    from certificacion import servicios as certificacion
    from certificacion.models import CertificacionFinal
    from evaluaciones import servicios as evaluaciones
    from obras import estados as estados_obra
    from subcontratacion import servicios as subcontratacion

    tecnico = carga.por_usuario["tecnico"]
    administracion = carga.por_usuario["administracion"]
    obra = _aceptar(carga, hace, presupuesto, nombre, poblacion, DIAS_LIQUIDADA_ACEPTADA)
    seccion = carga.seccion["PYL"]
    lineas = {linea.codigo: linea for linea in obra.lineas.all()}
    # Subcontratas contratadas al empezar
    contratos = []
    with hace(DIAS_LIQUIDADA_ACEPTADA - 2, hora=10):
        for clave, codigo, pct, parte, *_ in SUBCONTRATAS_LIQUIDADA:
            linea = lineas[codigo]
            contrato = subcontratacion.crear_contrato(obra, seccion, carga.tercero[clave],
                                                      tecnico)  # fmt: skip
            precio = (linea.precio * D(pct) / 100).quantize(D("0.01"))
            medicion = (linea.medicion_contratada * D(parte)).quantize(D("0.01"))
            subcontratacion.guardar_lineas(contrato, {linea.pk: (medicion, precio)},
                                           tecnico)  # fmt: skip
            contratos.append(subcontratacion.aprobar_contrato(contrato, carga.actor))
    # Primera valorada: el 60 % de todo
    _, medir = _valorada(
        carga,
        hace,
        obra,
        DIAS_VALORADA_1,
        lambda linea: (linea.medicion_contratada * PRIMERA).quantize(D("0.01")),
    )
    primera = medir()
    _proforma_del_cliente(carga, hace, obra, primera, "LEV-0412", DIAS_VALORADA_1 - 6)
    # La del trasdosado: su parte, en la primera valorada; se le paga y se cierra su contrato
    _subcontrata(carga, hace, contratos[1], DIAS_VALORADA_1, cerrar=True)
    # Precio contradictorio: propuesto, aprobado por Gerencia y aceptado por el cliente con la
    # segunda valorada abierta, donde se mide
    with hace(DIAS_CONTRADICTORIO, hora=12):
        pc = certificacion.proponer(obra, certificacion.DatosContradictorio(
            seccion=seccion, **CONTRADICTORIO), tecnico)  # fmt: skip
        certificacion.aprobar_contradictorio(pc, carga.actor)
    final = {codigo: (linea.medicion_contratada * EXCESO.get(codigo, 1)).quantize(D("0.01"))
             for codigo, linea in lineas.items()}  # fmt: skip
    segunda, _medir = _valorada(carga, hace, obra, DIAS_VALORADA_2, lambda linea: final.get(
        linea.codigo, MEDICION_CONTRADICTORIO))  # fmt: skip
    with hace(DIAS_VALORADA_2, hora=13):
        certificacion.aceptar_cliente(pc, carga.hoy - timedelta(days=DIAS_VALORADA_2 + 1),
                                      REFERENCIA_CONTRADICTORIO, administracion)  # fmt: skip
    segunda = _medir()
    _proforma_del_cliente(carga, hace, obra, segunda, "LEV-0533", DIAS_VALORADA_2 - 6)
    # Techos: una valorada con todo lo suyo, su proforma emitida y pagada; terminó su parte y
    # Gerencia cierra el contrato (se evalúa con la obra certificada)
    _subcontrata(carga, hace, contratos[0], DIAS_VALORADA_2, cerrar=True)
    # La plantilla propia: partes con las horas del presupuesto de lo suyo (un 2 % más) y el
    # material del descompuesto, comprado, facturado y pagado
    _plantilla_liquidada(carga, hace, obra, primera, segunda, contratos)
    # Terminada, certificada y en garantía; las subcontratas, evaluadas
    with hace(DIAS_TERMINADA, hora=17):
        estados_obra.cambiar(obra, "terminar", carga.actor)
    with hace(DIAS_CERTIFICADA + 2, hora=10):
        cf = certificacion.preparar(obra, seccion, administracion)
        if certificacion.liquidar(
            obra, seccion, carga.hoy - timedelta(days=DIAS_CERTIFICADA)
        ).desviacion:
            certificacion.guardar_cierre(cf, CertificacionFinal.RECONOCIDA,
                                         "Diferencias de redondeo de las proformas", "",
                                         administracion)  # fmt: skip
    with hace(DIAS_CERTIFICADA, hora=12):
        certificacion.aprobar(cf, carga.actor, hoy=carga.hoy - timedelta(days=DIAS_CERTIFICADA))
        for contrato, (*_, notas, comentario) in zip(contratos, SUBCONTRATAS_LIQUIDADA,
                                                     strict=True):  # fmt: skip
            contrato.refresh_from_db()
            calidad, plazo, documentacion, precio = notas
            evaluaciones.evaluar(contrato, {"calidad": calidad, "plazo": plazo,
                                            "documentacion": documentacion, "precio": precio},
                                 carga.actor, comentario)  # fmt: skip
    carga.obra_liquidada = obra


def _subcontrata(carga, hace, contrato, dias, cerrar=False):
    """Valorada de la subcontrata con todo lo asignado, su proforma emitida, facturada por ella
    y pagada (con la documentación de hoy en regla: la demo no guarda la de entonces)."""
    from proformas import servicios as proformas
    from subcontratacion import servicios as subcontratacion
    from subcontratacion import valoradas as valoradas_sub

    tecnico = carga.por_usuario["tecnico"]
    administracion = carga.por_usuario["administracion"]
    dia = carga.hoy - timedelta(days=dias)
    with hace(dias, hora=18):
        valorada = valoradas_sub.abrir_valorada(contrato, tecnico, hoy=dia)
        medidas = {lv.pk: lv.linea.medicion
                   for lv in valorada.lineas.select_related("linea")}  # fmt: skip
        valoradas_sub.medir(valorada, medidas, tecnico)
        valoradas_sub.revisar(valorada, tecnico)
        valoradas_sub.aprobar(valorada, carga.actor)
        proforma = proformas.preparar_emitida(valorada, administracion)
        proformas.emitir(proforma, carga.actor, hoy=dia)
    with hace(dias - 10, hora=10):
        proformas.marcar_facturada_emitida(proforma, administracion, f"FS-{contrato.pk}")
    proformas.marcar_pagada(proforma, administracion, carga.hoy - timedelta(days=dias - 40))
    if cerrar:
        with hace(dias - 5, hora=9):
            subcontratacion.cerrar_contrato(contrato, carga.actor)


def _operarios(carga, hace, obra, nombres, desde, hasta):
    """Asigna los operarios a la obra de `desde` a `hasta` (None: sin fin) con la
    documentación que tenían entonces."""
    from personal import servicios as personal

    from . import costes_obras
    from .personal_obra import buscar_persona

    quienes = [buscar_persona(n) for n in nombres]
    for persona in quienes:
        costes_obras.documentacion_en(carga, persona, desde, hasta or carga.hoy)
        with hace((carga.hoy - desde).days + 1, hora=8):
            personal.asignar(persona, obra, desde, hasta, carga.actor)
    return quienes


def _plantilla_liquidada(carga, hace, obra, primera, segunda, contratos):
    from . import costes_obras

    lineas = {linea.codigo: linea for linea in obra.lineas.all()}
    desde = carga.hoy - timedelta(days=DIAS_LIQUIDADA_ACEPTADA - 3)
    quienes = _operarios(carga, hace, obra, OPERARIOS_LIQUIDADA, desde,
                         carga.hoy - timedelta(days=DIAS_TERMINADA))  # fmt: skip
    subcontratado = defaultdict(lambda: D("0"))  # lo asignado a las subcontratas
    for contrato in contratos:
        for ls in contrato.lineas.select_related("linea"):
            subcontratado[ls.linea.codigo] += ls.medicion
    anterior = defaultdict(lambda: D("0"))
    for numero, (valorada, dias) in enumerate(((primera, DIAS_LIQUIDADA_ACEPTADA - 5),
                                               (segunda, DIAS_VALORADA_1 - 2))):  # fmt: skip
        propio, pendientes = {}, []
        for lv in valorada.lineas.select_related("linea__partida_origen"):
            codigo = lv.linea.codigo
            origen = lv.medicion_origen
            hecho = origen - anterior[codigo]
            anterior[codigo] = origen
            # Lo de las subcontratas sale primero de lo producido (lo que les queda, después)
            suyo = min(hecho, subcontratado[codigo])
            subcontratado[codigo] -= suyo
            hecho -= suyo
            if hecho <= 0:
                continue
            propio[lv.linea] = hecho
            por_ud = HORAS_CONTRADICTORIO if not lv.linea.partida_origen_id else None
            pendientes.append([lv.linea, costes_obras.horas(lv.linea, hecho, por_ud)])
        # La primera, desde que entra la plantilla; la segunda, su periodo
        inicio = desde if numero == 0 else valorada.periodo.desde
        costes_obras.repartir(carga, hace, obra, quienes, inicio, valorada.periodo.hasta,
                              pendientes)  # fmt: skip
        material = costes_obras.materiales(propio)
        if "PC.01" in {linea.codigo for linea in propio}:
            ml = propio[lineas["PC.01"]]
            for codigo, por_ml in MATERIAL_CONTRADICTORIO.items():
                material[codigo] = material.get(codigo, D("0")) + (ml * por_ml).quantize(D("1"))
        costes_obras.comprar(carga, hace, obra, dias, material, dias - 2, dias - 12, dias - 60)
        extra = [ALQUILER_ANDAMIO] if numero == 0 else [CONTENEDOR]
        costes_obras.comprar(carga, hace, obra, dias - 1, extra, dias - 3, dias - 12,
                             dias - 60)  # fmt: skip


def _en_curso(carga, hace, presupuesto, nombre, poblacion, dias_aceptada):
    """Aceptada hace meses, empezó el mes pasado con dos operarios: su primera valorada, los
    partes con las horas del presupuesto de lo producido y el material recibido (sin facturar
    todavía)."""
    from . import costes_obras

    obra = _aceptar(carga, hace, presupuesto, nombre, poblacion, dias_aceptada)
    mes_pasado = carga.hoy.replace(day=1) - timedelta(days=1)
    valorada, medir = _valorada(
        carga, hace, obra, (carga.hoy - mes_pasado).days,
        lambda linea: (linea.medicion_contratada * PRIMERA_EN_CURSO).quantize(D("0.01")),
    )  # fmt: skip
    periodo = valorada.periodo
    quienes = _operarios(carga, hace, obra, OPERARIOS_EN_CURSO, periodo.desde, None)
    valorada = medir()
    producido = {lv.linea: lv.medicion_origen
                 for lv in valorada.lineas.select_related("linea__partida_origen")}  # fmt: skip
    costes_obras.repartir(carga, hace, obra, quienes, periodo.desde, periodo.hasta,
                          [[linea, costes_obras.horas(linea, cantidad)]
                           for linea, cantidad in producido.items()])  # fmt: skip
    dias = (carga.hoy - periodo.desde).days
    costes_obras.comprar(carga, hace, obra, dias, costes_obras.materiales(producido), dias - 2)
    carga.obra_en_curso = obra


def _comparativo(carga, hace):
    from comparativos import servicios as comparativos
    from comparativos.models import SUBCONTRATA

    tecnico = carga.por_usuario["tecnico"]
    obra = carga.obra
    linea = obra.lineas.get(codigo="01.01")
    with hace(3, hora=10):
        comparativo = comparativos.crear(obra, SUBCONTRATA, linea.seccion, COMPARATIVO,
                                         tecnico, [linea])  # fmt: skip
        fila = comparativo.lineas.get()
        if fila.coste_estimado is None:
            comparativos.guardar_lineas(comparativo, {fila.pk: (fila.cantidad, (
                linea.precio * D("0.8")).quantize(D("0.0001")))}, tecnico)  # fmt: skip
            fila.refresh_from_db()
    for n, (clave, factor) in enumerate(OFERTAS):
        with hace(2 - n, hora=12):
            comparativos.guardar_oferta(
                comparativo,
                carga.tercero[clave],
                {fila.pk: (fila.coste_estimado * D(factor)).quantize(D("0.01"))},
                tecnico,
            )
