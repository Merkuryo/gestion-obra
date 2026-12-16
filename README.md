# Gestión de obra

Aplicación web para llevar la parte económica y de gestión de una **contrata o subcontrata de la construcción**, de cualquier oficio: albañilería, pladur, pintura, instalaciones, carpintería…

Une en un solo sitio lo que normalmente va repartido en hojas de cálculo, papeles y correos, desde que llega el proyecto del cliente hasta que se devuelven las retenciones. Los precios se calculan desde los **costes reales de la empresa**.

**presupuesto → obra → producción → valoradas → proformas → desviación → certificación final**

## Para quién es

Para empresas pequeñas y medianas que trabajan a dos bandas: **cobran** de constructoras, promotoras o particulares y **pagan** a sus propias subcontratas y proveedores. Cada persona entra con su rol (gerencia, administración, oficina técnica, jefe de obra, encargado u operario) y ve solo lo que le toca. Los importes, márgenes y nóminas tienen permisos propios.

## Qué hace

- **Presupuestos:** importa el proyecto del cliente en PDF, Excel o BC3 (FIEBDC-3) y lo deja revisar antes de guardarlo. Cuando el cliente cambia las mediciones, genera una versión nueva y la compara con la anterior. Valora las partidas desde el banco de precios propio con rendimientos, materiales con merma, desplazamientos y márgenes. Saca la oferta en PDF con cláusulas reutilizables y un Excel de respuesta en el mismo libro del cliente. Incluye el seguimiento comercial de las ofertas enviadas.
- **Coste hora en tiempo real:** cada alta o baja de personal y cada gasto de estructura actualiza el coste hora con el que se presupuesta. El cierre mensual compara el previsto con el real, y un simulador prueba escenarios.
- **Obra:** se da de alta al aceptar el presupuesto, con su código analítico. La ficha tiene pestañas de contrato, producción, subcontratas, compras, personal, documentación, proformas, resultado y liquidación.
- **Valoradas** propias y de subcontratas, mes a mes y a origen, con avisos cuando una subcontrata certifica más de lo que tú has producido.
- **Subcontratas:** comparativo de ofertas y adjudicación, contratos con su retención y su forma de pago, cierre del contrato con evaluación de la subcontrata y Libro de Subcontratación en PDF.
- **Documentación de seguridad (CAE):** tipos de documento configurables, semáforo por trabajador, máquina y empresa, bloqueo de la entrada en obra y del pago si falta algo, e importación del Excel de estados que se descarga de la plataforma de coordinación.
- **Personal y jornada:** asignación a obras por fechas con ausencias, vacaciones y festivos locales, partes de trabajo, registro de jornada y fichaje desde el móvil.
- **Compras:** artículos y tarifas de proveedor, pedidos, albaranes y facturas de proveedor con cuadre a tres bandas.
- **Proformas y tesorería:** proformas emitidas y recibidas con cruce frente a lo producido, cobros y pagos, retenciones de garantía y previsión de tesorería por semanas.
- **Certificación final y liquidación:** mediciones finales frente a contrato, precios contradictorios, desviación cerrada con su motivo y devolución de retenciones hasta cerrar la obra.
- **Informes y cuadro de mando:** resultado por obra, cliente y subcontrata, horas, presupuestos por estado y por mes con tasa de aceptación, y compras por proveedor, con exportación a Excel y PDF.
- **Historial** en cada ficha (quién cambió qué y cuándo) y **copias de seguridad cifradas**.
- **Conexión con tu propio asistente de IA** mediante un servidor MCP integrado. La aplicación no incluye ni paga ninguna IA. El asistente actúa con los permisos del usuario y solo **propone**: cada propuesta se acepta, se edita o se rechaza en la aplicación.

## Capturas

Todas las capturas salen de la demo, con una empresa y unos datos inventados.

![Presupuesto valorado](docs/capturas/01-presupuesto.jpg)
*Presupuesto valorado: capítulos y líneas del documento del cliente con su medición, su clase (incluida u opcional) y el precio calculado desde el coste hora.*

