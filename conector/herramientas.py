"""Lo que hace cada herramienta del servidor MCP, sin MCP: funciones normales que reciben el
usuario del token y devuelven un diccionario. Usan los servicios y los permisos de la app
(core/permisos.py), así que por MCP se ve lo mismo que en pantalla: sin «ver» en una parte no se
lee nada de ella, y sin «ver importes» no salen precios ni importes.

Los errores para quien llama son `ErrorHerramienta` (sin permiso, no existe o datos que no
valen), con un mensaje que se le puede enseñar tal cual.
"""

from datetime import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.utils import timezone

from catalogos import busqueda, calculos
from catalogos.models import Banco, Partida, Recurso
from catalogos.servicios import coste_hora_actual
from core.permisos import presupuestos_visibles, puede, puede_ver
from presupuestos import servicios as presupuestos
from presupuestos.models import Capitulo, DocumentoCliente, Linea, Presupuesto, Version

from . import propuestas
from .models import Propuesta

POR_PAGINA_PARTIDAS = busqueda.POR_PAGINA
POR_PAGINA_RECURSOS = 25
POR_PAGINA_PRESUPUESTOS = 25
POR_PAGINA_LINEAS = 100
BANCOS = ("todos", "propio", "externos")


class ErrorHerramienta(Exception):
    """Algo que quien llama tiene que saber (el mensaje se le enseña tal cual)."""


class SinPermiso(ErrorHerramienta):
    pass


class NoExiste(ErrorHerramienta):
    pass


class DatosNoValidos(ErrorHerramienta):
    pass


# ── Ayudas ─────────────────────────────────────────────────────────────────────

NOMBRES_PARTE = {"banco": "el banco de precios", "presupuestos": "los presupuestos"}


def exigir(usuario, parte: str, accion: str = "ver"):
    if not puede(usuario, parte, accion):
        que = {"ver": "ver", "editar": "editar", "ver_importes": "ver los importes de"}[accion]
        raise SinPermiso(f"Tu usuario no puede {que} {NOMBRES_PARTE.get(parte, parte)}.")


def cifra(valor) -> str | None:
    """Un Decimal como texto, sin ceros de más (12.5000 → «12.5»); None si no hay."""
    if valor is None:
        return None
    return format(Decimal(valor).normalize(), "f")


def fecha(valor) -> str | None:
    """La fecha (o la fecha y hora, en la hora de España) en ISO; None si no hay."""
    if isinstance(valor, datetime):
        valor = timezone.localtime(valor)
    return valor.isoformat() if valor else None


def _pagina(pagina) -> int:
    try:
        return max(1, int(pagina or 1))
    except (TypeError, ValueError) as error:
        raise DatosNoValidos("La página tiene que ser un número (1, 2, …).") from error


