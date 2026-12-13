"""Las provincias y su comunidad autónoma (para los festivos autonómicos de una obra)."""

PROVINCIAS = {
    # clave: (nombre, comunidad de empresa.models.COMUNIDADES)
    "alava": ("Álava", "pais_vasco"), "albacete": ("Albacete", "castilla_la_mancha"),
    "alicante": ("Alicante", "valenciana"), "almeria": ("Almería", "andalucia"),
    "asturias": ("Asturias", "asturias"), "avila": ("Ávila", "castilla_leon"),
    "badajoz": ("Badajoz", "extremadura"), "baleares": ("Illes Balears", "baleares"),
    "barcelona": ("Barcelona", "cataluna"), "burgos": ("Burgos", "castilla_leon"),
    "caceres": ("Cáceres", "extremadura"), "cadiz": ("Cádiz", "andalucia"),
    "cantabria": ("Cantabria", "cantabria"), "castellon": ("Castellón", "valenciana"),
    "ceuta": ("Ceuta", "ceuta"), "ciudad_real": ("Ciudad Real", "castilla_la_mancha"),
    "cordoba": ("Córdoba", "andalucia"), "coruna": ("A Coruña", "galicia"),
    "cuenca": ("Cuenca", "castilla_la_mancha"), "girona": ("Girona", "cataluna"),
    "granada": ("Granada", "andalucia"), "guadalajara": ("Guadalajara", "castilla_la_mancha"),
    "gipuzkoa": ("Gipuzkoa", "pais_vasco"), "huelva": ("Huelva", "andalucia"),
    "huesca": ("Huesca", "aragon"), "jaen": ("Jaén", "andalucia"),
    "leon": ("León", "castilla_leon"), "lleida": ("Lleida", "cataluna"),
    "lugo": ("Lugo", "galicia"), "madrid": ("Madrid", "madrid"),
    "malaga": ("Málaga", "andalucia"), "melilla": ("Melilla", "melilla"),
    "murcia": ("Murcia", "murcia"), "navarra": ("Navarra", "navarra"),
    "ourense": ("Ourense", "galicia"), "palencia": ("Palencia", "castilla_leon"),
    "las_palmas": ("Las Palmas", "canarias"), "pontevedra": ("Pontevedra", "galicia"),
    "rioja": ("La Rioja", "rioja"), "salamanca": ("Salamanca", "castilla_leon"),
    "tenerife": ("Santa Cruz de Tenerife", "canarias"), "segovia": ("Segovia", "castilla_leon"),
    "sevilla": ("Sevilla", "andalucia"), "soria": ("Soria", "castilla_leon"),
    "tarragona": ("Tarragona", "cataluna"), "teruel": ("Teruel", "aragon"),
    "toledo": ("Toledo", "castilla_la_mancha"), "valencia": ("Valencia", "valenciana"),
    "valladolid": ("Valladolid", "castilla_leon"), "bizkaia": ("Bizkaia", "pais_vasco"),
    "zamora": ("Zamora", "castilla_leon"), "zaragoza": ("Zaragoza", "aragon"),
}  # fmt: skip

OPCIONES = sorted(((clave, nombre) for clave, (nombre, _) in PROVINCIAS.items()),
                  key=lambda o: o[1].replace("Á", "A").replace("Ú", "U"))  # fmt: skip


def comunidad_de(provincia: str) -> str:
    """La comunidad autónoma de una provincia («» si no se sabe)."""
    return PROVINCIAS.get(provincia, ("", ""))[1]
