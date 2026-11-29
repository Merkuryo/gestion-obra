"""Traducciones al español de lo que llega en inglés en las exportaciones de agendas de
contactos (Google, Outlook, Apple y otras): las cabeceras de las columnas y las etiquetas de
los teléfonos. Es el único sitio de estas tablas; para ampliarlas, se añade aquí (en
minúsculas y sin tildes, como las deja `contactos_csv.normalizar`). Sin Django.

En pantalla, la cabecera traducida lleva el original entre paréntesis como referencia:
«Nombre (First Name)».
"""

import re
import unicodedata

# Cabeceras enteras
CABECERAS = {
    # Nombre
    "name": "Nombre completo",
    "full name": "Nombre completo",
    "display name": "Nombre completo",
    "first name": "Nombre",
    "given name": "Nombre",
    "middle name": "Segundo nombre",
    "additional name": "Segundo nombre",
    "last name": "Apellidos",
    "family name": "Apellidos",
    "surname": "Apellidos",
    "phonetic first name": "Nombre (pronunciación)",
    "phonetic middle name": "Segundo nombre (pronunciación)",
    "phonetic last name": "Apellidos (pronunciación)",
    "yomi name": "Nombre (pronunciación)",
    "given name yomi": "Nombre (pronunciación)",
    "additional name yomi": "Segundo nombre (pronunciación)",
    "family name yomi": "Apellidos (pronunciación)",
    "given yomi": "Nombre (pronunciación)",
    "surname yomi": "Apellidos (pronunciación)",
    "name prefix": "Tratamiento",
    "title": "Tratamiento",  # en Outlook, «Sr.», «Dra.»…
    "name suffix": "Sufijo",
    "suffix": "Sufijo",
    "nickname": "Apodo",
    "short name": "Nombre corto",
    "maiden name": "Apellido de soltera",
    "initials": "Iniciales",
    "file as": "Archivar como",
    # Empresa y cargo
    "organization name": "Empresa",
    "organisation name": "Empresa",
    "organization": "Empresa",
    "company": "Empresa",
    "company yomi": "Empresa (pronunciación)",
    "organization title": "Cargo",
    "organisation title": "Cargo",
    "job title": "Cargo",
    "organization department": "Departamento",
    "department": "Departamento",
    "office location": "Oficina",
    "manager's name": "Responsable",
    "assistant's name": "Asistente",
    "assistant's phone": "Teléfono del asistente",
    "profession": "Profesión",
    # Correo y web
    "e-mail address": "Correo",
    "e-mail 2 address": "Correo 2",
    "e-mail 3 address": "Correo 3",
    "e-mail display name": "Nombre del correo",
    "e-mail 2 display name": "Nombre del correo 2",
    "e-mail 3 display name": "Nombre del correo 3",
    "e-mail type": "Tipo de correo",
    "email": "Correo",
    "web page": "Web",
    "personal web page": "Web personal",
    "business web page": "Web del trabajo",
    # Teléfonos
    "phone": "Teléfono",
    "mobile phone": "Móvil",
    "mobile": "Móvil",
    "home phone": "Teléfono de casa",
    "home phone 2": "Teléfono de casa 2",
    "business phone": "Teléfono del trabajo",
    "business phone 2": "Teléfono del trabajo 2",
    "work phone": "Teléfono del trabajo",
    "other phone": "Otro teléfono",
    "primary phone": "Teléfono principal",
    "company main phone": "Teléfono principal de la empresa",
    "car phone": "Teléfono del coche",
    "callback": "Devolver la llamada",
    "radio phone": "Radioteléfono",
    "pager": "Buscapersonas",
    "business fax": "Fax del trabajo",
    "home fax": "Fax de casa",
    "other fax": "Otro fax",
    "telex": "Télex",
    "tty/tdd phone": "Teléfono de texto",
    "isdn": "RDSI",
    "imaddress": "Mensajería",
    # Direcciones (Outlook)
    "business street": "Calle (trabajo)",
    "business street 2": "Calle 2 (trabajo)",
    "business street 3": "Calle 3 (trabajo)",
    "business city": "Población (trabajo)",
    "business state": "Provincia (trabajo)",
    "business postal code": "Código postal (trabajo)",
    "business country/region": "País (trabajo)",
    "business address po box": "Apartado de correos (trabajo)",
    "home street": "Calle (casa)",
    "home street 2": "Calle 2 (casa)",
    "home street 3": "Calle 3 (casa)",
    "home city": "Población (casa)",
    "home state": "Provincia (casa)",
    "home postal code": "Código postal (casa)",
    "home country/region": "País (casa)",
    "home address po box": "Apartado de correos (casa)",
    "other street": "Calle (otra)",
    "other street 2": "Calle 2 (otra)",
    "other street 3": "Calle 3 (otra)",
    "other city": "Población (otra)",
    "other state": "Provincia (otra)",
    "other postal code": "Código postal (otra)",
    "other country/region": "País (otra)",
    "other address po box": "Apartado de correos (otra)",
    "address": "Dirección",
    "street": "Calle",
    "city": "Población",
    "state": "Provincia",
    "region": "Provincia",
    "zip": "Código postal",
    "postal code": "Código postal",
    "country": "País",
    # Otros
    "notes": "Notas",
    "note": "Notas",
    "birthday": "Cumpleaños",
    "anniversary": "Aniversario",
    "spouse": "Cónyuge",
    "children": "Hijos",
    "gender": "Sexo",
    "language": "Idioma",
    "hobby": "Aficiones",
    "location": "Ubicación",
    "schools": "Centros de estudios",
    "categories": "Categorías",
    "labels": "Etiquetas",
    "group membership": "Grupos",
    "photo": "Foto",
    "priority": "Prioridad",
    "sensitivity": "Confidencialidad",
    "private": "Privado",
    "account": "Cuenta",
    "billing information": "Facturación",
    "directory server": "Servidor de directorio",
    "mileage": "Kilometraje",
    "user 1": "Campo de usuario 1",
    "user 2": "Campo de usuario 2",
    "user 3": "Campo de usuario 3",
    "user 4": "Campo de usuario 4",
}

