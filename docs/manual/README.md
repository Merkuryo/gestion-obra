# Manual de usuario

Un manual por rol: qué ve cada uno, qué puede hacer y los recorridos de trabajo paso a paso.

| Rol | Para quién | Manual |
|---|---|---|
| Gerencia | Dirección de la empresa: lo ve todo, aprueba y decide | [gerencia.md](gerencia.md) |
| Administración | Terceros, personal, proformas, cobros, compras, tesorería y costes | [administracion.md](administracion.md) |
| Oficina técnica | Presupuestos, banco de precios, subcontratas y valoradas | [oficina-tecnica.md](oficina-tecnica.md) |
| Jefe de obra | Sus obras: producción, personal, partes, compras y resultado | [jefe-de-obra.md](jefe-de-obra.md) |
| Encargado | Sus obras, sin importes: personal, partes, jornada y material | [encargado.md](encargado.md) |
| Operario | Su jornada desde el móvil: fichar, sus partes y su calendario | [operario.md](operario.md) |

## Antes de empezar

- **Los permisos son configurables.** Lo que cuenta cada manual es la plantilla de serie de su
  rol. En *Ajustes → Roles* se cambia lo que puede cada rol (ver, crear, editar, aprobar y ver
  importes, en todas las obras o solo en las asignadas). En *Ajustes → Usuarios* se ajusta un
  usuario concreto. Si a alguien le falta o le sobra algo, se arregla ahí, sin tocar la aplicación.
- **«Solo las asignadas»** quiere decir que el usuario trabaja solo en las obras a las que está
  asignado. Las listas le salen filtradas, y las fichas de otras obras no se abren.
- **Importes, márgenes y nóminas** son permisos aparte. Sin ellos, las cifras no salen en ninguna
  pantalla, PDF ni Excel, y los campos tampoco se pueden editar.
- **Sección de trabajo.** El selector de la barra superior limita las listas a una sección (por
  ejemplo, Pladur o Pintura). El aviso «Mostrando: … · ver todas» quita el filtro. La sección
  nunca da acceso a nada que no permita el rol.
- **Números y fechas en formato español:** 1.234,56 y dd/mm/aaaa. En los campos numéricos se
  escribe con coma decimal.
- **Historial.** Al pie de cada ficha aparece quién cambió qué y cuándo. Los documentos emitidos
  no se borran: se anulan.

## El ciclo de una obra

1. **Presupuesto.** Oficina técnica lo crea, importa el documento del cliente (PDF, Excel o BC3),
   lo valora con el coste hora vigente y lo envía.
2. **Aceptación.** Gerencia acepta el presupuesto y da de alta la obra, con su código analítico y
   las líneas de contrato. Administración puede dejar el alta preparada.
3. **Producción.** Se asigna el personal (con la documentación CAE en regla), se hacen los partes
   de trabajo, se ficha la jornada y se compra el material.
4. **Valorada mensual.** El jefe de obra mide, oficina técnica revisa y Gerencia aprueba.
5. **Subcontratas.** Contrato, valorada de la subcontrata, proforma emitida y pago.
6. **Cobro.** Administración registra la proforma recibida del cliente, la cruza con la valorada y
   apunta los cobros.
7. **Cierre mensual y resultado.** El coste hora real del mes, y la venta frente al coste de cada
   obra.
8. **Final de obra.** Certificación final, liquidación, garantía y devolución de retenciones.
