import pytest
from django.contrib.auth.models import Group

from empresa.models import Empresa
from terceros import servicios as servicios_terceros
from terceros.models import Contacto, Tercero


@pytest.fixture
def empresa(db):
    return Empresa.objects.create(razon_social="Construcciones Ejemplo SL", cif="B12345674")


@pytest.fixture
def usuario_con_rol(django_user_model):
    """Fábrica: usuario_con_rol("Gerencia") → usuario del grupo (sin rol si es None)."""

    def crear(rol=None):
        usuario = django_user_model.objects.create_user(
            f"u_{(rol or 'sin_rol').replace(' ', '_')}", password="x"
        )
        if rol:
            usuario.groups.add(Group.objects.get(name=rol))
        return usuario

    return crear


@pytest.fixture
def cliente_con_rol(client, usuario_con_rol):
    """Fábrica: cliente_con_rol("Gerencia") → cliente HTTP ya identificado con ese rol."""

    def crear(rol=None):
        client.force_login(usuario_con_rol(rol))
        return client

    return crear


@pytest.fixture
def gerente(django_user_model):
    usuario = django_user_model.objects.create_user("gerente_terceros", password="x")
    usuario.groups.add(Group.objects.get(name="Gerencia"))
    return usuario


@pytest.fixture
def nuevo_tercero(gerente):
    def crear(razon_social="Obras del Norte SL", **datos):
        datos.setdefault("es_cliente", True)
        tercero = Tercero(razon_social=razon_social, **datos)
        return servicios_terceros.guardar_tercero(tercero, gerente)

    return crear


@pytest.fixture
def nuevo_contacto(gerente):
    def crear(nombre="Ana Ruiz", **datos):
        return servicios_terceros.guardar_contacto(Contacto(nombre=nombre, **datos), gerente)

    return crear