# Cabeceras numeradas: «Phone 1 - Value», «Address 2 - City»…
_NUMERADA = re.compile(r"^(.+?) (\d+) - (.+)$")
BASES = {
    "e-mail": "Correo",
    "email": "Correo",
    "phone": "Teléfono",
    "address": "Dirección",
    "website": "Web",
    "organization": "Empresa",
    "organisation": "Empresa",
    "relation": "Relación",
    "event": "Fecha",
    "custom field": "Campo personalizado",
    "im": "Mensajería",
    "external id": "Identificador externo",
    "calendar link": "Calendario",
    "jot": "Nota",
}
PARTES = {
    "value": "",
    "name": "",
    "label": "tipo",
    "type": "tipo",
    "formatted": "completa",
    "street": "calle",
    "city": "población",
    "po box": "apartado de correos",
    "region": "provincia",
    "postal code": "código postal",
    "country": "país",
    "extended address": "más datos",
    "title": "cargo",
    "department": "departamento",
    "location": "ubicación",
    "job description": "funciones",
    "symbol": "siglas",
    "yomi name": "pronunciación",
    "service": "servicio",
    "protocol": "protocolo",
}
# Para unir «Empresa 1» con su parte de forma natural: «Empresa 1: cargo» se dice «Cargo
# (empresa 1)»
_PARTES_PROPIAS = {("organization", "title"): "Cargo", ("organisation", "title"): "Cargo"}

# Etiquetas de los teléfonos («Phone 1 - Label»): móvil o teléfono fijo. Las que no están
# aquí son un teléfono fijo.
MOVIL, FIJO = "movil", "telefono"
ETIQUETAS_TELEFONO = {
    "mobile": MOVIL,
    "movil": MOVIL,
    "mobil": MOVIL,  # «mòbil»
    "cell": MOVIL,
    "cellular": MOVIL,
    "celular": MOVIL,
    "whatsapp": MOVIL,
    "iphone": MOVIL,
    "work mobile": MOVIL,
    "home mobile": MOVIL,
    "work": FIJO,
    "trabajo": FIJO,
    "feina": FIJO,
    "home": FIJO,
    "casa": FIJO,
    "particular": FIJO,
    "main": FIJO,
    "principal": FIJO,
    "other": FIJO,
    "otro": FIJO,
    "altre": FIJO,
}


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(texto.casefold().split())


def traducir_cabecera(cabecera: str) -> str:
    """La cabecera en español, o "" si no se conoce."""
    clave = _normalizar(cabecera)
    if clave in CABECERAS:
        return CABECERAS[clave]
    numerada = _NUMERADA.match(clave)
    if numerada:
        base, numero, parte = numerada.groups()
        if (base, parte) in _PARTES_PROPIAS:
            return f"{_PARTES_PROPIAS[base, parte]} {numero}"
        if base in BASES and parte in PARTES:
            texto = f"{BASES[base]} {numero}"
            return f"{texto}: {PARTES[parte]}" if PARTES[parte] else texto
    return ""


def etiqueta_cabecera(cabecera: str) -> str:
    """Cómo se enseña una cabecera: traducida con el original entre paréntesis («Nombre
    (First Name)») o tal cual si no se conoce o ya está en español."""
    traducida = traducir_cabecera(cabecera)
    if not traducida or _normalizar(traducida) == _normalizar(cabecera):
        return cabecera
    return f"{traducida} ({cabecera})"


def tipo_de_telefono(etiqueta: str) -> str:
    """MOVIL o FIJO según la etiqueta del teléfono («* Mobile», «Trabajo», «WhatsApp»…);
    "" si no hay etiqueta."""
    clave = _normalizar(etiqueta).lstrip("* ").strip()
    if not clave:
        return ""
    if clave in ETIQUETAS_TELEFONO:
        return ETIQUETAS_TELEFONO[clave]
    if any(p in clave.split() for p in ("mobile", "movil", "mobil", "cell", "whatsapp")):
        return MOVIL
    return FIJO
