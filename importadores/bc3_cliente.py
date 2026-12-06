"""El BC3 del cliente pasado a la misma lectura que el PDF y el Excel (`pdf_cliente.Lectura`),
para revisarlo e importarlo igual. Sin Django.

- Capítulos y subcapítulos (el código sin las `#`) y partidas en el orden del árbol, cada
  elemento con su `nivel` (el BC3 conoce el árbol: no se deduce del código).
- Partida: código, unidad, resumen, texto largo (~T), precio del proyectista (el del ~C) y
  medición: la de la partida en su capítulo (el rendimiento del ~D). Si el ~D no la trae, el
  total del ~M. Si el ~M dice otra cosa, aviso y manda la de la partida.
- Las líneas del ~M van como líneas de medición. Los subtotales, como líneas «Subtotal» con su
  parcial (`subtotal`: no se suman otra vez); las fórmulas, como comentario sin calcular.
- Los descompuestos no van al presupuesto (`descompuestos` cuenta cuántos trae, para ofrecer
  guardarlos como banco externo).
- El importe de cada capítulo (su precio en el ~C) sirve para el cuadre por capítulos.

Un BC3 sin ninguna partida con medición es un banco de precios: `NoEsPresupuesto`.
"""

from __future__ import annotations

from decimal import Decimal

from importadores import bc3 as b
from importadores.pdf_cliente import MEDICION, Elemento, Lectura, es

MAX_AVISOS = 20  # avisos del lector que se enseñan; del resto, solo cuántos son
MAX_NOMBRADOS = 10  # conceptos sin usar que se nombran
TIPOS_INFORMACION_BANCO = ("1", "4")  # base de datos y su actualización


class Bc3Ilegible(ValueError):
    """El fichero no se puede leer como BC3."""


class NoEsPresupuesto(ValueError):
    """El BC3 no tiene partidas con medición: es un banco de precios."""


def _d(valor) -> str:
    return "" if valor is None else format(valor, "f")


def es_bc3(inicio: bytes) -> bool:
    """¿Empieza como un BC3 (un registro «~V», «~K» o «~C»…, con o sin BOM y espacios)?"""
    texto = inicio.removeprefix(b"\xef\xbb\xbf").lstrip()
    return len(texto) > 2 and texto[:1] == b"~" and texto[1:2].isalpha() and texto[2:3] == b"|"


def _codigo(concepto) -> str:
    return concepto.codigo.rstrip("#")


def _detalle(medicion: b.Medicion | None) -> list[dict]:
    """Las líneas del ~M como líneas de medición: {comentario, uds, largo, ancho, alto,
    parcial} (y `subtotal`)."""
    if medicion is None:
        return []
    salida, desde_subtotal, acumulado = [], Decimal(0), Decimal(0)
    for ln in medicion.lineas:
        if ln.tipo in (b.SUBTOTAL_PARCIAL, b.SUBTOTAL_ACUMULADO):
            valor = desde_subtotal if ln.tipo == b.SUBTOTAL_PARCIAL else acumulado
            comentario = f"Subtotal: {ln.comentario}" if ln.comentario else "Subtotal"
            salida.append({"comentario": comentario[:255], "parcial": _d(valor),
                           "subtotal": True})  # fmt: skip
            desde_subtotal = Decimal(0)
            continue
        if ln.tipo == b.EXPRESION:
            salida.append({"comentario": f"Fórmula: {ln.comentario}"[:255]})
            continue
        parcial = ln.parcial
        if parcial is not None:
            desde_subtotal += parcial
            acumulado += parcial
        salida.append({
            "comentario": ln.comentario[:255], "uds": _d(ln.unidades), "largo": _d(ln.longitud),
            "ancho": _d(ln.latitud), "alto": _d(ln.altura), "parcial": _d(parcial),
        })  # fmt: skip
    return salida


def _medicion(nodo: b.Nodo) -> tuple[Decimal | None, list[str]]:
    """La medición de la partida y sus avisos."""
    avisos = []
    del_d = None if nodo.sin_rendimiento else nodo.factor * nodo.rendimiento
    del_m = nodo.medicion.total if nodo.medicion else None
    if del_d is None:
        return del_m, avisos
    if del_m is not None and del_m != del_d:
        avisos.append(f"Su medición (~M) dice {es(del_m, MEDICION)}: se importa la de la "
                      f"partida en su capítulo ({es(del_d, MEDICION)}).")  # fmt: skip
    return del_d, avisos


