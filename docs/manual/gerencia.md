# Manual de Gerencia

Gerencia lo ve todo en todas las obras, con importes, márgenes y nóminas. Es quien **aprueba**:
la aceptación de presupuestos, las valoradas, los contratos de subcontrata, la emisión de
proformas, el cierre del mes, las diferencias de facturas y el levantamiento de bloqueos de pago.

## Qué ve

En el inicio está el lanzador con todos los módulos: Presupuestos, Banco de precios, Obras,
Personal en obra, Documentación CAE, Compras, Tesorería, Proformas, Terceros, Costes, Informes y
Ajustes. Encima, el **coste hora vigente** en tiempo real y las **llamadas de seguimiento de
hoy** de los presupuestos que lleva.

## Qué hace

| Parte | Puede |
|---|---|
| Ajustes, usuarios y roles | Datos de la empresa, secciones, condiciones por defecto, roles y usuarios |
| Costes | Personal, nóminas, gastos, calendario, análisis y simulador; **cerrar y reabrir el mes** |
| Presupuestos y banco | Todo: crear, importar, valorar, enviar, duplicar, rechazar |
| Aceptación | **Aceptar** el presupuesto y dar de alta la obra (único que confirma) |
| Obras y valoradas | Cambiar el estado de la obra; **aprobar** o devolver la valorada |
| Subcontratas | **Aprobar** y cerrar contratos; aprobar valoradas de subcontrata; **emitir** proformas |
| Personal en obra | Asignar, y **asignar aunque falte documentación CAE** (queda registrado) |
| Compras | Todo; **aceptar las diferencias** de una factura que no cuadra |
| Tesorería | Vencimientos y previsión; **levantar el bloqueo** de un pago por documentación |
| Certificación final | Aprobarla y anularla; aprobar precios contradictorios |
| Informes | Cuadro de mando y todos los informes, en pantalla, Excel y PDF |

## Recorridos

