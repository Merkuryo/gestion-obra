"""Datos para el cuadro de mando y los informes: presupuestos de los últimos meses (aceptados,
rechazados por distintos motivos, caducados y pendientes), una obra de hace unos meses ya
liquidada (precio contradictorio, dos valoradas, proformas del cliente cruzadas, dos
subcontratas evaluadas, certificación final aprobada y en garantía), otra obra en curso con
su primera valorada y un comparativo de ofertas abierto en el que una subcontrata sale con
aviso por su evaluación. Todo con los servicios de la app y datos inventados."""

from datetime import timedelta
from decimal import Decimal

from presupuestos import estados
from presupuestos.models import Presupuesto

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
# % del precio de venta, notas de calidad, plazo, documentación y precio, comentario)
SUBCONTRATAS_LIQUIDADA = [
    ("techos", "01.03", "72", (5, 4, 5, 4), "Buen acabado y en plazo."),
    ("pinturas", "01.02", "70", (2, 1, 3, 3),
     "Retrasó dos semanas el trasdosado y hubo que repasar juntas."),
]  # fmt: skip
# La obra en curso: primera valorada del mes pasado
PRIMERA_EN_CURSO = D("0.40")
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
    with hace(alta):
        presupuesto = carga._desde_el_banco(cliente, contacto, tipo, obra, poblacion, lineas)
    carga._enviado_hace(presupuesto, envio)
    que = final[0]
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


def _aceptar(carga, hace, presupuesto, nombre, poblacion, dias):
    from obras import servicios as obras

    with hace(dias, hora=13):
        obra = obras.aceptar_presupuesto(presupuesto, obras.DatosAlta(
            nombre=nombre, poblacion=poblacion), carga.actor)  # fmt: skip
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
    from proformas import servicios as proformas
    from subcontratacion import servicios as subcontratacion
    from subcontratacion import valoradas as valoradas_sub

    tecnico = carga.por_usuario["tecnico"]
    administracion = carga.por_usuario["administracion"]
    obra = _aceptar(carga, hace, presupuesto, nombre, poblacion, DIAS_LIQUIDADA_ACEPTADA)
    seccion = carga.seccion["PYL"]
    lineas = {linea.codigo: linea for linea in obra.lineas.all()}
    # Subcontratas contratadas al empezar
    contratos = []
    with hace(DIAS_LIQUIDADA_ACEPTADA - 2, hora=10):
        for clave, codigo, pct, *_ in SUBCONTRATAS_LIQUIDADA:
            linea = lineas[codigo]
            contrato = subcontratacion.crear_contrato(obra, seccion, carga.tercero[clave],
                                                      tecnico)  # fmt: skip
            precio = (linea.precio * D(pct) / 100).quantize(D("0.01"))
            subcontratacion.guardar_lineas(contrato, {linea.pk: (linea.medicion_contratada,
                                                                 precio)}, tecnico)  # fmt: skip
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
    # Las subcontratas: una valorada con todo lo suyo y su proforma emitida
    # Solo la de techos mide y cobra; la del trasdosado se apartó por los retrasos (el resto lo
    # terminó la plantilla propia) y queda evaluada sin valorada
    for contrato in contratos[:1]:
        dia = carga.hoy - timedelta(days=DIAS_VALORADA_2)
        with hace(DIAS_VALORADA_2, hora=18):
            valorada = valoradas_sub.abrir_valorada(contrato, tecnico, hoy=dia)
            medidas = {lv.pk: lv.linea.linea.medicion_contratada
                       for lv in valorada.lineas.select_related("linea__linea")}  # fmt: skip
            valoradas_sub.medir(valorada, medidas, tecnico)
            valoradas_sub.revisar(valorada, tecnico)
            valoradas_sub.aprobar(valorada, carga.actor)
            proforma = proformas.preparar_emitida(valorada, administracion)
            proformas.emitir(proforma, carga.actor, hoy=dia)
        with hace(DIAS_VALORADA_2 - 10, hora=10):
            proformas.marcar_facturada_emitida(proforma, administracion, f"FS-{contrato.pk}")
        # pagada con la documentación de hoy en regla (la demo no guarda la de entonces)
        proformas.marcar_pagada(proforma, administracion,
                                carga.hoy - timedelta(days=DIAS_VALORADA_2 - 40))  # fmt: skip
        # Terminó su parte: Gerencia cierra el contrato (y se evalúa con la obra certificada)
        with hace(DIAS_VALORADA_2 - 5, hora=9):
            subcontratacion.cerrar_contrato(contrato, carga.actor)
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


def _en_curso(carga, hace, presupuesto, nombre, poblacion, dias_aceptada):
    obra = _aceptar(carga, hace, presupuesto, nombre, poblacion, dias_aceptada)
    mes_pasado = carga.hoy.replace(day=1) - timedelta(days=1)
    _, medir = _valorada(carga, hace, obra, (carga.hoy - mes_pasado).days,
                         lambda linea: (linea.medicion_contratada * PRIMERA_EN_CURSO).quantize(
                             D("0.01")))  # fmt: skip
    medir()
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
