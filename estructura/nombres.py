"""Partir un nombre completo en nombre, primer apellido y segundo apellido (sin Django).

Se usa al pasar las personas que tenían un solo campo de nombre: los dos últimos bloques son
los apellidos y lo de delante, el nombre; las partículas («de», «del», «la», «y»…) van con el
bloque que las sigue. Lo que no está claro (una o dos palabras, más de tres bloques) se marca
para revisar."""

PARTICULAS = {"de", "del", "la", "las", "los", "y", "i", "da", "das", "do", "dos", "van", "von",
              "san", "santa"}  # fmt: skip


def _bloques(texto: str) -> list[str]:
    bloques, pendientes = [], []
    for palabra in texto.split():
        pendientes.append(palabra)
        if palabra.lower() not in PARTICULAS:
            bloques.append(" ".join(pendientes))
            pendientes = []
    if pendientes:
        if bloques:
            bloques[-1] += " " + " ".join(pendientes)
        else:
            bloques.append(" ".join(pendientes))
    return bloques


def partir_nombre(texto: str) -> tuple[str, str, str, bool]:
    """(nombre, primer apellido, segundo apellido, dudoso)."""
    bloques = _bloques((texto or "").strip())
    if not bloques:
        return "", "", "", True
    if len(bloques) == 1:
        return bloques[0], "", "", True
    if len(bloques) == 2:
        return bloques[0], bloques[1], "", True
    nombre = " ".join(bloques[:-2])
    return nombre, bloques[-2], bloques[-1], len(bloques) > 3


def nombre_completo(nombre: str, primer_apellido: str, segundo_apellido: str) -> str:
    return " ".join(p for p in (nombre, primer_apellido, segundo_apellido) if p)
