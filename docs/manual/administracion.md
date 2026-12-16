# Manual de Administración

Administración lleva lo que entra y sale de la empresa: terceros, personal y nóminas,
documentación CAE, proformas, cobros, compras, facturas de proveedor, pagos y costes. Ve todas
las obras con importes y márgenes. No aprueba: prepara, y Gerencia confirma.

## Qué ve

Lanzador: Presupuestos (solo ver), Banco de precios (solo ver), Obras, Personal en obra,
Documentación CAE, Compras, Tesorería, Proformas, Terceros, Costes, Informes y Ajustes (solo
ver). En el inicio, el coste hora vigente.

## Qué hace

| Parte | Puede |
|---|---|
| Terceros y contactos | Altas y cambios de clientes, subcontratas y proveedores; códigos `S###` y `PV###`; archivar; importar contactos de un CSV |
| Costes | Personal (altas, bajas, coste empresa, nóminas), gastos, calendario y festivos; **preparar** el cierre del mes |
| Aceptación | **Preparar** el alta de la obra para que Gerencia la confirme |
| Obras | Ficha y estado de la obra |
| Personal en obra | Asignar personal a obra, ausencias y vacaciones |
| Documentación CAE | Documentos, tipos, plantillas, Excel de carga e importación de estados |
| Proformas | Preparar las emitidas a subcontratas (las emite Gerencia), marcarlas facturadas y pagadas; registrar las recibidas de clientes, cruzarlas y apuntar cobros |
| Compras | Pedidos, albaranes, facturas de proveedor y pagos |
| Tesorería | Ver vencimientos, retenciones y previsión |
| Certificación final | Prepararla y proponerla |
| Informes | Todos |

## Recorridos

### Aceptar y dar de alta la obra (preparar)
1. *Presupuestos* → el presupuesto enviado → **Aceptar**.
2. Paso 1: obra nueva o existente. Paso 2: revisar el código del cliente y el de la obra.
3. **Guardar preparado para Gerencia**. Gerencia lo ve preparado y lo confirma.

### Subcontrata y proforma
1. Antes del contrato, la subcontrata debe existir en *Terceros* con el papel de subcontrata (la
   app le da su código `S###`) y con su documentación de empresa en *Documentación CAE*.
2. Cuando Gerencia aprueba la valorada de la subcontrata: en la valorada → **Preparar la
   proforma**. Gerencia la emite.
3. Cuando llega la factura de la subcontrata: en la proforma → **Facturada por la subcontrata**
   (con su número).
4. Al pagar: **Pagada**. Si la documentación CAE de la subcontrata está caducada, el pago sale
   bloqueado en Tesorería hasta que la renueve o Gerencia levante el bloqueo.

### Cobro al cliente (proformas recibidas)
1. *Proformas* (o pestaña **Proformas** de la obra) → **Registrar la proforma** con el número del
   cliente, la fecha y los importes.
2. Cruzarla con la valorada del periodo: la app calcula la desviación del mes y a origen. Elegir
   el estado del cruce y **Guardar el cruce**.
3. **Apuntar cobro**, uno o varios parciales, hasta que queda *cobrada*. El plazo de cobro cuenta
   desde la fecha que digan las condiciones del cliente (la proforma, la factura o la conformidad
   del cruce).

### CAE y entrada en obra
1. *Documentación CAE* → panel con el semáforo: verde en regla, ámbar por caducar o rechazado en
   la plataforma, rojo caducado o falta.
2. Abrir el trabajador, la subcontrata (o uno de sus trabajadores) o la máquina → **Añadir** el
   documento con su fecha de expedición y su caducidad.
3. **Excel de carga**: *Documentación CAE* → **Descargar Excel** con la plantilla de la
   plataforma de coordinación que use el cliente. Se sube a mano a la plataforma.
4. **Importar estados**: descargar a mano de la plataforma el Excel de estados → *Documentación
   CAE* → **Importar estados** → **Subir y elegir columnas** → **Ver qué se haría** (crear, actualizar,
   igual, antiguo, no se reconoce) → **Importar lo marcado**. La última importación se puede
   **Deshacer**.
5. Asignar a obra: pestaña **Personal** de la obra → **Añadir** persona, fechas desde y hasta. Si
   le falta documentación en esas fechas, la app dice qué y no la asigna. Solo Gerencia puede
   forzarlo.

### Partes y fichaje (revisión)
1. *Personal en obra* → **Registro de jornada**: entradas y salidas por persona y día, con
   descarga en **CSV** y **PDF** (el registro legal de jornada).
2. Corregir un fichaje olvidado: en el registro, el día de la persona → editar la hora.
3. Los partes (horas por persona, obra y partida) los hacen el jefe de obra o el encargado. Aquí
   se consultan para el resultado.

### Compras
1. *Compras* → **Nuevo** pedido: obra, proveedor y líneas (artículo, cantidad y precio de tarifa)
   → **Crear en borrador** → **Enviar**.
2. Cuando llega el material, quien lo recibe en obra hace **Registrar el albarán** con lo
   recibido. El pedido pasa a recibido en parte o del todo. Si no se espera más: **Cerrar (no se
   espera más)**.
3. *Compras* → **Facturas** → **Registrar**: proveedor, número, fecha y los albaranes que
   factura (**Ver sus albaranes sin facturar**). El cuadre compara pedido, albarán y factura
   línea a línea.
4. Si no cuadra: **Guardar como dice la factura** y Gerencia acepta las diferencias. Si cuadra:
   **Aceptar y dejarla conforme**.
5. Al pagar: **Marcar como pagada**.

### Tesorería
1. *Tesorería* → **Hoy**, **Vencimientos** (cobros a clientes, pagos a subcontratas y a
   proveedores según sus condiciones), **Retenciones de garantía pendientes de devolver** y
   **Previsión** por semanas.
2. Los pagos bloqueados por documentación salen marcados con el documento que falta.

### Cierre mensual (preparar)
1. *Costes* → **Personal**: altas, bajas y cambios de nómina del mes (**Cambiar la nómina**, con
   fecha de efecto). El coste hora vigente se recalcula al instante.
2. *Costes* → **Gastos**: los gastos de estructura con su periodicidad.
3. *Costes* → **Cierres** → **Preparar el cierre** del mes anterior: coste real de personal y
   gastos, horas efectivas, coste hora real frente al vigente y reparto por secciones.
4. Gerencia revisa y cierra el mes.

### Informes
*Informes* → cuadro de mando y los seis informes, con filtros y descarga en Excel y PDF. Para el
día a día de Administración, los más útiles son **Por cliente** (obras y presupuestos sumados),
**Compras por proveedor** (pedido, recibido, facturado y facturas con diferencias) y la tesorería
del cuadro de mando.
