"""Palabras que nunca son una empresa al importar contactos: nombres de pila y apellidos
frecuentes en castellano y catalán, y palabras de cargo u oficio (estas van al cargo del
contacto). Más las palabras genéricas de nombres de empresa.

Es el único sitio de estas listas: para ampliarlas, se añaden aquí (en minúsculas y sin
tildes; los nombres compuestos van palabra a palabra: «miguel», «angel»). Sin Django.
"""

NOMBRES = frozenset(
    """
adrian agustin aitor albert alberto alejandro aleix alfonso alfredo alvaro andres angel antoni
antonio armando arnau arturo asier benito bernardo borja carles carlos cesar cristian cristobal
daniel david diego domingo eduardo emilio enric enrique eric ernesto esteban eugenio federico
felipe felix fernando ferran francesc francisco gabriel gerard gonzalo gregorio guillem guillermo
hector hugo ignacio iker isaac ismael ivan jaime jaume javier jesus joan joaquim joaquin jon jordi
jorge jose josep juan julian julio lluis lorenzo lucas luis manel manuel marc marcos mariano mario
marti martin mateo miguel mikel nicolas oriol oscar pablo pau pedro pere pol rafael ramon raul
ricardo roberto rodrigo ruben salvador samuel santiago sebastian sergi sergio tomas toni unai
vicente victor xavier xabier
alba alicia amparo ana angela angeles anna antonia ainhoa beatriz carla carmen carolina celia
clara concepcion consuelo cristina dolores elena elisa encarnacion esther ester eva francisca
gemma gloria ines inmaculada irene isabel jessica josefa julia laia laura lidia lorena lourdes
lucia luisa manuela margarita maria marina marta mercedes merce meritxell miriam monica montse
montserrat natalia nerea neus noelia nuria olga paloma patricia paula pilar raquel rebeca rocio
rosa rosario sara silvia sofia sonia susana teresa veronica victoria virginia yolanda
""".split()
)

APELLIDOS = frozenset(
    """
aguilar alonso alvarez arias badia batlle benitez blanco bonet bosch bravo caballero cabrera
calvo camps campos canals cano carmona carrasco casals casas castillo castro clos coll comas
cortes costa crespo cruz delgado diaz diez dominguez duran escriba esteban esteve farre ferrer
fernandez flores font fuentes gallardo gallego garcia garrido gil gimenez gomez gonzalez guerrero
gutierrez hernandez herrera herrero hidalgo ibanez iglesias jimenez leon llobet lopez lorenzo
lozano marin marquez marti martin martinez mas medina mendez mir miro molina montero mora morales
moreno moya munoz navarro nieto nunez oliver ortega ortiz parra pascual pastor pena perez pla
planas pons prat prieto puig pujol ramirez ramos reyes ribas riera rodriguez roig rojas roman
romero roca rovira rubio ruiz sabater saez sala sanchez santana santos sanz serra serrano soler
sole soto suarez torres vargas vazquez vega velasco vicente vidal vila vives
""".split()
)

# Palabras de cargo u oficio: van al cargo del contacto y se quitan del nombre. Las de varias
# palabras, con sus palabras separadas por espacios.
CARGOS = frozenset("""
administracion administrador administradora albanil alicatador almacen aparejador arquitecto
calidad capataz carpintero cintero comercial compras conductor contable coordinador coordinadora
delineante director directora electricista encargado encargada escayolista ferrallista fontanero
gerente gruista ingeniero jefa jefe mantenimiento montador montadora oficial operaria operario
peon pintor pintora prl produccion recepcion responsable secretaria seguridad soldador tecnica
tecnico topografo yesero
""".split()) | {
    "jefe de obra", "jefa de obra", "jefe de produccion", "jefa de produccion", "jefe de grupo",
    "jefe de equipo", "tecnico de estudios", "tecnica de estudios", "tecnico de prl",
    "director de obra", "encargado de obra", "recursos humanos",
}  # fmt: skip

# Palabras genéricas de nombres de empresa: solas no bastan para unir variantes («Obras
# Levante» y «Obras Norte» no son la misma por compartir «Obras»).
GENERICAS = frozenset(
    """
construcciones construccion obras reformas instalaciones grupo hermanos servicios estructuras
montajes promociones inmobiliaria ingenieria proyectos suministros materiales pinturas
excavaciones transportes empresa empresas industrial industrias
""".split()
)

UNIONES = frozenset("de del la las los el y e i d l".split())