def _paginado(total, pagina, por_pagina) -> dict:
    return {"total": total, "pagina": pagina, "paginas": max(1, -(-total // por_pagina))}


def _objeto(consulta, pk, que):
    try:
        objeto = consulta.filter(pk=int(pk)).first()
    except (TypeError, ValueError):
        objeto = None
    if objeto is None:
        raise NoExiste(f"No existe {que} con id {pk}.")
    return objeto


# ── Conexión ───────────────────────────────────────────────────────────────────


def quien_soy(usuario, token) -> dict:
    """Con qué usuario actúa la conexión y qué puede hacer con ella."""
    return {
        "usuario": usuario.get_full_name() or usuario.get_username(),
        "token": {
            "nombre": token.nombre,
            "principio": token.prefijo,
            "caduca": fecha(token.caduca_en),
        },  # fmt: skip
        "permisos": {
            parte: {
                "ver": puede_ver(usuario, parte),
                "editar": puede(usuario, parte, "editar"),
                "ver_importes": puede(usuario, parte, "ver_importes"),
            }  # fmt: skip
            for parte in ("banco", "presupuestos")
        },
        "aviso": "Todo lo que escribas queda como propuesta: el usuario la acepta o la rechaza "
        "en la app.",
    }


# ── Banco de precios ───────────────────────────────────────────────────────────


def _banco(banco) -> dict:
    return {"id": banco.pk, "nombre": banco.nombre, "propio": banco.es_propio}


def _partida_corta(partida, ve_importes) -> dict:
    datos = {"id": partida.pk, "banco": partida.banco.nombre, "propio": partida.banco.es_propio,
             "codigo": partida.codigo, "unidad": partida.unidad, "resumen": partida.resumen,
             "capitulo": str(partida.capitulo) if partida.capitulo_id else None}  # fmt: skip
    if ve_importes:
        datos |= {"precio": cifra(partida.precio), "fecha_precio": fecha(partida.fecha_precio)}
    return datos


def buscar_partidas(usuario, *, texto="", bancos="todos", unidad="", pagina=1) -> dict:
    """El buscador del banco (catalogos/busqueda.py) en todas las secciones."""
    exigir(usuario, "banco")
    if bancos not in BANCOS:
        raise DatosNoValidos("«bancos» tiene que ser «todos», «propio» o «externos».")
    elegidos = []
    if bancos == "propio":
        elegidos = [busqueda.PROPIO]
    elif bancos == "externos":
        elegidos = [str(pk) for pk in Banco.objects.filter(tipo=Banco.EXTERNO)
                    .values_list("pk", flat=True)] or ["0"]  # fmt: skip
    filtros = busqueda.Filtros(q=(texto or "").strip()[:200], bancos=elegidos,
                               seccion=busqueda.TODAS, unidad=(unidad or "").strip(),
                               pagina=_pagina(pagina))  # fmt: skip
    resultado = busqueda.buscar(usuario, filtros)
    return {
        **_paginado(resultado.total, filtros.pagina, POR_PAGINA_PARTIDAS),
        "palabras_ignoradas": resultado.ignoradas,
        "partidas": [_partida_corta(p, resultado.ve_importes) for p in resultado.partidas],
    }


def _linea_descompuesto(linea, ve_importes) -> dict:
    elemento = linea.recurso or linea.auxiliar
    datos = {
        "tipo": "recurso" if linea.recurso_id else "partida auxiliar",
        "id": elemento.pk, "codigo": elemento.codigo, "unidad": elemento.unidad,
        "resumen": elemento.resumen, "factor": cifra(linea.factor),
        "rendimiento": cifra(linea.rendimiento), "merma_pct": cifra(linea.merma_pct),
        "cantidad_por_unidad": cifra(calculos.cantidad_por_unidad(
            linea.factor, linea.rendimiento, linea.merma_pct)),
    }  # fmt: skip
    if linea.recurso_id:
        datos["tipo_recurso"] = linea.recurso.get_tipo_display()
    if ve_importes:
        datos["precio"] = cifra(elemento.precio)
        datos["importe"] = cifra(
            calculos.importe_linea(
                linea.factor, linea.rendimiento, linea.merma_pct, elemento.precio
            )
        )
    return datos


def ver_partida(usuario, *, id) -> dict:
    """Una partida con su texto largo y su descompuesto."""
    exigir(usuario, "banco")
    partida = _objeto(Partida.objects.select_related("banco", "capitulo", "seccion"), id,
                      "ninguna partida")  # fmt: skip
    ve_importes = puede(usuario, "banco", "ver_importes")
    lineas = partida.lineas.select_related("recurso", "auxiliar").order_by("orden", "pk")
    return {
        **_partida_corta(partida, ve_importes), "texto": partida.texto,
        "auxiliar": partida.auxiliar,
        "seccion": str(partida.seccion) if partida.seccion_id else None,
        "origen": partida.origen,
        "descompuesto": [_linea_descompuesto(linea, ve_importes) for linea in lineas],
    }  # fmt: skip


def _recurso(recurso, ve_importes) -> dict:
    datos = {"id": recurso.pk, "banco": recurso.banco.nombre, "propio": recurso.banco.es_propio,
             "codigo": recurso.codigo, "tipo": recurso.get_tipo_display(),
             "unidad": recurso.unidad, "resumen": recurso.resumen}  # fmt: skip
    if ve_importes:
        datos |= {"precio": cifra(recurso.precio), "fecha_precio": fecha(recurso.fecha_precio)}
    return datos


def buscar_recursos(usuario, *, texto="", tipo="", bancos="todos", pagina=1) -> dict:
    """Recursos (mano de obra, maquinaria, material) por código o resumen."""
    exigir(usuario, "banco")
    if bancos not in BANCOS:
        raise DatosNoValidos("«bancos» tiene que ser «todos», «propio» o «externos».")
    tipos = {t for t, _ in Recurso.TIPOS}
    if tipo and tipo not in tipos:
        raise DatosNoValidos(f"«tipo» tiene que ser uno de: {', '.join(sorted(tipos))}.")
    recursos = Recurso.objects.select_related("banco")
    if bancos != "todos":
        recursos = recursos.filter(banco__tipo=Banco.PROPIO if bancos == "propio"
                                   else Banco.EXTERNO)  # fmt: skip
    if tipo:
        recursos = recursos.filter(tipo=tipo)
    for palabra in busqueda.palabras(texto or "")[:10]:
        recursos = recursos.filter(Q(codigo__unaccent__icontains=palabra)
                                   | Q(resumen__unaccent__icontains=palabra))  # fmt: skip
    pagina = _pagina(pagina)
    total = recursos.count()
    inicio = (pagina - 1) * POR_PAGINA_RECURSOS
    lista = recursos.order_by("banco__tipo", "codigo", "pk")[inicio : inicio + POR_PAGINA_RECURSOS]
    ve_importes = puede(usuario, "banco", "ver_importes")
    return {**_paginado(total, pagina, POR_PAGINA_RECURSOS),
            "recursos": [_recurso(r, ve_importes) for r in lista]}  # fmt: skip


def ver_recurso(usuario, *, id) -> dict:
    exigir(usuario, "banco")
    recurso = _objeto(Recurso.objects.select_related("banco"), id, "ningún recurso")
    ve_importes = puede(usuario, "banco", "ver_importes")
    datos = {**_recurso(recurso, ve_importes), "texto": recurso.texto, "origen": recurso.origen,
             "pendiente": recurso.get_pendiente_display() if recurso.pendiente else None,
             "usado_en_partidas": recurso.lineas.values("partida").distinct().count()}  # fmt: skip
    if ve_importes:
        datos["fuente_precio"] = recurso.fuente_precio
    return datos


# ── Presupuestos ───────────────────────────────────────────────────────────────


def _presupuesto_corto(p) -> dict:
    return {"id": p.pk, "numero": p.numero, "fecha": fecha(p.fecha), "cliente": str(p.cliente),
            "obra_prevista": p.obra_prevista_nombre, "tipo": p.get_tipo_display(),
            "estado": p.get_estado_display()}  # fmt: skip


def listar_presupuestos(usuario, *, texto="", estado="", pagina=1) -> dict:
    exigir(usuario, "presupuestos")
    estados = {e for e, _ in Presupuesto.ESTADOS}
    if estado and estado not in estados:
        raise DatosNoValidos(f"«estado» tiene que ser uno de: {', '.join(sorted(estados))}.")
    lista = presupuestos_visibles(usuario, Presupuesto.objects.select_related("cliente"))
    if estado:
        lista = lista.filter(estado=estado)
    for palabra in busqueda.palabras(texto or "")[:10]:
        lista = lista.filter(Q(numero__icontains=palabra)
                             | Q(cliente__razon_social__unaccent__icontains=palabra)
                             | Q(obra_prevista_nombre__unaccent__icontains=palabra))  # fmt: skip
    pagina = _pagina(pagina)
    total = lista.count()
    inicio = (pagina - 1) * POR_PAGINA_PRESUPUESTOS
    return {**_paginado(total, pagina, POR_PAGINA_PRESUPUESTOS),
            "presupuestos": [_presupuesto_corto(p) for p in
                             lista[inicio:inicio + POR_PAGINA_PRESUPUESTOS]]}  # fmt: skip


def _version(presupuesto, numero) -> Version:
    versiones = presupuesto.versiones.order_by("-numero")
    version = versiones.filter(numero=numero).first() if numero else versiones.first()
    if version is None:
        raise NoExiste(f"El presupuesto {presupuesto} no tiene la versión {numero}.")
    return version


def _documento(d) -> dict:
    return {"id": d.pk, "nombre": d.nombre, "formato": d.get_formato_display(),
            "estado": d.get_estado_display(), "fecha": fecha(timezone.localdate(d.creado_en)),
            "version": d.version.numero}  # fmt: skip


def ver_presupuesto(usuario, *, id, version=None) -> dict:
    """Cabecera, versiones (con el documento del cliente que originó cada una), documentos y
    capítulos de una versión (por defecto, la actual)."""
    exigir(usuario, "presupuestos")
    presupuesto = _objeto(presupuestos_visibles(usuario, Presupuesto.objects.select_related(
        "cliente", "contacto", "seccion")),
                          id, "ningún presupuesto")  # fmt: skip
    vista = _version(presupuesto, version)
    documentos = list(DocumentoCliente.objects.filter(version__presupuesto=presupuesto)
                      .exclude(estado=DocumentoCliente.CANCELADO).select_related("version")
                      .order_by("creado_en", "pk"))  # fmt: skip
    por_pk = {d.pk: d for d in documentos}
    versiones = []
    for v in presupuesto.versiones.order_by("numero"):
        origen = por_pk.get(v.documento_origen_id)
        versiones.append({"numero": v.numero, "nombre": str(v), "estado": v.get_estado_display(),
                          "fecha": fecha(timezone.localdate(v.creado_en)), "nota": v.nota,
                          "documento_origen": origen.nombre if origen else None})  # fmt: skip
    cuantas = dict(Linea.objects.filter(version=vista).values_list("capitulo")
                   .annotate(n=Count("pk")).values_list("capitulo", "n"))  # fmt: skip
    capitulos = []

    def recorrer(nodos):
        for nodo in nodos:
            if nodo.es_capitulo:
                c = nodo.objeto
                capitulos.append({"id": c.pk, "codigo": c.codigo, "titulo": c.titulo,
                                  "nivel": nodo.nivel, "lineas": cuantas.get(c.pk, 0)})  # fmt: skip
                recorrer(nodo.hijos)

    recorrer(presupuestos.arbol(vista))
    return {
        **_presupuesto_corto(presupuesto),
        "contacto": str(presupuesto.contacto) if presupuesto.contacto_id else None,
        "obra_direccion": presupuesto.obra_prevista_direccion,
        "obra_poblacion": presupuesto.obra_prevista_poblacion,
        "seccion": str(presupuesto.seccion) if presupuesto.seccion_id else None,
        "validez_dias": presupuesto.validez_dias, "notas": presupuesto.notas,
        "version": {"numero": vista.numero, "nombre": str(vista),
                    "estado": vista.get_estado_display(), "editable": vista.editable},
        "versiones": versiones,
        "documentos": [_documento(d) for d in documentos],
        "lineas": sum(cuantas.values()), "lineas_sin_capitulo": cuantas.get(None, 0),
        "capitulos": capitulos,
    }  # fmt: skip


def _linea(linea, ve_importes, capitulo=None) -> dict:
    datos = {
        "id": linea.pk, "codigo": linea.codigo, "unidad": linea.unidad, "resumen": linea.resumen,
        "medicion_cliente": cifra(linea.medicion_cliente),
        "medicion_revisada": cifra(linea.medicion_revisada),
        "clase": linea.get_clase_display(), "motivo": linea.motivo,
        "eliminada_por_el_cliente": linea.eliminada_cliente,
        "partida_banco": ({"id": linea.partida_banco_id, "codigo": linea.partida_banco.codigo}
                          if linea.partida_banco_id else None),
    }  # fmt: skip
    if capitulo is not None:
        datos["capitulo"] = capitulo
    if ve_importes:
        datos["precio_proyectista"] = cifra(linea.precio_referencia)
    return datos


def ver_lineas(usuario, *, presupuesto_id, version=None, capitulo_id=None, pagina=1) -> dict:
    """Las líneas en el orden del presupuesto, de 100 en 100; con `capitulo_id`, solo las de ese
    capítulo (y sus subcapítulos)."""
    exigir(usuario, "presupuestos")
    presupuesto = _objeto(
        presupuestos_visibles(usuario, Presupuesto.objects.all()),
        presupuesto_id,
        "ningún presupuesto",
    )
    vista = _version(presupuesto, version)
    if (
        capitulo_id is not None
        and not Capitulo.objects.filter(version=vista, pk=capitulo_id).exists()
    ):
        raise NoExiste(f"La versión {vista} no tiene el capítulo con id {capitulo_id}.")
    filas = []

    def recorrer(nodos, titulo, dentro):
        for nodo in nodos:
            if nodo.es_capitulo:
                c = nodo.objeto
                recorrer(nodo.hijos, f"{c.codigo} {c.titulo}".strip(),
                         dentro or capitulo_id is None or c.pk == int(capitulo_id))  # fmt: skip
            elif dentro:
                filas.append((nodo.objeto, titulo))

    recorrer(presupuestos.arbol(vista), None, capitulo_id is None)
    pagina = _pagina(pagina)
    inicio = (pagina - 1) * POR_PAGINA_LINEAS
    ve_importes = puede(usuario, "presupuestos", "ver_importes")
    return {"presupuesto": presupuesto.numero, "version": str(vista),
            **_paginado(len(filas), pagina, POR_PAGINA_LINEAS),
            "lineas": [_linea(linea, ve_importes, titulo)
                       for linea, titulo in filas[inicio:inicio + POR_PAGINA_LINEAS]]}  # fmt: skip


def linea_visible(usuario, id) -> Linea:
    exigir(usuario, "presupuestos")
    lineas = Linea.objects.select_related("version__presupuesto", "capitulo", "partida_banco")
    return _objeto(presupuestos_visibles(usuario, lineas, "version__presupuesto"), id,
                   "ninguna línea")  # fmt: skip


def ver_linea(usuario, *, id) -> dict:
    """Una línea con sus textos y las líneas de medición del cliente."""
    linea = linea_visible(usuario, id)
    ve_importes = puede(usuario, "presupuestos", "ver_importes")
    capitulo = f"{linea.capitulo.codigo} {linea.capitulo.titulo}".strip() if linea.capitulo_id \
        else None  # fmt: skip
    return {
        **_linea(linea, ve_importes, capitulo),
        "presupuesto": {"id": linea.version.presupuesto_id,
                        "numero": linea.version.presupuesto.numero},
        "version": {"numero": linea.version.numero, "nombre": str(linea.version),
                    "editable": linea.version.editable},
        "descripcion_original": linea.descripcion_original,
        "descripcion_trabajo": linea.descripcion_trabajo,
        "notas": [{"tipo": n.get_tipo_display(), "texto": n.texto}
                  for n in linea.notas.order_by("pk")],
        "propuestas_pendientes": [_propuesta(p, ve_importes)
                                  for p in linea.propuestas.filter(estado=Propuesta.PENDIENTE)],
        "lineas_de_medicion": [
            {"comentario": m.comentario, "uds": cifra(m.uds), "largo": cifra(m.largo),
             "ancho": cifra(m.ancho), "alto": cifra(m.alto), "parcial": cifra(m.parcial),
             "subtotal": m.subtotal} for m in linea.mediciones.order_by("orden", "pk")],
    }  # fmt: skip


# ── Parámetros de coste ────────────────────────────────────────────────────────


def ver_parametros_coste(usuario, *, presupuesto_id=None) -> dict:
    """El coste hora (si existe ya) y los parámetros que usa el presupuesto."""
    from condiciones.servicios import condiciones_efectivas
    from empresa.models import Empresa

    if not (puede_ver(usuario, "presupuestos") or puede_ver(usuario, "banco")):
        raise SinPermiso("Tu usuario no puede ver ni el banco de precios ni los presupuestos.")
    empresa = Empresa.actual()
    coste_hora = coste_hora_actual()
    ve_importes = puede(usuario, "banco", "ver_importes")
    datos = {
        "coste_hora": cifra(coste_hora) if ve_importes else None,
        "empresa": None if empresa is None else {
            "jornada_horas": cifra(empresa.jornada_horas),
            "recargo_festivos_pct": cifra(empresa.recargo_festivos),
            "pct_desvio_defecto": cifra(empresa.pct_desvio_defecto),
            "pct_desvio_maximo": cifra(empresa.pct_desvio_tope),
            "pct_financiero_defecto": cifra(empresa.pct_financiero_defecto),
        },
    }  # fmt: skip
    if coste_hora is None:
        datos["aviso_coste_hora"] = (
            "La app todavía no tiene coste hora: llega con la estructura "
            "de costes. La mano de obra copiada de bancos externos "
            "conserva su precio de origen, marcada para recalcular."
        )
    elif not ve_importes:
        datos["aviso_coste_hora"] = "Tu usuario no puede ver los importes del banco de precios."
    if presupuesto_id is not None:
        exigir(usuario, "presupuestos")
        visibles = presupuestos_visibles(usuario, Presupuesto.objects.select_related("cliente"))
        presupuesto = _objeto(visibles, presupuesto_id, "ningún presupuesto")
        datos["presupuesto"] = {
            "numero": presupuesto.numero, "validez_dias": presupuesto.validez_dias,
            "pct_financiero": cifra(presupuesto.pct_financiero),
            "condiciones": [{"condicion": c.etiqueta, "valor": c.texto,
                             "de_donde_viene": c.texto_origen, "aviso": c.aviso or None}
                            for c in condiciones_efectivas(presupuesto)],
        }  # fmt: skip
    return datos


# ── Propuestas ─────────────────────────────────────────────────────────────────


def _propuesta(p, ve_importes) -> dict:
    """Una propuesta para el asistente. Sin «ver importes» del banco, sin los precios."""
    datos = p.datos
    if p.tipo == Propuesta.DESCOMPUESTO and not ve_importes:
        datos = {**datos, "lineas": [{k: v for k, v in d.items() if k != "precio"}
                                     for d in datos.get("lineas", [])]}  # fmt: skip
    return {
        "id": p.pk, "tipo": p.get_tipo_display(), "estado": p.get_estado_display(),
        "presupuesto": p.presupuesto.numero if p.presupuesto_id else None,
        "linea_id": p.linea_id, "propuesto": datos, "explicacion": p.explicacion,
        "avisos": propuestas.avisos(p), "fecha": fecha(p.creado_en),
        "motivo": p.motivo or None,
    }  # fmt: skip


def _proponer(usuario, token, tipo, datos, *, linea_id=None, explicacion=""):
    linea = linea_visible(usuario, linea_id) if linea_id is not None else None
    try:
        p = propuestas.crear(usuario, tipo, datos, linea=linea, explicacion=explicacion,
                             token=token)  # fmt: skip
    except PermissionError as error:
        raise SinPermiso(str(error)) from None
    except ValidationError as error:
        raise DatosNoValidos(" ".join(error.messages)) from None
    donde = (
        f"en el presupuesto {p.presupuesto.numero}, «Propuestas del asistente»"
        if p.presupuesto_id
        else "en el banco de precios, «Propuestas del asistente»"
    )
    return {
        **_propuesta(p, puede(usuario, "banco", "ver_importes")),
        "donde_revisarla": f"El usuario la acepta, la edita o la rechaza {donde}.",
    }


def proponer_partida_para_linea(usuario, token, *, linea_id, partida_id, explicacion=""):
    """Propone enlazar una línea del presupuesto con una partida del banco."""
    return _proponer(usuario, token, Propuesta.PARTIDA, {"partida_id": partida_id},
                     linea_id=linea_id, explicacion=explicacion)  # fmt: skip


def proponer_descompuesto(usuario, token, *, codigo, unidad, resumen, lineas, texto="",
                          linea_id=None, explicacion=""):  # fmt: skip
    """Propone una partida nueva para el banco propio con su descompuesto (y, con `linea_id`,
    enlazarla a esa línea)."""
    datos = {"codigo": codigo, "unidad": unidad, "resumen": resumen, "texto": texto,
             "lineas": lineas}  # fmt: skip
    return _proponer(usuario, token, Propuesta.DESCOMPUESTO, datos, linea_id=linea_id,
                     explicacion=explicacion)  # fmt: skip


def proponer_nota(usuario, token, *, linea_id, texto, tipo="nota", explicacion=""):
    """Propone una nota o un aviso sobre una línea."""
    return _proponer(usuario, token, Propuesta.NOTA, {"tipo": tipo, "texto": texto},
                     linea_id=linea_id, explicacion=explicacion)  # fmt: skip


def ver_propuestas(usuario, *, presupuesto_id=None, estado="pendiente") -> dict:
    """Las propuestas de un presupuesto (o, sin él, las del banco), para no repetirlas."""
    estados = {e for e, _ in Propuesta.ESTADOS}
    if estado and estado not in estados:
        raise DatosNoValidos(f"«estado» tiene que ser uno de: {', '.join(sorted(estados))}.")
    lista = Propuesta.objects.select_related("presupuesto", "linea__version")
    if presupuesto_id is not None:
        exigir(usuario, "presupuestos")
        presupuesto = _objeto(presupuestos_visibles(usuario, Presupuesto.objects.all()),
                              presupuesto_id, "ningún presupuesto")  # fmt: skip
        lista = lista.filter(presupuesto=presupuesto)
    else:
        exigir(usuario, "banco")
        lista = lista.filter(presupuesto__isnull=True)
    if estado:
        lista = lista.filter(estado=estado)
    ve_importes = puede(usuario, "banco", "ver_importes")
    return {"propuestas": [_propuesta(p, ve_importes) for p in lista[:100]]}
