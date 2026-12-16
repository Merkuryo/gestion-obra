"""Datos de demostración: una empresa de reformas e instalaciones inventada, con sus usuarios,
clientes, subcontratas, proveedores, banco de precios y los presupuestos de sus clientes.

Todo es ficticio: empresas con «Ejemplo», «Demo» o «Prueba» en el nombre, personas con uno de
esos apellidos, correos en el dominio reservado «.example» y teléfonos 600 000 0NN o
930 000 0NN. Nada es aleatorio: cada carga deja lo mismo (salvo las fechas, que van con el día
en que se carga).
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

DOMINIO = "example"
CENTIMO = Decimal("0.01")


def d(valor) -> Decimal | None:
    return None if valor in (None, "") else Decimal(str(valor))


# ── Empresa, secciones y usuarios ──────────────────────────────────────────────

EMPRESA = {
    "razon_social": "Construcciones Ejemplo SL",
    "nombre_comercial": "Construcciones Ejemplo",
    "cif": "B12345674",  # ficticio, con dígito de control válido
    "direccion": "Calle de Ejemplo, 1",
    "cp": "08001",
    "poblacion": "Barcelona",
    "provincia": "Barcelona",
    "comunidad_autonoma": "cataluna",
    "telefono": "930000001",
    "email": f"oficina@construccionesejemplo.{DOMINIO}",
    "web": f"https://construccionesejemplo.{DOMINIO}",
    "color_primario": "#C2410C",
    "forma_pago": "transferencia",
    "plazo_pago_dias": 60,
    "base_computo": "factura",
    "mes_revision_precios": 1,
}

# Biblioteca de cláusulas: (categoría, texto, sección o None, por defecto). Las coletillas van
# sin variables. Huecos: opcional por obra, no va por defecto.
CLAUSULAS = [
    ("generales", "Los trabajos realizados en sábados y festivos tienen un incremento del "
                  "{recargo_festivos} sobre la tarifa ofertada.", None, True),
    ("generales", "Precios revisables anualmente en el mes de **{mes_revision_precios}** según "
                  "IPC.", None, True),
    ("tecnicas", "Para la ejecución de pintura, las paredes estarán terminadas y porosas, sin "
                 "restos de grasa, aceite o polvo. En tabiquería en seco, las juntas deben estar "
                 "terminadas y lijadas.", "PT", True),
    ("tecnicas", "Los precios están calculados según los planos y mediciones aportados por el "
                 "cliente. Cualquier modificación que surja durante la obra podrá ser objeto de "
                 "un precio revisado.", None, True),
    ("tecnicas", "Los precios están calculados sobre una jornada de {jornada_horas} horas "
                 "diarias de lunes a viernes laborables. Los trabajos deberán ejecutarse de forma "
                 "continua en el tiempo y sin dispersión de tajos.", None, True),
    ("tecnicas", "Los trabajos presupuestados que no tengan continuidad en el tiempo por motivos "
                 "organizativos o indicaciones de la Dirección Facultativa, o que no justifiquen "
                 "un rendimiento mínimo que cubra la jornada laboral, se realizarán por "
                 "administración a **{precio_hora_administracion} €/h**.", None, True),
    ("cliente", "Un juego completo de los planos de obra concernientes a nuestros trabajos, "
                "antes del inicio de los mismos.", None, True),
    ("cliente", "El programa de obra que afecte a nuestros trabajos, para evitar interferencias "
                "entre industriales.", None, True),
    ("cliente", "La organización de la unidad de obra y la coordinación de los trabajos con los "
                "demás industriales.", None, True),
    ("cliente", "El suministro de agua, energía eléctrica y luz suficiente en la zona de "
                "trabajo, a partir de un cuadro legalizado.", None, True),
    ("cliente", "Los medios mecánicos y el personal necesarios para la descarga y elevación de "
                "materiales en planta.", None, True),
    ("cliente", "El suministro y montaje de los andamios o equipos de elevación necesarios para "
                "ejecutar los trabajos.", None, True),
    ("cliente", "La retirada y limpieza de escombros de cada planta y su traslado a vertedero.",
     None, True),
    ("cliente", "La protección de suelos y elementos.", None, True),
    ("pago", "Condiciones de pago: **{forma_pago}**.", None, True),
    ("facturacion", "El criterio de facturación se basa en el porcentaje de trabajo ejecutado en "
                    "cada aplicación, distribuido según el número de manos aplicadas.", "PT",
     True),
    ("coletillas", "Ningún sobrecoste se aceptará como trabajo de obra sin una orden escrita: "
                   "lo que no esté en esta oferta se valorará aparte antes de ejecutarlo.", None,
     True),
    ("coletillas", "Los precios se basan en unos mínimos de ejecución (por ejemplo, 1.000 m² de "
                   "tabique por fase o un máximo de 10 visitas a la obra). Por debajo de ellos, o "
                   "con más visitas, los trabajos se valorarán por administración.", None, True),
    ("coletillas", "Los trabajos se ofertan para ejecutarse de forma continua. Las esperas, "
                   "paradas o vueltas a la obra por causas ajenas a nuestra empresa se "
                   "valorarán aparte.", None, True),
    ("coletillas", "Huecos de 0 a 4 m² no se descuentan; huecos de 4 a 8 m² se descuentan al "
                   "50 %; huecos de más de 8 m² se descuentan al 100 %. Se aplica hueco a hueco.",
     None, False),
]  # fmt: skip

# (código, nombre, % beneficio objetivo, fases de avance)
SECCIONES = [
    ("ALB", "Albañilería", "15.00", []),
    ("INS", "Instalaciones", "18.00", [
        {"nombre": "Preinstalación", "pct": 40},
        {"nombre": "Instalación", "pct": 40},
        {"nombre": "Pruebas y puesta en marcha", "pct": 20},
    ]),
    ("CAR", "Carpintería", "12.00", []),
    ("PYL", "Pladur", "20.00", []),
    ("PT", "Pintura", "22.00", [
        {"nombre": "Imprimación", "pct": 30},
        {"nombre": "Primera mano", "pct": 35},
        {"nombre": "Acabado", "pct": 35},
    ]),
]  # fmt: skip

# (usuario, nombre, apellidos, rol, cargo, sección de trabajo)
USUARIOS = [
    ("gerencia", "Marta", "Ejemplo Soler", "Gerencia", "Gerente", None),
    ("administracion", "Jordi", "Demo Puig", "Administración", "Administración", None),
    ("tecnico", "Nuria", "Prueba Casas", "Oficina técnica", "Técnica de estudios", None),
    ("jefe", "Sergio", "Ejemplo Mas", "Jefe de obra", "Jefe de obra", "ALB"),
    ("encargado", "Antonio", "Demo Ribas", "Encargado", "Encargado de obra", "ALB"),
    ("operario", "Raúl", "Demo Vidal", "Operario", "Oficial", None),
]


def laborable(fecha):
    """El mismo día o, si cae en fin de semana, el lunes siguiente (inicio de una obra)."""
    from datetime import timedelta

    return fecha + timedelta(days=7 - fecha.weekday() if fecha.weekday() >= 5 else 0)


def correo_usuario(usuario):
    return f"{usuario}@construccionesejemplo.{DOMINIO}"


# ── Terceros y contactos ───────────────────────────────────────────────────────


@dataclass
class Tercero:
    clave: str
    razon_social: str
    papeles: tuple  # cliente, subcontrata, proveedor
    poblacion: str
    provincia: str = "Barcelona"
    telefono: str = ""
    dominio: str = ""
    condiciones: dict = field(default_factory=dict)
    notas: str = ""
    contactos: list = field(default_factory=list)  # (nombre, cargo, móvil, usuario del correo)


TERCEROS = [
    Tercero("norte", "Constructora Demo Norte SL", ("cliente",), "Barcelona",
            telefono="930000010", dominio="constructorademonorte",
            condiciones={"forma_pago": "confirming", "plazo_pago_dias": 60,
                         "pct_retencion_garantia": Decimal("5.00")},
            notas="Contratista general. Pide oferta por capítulos de oficio.",
            contactos=[("Laura Ejemplo Vidal", "Jefa de estudios", "600000011", "laura.vidal"),
                       ("Marcos Prueba Roca", "Jefe de obra", "600000012", "marcos.roca"),
                       ("Clara Demo Serra", "Compras", "600000013", "compras")]),
    Tercero("levante", "Promociones Ejemplo Levante SL", ("cliente",), "Sabadell",
            telefono="930000020", dominio="promocionesejemplo",
            notas="Promotora. Manda las mediciones en Excel.",
            contactos=[("Irene Demo Ferrer", "Directora técnica", "600000021", "irene.ferrer"),
                       ("Pablo Ejemplo Gil", "Arquitecto técnico", "600000022", "pablo.gil")]),
    Tercero("particular", "Elena Prueba Martín", ("cliente",), "Sant Cugat del Vallès",
            notas="Particular. El proyecto de la reforma lo ha hecho su arquitecta.",
            contactos=[("Elena Prueba Martín", "Propietaria", "600000031", "elena.prueba")]),
    Tercero("instalaciones", "Instalaciones Demo Vallès SL", ("subcontrata",), "Terrassa",
            telefono="930000040", dominio="instalacionesdemo",
            contactos=[("Raúl Demo Pons", "Gerente", "600000041", "raul.pons")]),
    Tercero("techos", "Pladur y Techos Ejemplo SL", ("subcontrata",), "Granollers",
            telefono="930000050", dominio="techosejemplo",
            contactos=[("Óscar Ejemplo Font", "Encargado", "600000051", "oscar.font")]),
    Tercero("pinturas", "Pinturas Prueba Garraf SL", ("subcontrata",), "Vilanova i la Geltrú",
            telefono="930000060", dominio="pinturasprueba",
            contactos=[("Sílvia Prueba Bosch", "Administración", "600000061", "silvia.bosch")]),
    Tercero("almacen", "Almacén de Materiales Ejemplo SA", ("proveedor",), "Badalona",
            telefono="930000070", dominio="almacenejemplo",
            contactos=[("David Ejemplo Riera", "Comercial", "600000071", "david.riera")]),
    Tercero("suministros", "Suministros Demo Construcción SL", ("proveedor",), "Mataró",
            telefono="930000080", dominio="suministrosdemo",
            contactos=[("Ana Demo Pujol", "Mostrador", "600000081", "ana.pujol")]),
    Tercero("barnices", "Pinturas y Barnices Prueba SL", ("proveedor",), "Sabadell",
            telefono="930000090", dominio="barnicesprueba",
            contactos=[("Teresa Prueba Camps", "Comercial", "600000091", "teresa.camps")]),
]  # fmt: skip


def correo(tercero: Tercero, usuario: str) -> str:
    return f"{usuario}@{tercero.dominio or 'correo'}.{DOMINIO}"


# ── Presupuestos: capítulos y partidas con su medición ─────────────────────────


@dataclass
class Partida:
    codigo: str
    unidad: str
    resumen: str
    texto: str
    precio: Decimal | None
    detalle: list  # [(comentario, uds, largo, ancho, alto)]
    descompuesto: list = field(default_factory=list)  # BC3: [(recurso, rendimiento)]

    def parciales(self):
        """[(comentario, uds, largo, ancho, alto, parcial)] con el parcial a 2 decimales."""
        filas = []
        for comentario, *factores in self.detalle:
            valores = [d(f) for f in factores] + [None] * (4 - len(factores))
            parcial = Decimal(1)
            for v in valores:
                if v is not None:
                    parcial *= v
            filas.append((comentario, *valores, parcial.quantize(CENTIMO, ROUND_HALF_UP)))
        return filas

    @property
    def medicion(self) -> Decimal:
        return sum((f[-1] for f in self.parciales()), Decimal(0))

    @property
    def importe(self) -> Decimal:
        return (self.medicion * (self.precio or 0)).quantize(CENTIMO, ROUND_HALF_UP)


@dataclass
class Capitulo:
    codigo: str
    titulo: str
    partidas: list

    @property
    def importe(self) -> Decimal:
        return sum((p.importe for p in self.partidas), Decimal(0))


def P(codigo, unidad, resumen, texto, precio, *detalle, descompuesto=()):  # noqa: N802
    return Partida(codigo, unidad, resumen, texto, d(precio), list(detalle), list(descompuesto))


# 1) Instalaciones de una clínica dental: el libro del proyecto en PDF, con precios del
# proyectista (contratista general → nosotros, para el capítulo de instalaciones).

OBRA_CLINICA = "ADECUACIÓN DE LOCAL PARA CLÍNICA DENTAL"
PROYECTO_CLINICA = "PROYECTO DE EJECUCIÓN DE INSTALACIONES"

CLINICA = [
    Capitulo("01", "FONTANERÍA Y AGUA CALIENTE SANITARIA", [
        P("01.01", "ml", "Tubería multicapa de 20 mm",
          "Tubería multicapa de polietileno reticulado y aluminio de diámetro 20 mm, "
          "colocada en falso techo con abrazaderas, incluso accesorios de unión por "
          "prensado y prueba de estanqueidad.", "9.85",
          ("Distribución general", 1, "38.50"), ("Gabinetes", 4, "6.25"),
          ("Sala de esterilización", 1, "8.40")),
        P("01.02", "ml", "Tubería multicapa de 16 mm",
          "Tubería multicapa de polietileno reticulado y aluminio de diámetro 16 mm para "
          "derivaciones a aparatos, empotrada en tabique con tubo corrugado.", "7.40",
          ("Derivaciones gabinetes", 8, "3.20"), ("Aseos y office", 5, "2.80")),
        P("01.03", "ud", "Punto de consumo de agua fría y caliente",
          "Punto de consumo completo con llaves de corte de escuadra, latiguillos y "
          "conexión a la red interior.", "64.20",
          ("Lavamanos de gabinete", 4), ("Aseos", 2), ("Office", 1),
          ("Sala de esterilización", 2)),
        P("01.04", "ud", "Termo eléctrico de 80 litros",
          "Termo eléctrico de 80 litros de capacidad para agua caliente sanitaria, con "
          "válvula de seguridad, vaso de expansión y conexiones.", "412.00",
          ("Cuarto técnico", 1)),
        P("01.05", "ml", "Aislamiento de tubería de agua caliente",
          "Aislamiento térmico con coquilla elastomérica de 19 mm de espesor para tuberías de "
          "agua caliente, incluso cinta y adhesivo.", "4.35",
          ("Retorno y distribución", 1, "46.80")),
    ]),
    Capitulo("02", "SANEAMIENTO", [
        P("02.01", "m3", "Excavación en zanja para saneamiento",
          "Excavación en zanja en solera existente con medios manuales y martillo, incluso "
          "corte con disco, carga de escombros y relleno posterior.", "58.60",
          ("Ramal de gabinetes", 1, "12.50", "0.40", "0.50"),
          ("Ramal de aseos", 1, "7.20", "0.40", "0.50")),
        P("02.02", "ml", "Tubería de PVC de 40 mm",
          "Tubería de PVC para desagües de aparatos, con accesorios y pegado, colgada o "
          "empotrada.", "8.90",
          ("Desagües de gabinetes", 4, "4.50"), ("Aseos y office", 3, "3.60")),
        P("02.03", "ml", "Colector de PVC de 110 mm",
          "Colector enterrado de PVC liso de diámetro 110 mm sobre cama de arena, con "
          "pendiente mínima del 2 %, incluso piezas especiales.", "21.70",
          ("Colector general", 1, "19.70")),
        P("02.04", "ud", "Bote sifónico registrable",
          "Bote sifónico de PVC con tapa registrable de acero inoxidable, conexionado.",
          "38.50", ("Aseos", 2), ("Esterilización", 1)),
    ]),
    Capitulo("03", "ELECTRICIDAD E ILUMINACIÓN", [
        P("03.01", "ud", "Cuadro general de mando y protección",
          "Cuadro general de mando y protección empotrado con interruptor general, "
          "diferenciales y magnetotérmicos según esquema unifilar, montado y conexionado.",
          "1240.00", ("Recepción", 1)),
        P("03.02", "ml", "Derivación individual 3 × 16 mm²",
          "Derivación individual con conductor de cobre libre de halógenos bajo tubo, desde "
          "la centralización de contadores hasta el cuadro general.", "18.60",
          ("Desde centralización", 1, "24.00")),
        P("03.03", "ud", "Punto de luz sencillo",
          "Punto de luz con interruptor, cable libre de halógenos de 1,5 mm² bajo tubo "
          "corrugado, mecanismo y caja de registro.", "42.80",
          ("Gabinetes", 4, "2"), ("Pasillo y recepción", 1, "6"), ("Aseos y office", 3, "1")),
        P("03.04", "ud", "Toma de corriente de 16 A",
          "Toma de corriente con toma de tierra, cable de 2,5 mm² bajo tubo, mecanismo y "
          "caja.", "38.90",
          ("Gabinetes", 4, "4"), ("Recepción y despachos", 1, "9"), ("Office", 1, "4")),
        P("03.05", "ud", "Downlight LED de 18 W",
          "Luminaria empotrable tipo downlight LED de 18 W, 4000 K, montada en falso techo y "
          "conexionada.", "56.40",
          ("Pasillo", 1, "10"), ("Recepción", 1, "8"), ("Aseos", 2, "2")),
        P("03.06", "ud", "Panel LED de 60 × 60 cm",
          "Panel LED de 40 W para falso techo registrable, difusor opal y driver, montado y "
          "conexionado.", "88.50",
          ("Gabinetes", 4, "2"), ("Despachos", 2, "2")),
        P("03.07", "ud", "Luminaria de emergencia",
          "Luminaria autónoma de emergencia LED de 300 lúmenes, con autonomía de una hora, "
          "montada y probada.", "61.20",
          ("Recorridos de evacuación", 1, "9")),
    ]),
    Capitulo("04", "CLIMATIZACIÓN Y VENTILACIÓN", [
        P("04.01", "ud", "Bomba de calor de conductos",
          "Equipo de bomba de calor aire-aire de conductos de 12,5 kW de potencia frigorífica, "
          "con unidad exterior en cubierta y control por zonas.", "4850.00",
          ("Cubierta y falso techo", 1)),
        P("04.02", "m2", "Conducto de panel de lana mineral",
          "Conducto rectangular de panel de lana mineral con revestimiento de aluminio por "
          "las dos caras, incluso embocaduras, soportes y sellado.", "27.30",
          ("Tramo principal", 1, "14.00", "2.40"), ("Ramales a gabinetes", 4, "3.50", "1.60")),
        P("04.03", "ud", "Rejilla de impulsión de doble deflexión",
          "Rejilla de aluminio lacado de doble deflexión con regulación de caudal, montada "
          "en conducto.", "46.70",
          ("Gabinetes", 4, "2"), ("Recepción y despachos", 1, "4")),
        P("04.04", "ud", "Recuperador de calor de 800 m³/h",
          "Recuperador de calor de flujo cruzado para ventilación, con filtros y control, "
          "colgado del forjado.", "2380.00", ("Pasillo", 1)),
        P("04.05", "ml", "Línea frigorífica de cobre aislada",
          "Línea frigorífica de tubo de cobre aislado para líquido y gas, con cable de "
          "control y canaleta en cubierta.", "32.40",
          ("Hasta la cubierta", 1, "22.50")),
    ]),
    Capitulo("05", "PROTECCIÓN CONTRA INCENDIOS", [
        P("05.01", "ud", "Extintor de polvo ABC de 6 kg",
          "Extintor portátil de polvo polivalente ABC de 6 kg con soporte y señal.", "48.30",
          ("Planta", 1, "4")),
        P("05.02", "ud", "Extintor de CO2 de 5 kg",
          "Extintor portátil de dióxido de carbono de 5 kg junto al cuadro eléctrico.",
          "96.80", ("Cuadro general", 1)),
        P("05.03", "ud", "Señal fotoluminiscente de evacuación",
          "Señal de evacuación fotoluminiscente de 297 × 210 mm en PVC, colocada.", "9.60",
          ("Recorridos", 1, "12")),
    ]),
    Capitulo("06", "AYUDAS Y LEGALIZACIÓN", [
        P("06.01", "pa", "Ayudas de albañilería a instalaciones",
          "Partida alzada de ayudas de albañilería: rozas, pasos de tabique, recibido de "
          "cajas y remates.", "1850.00", ("Toda la obra", 1)),
        P("06.02", "ud", "Legalización de las instalaciones",
          "Tramitación y legalización de las instalaciones de baja tensión, térmicas y de "
          "protección contra incendios, con certificados y boletines.", "980.00",
          ("Toda la obra", 1)),
    ]),
]  # fmt: skip


# 2) Tabiquería seca y techos de un edificio de viviendas: las mediciones del promotor en
# Excel, sin precios (piden oferta).

OBRA_VIVIENDAS = "Edificio de 24 viviendas, locales y garaje"
EXCEL_TITULO = "MEDICIONES · EDIFICIO DE 24 VIVIENDAS, LOCALES Y GARAJE"
EXCEL_LOTE = "Lote 05-07: tabiquería seca, trasdosados y falsos techos"

VIVIENDAS = [
    Capitulo("05", "TABIQUERÍA SECA Y TRASDOSADOS", [
        P("05.01", "m2", "Tabique PYL 15+48+15 con lana mineral",
          "Tabique de una placa de yeso laminado de 15 mm a cada lado de una estructura de "
          "acero galvanizado de 48 mm, con lana mineral de 45 mm, tratamiento de juntas "
          "listo para pintar.", None,
          ("Viviendas tipo A", 8, "32.40", None, "2.60"),
          ("Viviendas tipo B", 12, "27.80", None, "2.60"),
          ("Áticos", 4, "36.50", None, "2.60")),
        P("05.02", "m2", "Tabique PYL 15+70+15 entre cocina y salón",
          "Tabique de una placa de 15 mm a cada lado de estructura de 70 mm con lana "
          "mineral de 65 mm, en separación de cocinas abiertas.", None,
          ("Viviendas tipo A", 8, "4.20", None, "2.60"),
          ("Áticos", 4, "5.40", None, "2.60")),
        P("05.03", "m2", "Tabique PYL hidrófugo en baños",
          "Tabique con placa hidrófuga de 15 mm en las caras de baño y estándar en la otra, "
          "sobre estructura de 48 mm con lana mineral.", None,
          ("Baños viviendas tipo A", 16, "6.80", None, "2.50"),
          ("Baños viviendas tipo B", 12, "7.20", None, "2.50"),
          ("Baños áticos", 8, "7.60", None, "2.50")),
        P("05.04", "m2", "Trasdosado autoportante 15+48 en fachada",
          "Trasdosado autoportante de una placa de 15 mm sobre estructura de 48 mm separada "
          "de la fachada, con lana mineral de 45 mm.", None,
          ("Viviendas tipo A", 8, "18.60", None, "2.60"),
          ("Viviendas tipo B", 12, "15.20", None, "2.60"),
          ("Áticos", 4, "24.00", None, "2.60")),
        P("05.05", "m2", "Trasdosado directo en medianeras",
          "Trasdosado directo de placa de 15 mm recibida con pasta de agarre sobre muro "
          "de fábrica, juntas tratadas.", None,
          ("Medianera norte", 6, "11.40", None, "2.60"),
          ("Medianera sur", 6, "9.80", None, "2.60")),
    ]),
    Capitulo("06", "FALSOS TECHOS", [
        P("06.01", "m2", "Falso techo continuo de placa de 15 mm",
          "Falso techo continuo de placa de yeso laminado de 15 mm atornillada a "
          "estructura de maestras suspendida, juntas tratadas.", None,
          ("Pasillos y recibidores", 24, "6.50", "1.20"),
          ("Cocinas", 24, "3.20", "2.50")),
        P("06.02", "m2", "Falso techo de placa hidrófuga en baños",
          "Falso techo continuo con placa hidrófuga de 15 mm en baños, con registro para "
          "la máquina de ventilación.", None,
          ("Baños", 36, "2.40", "1.80")),
        P("06.03", "m2", "Falso techo registrable 60 × 60 en zonas comunes",
          "Falso techo registrable de placa de yeso laminado de 60 × 60 cm sobre perfilería "
          "vista lacada en blanco.", None,
          ("Vestíbulo de planta baja", 1, "12.40", "6.50"),
          ("Rellanos", 5, "4.20", "2.50")),
        P("06.04", "ml", "Foseado perimetral para cortinas",
          "Foseado perimetral de placa de yeso laminado de 15 cm para cortinas en salones.",
          None,
          ("Salones", 24, "4.50")),
        P("06.05", "ud", "Trampilla de registro de 60 × 60 cm",
          "Trampilla de registro con marco de aluminio y placa de yeso laminado, con "
          "cierre a presión.", None,
          ("Baños", 24, "1"), ("Cocinas", 24, "1")),
    ]),
    Capitulo("07", "VARIOS", [
        P("07.01", "h", "Remates y ajustes con otros oficios",
          "Remates en obra con oficial y ayudante, a valorar según las horas reales.", None,
          ("Estimación", 1, "60")),
        P("07.02", "m2", "Limpieza final de los tajos",
          "Limpieza final de los tajos de tabiquería y techos, con retirada de restos a "
          "contenedor de obra.", None,
          ("Superficie útil", 1, "2140.00")),
        P("07.03", "m3", "Retirada de escombros a contenedor",
          "Carga de recortes y escombros y transporte a contenedor de obra.", None,
          ("Plantas 1 a 5", 5, "4.00", "2.00", "1.20")),
    ]),
]  # fmt: skip

# Parámetros de la valoración del presupuesto de las viviendas
PARAMETROS_VIVIENDAS = {
    "km_obra": Decimal("24"),
    "operarios_desplazados": 4,
    "horas_viaje": Decimal("0.50"),
    "pct_desvio": Decimal("3.00"),
}

# Las líneas sin partida del banco, valoradas a mano: (código, rendimiento en ud por día y
# operario, categoría, [(tipo, código, descripción, unidad, consumo por ud, merma %, precio,
# fuente del precio)])
VALORACION_VIVIENDAS = [
    ("05.02", "14", "Oficial de primera", [
        ("material", "MT-PLACA", "Placa de yeso laminado estándar de 15 mm", "m2", "2", "6",
         "3.85", "Tarifa del distribuidor de placa"),
        ("material", "MT-MONT70", "Montante de 70 mm", "ml", "2.2", "5", "1.72",
         "Tarifa del distribuidor de placa"),
        ("material", "MT-CANAL70", "Canal de 70 mm", "ml", "0.8", "5", "1.55",
         "Tarifa del distribuidor de placa"),
        ("material", "MT-LANA65", "Lana mineral de 65 mm", "m2", "1", "5", "4.10",
         "Tarifa del distribuidor de placa"),
        ("material", "MT-JUNTAS", "Pasta y cinta de juntas", "kg", "0.7", "0", "0.90",
         "Tarifa del distribuidor de placa"),
    ]),
    ("05.03", "13", "Oficial de primera", [
        ("material", "MT-PLACAH", "Placa de yeso laminado hidrófuga de 15 mm", "m2", "1", "6",
         "5.40", "Tarifa del distribuidor de placa"),
        ("material", "MT-PLACA", "Placa de yeso laminado estándar de 15 mm", "m2", "1", "6",
         "3.85", "Tarifa del distribuidor de placa"),
        ("material", "MT-MONT48", "Montante de 48 mm", "ml", "2.2", "5", "1.35",
         "Tarifa del distribuidor de placa"),
        ("material", "MT-CANAL48", "Canal de 48 mm", "ml", "0.8", "5", "1.20",
         "Tarifa del distribuidor de placa"),
        ("material", "MT-LANA45", "Lana mineral de 45 mm", "m2", "1", "5", "2.95",
         "Tarifa del distribuidor de placa"),
        ("material", "MT-JUNTAS", "Pasta y cinta de juntas", "kg", "0.7", "0", "0.90",
         "Tarifa del distribuidor de placa"),
    ]),
    ("05.05", "28", "Oficial de segunda", [
        ("material", "MT-PLACA", "Placa de yeso laminado estándar de 15 mm", "m2", "1", "6",
         "3.85", "Tarifa del distribuidor de placa"),
        ("material", "MT-AGARRE", "Pasta de agarre", "kg", "4", "5", "0.38",
         "Tarifa del distribuidor de placa"),
        ("material", "MT-JUNTAS", "Pasta y cinta de juntas", "kg", "0.4", "0", "0.90",
         "Tarifa del distribuidor de placa"),
    ]),
    ("06.02", "18", "Oficial de primera", [
        ("material", "MT-PLACAH", "Placa de yeso laminado hidrófuga de 15 mm", "m2", "1", "6",
         "5.40", "Tarifa del distribuidor de placa"),
        ("material", "MT-MONT48", "Montante de 48 mm", "ml", "3.2", "5", "1.35",
         "Tarifa del distribuidor de placa"),
        ("material", "MT-JUNTAS", "Pasta y cinta de juntas", "kg", "0.4", "0", "0.90",
         "Tarifa del distribuidor de placa"),
    ]),
    ("06.03", "22", "Oficial de segunda", [
        ("material", "MT-PREG", "Placa registrable de 60 × 60 cm", "m2", "1", "4", "6.20",
         "Oferta del distribuidor de techos"),
        ("material", "MT-PERF", "Perfilería vista lacada en blanco", "m2", "1", "3", "3.40",
         "Oferta del distribuidor de techos"),
    ]),
    ("06.04", "16", "Oficial de primera", [
        ("material", "MT-PLACA", "Placa de yeso laminado estándar de 15 mm", "m2", "0.45", "8",
         "3.85", "Tarifa del distribuidor de placa"),
        ("material", "MT-CANAL48", "Canal de 48 mm", "ml", "2", "5", "1.20",
         "Tarifa del distribuidor de placa"),
        ("material", "MT-JUNTAS", "Pasta y cinta de juntas", "kg", "0.3", "0", "0.90",
         "Tarifa del distribuidor de placa"),
    ]),
    ("06.05", "10", "Oficial de primera", [
        ("material", "MT-TRAMP", "Trampilla de registro de 60 × 60 cm con marco de aluminio", "ud",
         "1", "0", "24.50", "Oferta del distribuidor de techos"),
    ]),
]  # fmt: skip

# Las líneas que la oferta no incluye o deja aparte: (código, clase, motivo)
CLASES_VIVIENDAS = [
    ("06.03", "opcional", "Depende de si la propiedad elige techo registrable o continuo"),
    ("06.04", "opcional", "Solo si se confirma con los compradores"),
    ("07.01", "in_situ", "Se valora por horas reales en obra"),
    ("07.02", "excluida", "La limpieza final la hace la constructora"),
    ("07.03", "excluida", "Los escombros van al contenedor de la constructora"),
]

# 3) Reforma integral de una vivienda: el BC3 de la arquitecta, con precios y descompuestos;
# después llega el proyecto modificado (R2).

OBRA_REFORMA = "Reforma integral de vivienda unifamiliar"

# Presupuesto aceptado con su obra (cliente «norte»): código de línea, partida del banco y
# medición
OBRA_ACEPTADA = "Distribución de oficinas en planta segunda"
DIRECCION_ACEPTADA = "Calle Ejemplo, 12"
LINEAS_ACEPTADA = [
    ("01.01", "PYL-001", "185.40"),
    ("01.02", "PYL-002", "96.00"),
    ("01.03", "PYL-003", "240.75"),
]
# Valoradas de esa obra: medición a origen por código, las dos aprobadas (la del mes pasado, a
# primeros de este mes; la de este, hoy): la plantilla propia hace los tabiques (01.01) y los
# trasdosados (01.02) y la subcontrata los techos (01.03). En la primera se midieron 100 m² de
# trasdosado de 96 y la segunda lo corrige (medición negativa en el periodo, con aviso)
VALORADA_1 = [("01.01", "92.70"), ("01.02", "100.00"), ("01.03", "120.00")]
VALORADA_2 = [("01.01", "185.40"), ("01.02", "96.00"), ("01.03", "240.75")]
# Subcontrata de esa obra (tercero «techos»): solo los techos, a un % del precio de venta; sus
# valoradas miden lo mismo que las nuestras en los techos, aprobadas y con su proforma emitida
SUBCONTRATA_OBRA = "techos"
LINEAS_SUBCONTRATA = ["01.03"]
PCT_PRECIO_SUBCONTRATA = "75"
VALORADA_SUBCONTRATA = [("01.03", "120.00")]
VALORADA_SUBCONTRATA_2 = [("01.03", "240.75")]
# Horas de los partes de la plantilla propia frente a las del presupuesto (horas por unidad ×
# lo producido en cada periodo): un 2 % más
FACTOR_HORAS = "1.02"
# Datos del Libro de Subcontratación del contrato de techos
LIBRO_SUBCONTRATA = {
    "objeto": "Falso techo continuo de placa de yeso laminado de las oficinas",
    "responsable_direccion": "Iker Demo Ferrer (encargado de la subcontrata)",
    "representante_trabajadores": "Marc Prueba Riera",
}
# Proforma del cliente del mes pasado: reconoce el trasdosado contratado (96 m²), no los 100
# medidos; el cruce queda en discusión
PROFORMA_CLIENTE = "CDN-2026/0147"
RECONOCIDO_CLIENTE = {"01.02": "96.00"}
MOTIVO_CRUCE = "Reconoce 96 m² de trasdosado (lo contratado); medimos 100 m²"

# Fechas de la demo, en días antes del día en que se carga: alta, envío y lo que pasa después
# (todo en el pasado: de 1 a 6 semanas atrás)
DIAS_REFORMA, DIAS_REFORMA_R2 = 38, 30  # BC3 importado y versión nueva del proyecto modificado
DIAS_OBRA_ALTA, DIAS_OBRA_ENVIO, DIAS_OBRA_ACEPTADA = 41, 40, 33
DIAS_RECHAZADO_ALTA, DIAS_RECHAZADO_ENVIO, DIAS_RECHAZADO = 40, 37, 23
DIAS_LLAMADA_ALTA, DIAS_LLAMADA_ENVIO = 22, 20
DIAS_SEGUIMIENTO_ALTA, DIAS_SEGUIMIENTO_ENVIO = 17, 14
DIAS_VIVIENDAS = 16  # el del Excel, en borrador
DIAS_CLINICA = 9  # el del PDF, en borrador

# Presupuesto en seguimiento (cliente «levante») con dos contactos registrados: días atrás,
# medio, resultado, nota y próximo seguimiento (días desde hoy: 0 = hoy, una llamada del día)
OBRA_SEGUIMIENTO = "Trasdosados de la promoción de 12 viviendas"
LINEAS_SEGUIMIENTO = [("01", "PYL-002", "640.00"), ("02", "PYL-003", "410.50")]
CONTACTOS_SEGUIMIENTO = [
    (12, "llamada", "Lo están comparando con otras dos ofertas", "", -5),
    (5, "correo", "Piden plazo de ejecución", "Enviado el plazo: 5 semanas con dos equipos.",
     0),
]  # fmt: skip

# Estudio enviado (cliente «levante») que lleva Gerencia, con una llamada sin respuesta y el
# siguiente seguimiento hoy
OBRA_LLAMADA = "Falso techo registrable del local de la planta baja"
LINEAS_LLAMADA = [("01", "PYL-003", "186.00")]
CONTACTOS_LLAMADA = [
    (5, "llamada", "No estaba; volver a llamar", "Dejado recado a la oficina técnica.", 0),
]  # fmt: skip

# Presupuesto rechazado (cliente «norte»)
OBRA_RECHAZADA = "Falsos techos de la nave de oficinas"
LINEAS_RECHAZADA = [("01", "PYL-003", "520.00")]
RECHAZO = {
    "nota": "Otra empresa ofertó un 8 % por debajo.",
    "adjudicado_a": "Techos Prueba Costa SL",
    "precio_adjudicacion": Decimal("16800.00"),
}
ARQUITECTA_BC3 = "ESTUDIO DE ARQUITECTURA EJEMPLO SLP"
TITULO_REFORMA = "Reforma integral de vivienda unifamiliar"

# Recursos del proyectista: (código, unidad, resumen, precio, tipo)
RECURSOS_REFORMA = [
    ("MO.OF1", "h", "Oficial de primera", "21.30", "mano_obra"),
    ("MO.AY", "h", "Ayudante", "19.10", "mano_obra"),
    ("MO.PE", "h", "Peón ordinario", "18.40", "mano_obra"),
    ("MO.PIN", "h", "Oficial pintor", "20.20", "mano_obra"),
    ("MQ.MART", "h", "Martillo eléctrico", "3.10", "maquinaria"),
    ("MQ.CONT", "ud", "Alquiler de contenedor de 6 m³", "195.00", "maquinaria"),
    ("MT.LHD", "ud", "Ladrillo cerámico hueco doble", "0.27", "material"),
    ("MT.MORT", "m3", "Mortero de cemento M-7,5", "74.50", "material"),
    ("MT.YESO", "kg", "Yeso de construcción", "0.14", "material"),
    ("MT.AZUL", "m2", "Azulejo cerámico de 30 × 60 cm", "16.80", "material"),
    ("MT.GRES", "m2", "Baldosa de gres porcelánico de 60 × 60 cm", "21.40", "material"),
    ("MT.ADH", "kg", "Adhesivo cementoso C2TE", "0.42", "material"),
    ("MT.ROD", "ml", "Rodapié de gres porcelánico", "4.20", "material"),
    ("MT.PYL", "m2", "Placa de yeso laminado de 15 mm", "3.60", "material"),
    ("MT.PERF", "ml", "Perfilería galvanizada para techos", "1.25", "material"),
    ("MT.PUER", "ud", "Puerta de paso lisa lacada en blanco", "185.00", "material"),
    ("MT.VENT", "ud", "Ventana de aluminio con rotura de puente térmico", "540.00", "material"),
    ("MT.IMPER", "m2", "Lámina impermeabilizante con malla", "9.80", "material"),
    ("MT.PLAS", "l", "Pintura plástica mate", "3.20", "material"),
    ("MT.ESM", "l", "Esmalte sintético", "9.50", "material"),
]


def reforma(modificado=False):
    """Los capítulos del BC3 de la reforma. `modificado`: el proyecto modificado de la R2
    (cambian mediciones, se quita la ventana, llega la impermeabilización de la ducha y cambia
    el texto de la pintura)."""
    m = modificado
    capitulos = [
        Capitulo("01", "Demoliciones y desmontajes", [
            P("DEM010", "m2", "Demolición de tabique de ladrillo hueco",
              "Demolición de tabique de ladrillo hueco sencillo o doble con medios manuales, "
              "incluso retirada de escombros a pie de carga.", None,
              ("Cocina y comedor", 1, "4.80", None, "2.60"),
              ("Baño principal", 1, "3.10", None, "2.60"),
              *([("Distribuidor", 1, "2.40", None, "2.60")] if m else []),
              descompuesto=[("MO.PE", "0.42"), ("MQ.MART", "0.20")]),
            P("DEM020", "m2", "Picado de alicatado en paredes",
              "Picado de alicatado y mortero de agarre en paredes con martillo eléctrico, "
              "dejando el soporte listo para alicatar.", None,
              ("Baño principal", 1, "9.60", None, "2.40"),
              ("Cocina", 1, "6.20", None, "1.60"),
              descompuesto=[("MO.PE", "0.35"), ("MQ.MART", "0.25")]),
            P("DEM030", "m2", "Levantado de pavimento cerámico",
              "Levantado de pavimento cerámico y su base de mortero con martillo eléctrico.",
              None,
              ("Cocina", 1, "4.20", "3.10"), ("Baño principal", 1, "2.40", "1.90"),
              ("Pasillo", 1, "6.50", "1.10"),
              descompuesto=[("MO.PE", "0.30"), ("MQ.MART", "0.18")]),
            P("DEM040", "ud", "Desmontaje de aparatos sanitarios",
              "Desmontaje de aparatos sanitarios y griferías con retirada a contenedor.",
              None, ("Baño principal", 1, "4"), ("Aseo", 1, "2"),
              descompuesto=[("MO.OF1", "0.50"), ("MO.PE", "0.50")]),
        ]),
        Capitulo("02", "Albañilería", [
            P("ALB010", "m2", "Tabique de ladrillo hueco doble de 7 cm",
              "Tabique de ladrillo cerámico hueco doble de 7 cm de espesor recibido con "
              "mortero de cemento M-7,5, incluso replanteo, nivelación y aplomado.", None,
              ("Nuevo baño", 1, "5.40", None, "2.60"),
              ("Despensa", 1, "3.20", None, "2.60"),
              descompuesto=[("MO.OF1", "0.45"), ("MO.PE", "0.22"), ("MT.LHD", "33"),
                            ("MT.MORT", "0.012")]),
            P("ALB020", "m2", "Recrecido de mortero para nivelación",
              "Recrecido de mortero de cemento de 4 cm de espesor medio para nivelación del "
              "soporte antes del solado.", None,
              ("Cocina", 1, "4.20", "3.10"), ("Baño principal", 1, "2.40", "1.90"),
              ("Pasillo", 1, "6.50", "1.10"),
              descompuesto=[("MO.OF1", "0.20"), ("MO.PE", "0.20"), ("MT.MORT", "0.042")]),
            P("ALB030", "m2", "Guarnecido y enlucido de yeso en paredes",
              "Guarnecido de yeso de construcción maestreado y enlucido de yeso fino en "
              "paredes, incluso guardavivos en esquinas.", None,
              ("Cocina y comedor", 2, "4.80", None, "2.60"),
              ("Dormitorios", 3, "12.40", None, "2.60"),
              descompuesto=[("MO.OF1", "0.24"), ("MO.PE", "0.12"), ("MT.YESO", "11")]),
            P("ALB040", "ud", "Ayudas de albañilería a instalaciones",
              "Ayudas de albañilería a fontanería, saneamiento y electricidad: rozas, pasos "
              "y recibido de cajas.", None, ("Vivienda", 1),
              descompuesto=[("MO.OF1", "16"), ("MO.PE", "16")]),
        ]),
        Capitulo("03", "Revestimientos y solados", [
            P("REV010", "m2", "Alicatado con azulejo de 30 × 60 cm",
              "Alicatado con azulejo cerámico de 30 × 60 cm recibido con adhesivo cementoso "
              "C2TE, incluso cortes, piezas especiales y rejuntado.", None,
              ("Baño principal", 1, "9.60", None, "2.60" if m else "2.40"),
              ("Cocina", 1, "6.20", None, "1.60"),
              descompuesto=[("MO.OF1", "0.48"), ("MO.AY", "0.24"), ("MT.AZUL", "1.05"),
                            ("MT.ADH", "5")]),
            *([P("REV015", "m2", "Impermeabilización de suelo de ducha",
                 "Impermeabilización del suelo de la ducha con lámina impermeabilizante y "
                 "malla, con remonte de 20 cm en paredes.", None,
                 ("Ducha del baño principal", 1, "1.80", "1.20"),
                 descompuesto=[("MO.OF1", "0.30"), ("MT.IMPER", "1.15")])] if m else []),
            P("REV020", "m2", "Solado de gres porcelánico de 60 × 60 cm",
              "Solado de baldosa de gres porcelánico rectificado de 60 × 60 cm recibido con "
              "adhesivo cementoso C2TE, incluso rejuntado y limpieza.", None,
              ("Cocina", 1, "4.20", "3.10"), ("Baño principal", 1, "2.40", "1.90"),
              ("Pasillo", 1, "6.50", "1.10"),
              descompuesto=[("MO.OF1", "0.40"), ("MO.AY", "0.20"), ("MT.GRES", "1.05"),
                            ("MT.ADH", "5")]),
            P("REV030", "ml", "Rodapié de gres porcelánico",
              "Rodapié de gres porcelánico de 8 cm recibido con adhesivo.", None,
              ("Cocina", 1, "14.60"), ("Pasillo", 1, "15.20"),
              descompuesto=[("MO.OF1", "0.12"), ("MT.ROD", "1.05"), ("MT.ADH", "0.5")]),
        ]),
        Capitulo("04", "Falsos techos", [
            P("TEC010", "m2", "Falso techo continuo de placa de yeso laminado",
              "Falso techo continuo de placa de yeso laminado de 15 mm sobre perfilería "
              "galvanizada suspendida, juntas tratadas.", None,
              ("Cocina", 1, "4.20", "3.10"), ("Baño principal", 1, "2.40", "1.90"),
              ("Pasillo", 1, "6.50", "1.10"),
              descompuesto=[("MO.OF1", "0.35"), ("MO.AY", "0.35"), ("MT.PYL", "1.05"),
                            ("MT.PERF", "3.2")]),
        ]),
        Capitulo("05", "Carpintería", [
            P("CAR010", "ud", "Puerta de paso lisa lacada en blanco",
              "Puerta de paso de una hoja lisa lacada en blanco con precerco, tapajuntas y "
              "herrajes, colocada.", None,
              ("Dormitorios", 1, "3"), ("Baño y cocina", 1, "2"),
              descompuesto=[("MO.OF1", "1.50"), ("MT.PUER", "1")]),
            *([] if m else [P("CAR020", "ud", "Ventana de aluminio de 120 × 100 cm",
              "Ventana de aluminio con rotura de puente térmico de dos hojas practicables, "
              "con doble acristalamiento, colocada y sellada.", None,
              ("Baño principal", 1, "1"),
              descompuesto=[("MO.OF1", "2.00"), ("MT.VENT", "1")])]),
        ]),
        Capitulo("06", "Pintura", [
            P("PIN010", "m2", "Pintura plástica lisa en paredes y techos",
              ("Pintura plástica lisa mate en color a elegir por la propiedad, en paredes y "
               "techos, dos manos sobre una de imprimación." if m else
               "Pintura plástica lisa mate en blanco, en paredes y techos, dos manos sobre "
               "una de imprimación."), None,
              ("Paredes", 1, "184.50"), ("Techos", 1, "92.30"),
              descompuesto=[("MO.PIN", "0.16"), ("MT.PLAS", "0.30")]),
            P("PIN020", "m2", "Esmalte sintético sobre carpintería metálica",
              "Esmalte sintético brillante sobre barandillas y rejas, dos manos sobre una de "
              "imprimación antioxidante.", None,
              ("Barandilla de terraza", 1, "6.20", None, "1.00"),
              ("Rejas de ventanas", 3, "1.20", None, "1.10"),
              descompuesto=[("MO.PIN", "0.22"), ("MT.ESM", "0.22")]),
        ]),
        Capitulo("07", "Gestión de residuos", [
            P("RES010", "ud", "Alquiler de contenedor de residuos de 6 m³",
              "Alquiler de contenedor de 6 m³ para residuos de construcción, con entrega, "
              "recogida y canon de vertido.", None,
              ("Obra", 1, "3" if m else "2"),
              descompuesto=[("MQ.CONT", "1")]),
        ]),
    ]  # fmt: skip
    precios = {c: d(p) for c, _, _, p, _ in RECURSOS_REFORMA}
    for capitulo in capitulos:
        for partida in capitulo.partidas:
            partida.precio = sum((precios[r] * d(rend) for r, rend in partida.descompuesto),
                                 Decimal(0)).quantize(CENTIMO, ROUND_HALF_UP)  # fmt: skip
    return capitulos


# Banco externo de precios de referencia (un BC3 de varios oficios, sin mediciones)
BANCO_EXTERNO = "BANCO DE PRECIOS DE REFORMA Y ACABADOS (EJEMPLO)"
RECURSOS_BANCO = [
    ("O.OF1", "h", "Oficial de primera de construcción", "22.10", "mano_obra"),
    ("O.PE", "h", "Peón de construcción", "18.90", "mano_obra"),
    ("O.PYL", "h", "Oficial montador de placa de yeso", "23.40", "mano_obra"),
    ("O.PIN", "h", "Oficial pintor", "21.60", "mano_obra"),
    ("O.ELE", "h", "Oficial electricista", "23.80", "mano_obra"),
    ("M.LHD", "ud", "Ladrillo cerámico hueco doble de 7 cm", "0.28", "material"),
    ("M.MORT", "m3", "Mortero de cemento M-7,5 en saco", "79.00", "material"),
    ("M.YESO", "kg", "Yeso de construcción de fraguado normal", "0.15", "material"),
    ("M.PLACA", "m2", "Placa de yeso laminado estándar de 15 mm", "3.70", "material"),
    ("M.PLACAH", "m2", "Placa de yeso laminado hidrófuga de 15 mm", "5.60", "material"),
    ("M.MONT", "ml", "Montante de acero galvanizado de 48 mm", "1.40", "material"),
    ("M.CANAL", "ml", "Canal de acero galvanizado de 48 mm", "1.25", "material"),
    ("M.LANA", "m2", "Panel de lana mineral de 45 mm", "3.10", "material"),
    ("M.PASTA", "kg", "Pasta de juntas", "0.95", "material"),
    ("M.PLAS", "l", "Pintura plástica mate blanca", "3.40", "material"),
    ("M.CABLE", "ml", "Cable libre de halógenos de 2,5 mm²", "0.62", "material"),
    ("M.MEC", "ud", "Mecanismo con caja y marco", "6.80", "material"),
]
BANCO = [
    Capitulo("ALB", "Albañilería", [
        P("ALB.TAB7", "m2", "Tabique de ladrillo hueco doble de 7 cm",
          "Tabique de ladrillo cerámico hueco doble de 7 cm recibido con mortero M-7,5.",
          None, descompuesto=[("O.OF1", "0.46"), ("O.PE", "0.23"), ("M.LHD", "33"),
                              ("M.MORT", "0.012")]),
        P("ALB.GUAR", "m2", "Guarnecido y enlucido de yeso en paredes",
          "Guarnecido maestreado y enlucido de yeso en paramentos verticales.", None,
          descompuesto=[("O.OF1", "0.25"), ("O.PE", "0.13"), ("M.YESO", "11.5")]),
    ]),
    Capitulo("PYL", "Placa de yeso laminado", [
        P("PYL.T48", "m2", "Tabique de placa 15+48+15 con lana mineral",
          "Tabique de una placa de 15 mm a cada lado de estructura de 48 mm con lana "
          "mineral, juntas tratadas.", None,
          descompuesto=[("O.PYL", "0.55"), ("M.PLACA", "2.10"), ("M.MONT", "2.20"),
                        ("M.CANAL", "0.80"), ("M.LANA", "1.05"), ("M.PASTA", "0.70")]),
        P("PYL.TH48", "m2", "Tabique de placa hidrófuga 15+48+15",
          "Tabique con placa hidrófuga de 15 mm a cada lado de estructura de 48 mm.", None,
          descompuesto=[("O.PYL", "0.58"), ("M.PLACAH", "2.10"), ("M.MONT", "2.20"),
                        ("M.CANAL", "0.80"), ("M.LANA", "1.05"), ("M.PASTA", "0.70")]),
        P("PYL.TR48", "m2", "Trasdosado autoportante de placa 15+48",
          "Trasdosado autoportante de una placa de 15 mm sobre estructura de 48 mm.", None,
          descompuesto=[("O.PYL", "0.38"), ("M.PLACA", "1.05"), ("M.MONT", "2.00"),
                        ("M.CANAL", "0.80"), ("M.LANA", "1.05"), ("M.PASTA", "0.40")]),
        P("PYL.TC15", "m2", "Falso techo continuo de placa de 15 mm",
          "Falso techo continuo de placa de 15 mm sobre maestras suspendidas.", None,
          descompuesto=[("O.PYL", "0.42"), ("M.PLACA", "1.05"), ("M.MONT", "3.20"),
                        ("M.PASTA", "0.40")]),
    ]),
    Capitulo("PIN", "Pintura", [
        P("PIN.PLAS", "m2", "Pintura plástica lisa en paredes",
          "Pintura plástica lisa mate, dos manos sobre imprimación.", None,
          descompuesto=[("O.PIN", "0.15"), ("M.PLAS", "0.30")]),
    ]),
    Capitulo("ELE", "Electricidad", [
        P("ELE.PL", "ud", "Punto de luz sencillo",
          "Punto de luz sencillo con cable libre de halógenos bajo tubo y mecanismo.", None,
          descompuesto=[("O.ELE", "0.70"), ("M.CABLE", "14"), ("M.MEC", "1")]),
        P("ELE.TC", "ud", "Toma de corriente de 16 A",
          "Toma de corriente con toma de tierra, cable de 2,5 mm² y mecanismo.", None,
          descompuesto=[("O.ELE", "0.65"), ("M.CABLE", "18"), ("M.MEC", "1")]),
    ]),
]  # fmt: skip
# Las que se copian al banco propio (la mano de obra queda pendiente del coste hora)
COPIAR_DEL_BANCO = [("PYL.TH48", "PYL"), ("ELE.PL", "INS")]

# ── Estructura de costes: lo que da el coste hora vigente ──────────────────────

# Festivos oficiales de fecha fija (valen para cualquier año): (día, mes, ámbito, lugar,
# descripción). La empresa está en Barcelona (Cataluña): los de otra comunidad o de otro
# municipio salen en la lista como «No aplica». Los que caen en domingo no se cargan (no se
# trasladan en Cataluña).
FESTIVOS = [
    (1, 1, "nacional", "", "Año Nuevo"), (6, 1, "nacional", "", "Epifanía del Señor"),
    (1, 5, "nacional", "", "Fiesta del Trabajo"),
    (24, 6, "autonómico", "Cataluña", "San Juan"),
    (15, 8, "nacional", "", "Asunción de la Virgen"),
    (11, 9, "autonómico", "Cataluña", "Diada Nacional de Catalunya"),
    (24, 9, "local", "Barcelona", "La Mercè"),
    (12, 10, "nacional", "", "Fiesta Nacional de España"),
    (1, 11, "nacional", "", "Todos los Santos"), (6, 12, "nacional", "", "Día de la Constitución"),
    (8, 12, "nacional", "", "Inmaculada Concepción"), (25, 12, "nacional", "", "Navidad"),
    (26, 12, "autonómico", "Cataluña", "San Esteban"),
    (19, 3, "autonómico", "Comunitat Valenciana", "San José"),
    (8, 9, "local", "Villaejemplo", "Fiesta mayor"),
]  # fmt: skip
# Los que dependen de la Pascua: (días desde el domingo de Pascua, ámbito, lugar, descripción)
FESTIVOS_PASCUA = [
    (-2, "nacional", "", "Viernes Santo"),
    (1, "autonómico", "Cataluña", "Lunes de Pascua"),
    (50, "local", "Barcelona", "Lunes de Pascua Granada"),
]  # fmt: skip

# Vacaciones colectivas del año de la demo (dos periodos; el resto, hasta las 22 del convenio,
# las coge cada trabajador): ((día, mes) desde, (día, mes) hasta, descripción)
VACACIONES_COLECTIVAS = [((10, 8), (21, 8), "Vacaciones de verano"),
                         ((24, 12), (31, 12), "Navidad")]  # fmt: skip

# (nombre, categoría, tipo, % en obra, sección, años en la empresa, coste empresa mensual)
PERSONAL = [
    ("Pau Ejemplo Font", "Oficial de primera", "productivo", None, "PYL", 6, "3150.00"),
    ("Raúl Demo Vidal", "Oficial de primera", "productivo", None, "PYL", 4, "3080.00"),
    ("Iván Prueba Roca", "Oficial de segunda", "productivo", None, "PYL", 2, "2860.00"),
    ("Óscar Ejemplo Gil", "Ayudante", "productivo", None, "PYL", 1, "2540.00"),
    ("Joan Demo Serra", "Oficial de primera", "productivo", None, "ALB", 8, "3120.00"),
    ("David Prueba Pons", "Peón", "productivo", None, "ALB", 3, "2410.00"),
    ("Carlos Ejemplo Ruiz", "Oficial instalador", "productivo", None, "INS", 5, "3260.00"),
    ("Hugo Demo Navarro", "Oficial pintor", "productivo", None, "PT", 4, "2980.00"),
    ("Sergio Ejemplo Mas", "Jefe de obra", "mixto", "50.00", None, 9, "4100.00"),
    ("Nuria Prueba Casas", "Técnica de estudios", "estructura", None, None, 5, "3350.00"),
    ("Jordi Demo Puig", "Administrativo", "estructura", None, None, 7, "2650.00"),
]  # fmt: skip

# (categoría, concepto, importe, periodicidad, vida útil en meses)
GASTOS = [
    ("local", "Alquiler de la nave y la oficina", "1450.00", "mensual", 1),
    ("local", "Luz, agua y limpieza de la oficina", "320.00", "mensual", 1),
    ("seguros", "Seguro de responsabilidad civil", "3900.00", "anual", 1),
    ("vehiculos", "Renting de tres furgonetas", "1260.00", "mensual", 1),
    ("vehiculos", "Combustible y mantenimiento sin imputar a obras", "540.00", "mensual", 1),
    ("maquinaria", "Andamio y elevador de placas", "9600.00", "puntual", 48),
    ("profesionales", "Gestoría laboral y fiscal", "480.00", "mensual", 1),
    ("software", "Programas, teléfonos e internet", "260.00", "mensual", 1),
    ("financieros", "Comisiones y gastos bancarios", "390.00", "trimestral", 1),
]  # fmt: skip

# ── Análisis del coste hora ────────────────────────────────────────────────────

# Precio hora de referencia (importe, de dónde sale): por encima del coste hora real
PRECIO_REFERENCIA = ("34.00", "Precio hora que se suele cobrar en la zona (orientativo)")

# Escenarios del simulador: (nombre, notas, cambios, partida tipo)
ESCENARIOS = [
    ("Dos oficiales más",
     "Contratar dos oficiales de pladur con la media de sueldo actual, sin más estructura.",
     {"operarios_nuevos": 2}, "PYL-001"),
    ("Empresa grande: 500 operarios y 20 de estructura",
     "Para ver cuánto pesa la estructura con muchas más horas productivas: más oficina, "
     "vehículos y un local mayor.",
     {"operarios_nuevos": 492, "estructura_nuevos": 18,
      "gastos_nuevos": [{"concepto": "Oficina y nave mayores", "importe": "9500.00",
                         "periodicidad": "mensual"},
                        {"concepto": "Flota de vehículos", "importe": "42000.00",
                         "periodicidad": "mensual"}]},
     "ALB-001"),
]  # fmt: skip

# ── Banco propio ───────────────────────────────────────────────────────────────

# (código, tipo, unidad, resumen, precio, días desde el precio, fuente)
RECURSOS_PROPIOS = [
    ("MO-ALB1", "mano_obra", "h", "Oficial de primera albañil", "24.80", 20,
     "Coste hora de la empresa (provisional)"),
    ("MO-PEON", "mano_obra", "h", "Peón", "19.60", 20, "Coste hora de la empresa (provisional)"),
    ("MO-PYL", "mano_obra", "h", "Oficial montador de pladur", "25.40", 20,
     "Coste hora de la empresa (provisional)"),
    ("MO-INS", "mano_obra", "h", "Oficial instalador electricista", "26.20", 20,
     "Coste hora de la empresa (provisional)"),
    ("MT-LHD7", "material", "ud", "Ladrillo cerámico hueco doble de 7 cm", "0.29", 45,
     "Tarifa del almacén habitual"),
    ("MT-MORT", "material", "m3", "Mortero de cemento M-7,5", "78.00", 45,
     "Tarifa del almacén habitual"),
    ("MT-YESO", "material", "kg", "Yeso de construcción en saco", "0.16", 45,
     "Tarifa del almacén habitual"),
    ("MT-AZUL", "material", "m2", "Azulejo cerámico blanco de 30 × 60 cm", "15.90", 60,
     "Oferta del almacén para la obra anterior"),
    ("MT-ADH", "material", "kg", "Adhesivo cementoso C2TE", "0.44", 60,
     "Tarifa del almacén habitual"),
    ("MT-PLACA", "material", "m2", "Placa de yeso laminado estándar de 15 mm", "3.85", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-PLACAH", "material", "m2", "Placa de yeso laminado hidrófuga de 15 mm", "5.40", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-MONT48", "material", "ml", "Montante de 48 mm", "1.35", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-CANAL48", "material", "ml", "Canal de 48 mm", "1.20", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-LANA45", "material", "m2", "Lana mineral de 45 mm", "2.95", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-JUNTAS", "material", "kg", "Pasta y cinta de juntas", "0.90", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-CABLE25", "material", "ml", "Cable libre de halógenos de 2,5 mm²", "0.58", 15,
     "Tarifa del almacén de material eléctrico"),
    ("MT-MEC", "material", "ud", "Mecanismo con caja y marco", "6.40", 15,
     "Tarifa del almacén de material eléctrico"),
    ("MT-MONT70", "material", "ml", "Montante de 70 mm", "1.72", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-CANAL70", "material", "ml", "Canal de 70 mm", "1.55", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-LANA65", "material", "m2", "Lana mineral de 65 mm", "4.10", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-AGARRE", "material", "kg", "Pasta de agarre", "0.38", 30,
     "Tarifa del distribuidor de placa"),
    ("MT-PREG", "material", "m2", "Placa registrable de 60 × 60 cm", "6.20", 30,
     "Oferta del distribuidor de techos"),
    ("MT-PERF", "material", "m2", "Perfilería vista lacada en blanco", "3.40", 30,
     "Oferta del distribuidor de techos"),
    ("MT-TRAMP", "material", "ud", "Trampilla de registro de 60 × 60 cm con marco de aluminio",
     "24.50", 30, "Oferta del distribuidor de techos"),
]  # fmt: skip

# Cómo se compra cada material, para el despiece: (unidad de compra, contenido, peso por unidad
# en kg, volumen por unidad en m³). Placa de 2,50 × 1,20 m = 3 m²; perfiles en barras de 3 m.
COMPRA_RECURSOS = {
    "MT-LHD7": ("palé de 300", "300", "2.2", None),
    "MT-YESO": ("saco de 20 kg", "20", "1", None),
    "MT-AZUL": ("caja de 1,44 m²", "1.44", "18", None),
    "MT-ADH": ("saco de 25 kg", "25", "1", None),
    "MT-PLACA": ("placa de 2,50 × 1,20", "3", "11", "0.015"),
    "MT-PLACAH": ("placa de 2,50 × 1,20", "3", "12", "0.015"),
    "MT-MONT48": ("barra de 3 m", "3", "0.55", None),
    "MT-CANAL48": ("barra de 3 m", "3", "0.5", None),
    "MT-MONT70": ("barra de 3 m", "3", "0.7", None),
    "MT-CANAL70": ("barra de 3 m", "3", "0.6", None),
    "MT-LANA45": ("rollo de 12 m²", "12", "0.6", "0.045"),
    "MT-LANA65": ("rollo de 8,4 m²", "8.4", "0.85", "0.065"),
    "MT-JUNTAS": ("saco de 20 kg", "20", "1", None),
    "MT-AGARRE": ("saco de 25 kg", "25", "1", None),
    "MT-CABLE25": ("rollo de 100 m", "100", "0.06", None),
    "MT-PREG": ("caja de 4,32 m²", "4.32", "8", "0.02"),
    "MT-TRAMP": ("", None, "4", None),
}

# (código, sección, unidad, resumen, texto, [(recurso, rendimiento, merma %)])
PARTIDAS_PROPIAS = [
    ("ALB-001", "ALB", "m2", "Tabique de ladrillo hueco doble de 7 cm",
     "Tabique de ladrillo cerámico hueco doble de 7 cm recibido con mortero M-7,5, con "
     "replanteo, nivelación y aplomado.",
     [("MO-ALB1", "0.42", "0"), ("MO-PEON", "0.21", "0"), ("MT-LHD7", "33", "5"),
      ("MT-MORT", "0.012", "5")]),
    ("ALB-002", "ALB", "m2", "Guarnecido y enlucido de yeso en paredes",
     "Guarnecido de yeso maestreado y enlucido de yeso fino en paredes, con guardavivos.",
     [("MO-ALB1", "0.26", "0"), ("MO-PEON", "0.13", "0"), ("MT-YESO", "11", "8")]),
    ("ALB-003", "ALB", "m2", "Alicatado con azulejo de 30 × 60 cm",
     "Alicatado con azulejo cerámico recibido con adhesivo C2TE, cortes y rejuntado.",
     [("MO-ALB1", "0.50", "0"), ("MO-PEON", "0.25", "0"), ("MT-AZUL", "1", "8"),
      ("MT-ADH", "5", "5")]),
    ("PYL-001", "PYL", "m2", "Tabique PYL 15+48+15 con lana mineral",
     "Tabique de una placa de 15 mm a cada lado de estructura de 48 mm con lana mineral de "
     "45 mm, juntas tratadas listas para pintar.",
     [("MO-PYL", "0.52", "0"), ("MT-PLACA", "2", "6"), ("MT-MONT48", "2.2", "5"),
      ("MT-CANAL48", "0.8", "5"), ("MT-LANA45", "1", "5"), ("MT-JUNTAS", "0.7", "0")]),
    ("PYL-002", "PYL", "m2", "Trasdosado autoportante 15+48 con lana mineral",
     "Trasdosado autoportante de una placa de 15 mm sobre estructura de 48 mm con lana "
     "mineral.",
     [("MO-PYL", "0.36", "0"), ("MT-PLACA", "1", "6"), ("MT-MONT48", "2", "5"),
      ("MT-CANAL48", "0.8", "5"), ("MT-LANA45", "1", "5"), ("MT-JUNTAS", "0.4", "0")]),
    ("PYL-003", "PYL", "m2", "Falso techo continuo de placa de 15 mm",
     "Falso techo continuo de placa de 15 mm atornillada a maestras suspendidas.",
     [("MO-PYL", "0.40", "0"), ("MT-PLACA", "1", "6"), ("MT-MONT48", "3.2", "5"),
      ("MT-JUNTAS", "0.4", "0")]),
    ("INS-001", "INS", "ud", "Toma de corriente de 16 A",
     "Toma de corriente con toma de tierra, cable de 2,5 mm² bajo tubo y mecanismo.",
     [("MO-INS", "0.60", "0"), ("MT-CABLE25", "18", "5"), ("MT-MEC", "1", "0")]),
]  # fmt: skip

# Plantilla de cálculo de pintura: (hoja, medición, mano de obra €/m², materiales
# [(nombre, precio, dto, consumo)], fijaciones, transportes, total de venta)
PLANTILLA_PINTURA = [
    ("PINTURA PLÁSTICA LISA INTERIOR", 250, 2.4,
     [("Pintura plástica mate blanca", 3.1, 0.1, 0.3), ("Imprimación selladora", 4.2, 0.1, 0.1)],
     0, 0.1, 1450),
    ("PINTURA PLÁSTICA EN FACHADA", 180, 3.6,
     [("Pintura de fachada lisa", 5.8, 0.1, 0.35), ("Fijador acrílico", 4.6, 0.1, 0.12)],
     0, 0.2, 1980),
    ("ALISADO DE GOTELÉ Y PINTURA", 120, 7.2,
     [("Masilla de alisar en polvo", 1.1, 0, 1.2), ("Pintura plástica mate blanca", 3.1, 0.1,
                                                   0.3)],
     0, 0.1, 1680),
    ("BARNIZ SOBRE MADERA", 40, 9.5,
     [("Barniz sintético satinado", 12.4, 0.1, 0.18), ("Fondo para madera", 9.6, 0.1, 0.1)],
     0, 0.1, 720),
]  # fmt: skip

# ── Propuestas del asistente en la R2 de la reforma ───────────────────────────

EXPLICACION_ESMALTE = (
    "Descompuesto para el esmalte de la barandilla y las rejas: lijado, una mano de "
    "imprimación antioxidante y dos de esmalte. El rendimiento de la mano de obra sale de tus "
    "partidas de pintura (alisado y barniz). El precio del proyectista solo cubre una mano "
    "y no lleva imprimación."
)
# (código, tipo, unidad, resumen, precio, días desde el precio, fuente, rendimiento, merma %)
RECURSOS_ESMALTE = [
    ("MT-IMPANT", "material", "l", "Imprimación antioxidante", "11.40", 6,
     "Tarifa pública de un distribuidor de pinturas de la zona", "0.12", "10"),
    ("MT-ESMSIN", "material", "l", "Esmalte sintético brillante", "14.20", 6,
     "Tarifa pública de un distribuidor de pinturas de la zona", "0.22", "10"),
    ("MT-LIJA", "material", "ud", "Lija, disolvente y pequeño material", "0.65", 6,
     "Estimación con las compras de la última obra", "1", "0"),
]  # fmt: skip
RENDIMIENTO_PINTOR = "0.45"  # h/m² con la mano de obra de pintura del banco propio
NOTA_ALICATADO = (
    "La medición del cliente no descuenta el hueco de la ventana del baño (1,20 × 1,00 m): "
    "son 1,20 m² de menos."
)

# ── Libro del proyecto: páginas de texto de la memoria, el pliego y los anejos ─

# (título de la página, páginas, apartados [(subtítulo, [párrafos])])
MEMORIA = [
    ("MEMORIA DESCRIPTIVA", 18, [
        ("1. Agentes", [
            "El encargo se realiza por la propiedad del local para la adecuación de sus "
            "instalaciones al uso de clínica dental, con cuatro gabinetes, sala de "
            "esterilización, recepción, despachos, aseos y office.",
            "La redacción del proyecto corresponde al equipo técnico del estudio, que "
            "asume también la dirección facultativa de las obras de instalaciones."]),
        ("2. Información previa", [
            "El local se sitúa en la planta baja de un edificio de viviendas entre "
            "medianeras, con fachada a la calle principal y patio de manzana en la parte "
            "posterior.",
            "Tiene una superficie construida de 186 metros cuadrados y una altura libre "
            "de 3,40 metros hasta la cara inferior del forjado.",
            "El local dispone de acometida de agua, saneamiento conectado a la red del "
            "edificio y suministro eléctrico en baja tensión desde la centralización de "
            "contadores."]),
        ("3. Descripción del proyecto", [
            "Se proyectan las instalaciones de fontanería, agua caliente sanitaria, "
            "saneamiento, electricidad, iluminación, climatización, ventilación y "
            "protección contra incendios necesarias para la actividad.",
            "La distribución interior se resuelve con tabiquería seca y falso techo "
            "registrable en gabinetes, lo que facilita el paso y el mantenimiento de las "
            "instalaciones.",
            "Las instalaciones se diseñan para permitir el funcionamiento independiente de "
            "cada gabinete y su ampliación futura sin afectar al resto del local."]),
    ]),
    ("MEMORIA CONSTRUCTIVA", 22, [
        ("4. Sistema de instalaciones", [
            "La red de agua fría y caliente se ejecuta con tubería multicapa colgada del "
            "forjado y derivaciones empotradas a cada aparato, con llaves de corte por "
            "local húmedo.",
            "La producción de agua caliente sanitaria se resuelve con un termo eléctrico "
            "situado en el cuarto técnico, con recirculación hasta los gabinetes.",
            "El saneamiento discurre enterrado bajo la solera existente hasta la arqueta "
            "general del edificio, con pendiente mínima del dos por ciento.",
            "La climatización se resuelve con un equipo de bomba de calor de conductos y "
            "control por zonas, y la ventilación con un recuperador de calor de flujo "
            "cruzado."]),
        ("5. Electricidad e iluminación", [
            "La instalación eléctrica parte del cuadro general situado junto a la "
            "recepción, con circuitos independientes para alumbrado, tomas de uso "
            "general, gabinetes, climatización y esterilización.",
            "Todos los conductores son de cobre libres de halógenos, bajo tubo corrugado "
            "en tabiques y bandeja en falso techo.",
            "La iluminación general se realiza con luminarias LED de temperatura de color "
            "neutra, con niveles adecuados a cada uso según la normativa de aplicación."]),
    ]),
    ("CUMPLIMIENTO DEL CÓDIGO TÉCNICO", 26, [
        ("6. Seguridad en caso de incendio", [
            "El local constituye un único sector de incendio de uso sanitario "
            "ambulatorio, con una ocupación calculada de veintiocho personas.",
            "Los recorridos de evacuación no superan los veinticinco metros hasta la "
            "salida a la vía pública y se señalizan con señales fotoluminiscentes.",
            "Se dispone de extintores portátiles de eficacia mínima 21A-113B cada quince "
            "metros de recorrido y junto al cuadro eléctrico."]),
        ("7. Salubridad", [
            "Se garantiza el caudal mínimo de ventilación en cada estancia mediante "
            "impulsión y extracción mecánica con recuperación de calor.",
            "Los aparatos sanitarios disponen de cierre hidráulico y la red de "
            "evacuación cuenta con ventilación primaria hasta la cubierta del edificio."]),
        ("8. Ahorro de energía", [
            "La potencia instalada en iluminación no supera los valores límite y se "
            "dispone de detectores de presencia en aseos y zonas de paso.",
            "El rendimiento del equipo de climatización y la recuperación de calor "
            "permiten cumplir las exigencias de eficiencia energética."]),
    ]),
    ("ANEJO 1. CÁLCULO DE FONTANERÍA", 22, [
        ("1.1 Caudales instantáneos", [
            "Se consideran los caudales instantáneos mínimos de cada aparato y un "
            "coeficiente de simultaneidad según el número de aparatos servidos por cada "
            "tramo.",
            "La presión disponible en la acometida es suficiente para garantizar la "
            "presión mínima en el punto de consumo más desfavorable sin grupo de presión."]),
        ("1.2 Dimensionado de la red", [
            "Los diámetros se fijan para que la velocidad del agua se mantenga entre 0,5 "
            "y 2 metros por segundo en todos los tramos.",
            "Las pérdidas de carga se calculan por tramos, sumando las singulares como un "
            "porcentaje de las lineales."]),
    ]),
    ("ANEJO 2. CÁLCULO DE BAJA TENSIÓN", 28, [
        ("2.1 Previsión de cargas", [
            "La potencia prevista resulta de la suma de las cargas de alumbrado, fuerza, "
            "climatización y equipos de los gabinetes, afectada por su simultaneidad.",
            "Se ha previsto una reserva de potencia para la incorporación futura de un "
            "equipo de radiología."]),
        ("2.2 Secciones y protecciones", [
            "Las secciones de los conductores se calculan por intensidad admisible y por "
            "caída de tensión, que no supera el tres por ciento en alumbrado ni el cinco "
            "por ciento en fuerza.",
            "Cada circuito dispone de su protección magnetotérmica y diferencial de alta "
            "sensibilidad."]),
    ]),
    ("ANEJO 3. CÁLCULO DE CLIMATIZACIÓN", 24, [
        ("3.1 Cargas térmicas", [
            "Las cargas de refrigeración y calefacción se calculan para las condiciones "
            "exteriores de proyecto de la localidad y las interiores de confort.",
            "Se consideran las cargas por ocupación, iluminación, equipos, transmisión y "
            "ventilación de cada zona."]),
        ("3.2 Red de conductos", [
            "Los conductos se dimensionan por el método de pérdida de carga constante, "
            "con velocidades que no producen ruido molesto en los gabinetes."]),
    ]),
    ("ANEJO 4. GESTIÓN DE RESIDUOS", 14, [
        ("4.1 Estimación de residuos", [
            "Se estiman los residuos de construcción y demolición por tipos según la "
            "lista europea de residuos, con su peso y volumen aproximados.",
            "Los residuos se separarán en obra en las fracciones que exige la normativa y "
            "se entregarán a gestor autorizado."]),
    ]),
    ("ESTUDIO BÁSICO DE SEGURIDAD Y SALUD", 30, [
        ("1. Objeto", [
            "Este estudio establece las previsiones respecto a la prevención de riesgos "
            "de accidentes y enfermedades profesionales durante la ejecución de la obra.",
            "Servirá de base para que el contratista elabore el plan de seguridad y salud "
            "en el trabajo."]),
        ("2. Riesgos y medidas preventivas", [
            "En los trabajos en altura sobre andamios de borriquetas o plataformas se "
            "dispondrán barandillas y se usarán los equipos de protección individual.",
            "Las rozas y cortes se realizarán con herramientas con aspiración de polvo y "
            "con protección ocular y auditiva.",
            "La instalación eléctrica provisional de obra contará con protección "
            "diferencial y toma de tierra."]),
    ]),
    ("PLIEGO DE CONDICIONES", 49, [
        ("Artículo 1. Condiciones generales", [
            "Las obras se ejecutarán de acuerdo con el proyecto, las órdenes de la "
            "dirección facultativa y la normativa vigente.",
            "El contratista dispondrá de los medios humanos y materiales necesarios para "
            "cumplir el plazo de ejecución."]),
        ("Artículo 2. Materiales", [
            "Todos los materiales tendrán el marcado obligatorio y se acompañarán de su "
            "documentación técnica, que se entregará a la dirección facultativa antes de "
            "su colocación.",
            "La dirección facultativa podrá rechazar los materiales que no cumplan las "
            "condiciones de este pliego."]),
        ("Artículo 3. Pruebas de las instalaciones", [
            "La red de agua se someterá a una prueba de presión hidráulica antes de cerrar "
            "los tabiques y los falsos techos.",
            "La instalación eléctrica se verificará antes de su puesta en servicio, con "
            "medida del aislamiento y de la resistencia de tierra.",
            "Los equipos de climatización se pondrán en marcha y se equilibrarán los "
            "caudales de cada rejilla."]),
        ("Artículo 4. Medición y abono", [
            "Las unidades de obra se medirán según los criterios de las mediciones del "
            "proyecto y se abonarán a los precios del presupuesto.",
            "No se abonarán las unidades no ejecutadas ni las ejecutadas sin la "
            "aprobación de la dirección facultativa."]),
    ]),
]  # fmt: skip
INDICE = [
    "DOCUMENTO 1. MEMORIA",
    "    Memoria descriptiva",
    "    Memoria constructiva",
    "    Cumplimiento del Código Técnico",
    "    Anejos de cálculo",
    "    Gestión de residuos",
    "DOCUMENTO 2. ESTUDIO BÁSICO DE SEGURIDAD Y SALUD",
    "DOCUMENTO 3. PLIEGO DE CONDICIONES",
    "DOCUMENTO 4. MEDICIONES Y PRESUPUESTO",
    "    Mediciones",
    "    Cuadro de precios nº 1",
    "    Presupuesto",
    "    Resumen de presupuesto",
]
