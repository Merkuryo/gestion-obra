# Manual de Oficina técnica

Oficina técnica hace los presupuestos y mantiene el banco de precios. En obra, prepara los
contratos de subcontrata, revisa las valoradas y propone la certificación final. Ve todas las
obras con importes y márgenes. No aprueba: eso es de Gerencia.

## Qué ve

Lanzador: Presupuestos, Banco de precios, Obras, Personal en obra (solo ver), Documentación CAE
(solo ver), Compras (solo ver), Proformas (solo ver), Terceros, Costes (solo ver), Informes y
Ajustes (solo ver). En el inicio, el coste hora vigente y las **llamadas de seguimiento de hoy**.

## Qué hace

| Parte | Puede |
|---|---|
| Presupuestos | Crear, importar el documento del cliente, valorar, versiones, cláusulas, enviar, duplicar, rechazar, seguimiento |
| Banco de precios | Partidas, recursos y descompuestos propios; importar bancos BC3 y plantillas de cálculo; copiar del banco externo al propio |
| Cláusulas | Biblioteca de cláusulas de la oferta |
| Terceros | Ver; dar de alta contactos y clientes potenciales |
| Valoradas | Medir y **revisar** las valoradas propias y de subcontrata |
| Subcontratas | Crear y editar contratos (los aprueba Gerencia) |
| Certificación final | Prepararla y proponerla; precios contradictorios |
| Comparativos | Comparar ofertas de subcontratas o de proveedores para una obra |

## Recorridos

### Presupuestar y enviar
1. *Presupuestos* → **Nuevo**: cliente (o alta rápida de cliente potencial), persona de contacto,
   obra prevista, sección, tipo (*estudio* u *obra en firme*) y, si se licita con otras empresas,
   el **grupo de licitación**. El número sale solo con la fecha: `AAAAMMDD`, o `AAAAMMDD-1` si ya
   hay otro ese día.
2. **Importar** el documento del cliente:
   - **PDF** del proyecto: la app propone las páginas de presupuesto y mediciones por sus títulos
     → **Leer las partidas** → revisión obligatoria (avisos, cuadre con el resumen) → **Importar
     lo marcado**.
   - **Excel**: elegir la hoja y la fila de cabecera; las columnas se proponen por su nombre y se
     recuerdan para ese cliente → **Usar esta hoja** → revisión → **Importar lo marcado**.
   - **BC3**: va directo a la revisión. Si ya hay líneas del cliente, se elige entre **Añadir al
     final** o **Actualizar mediciones en una versión nueva** (iguales, medición cambiada, texto
     cambiado, nuevas y eliminadas por el cliente; cada cambio se puede desmarcar).
   - Durante 7 días, **Deshacer la importación** si nada se ha tocado.
3. Editor de líneas: capítulos, orden, sangrar, clase (incluida, excluida, opcional, alzada) y
   motivo.
4. **Valorar** cada línea: elegir una partida del banco con el buscador (marca las que tienen
   otra unidad) → **Copiar y valorar**. La partida se copia a la línea y queda independiente del
   banco. También se puede escribir el descompuesto a mano: rendimientos, material con merma y
   mano de obra al **coste hora vigente**.
5. **Parámetros** del presupuesto: desplazamiento (km, operarios desplazados), desvío (tope 4 %),
   gasto financiero, márgenes e inicio previsto.
6. **Resultados**: horas, plazo, despiece de material con merma y unidades de compra, costes,
   margen y precio. Aviso en rojo si un precio queda por debajo del coste directo.
7. **Cláusulas**: llegan las de la biblioteca por defecto según la sección y el tipo. Se pueden
   editar, quitar, añadir y reordenar sin tocar la biblioteca. Si falta el valor de una variable,
   el envío se bloquea y la app dice cuál.
8. Salidas: **PDF de la oferta** (con anexo de cláusulas), **PDF interno** y **Excel de
   respuesta** en el mismo libro del cliente.
9. **Enviar**: congela la versión. Para cambiar algo después, crear una **versión nueva**.
10. Seguimiento: la app propone la fecha de la próxima llamada según el tipo. Registrar cada
    llamada o correo con la persona de contacto. *Presupuestos* → filtro **Ofertas por seguir**.
11. Si el cliente dice que no: **Marcar como rechazado** con el motivo (precio, plazo, perdido,
    sin respuesta o no adjudicada), y a quién se adjudicó y por cuánto si se sabe. Si pasa a
    *obra en firme* y está en un grupo de licitación, la app propone marcar los demás del grupo
    como no adjudicados (siempre con confirmación).
12. **Duplicar** un presupuesto parecido: copia cabecera, capítulos, partidas, mediciones y
    valoración con un número nuevo, en el mismo grupo de licitación.

### Banco de precios
1. *Banco de precios* → **Buscar partidas**: texto completo, tolera erratas, y filtra por banco,
   sección, unidad, capítulo y precio.
2. Importar un banco externo en **BC3** (vista previa; repetirlo no duplica). Es de solo lectura:
   para usar una partida, copiarla al banco propio.
3. Importar las **plantillas de cálculo** propias: vista previa editable con el código, la unidad
   y el coste día provisional. Si la hoja ya existe en el banco, se elige actualizar, crear otra u
   omitir.
4. En el banco propio, la mano de obra marcada «usa el coste hora» se recalcula sola con el
   vigente.

### Valorada mensual (revisar)
1. El jefe de obra mide la valorada del periodo en borrador.
2. *Obras* → la obra → **Valoradas** → la valorada → comprobar las mediciones → **Marcar como
   revisada**. También se pueden corregir mediciones antes de revisarla.
3. Gerencia la aprueba o la devuelve a borrador.

### Subcontrata y proforma (contrato y revisión)
1. Pestaña **Subcontratas** de la obra → **Contrato de subcontrata**: subcontrata, sección y
   líneas de contrato que asume (enteras o en parte). Por línea se ve el precio de venta, el coste
   con medios propios, el precio de la subcontrata y el margen. Retención e ISP salen por defecto
   de las condiciones.
2. **Guardar líneas** y **Guardar condiciones** → Gerencia aprueba el contrato.
3. Antes de elegir subcontrata, se puede abrir un **comparativo** de ofertas en la obra
   (*Comparativos*).
4. Cada mes, la valorada de la subcontrata: el jefe de obra mide → **Marcar como revisada**. Si
   mide más que tu valorada propia del mismo periodo, la app avisa.

### Informes
*Informes*: **Presupuestos por estado**, **Por cliente**, **Horas propias por obra y partida**
(horas objetivo del presupuesto frente a horas reales de los partes) y **Por subcontrata** (precio
de venta frente al precio de la subcontrata). Con filtros y en Excel o PDF.

### Final de obra
Pestaña **Liquidación** → **Preparar la certificación final** con las mediciones finales y los
precios contradictorios → **Proponer**. Gerencia la aprueba.