![Resultado de una obra](docs/capturas/02-resultado-obra.jpg)
*Resultado de una obra a origen: venta certificada, lo reconocido por el cliente, subcontratas, mano de obra propia por las horas de los partes, maquinaria y materiales, con el margen; debajo, las horas de cada partida frente a las del presupuesto.*

![Valorada mensual](docs/capturas/03-valorada.jpg)
*Valorada mensual de una obra: medición a origen de cada línea, con aviso cuando se pasa de lo contratado.*

![Simulador del coste hora](docs/capturas/04-simulador-coste-hora.jpg)
*Simulador del coste hora: cómo cambia si cambian la plantilla, las nóminas o los gastos de estructura, y cuántas horas productivas hacen falta para pagar la estructura.*

![Documentación de seguridad](docs/capturas/05-cae.jpg)
*Documentación de seguridad: semáforo por trabajador, subcontrata y máquina, con lo que falta o caduca.*

![Tesorería](docs/capturas/06-tesoreria.jpg)
*Tesorería: previsión de cobros y pagos por semana con el saldo acumulado.*

![Cuadro de mando](docs/capturas/07-cuadro-de-mando.jpg)
*Cuadro de mando: obras en curso con su margen y la cartera pendiente, y presupuestos enviados por mes con la tasa de aceptación.*

En el móvil:

<p>
<img src="docs/capturas/08-movil-resultado-obra.jpg" alt="Resultado de una obra en el móvil" width="240">
<img src="docs/capturas/09-movil-fichaje.jpg" alt="Fichaje desde el móvil" width="240">
</p>

## Arrancarla con Docker

Requisitos: Docker con Docker Compose.

```bash
cp .env.example .env              # pon una clave larga en DJANGO_SECRET_KEY y una contraseña en DEMO_CONTRASENA
docker compose up -d --build      # aplica las migraciones y arranca la aplicación
```

### Con la demo

```bash
docker compose exec web make demo       # base de datos aparte con la empresa de demostración
docker compose exec web make run-demo   # la aplicación contra esa base
```

Abre http://localhost:8001 y entra con `gerencia`, `administracion`, `tecnico`, `jefe`, `encargado` u `operario` y la contraseña que pusiste en `DEMO_CONTRASENA`. Cada usuario ve la aplicación con los permisos de su rol.

La demo trae presupuestos de los últimos meses en todos los estados, varias obras en curso, una ya liquidada y en garantía, subcontratas y proveedores con su documentación, personal con partes y fichajes, compras y tesorería.

### Con tu propia empresa

```bash
docker compose exec web python manage.py createsuperuser
```

Abre http://localhost:8001 y empieza por **Ajustes → Empresa**. El correo de pruebas se ve en http://localhost:8025.

### Pruebas

```bash
docker compose exec web make check        # estilo, pruebas y migraciones al día
docker compose exec web make aceptacion   # pruebas de aceptación de cada bloque
```

## Tecnología

- Python 3.13 · Django 5.2 LTS · PostgreSQL 16
- Plantillas de Django, Bootstrap 5.3, Bootstrap Icons, HTMX y Alpine.js, servidos en local y sin compilación
- `Decimal` en todos los importes, nunca coma flotante
- Historial de cambios en los documentos y maestros económicos
- PDF con WeasyPrint y Excel con openpyxl
- pytest y ruff, con integración continua
- Docker Compose

## Cómo se hace

La construyo yo con IA a partir de mi experiencia en obra: las reglas de negocio, los flujos y las pruebas de aceptación salen de cómo se trabaja de verdad en una contrata, y la IA me ayuda a programarlas.

**Estado:** en desarrollo activo. Si trabajas en obra y quieres probarla o darme tu opinión, [escríbeme](https://www.linkedin.com/in/rafael-caballero-dev).

## Licencia

Copyright © 2026 Rafael Caballero. Todos los derechos reservados.

El código se puede consultar; no se permite usarlo, copiarlo ni distribuirlo sin permiso. Consulta [LICENSE](LICENSE). Las librerías de `static/vendor/` conservan sus propias licencias.