# ── Pruebas de aceptación (make aceptacion) ─────────────────────────────────────
# Cada prueba, con los tests que la cubren. Se marcan con `aceptacion` al recogerlos, así que
# `pytest -m aceptacion` lanza solo estos. Las que aún no se pueden hacer están en
# core/tests/test_aceptacion.py, saltadas con el motivo.
ACEPTACION = {
    1: ["core/tests/test_aceptacion.py::test_1_coste_hora_en_el_inicio",
        "estructura/tests/test_pantallas.py::test_preparar_el_cierre_del_mes_anterior",
        "estructura/tests/test_coste_hora.py::test_cierre_compara_el_real_del_mes_con_el_vigente_usado"],  # noqa: E501
    2: ["presupuestos/tests/test_servicios.py::test_numeracion_del_dia",
        "presupuestos/tests/test_servicios.py::test_numeracion_concurrente_veinte_a_la_vez"],
    3: ["catalogos/tests/test_buscador.py::test_tambien_lo_importado_de_bc3",
        "catalogos/tests/test_buscador.py::test_rapido_con_un_banco_grande"],
    4: ["importadores/tests/test_plantilla.py::test_leccion_1_los_totales_salen_de_las_hojas_no_de_los_resumenes"],  # noqa: E501
    5: ["core/tests/test_aceptacion.py::test_5_instalaciones_con_desplazamiento_y_clases"],
    6: ["presupuestos/tests/test_valoracion.py::test_desvio_con_tope",
        "empresa/tests/test_empresa.py::test_validar_pct_desvio"],
    7: ["core/tests/test_aceptacion.py::test_7_precio_por_debajo_del_coste_directo"],
    8: ["obras/tests/test_aceptar.py::test_aceptacion_8_enviar_r2_aceptar",
        "obras/tests/test_aceptar.py::test_codigos_elegidos_a_mano"],
    9: ["core/tests/test_aceptacion.py::test_9_simulador"],
    10: ["core/tests/test_roles.py::test_ver_margenes_respeta_la_parte_y_el_ambito",
         "core/tests/test_roles.py::test_encargado_no_ve_margenes",
         "presupuestos/tests/test_pantallas_valoracion.py::test_sin_ver_margenes_no_se_ven_los_margenes",  # noqa: E501
         "core/tests/test_aceptacion.py::test_10_jefe_de_obra_ve_margenes_solo_de_sus_obras",
         "core/tests/test_permisos_usuario.py::test_quitar_y_devolver_los_margenes_al_jefe_de_obra_desde_el_rol",  # noqa: E501
         "core/tests/test_permisos_usuario.py::test_quitar_y_devolver_los_margenes_a_un_jefe_de_obra_concreto",  # noqa: E501
         "demo/tests/test_permisos_demo.py::test_el_encargado_no_ve_importes_en_las_paginas_de_obra"],
    11: ["presupuestos/tests/test_seguimiento.py::test_buscar_en_el_texto_de_las_partidas_con_filtros",  # noqa: E501
         "presupuestos/tests/test_seguimiento.py::test_pantalla_de_lista_con_filtros_vistas_y_favoritos"],  # noqa: E501
    12: ["presupuestos/tests/test_seguimiento.py::test_ofertas_por_seguir",
         "presupuestos/tests/test_seguimiento.py::test_pantalla_de_seguimiento_y_llamadas_del_dia"],
    13: ["estructura/tests/test_coste_hora.py::test_alta_de_no_productivo_sube_y_de_productivo_baja",  # noqa: E501
         "estructura/tests/test_coste_hora.py::test_alta_futura_no_cuenta_hoy_y_la_baja_deja_de_contar_desde_su_fecha",  # noqa: E501
         "core/tests/test_aceptacion.py::test_13_aviso_por_el_inicio_previsto"],
    14: ["presupuestos/tests/test_valoracion.py::test_aviso_si_cambia_el_coste_hora_y_revalorar",
         "presupuestos/tests/test_valoracion.py::test_lo_enviado_no_cambia"],
    15: ["estructura/tests/test_coste_hora.py::test_mismo_coste_hora_en_agosto_y_en_septiembre"],
    16: ["estructura/tests/test_pantallas.py::test_nominas_solo_con_su_permiso",
         "estructura/tests/test_pantallas.py::test_tecnicos_ven_el_coste_hora_sin_desglose_ni_personal"],  # noqa: E501
    17: ["core/tests/test_aceptacion.py::test_17_cerrar_un_mes_sin_cambios",
         "estructura/tests/test_coste_hora.py::test_sin_cambios_ningun_mes_se_desvia",
         "estructura/tests/test_coste_hora.py::test_sin_vacaciones_en_el_calendario_avisa"],
    18: ["clausulas/tests/test_oferta.py::test_anexo_con_las_condiciones_y_las_dos_coletillas"],
    19: ["core/tests/test_permisos.py::test_matriz_ajustes",
         "core/tests/test_pantalla_roles.py::test_quitar_ajustes_a_oficina_tecnica_desde_la_pantalla"],  # noqa: E501
    20: ["subcontratacion/tests/test_contratos.py::test_condiciones_por_defecto_y_heredadas",
         "subcontratacion/tests/test_contratos.py::test_aprobar_y_anular",
         "subcontratacion/tests/test_contratos.py::test_resultado_de_cada_linea_frente_a_la_venta",  # noqa: E501
         "subcontratacion/tests/test_pantallas.py::test_margenes_solo_para_quien_los_ve"],
    21: ["subcontratacion/tests/test_valoradas.py::test_aviso_si_la_subcontrata_certifica_mas_que_tu",  # noqa: E501
         "subcontratacion/tests/test_valoradas.py::test_valorada_de_subcontrata_de_principio_a_fin",  # noqa: E501
         "proformas/tests/test_emitidas.py::test_de_borrador_a_pagada",
         "proformas/tests/test_emitidas.py::test_anulada_no_reutiliza_el_numero",
         "proformas/tests/test_emitidas.py::test_pdf_con_la_leyenda_isp",
         "proformas/tests/test_pantallas.py::test_pestana_resultado"],
    22: ["proformas/tests/test_recibidas.py::test_alta_cruce_desviacion_y_cobros",
         "proformas/tests/test_recibidas.py::test_desviacion_a_origen_suma_los_meses",
         "proformas/tests/test_pantallas.py::test_recibida_alta_cruce_y_cobro"],
    # 23. Ausencias, vacaciones y asignación a obra
    23: ["personal/tests/test_servicios.py::test_contador_de_vacaciones",
         "personal/tests/test_servicios.py::test_festivos_locales_del_municipio_de_la_obra",
         "personal/tests/test_servicios.py::test_asignar_a_obra_por_fechas",
         "personal/tests/test_pantallas.py::test_pestana_personal_de_la_obra_y_asignar",
         "personal/tests/test_pantallas.py::test_el_cierre_usa_las_ausencias_reales",
         "estructura/tests/test_coste_hora.py::test_cierre_con_las_ausencias_reales_en_lugar_del_reparto"],  # noqa: E501
    # 24. Partes de trabajo, registro de jornada y mano de obra en el resultado
    24: ["jornada/tests/test_servicios.py::test_parte_con_varias_personas_y_avisos",
         "jornada/tests/test_servicios.py::test_mano_obra_con_el_coste_hora_del_dia_o_el_real_del_mes",  # noqa: E501
         "jornada/tests/test_servicios.py::test_registro_de_jornada_con_totales_y_csv",
         "jornada/tests/test_pantallas.py::test_horas_objetivo_por_partida_y_resultado",
         "jornada/tests/test_pantallas.py::test_parte_desde_el_movil",
         "jornada/tests/test_pantallas.py::test_registro_de_jornada_csv_y_pdf"],
    # 25. Documentación CAE: semáforo, asignar sin ella, avisos y Excel de carga
    25: ["cae/tests/test_servicios.py::test_semaforo_de_un_trabajador",
         "cae/tests/test_servicios.py::test_estructura_y_mixto_solo_la_aptitud_sin_obra",
         "cae/tests/test_servicios.py::test_aptitud_medica_solo_apto_sin_archivo",
         "cae/tests/test_servicios.py::test_asignar_sin_documentacion_pide_quien_aprueba",
         "cae/tests/test_servicios.py::test_avisos_de_caducidad_a_30_15_y_7_dias",
         "cae/tests/test_servicios.py::test_excel_de_carga_con_columnas_configurables",
         "cae/tests/test_pantallas.py::test_semaforo_documentos_y_configuracion",
         "cae/tests/test_pantallas.py::test_encargado_ve_la_cae_de_sus_obras"],
    # 26. Trabajadores de subcontratas y máquinas en obra con su documentación CAE
    26: ["cae/tests/test_subcontratas_y_maquinas.py::test_semaforo_del_trabajador_de_una_subcontrata",  # noqa: E501
         "cae/tests/test_subcontratas_y_maquinas.py::test_entrada_en_obra_mira_su_documentacion_y_la_de_su_empresa",  # noqa: E501
         "cae/tests/test_subcontratas_y_maquinas.py::test_maquina_en_obra_con_su_revision",
         "cae/tests/test_subcontratas_y_maquinas.py::test_pantallas_de_subcontratas_y_maquinas_en_obra",  # noqa: E501
         "cae/tests/test_subcontratas_y_maquinas.py::test_el_encargado_ve_los_trabajadores_de_subcontrata_de_sus_obras"],  # noqa: E501
    # 27. Importar el Excel de estados de la plataforma de CAE
    27: ["cae/tests/test_importar.py::test_vista_previa_y_aplicar_solo_lo_elegido",
         "cae/tests/test_importar.py::test_rechazado_en_la_plataforma_pone_el_semaforo_en_rojo_y_bloquea",  # noqa: E501
         "cae/tests/test_importar.py::test_pantallas_de_la_importacion"],
    # 28. Fichaje desde el móvil con el rol Operario
    28: ["jornada/tests/test_fichar.py::test_fichar_entrada_y_salida_en_la_obra_del_dia",
         "jornada/tests/test_fichar.py::test_sin_obra_con_ausencia_o_sin_documentacion_ficha_y_avisa",  # noqa: E501
         "jornada/tests/test_fichar.py::test_el_operario_solo_ve_su_jornada",
         "jornada/tests/test_fichar.py::test_el_operario_ve_su_documentacion_en_solo_lectura",
         "core/tests/test_roles.py::test_plantillas_de_serie",
         "demo/tests/test_permisos_demo.py::test_el_operario_de_la_demo_solo_ve_su_jornada"],
    # 29. Pendientes de CAE: subcontratas en el Excel de carga, deshacer la última importación
    # de estados y coste de las máquinas en el resultado de la obra
    29: ["cae/tests/test_servicios.py::test_excel_de_carga_con_columnas_configurables",
         "cae/tests/test_importar.py::test_deshacer_la_ultima_importacion",
         "cae/tests/test_subcontratas_y_maquinas.py::test_coste_de_la_maquina_en_obra_entra_en_el_resultado"],  # noqa: E501
    # 30. Compras: tarifas y comparativo, pedido por obra, albaranes contra pedido, factura
    # contra albaranes con el cuadre a tres bandas y las diferencias marcadas, y el coste de
    # materiales en el resultado de la obra
    30: ["compras/tests/test_servicios.py::test_tarifa_nueva_cierra_la_anterior_y_comparativo",
         "compras/tests/test_servicios.py::test_cuadre_a_tres_bandas_con_diferencia_de_precio_y_cantidad",  # noqa: E501
         "compras/tests/test_servicios.py::test_coste_de_compras_en_el_resultado_de_la_obra",
         "compras/tests/test_pantallas.py::test_pedido_de_principio_a_fin_por_pantalla",
         "compras/tests/test_pantallas.py::test_factura_por_pantalla_con_diferencia_aceptada",
         "demo/tests/test_cargar_demo.py::test_compras_de_la_obra"],
    # 31. Pagos y tesorería: vencimientos según las condiciones, pago a una subcontrata
    # bloqueado por su documentación en rojo (Gerencia lo levanta con motivo), retenciones
    # pendientes con su fecha y la previsión por semanas y meses
    31: ["tesoreria/tests/test_tesoreria.py::test_pago_bloqueado_por_documentacion_y_levantado_por_gerencia",  # noqa: E501
         "tesoreria/tests/test_tesoreria.py::test_cobros_retenciones_y_prevision",
         "tesoreria/tests/test_tesoreria.py::test_factura_con_diferencias_no_se_paga",
         "tesoreria/tests/test_tesoreria.py::test_pantalla_de_tesoreria",
         "demo/tests/test_cargar_demo.py::test_tesoreria_de_la_demo"],
    # 32. Libro de Subcontratación: nivel de cada subcontrata, nivel máximo que impide
    # aprobar, entradas y trabajadores en la obra, y su PDF
    32: ["subcontratacion/tests/test_libro.py::test_niveles_y_nivel_maximo",
         "subcontratacion/tests/test_libro.py::test_libro_con_entradas_de_trabajadores_y_pdf"],
    # 33. El plazo de cobro cuenta desde la proforma, la factura o la conformidad según las
    # condiciones; nuestro nivel en la obra se elige al aceptar el presupuesto; los datos del
    # Libro oficial en el contrato (también aprobado) y en el PDF del Libro
    33: ["tesoreria/tests/test_tesoreria.py::test_cobro_cuenta_desde_la_fecha_de_las_condiciones",
         "obras/tests/test_aceptar.py::test_administracion_prepara_y_gerencia_confirma",
         "obras/tests/test_pantallas.py::test_asistente_gerencia_en_dos_pasos",
         "subcontratacion/tests/test_libro.py::test_datos_del_libro_en_el_contrato_aprobado_y_en_el_pdf"],  # noqa: E501
    # 34. El trabajador de una subcontrata sale en rojo con la documentación de su empresa en
    # rojo; lista general de proformas en el lanzador; la demo cuenta bien la obra (margen,
    # horas, materiales, CAE con tres casos y Libro)
    34: ["cae/tests/test_subcontratas_y_maquinas.py::test_rojo_por_su_empresa_en_el_panel_la_obra_y_su_ficha",  # noqa: E501
         "proformas/tests/test_pantallas.py::test_lista_general_de_proformas",
         "jornada/tests/test_pantallas.py::test_partida_subcontratada_sin_horas_propias",
         "demo/tests/test_cargar_demo.py::test_obra_para_el_video"],
    # 35. Precio contradictorio aprobado por Gerencia y aceptado por el cliente que se mide en
    # la valorada; certificación final por sección (mediciones finales frente a contrato, de
    # más y de menos, contradictorios, desviación cerrada con motivo, retenciones con fecha)
    # que liquida la obra y la deja en garantía; devueltas las retenciones, la obra se cierra
    35: ["certificacion/tests/test_certificacion.py::test_contradictorio_de_propuesto_a_aceptado_y_medible",  # noqa: E501
         "certificacion/tests/test_certificacion.py::test_certificacion_final_liquida_y_la_obra_pasa_a_garantia",  # noqa: E501
         "certificacion/tests/test_certificacion.py::test_devolver_las_retenciones_cierra_la_obra",  # noqa: E501
         "certificacion/tests/test_pantallas.py::test_certificacion_por_pantalla"],
    # 36. Comparativo de ofertas de subcontratas para líneas de la obra (lo pendiente de asignar,
    # precio por línea, total, diferencias y coste estimado); adjudicar crea el contrato en
    # borrador (o el pedido, si es de proveedores) y pide motivo si no es la más barata
    36: ["comparativos/tests/test_comparativos.py::test_comparacion_por_linea_total_y_estimado",
         "comparativos/tests/test_comparativos.py::test_adjudicar_crea_el_contrato_en_borrador",
         "comparativos/tests/test_comparativos.py::test_no_la_mas_barata_pide_motivo",
         "comparativos/tests/test_comparativos.py::test_proveedor_crea_el_pedido",
         "comparativos/tests/test_pantallas.py::test_alta_ofertas_y_adjudicar"],
    # 37. Cuadro de mando e informes (resultado por obra, subcontrata, cliente, horas,
    # presupuestos y compras) con filtros, Excel y PDF; cada importe y margen, solo si se ve en
    # su parte y con su ámbito (obras asignadas)
    37: ["informes/tests/test_informes.py::test_resultado_por_obra_con_cartera_y_totales",
         "informes/tests/test_informes.py::test_jefe_de_obra_solo_sus_obras_y_sin_importes_sin_permiso",  # noqa: E501
         "informes/tests/test_informes.py::test_cuadro_de_mando",
         "informes/tests/test_pantallas.py::test_cuadro_e_informes"],
    # 38. Evaluación de subcontratas y proveedores al terminar: media en su ficha y aviso (con
    # motivo para adjudicar) en el comparativo por debajo del umbral
    38: ["evaluaciones/tests/test_evaluaciones.py::test_se_evalua_al_terminar_y_se_corrige",
         "evaluaciones/tests/test_evaluaciones.py::test_aviso_en_el_comparativo_por_debajo_del_umbral",  # noqa: E501
         "evaluaciones/tests/test_evaluaciones.py::test_pantallas"],
    # 39. Copias de seguridad cifradas con la clave del entorno, que se restauran
    39: ["core/tests/test_despliegue.py::test_cifrar_y_descifrar",
         "core/tests/test_despliegue.py::test_sin_clave_no_copia_salvo_que_se_pida",
         "core/tests/test_despliegue.py::test_copia_cifrada_se_restaura"],
}  # fmt: skip


def pytest_collection_modifyitems(config, items):
    prueba = {nodo: n for n, nodos in ACEPTACION.items() for nodo in nodos}
    for item in items:
        nodo = item.nodeid.split("[")[0]
        if nodo in prueba:
            item.add_marker(pytest.mark.aceptacion(prueba[nodo]))