def _avisos_del_lector(resultado: b.ResultadoBC3) -> list[str]:
    """Errores y avisos del lector, sin los de la medición que no cuadra con sus líneas (la
    revisión ya lo dice en la fila) ni los de registros que no se usan (~L, ~G…). Los
    conceptos que no cuelgan del árbol se dicen con sus códigos."""
    textos = [f"BC3, {i}" for i in resultado.incidencias
              if not i.mensaje.startswith(("La medición de ", "Registros ~"))
              and not i.mensaje.endswith("del árbol de la raíz.")]  # fmt: skip
    sueltos = _sin_usar(resultado)
    if sueltos:
        nombres = ", ".join(sueltos[:MAX_NOMBRADOS])
        nombres += "…" if len(sueltos) > MAX_NOMBRADOS else ""
        if len(sueltos) == 1:
            texto = (f"El BC3 trae 1 concepto que no se usa en el presupuesto ({nombres}); no se "
                     "importa.")  # fmt: skip
        else:
            texto = (f"El BC3 trae {len(sueltos)} conceptos que no se usan en el presupuesto "
                     f"({nombres}); no se importan.")  # fmt: skip
        textos.insert(0, texto)
    if len(textos) > MAX_AVISOS:
        resto = len(textos) - MAX_AVISOS
        textos = [*textos[:MAX_AVISOS], f"Y {resto} aviso{'s' if resto > 1 else ''} más del BC3."]
    return textos


def _sin_usar(resultado: b.ResultadoBC3) -> list[str]:
    """Códigos de los conceptos que no cuelgan del árbol de la raíz (ni como capítulo, partida
    o descompuesto), en el orden del fichero."""
    if resultado.raiz is None:
        return []
    en_arbol = {resultado.raiz.codigo}
    for nodo in resultado.capitulos + resultado.partidas + resultado.lineas_descompuestas:
        en_arbol.add(nodo.codigo)
    return [c for c in resultado.conceptos if c not in en_arbol]


def leer(datos: bytes) -> tuple[Lectura, int]:
    """La lectura del BC3 y cuántos descompuestos distintos trae."""
    resultado = b.leer_bc3(datos)
    if not resultado.conceptos:
        motivo = "; ".join(i.mensaje for i in resultado.errores[:3])
        raise Bc3Ilegible("No se puede leer el BC3" + (f": {motivo}" if motivo else "."))
    con_medicion = [n for n in resultado.partidas
                    if n.medicion is not None or n.factor * n.rendimiento != 1]  # fmt: skip
    if not con_medicion and (resultado.tipo_informacion in TIPOS_INFORMACION_BANCO
                             or not resultado.mediciones):  # fmt: skip
        raise NoEsPresupuesto("Este BC3 es un banco de precios (sus partidas no tienen "
                              "medición): impórtalo en Banco de precios.")  # fmt: skip

    lectura = Lectura(con_mediciones=True, origen_totales="bc3")

    def recorrer(nodos, nivel):
        for nodo in nodos:
            c = nodo.concepto
            if nodo.clase == "capitulo":
                lectura.elementos.append(Elemento(tipo="capitulo", codigo=_codigo(c),
                                                  resumen=c.resumen, nivel=nivel))  # fmt: skip
                if c.precio is not None and _codigo(c):
                    lectura.totales_capitulo[_codigo(c)] = _d(c.precio)
                recorrer(nodo.hijos, nivel + 1)
            elif nodo.clase == "partida":
                medicion, avisos = _medicion(nodo)
                lectura.elementos.append(Elemento(
                    tipo="partida", codigo=c.codigo, unidad=c.unidad, resumen=c.resumen,
                    texto=c.texto if c.texto != c.resumen else "", medicion=_d(medicion),
                    precio=_d(c.precio), detalle=_detalle(nodo.medicion), avisos_lectura=avisos,
                    nivel=nivel,
                ))  # fmt: skip

    if resultado.raiz is not None:
        recorrer(resultado.raiz.hijos, 1)
    else:
        recorrer([n for n in resultado.capitulos if n.nivel == 1], 1)
    if not any(e.tipo == "partida" for e in lectura.elementos):
        raise NoEsPresupuesto("El BC3 no tiene partidas colgadas de sus capítulos.")
    lectura.con_precios = any(e.precio for e in lectura.elementos if e.tipo == "partida")
    if resultado.raiz and resultado.raiz.concepto.precio is not None:
        lectura.total_resumen = _d(resultado.raiz.concepto.precio)
    lectura.avisos = _avisos_del_lector(resultado)
    return lectura, len(resultado.descompuestos)