### Presupuestar y enviar (revisión de Gerencia)
Normalmente lo prepara Oficina técnica ([manual](oficina-tecnica.md#presupuestar-y-enviar)).
Gerencia lo revisa antes de que salga:
1. *Presupuestos* → abrir el presupuesto.
2. **Resultados**: horas, plazo, despiece de material, coste directo, margen y precio. Las líneas
   por debajo del coste directo salen en rojo.
3. Si el coste hora ha cambiado desde que se valoró, la cabecera lo avisa: **Revalorar con el
   vigente**.
4. Revisar el **PDF de la oferta** y el **PDF interno** (con costes y márgenes, para uso propio).
5. **Enviar** congela la versión. Para cambiarla después se crea una versión nueva (R2, R3…).

### Aceptar y dar de alta la obra
1. *Presupuestos* → el presupuesto enviado → **Aceptar**.
2. **Paso 1, obra nueva o existente.** Una obra nueva se crea en preparación. Con una existente,
   las partidas se añaden a esa obra, que conserva su código.
3. **Paso 2, códigos y confirmar.** Si el cliente aún no tiene código, se le propone el siguiente.
   El código de obra es el del cliente más el número de obra. Se crean las líneas de contrato
   con las partidas incluidas y las alzadas; las excluidas, las opcionales y las eliminadas por el
   cliente no entran.
4. Elegir el nivel en la cadena de subcontratación (para el Libro de Subcontratación).
5. **Aceptar y dar de alta.** Si Administración dejó el alta preparada, aparece el aviso y basta
   con revisarla y confirmar.
6. **Deshacer la aceptación** solo es posible mientras la obra no tenga movimientos.

### Valorada mensual (aprobar)
1. *Obras* → la obra → pestaña **Valoradas** → la valorada en estado *Revisada*.
2. Comprobar las mediciones del periodo y a origen. Salen avisos en ámbar si se mide más de lo
   contratado o si el periodo queda en negativo; no bloquean.
3. **Aprobar** (cierra el periodo y la valorada ya no cambia) o **Devolver a borrador** con un
   motivo.
4. **PDF** de la valorada para enviarla al cliente.

### Subcontrata y proforma (aprobar y emitir)
1. Pestaña **Subcontratas** de la obra → el contrato en borrador → revisar líneas, precios y
   margen por línea → **Aprobar contrato**. No se puede aprobar por encima del nivel máximo de
   subcontratación de la empresa.
2. Cada mes, la valorada de la subcontrata llega *Revisada* → **Aprobar**.
3. Administración prepara la proforma desde la valorada → Gerencia la **Emite** (con ISP y
   retención si corresponde) o la **Anula**. Un número anulado no se reutiliza.
4. Al terminar los trabajos: **Cerrar contrato**. **Deshacer el cierre** lo reabre si hace falta.
   Cerrado el contrato, se puede **evaluar** a la subcontrata (calidad, plazo, documentación y
   precio).

### CAE y entrada en obra
1. *Documentación CAE* → panel con el semáforo de trabajadores, subcontratas y máquinas.
2. Al asignar a alguien a una obra (*Personal en obra* o pestaña **Personal** de la obra), la app
   comprueba su documentación en esas fechas. Si falta algo, dice qué. Solo Gerencia puede
   asignar igualmente, y queda registrado.
3. Un trabajador de subcontrata sale en rojo si **su empresa** no tiene en regla un documento que
   bloquea.

### Compras (diferencias de factura)
1. *Compras* → **Facturas** → la factura con diferencias frente al pedido y los albaranes (cuadre
   a tres bandas).
2. **Aceptar las diferencias…** con un motivo. Queda conforme y Administración puede pagarla.

### Tesorería (bloqueos)
1. *Tesorería* → **Vencimientos**: cobros y pagos previstos y la previsión por semanas.
2. Un pago a una subcontrata con documentación CAE caducada sale **bloqueado**.
3. **Levantar** el bloqueo con un motivo. Queda en el historial.

### Cierre mensual
1. *Costes* → **Cierres** → el mes que Administración ha dejado preparado.
2. Revisar el coste real del mes frente al coste hora vigente que se usó, la desviación y el
   reparto por secciones.
3. **Cerrar el mes**. Si hay que corregir algo, **Reabrir el mes** (solo Gerencia).
4. *Costes* → **Análisis** y **Simulador**: qué pasa con el coste hora si entra o sale personal
   productivo o cambia un gasto, y su efecto en una partida tipo.

### Informes
1. *Informes* → **Cuadro de mando**: obras en curso (contratado, venta, coste, margen y pendiente
   de ejecutar), cartera, presupuestos enviados por mes con su tasa de aceptación y los que siguen
   sin respuesta, coste hora, tesorería a 8 semanas, CAE en rojo y facturas con diferencias.
2. Informes: **Resultado por obra**, **Por subcontrata**, **Por cliente**, **Horas propias por
   obra y partida**, **Presupuestos por estado** y **Compras por proveedor**. Todos tienen filtros
   y se descargan en **Excel** y **PDF**.

### Final de obra
1. Pestaña **Liquidación** de la obra → la certificación final que propone Oficina técnica o
   Administración → **Aprobar**. Si el cliente responde, **Aceptado por el cliente** o
   **Devuelta**.
2. Los precios contradictorios (trabajos fuera del contrato) se aprueban o se rechazan.
3. Cambiar el estado de la obra: terminada → liquidada → en garantía → cerrada. Al vencer la
   garantía se devuelven las retenciones.

## Ajustes que solo hace Gerencia
- *Ajustes → Roles*: copiar una plantilla, activar o desactivar partes y acciones, y elegir el
  ámbito (todas o solo las asignadas); también ver márgenes y ver nóminas.
- *Ajustes → Usuarios*: altas, roles y permisos propios de un usuario (sustituyen a los de sus
  roles en esa parte).
- *Ajustes → Conexiones del asistente*: los tokens con los que cada usuario conecta su asistente
  de IA (actúa con los permisos de ese usuario). Se pueden revocar.
