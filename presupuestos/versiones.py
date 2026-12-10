"""Actualizar las mediciones con un documento nuevo del cliente (el proyecto modificado) en una
versión nueva del presupuesto, y comparar versiones.

1. El documento (PDF, Excel o BC3) se lee y se revisa igual que al importarlo; con el modo
   «actualizar» (`DocumentoCliente.ACTUALIZAR`), en vez de importarlo se **compara** con la
   versión abierta (`preparar`): las partidas se casan por código y, las que no tienen, por el
   resumen normalizado (solo si es único en los dos lados). Cada partida queda como igual,
   medición cambiada, texto cambiado (también la unidad), nueva o eliminada por el cliente.
2. El usuario desmarca lo que no quiera y aplica (`aplicar`): se copia la versión entera
   (capítulos, líneas con todo lo propio y líneas de medición) como versión nueva, se aplican
   los cambios marcados y la versión anterior queda cerrada. Las mediciones cambiadas conservan
   lo propio de la línea (medición revisada, descripción de trabajo, clase, partida del banco…);
   las nuevas van al final de su capítulo (que se crea si no existe); las eliminadas no se
   borran: quedan marcadas, fuera del total, y se pueden recuperar. El precio del proyectista se
   actualiza siempre que cambie.
3. `deshacer` borra la versión nueva y reabre la anterior, durante los días de las importaciones
   y solo si nada de la versión nueva se ha tocado después.

`comparar_versiones` compara dos versiones cualesquiera por el enlace de cada línea con la
línea de la que se copió (`Linea.linea_anterior`), sin depender del código.
"""

import unicodedata
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone
from simple_history.utils import bulk_create_with_history

from core import importaciones, unidades
from core.textos import contar, enumerar
from importadores import pdf_cliente
from importadores.pdf_cliente import MEDICION, es

from . import servicios
from .models import (
    Capitulo,
    DocumentoCliente,
    Linea,
    LineaMedicion,
    NotaLinea,
    Presupuesto,
    RecursoLinea,
    Version,
)

IGUAL, MEDICION_CAMBIADA, TEXTO, NUEVA, ELIMINADA = (
    "igual", "medicion", "texto", "nueva", "eliminada")  # fmt: skip
TIPOS = [(MEDICION_CAMBIADA, "Medición cambiada"), (TEXTO, "Texto cambiado"), (NUEVA, "Nueva"),
         (ELIMINADA, "Eliminada por el cliente"), (IGUAL, "Igual")]  # fmt: skip
NOMBRES = dict(TIPOS)
CAMPOS_COPIA_FUERA = ("id", "creado_en", "modificado_en")


# ── Ayudas ─────────────────────────────────────────────────────────────────────


def normalizar(texto: str) -> str:
    """Para casar textos: sin tildes, en minúsculas, sin puntuación ni espacios de más."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    texto = "".join(c if c.isalnum() else " " for c in texto)
    return " ".join(texto.split())


def _dec(texto, decimales=MEDICION) -> Decimal | None:
    if texto in (None, ""):
        return None
    return Decimal(texto).quantize(Decimal(1).scaleb(-decimales), ROUND_HALF_UP)


def _txt(valor) -> str:
    return "" if valor is None else format(valor, "f")


def de_cliente(linea) -> bool:
    """¿La línea viene de un documento del cliente? (las añadidas a mano no se dan por
    eliminadas si el cliente no las trae)."""
    return (linea.orden_cliente is not None or linea.medicion_cliente is not None
            or linea.eliminada_cliente)  # fmt: skip


def hay_importadas(version) -> bool:
    """¿Tiene líneas del cliente? Entonces, al subir otro documento, se ofrece actualizar."""
    del_cliente = Q(orden_cliente__isnull=False) | Q(medicion_cliente__isnull=False)
    return Linea.objects.filter(del_cliente, version=version).exists()


def etiqueta_capitulo(capitulo) -> str:
    return f"{capitulo.codigo} {capitulo.titulo}".strip() if capitulo else "(sin capítulo)"


# ── 1. Comparar el documento con la versión ────────────────────────────────────


def _capitulos_del_documento(elementos):
    """{índice: (código, título, índice del padre)} de los capítulos incluidos."""
    suyos = pdf_cliente.padres(elementos)
    capitulos = {}
    for i, e in enumerate(elementos):
        if e["tipo"] == "capitulo" and e.get("incluir"):
            padre = suyos[i]
            while padre is not None and padre not in capitulos and padre < i:
                padre = suyos[padre]
            capitulos[i] = (e.get("codigo") or "", e.get("resumen") or "", padre)
    return capitulos, suyos


def _casar_capitulos(capitulos_doc, capitulos_version):
    """{índice del capítulo del documento: capítulo de la versión}, por código y, si no tiene,
    por título normalizado (único)."""
    por_codigo = {}
    por_titulo = {}
    for c in capitulos_version:
        if c.codigo:
            por_codigo.setdefault(c.codigo, []).append(c)
        por_titulo.setdefault(normalizar(c.titulo), []).append(c)
    casados, usados = {}, set()
    for i, (codigo, titulo, _) in capitulos_doc.items():
        if codigo:
            candidatos = por_codigo.get(codigo, [])
        else:
            candidatos = por_titulo.get(normalizar(titulo), [])
        candidatos = [c for c in candidatos if c.pk not in usados]
        if candidatos and (codigo or len(candidatos) == 1):
            casados[i] = candidatos[0]
            usados.add(candidatos[0].pk)
    return casados


def _casar_partidas(partidas_doc, lineas):
    """[(índice del elemento o None, línea o None)]: primero por código (en orden, si se
    repite), después por resumen normalizado entre lo que queda sin código, si es único en
    los dos lados."""
    por_codigo = {}
    for linea in lineas:
        if linea.codigo:
            por_codigo.setdefault(linea.codigo, []).append(linea)
    pares, sin_casar = [], []
    usadas = set()
    for i, e in partidas_doc:
        codigo = e.get("codigo") or ""
        candidatas = por_codigo.get(codigo) if codigo else None
        if candidatas:
            linea = candidatas.pop(0)
            usadas.add(linea.pk)
            pares.append((i, linea))
        else:
            sin_casar.append((i, e))
    libres = [ln for ln in lineas if ln.pk not in usadas and not ln.codigo]
    por_resumen = {}
    for linea in libres:
        por_resumen.setdefault(normalizar(linea.resumen), []).append(linea)
    del_doc = {}
    for i, e in sin_casar:
        if not e.get("codigo"):
            del_doc.setdefault(normalizar(e.get("resumen") or e.get("texto") or ""), []).append(i)
    for i, e in sin_casar:
        clave = normalizar(e.get("resumen") or e.get("texto") or "")
        if (not e.get("codigo") and clave and len(del_doc.get(clave, [])) == 1
                and len(por_resumen.get(clave, [])) == 1):  # fmt: skip
            linea = por_resumen[clave][0]
            usadas.add(linea.pk)
            pares.append((i, linea))
        else:
            pares.append((i, None))
    pares += [(None, ln) for ln in lineas if ln.pk not in usadas]
    return pares


def _fila(clave, tipos, *, linea=None, e=None, donde="", avisos=None):
    antes = ahora = None
    if linea is not None:
        antes = {"codigo": linea.codigo, "resumen": linea.resumen, "unidad": linea.unidad,
                 "medicion": _txt(linea.medicion_cliente),
                 "precio": _txt(linea.precio_referencia)}  # fmt: skip
    if e is not None:
        ahora = {"codigo": e.get("codigo") or "", "resumen": e.get("resumen") or "",
                 "unidad": unidades.unidad(e.get("unidad") or ""),
                 "medicion": _txt(_dec(e.get("medicion"))),
                 "precio": _txt(_dec(e.get("precio"), 4))}  # fmt: skip
    medicion_antes = _dec(antes["medicion"]) if antes else None
    medicion_ahora = _dec(ahora["medicion"]) if ahora else None
    diferencia = None
    if medicion_antes is not None or medicion_ahora is not None:
        diferencia = (medicion_ahora or 0) - (medicion_antes or 0)
    return {
        "clave": clave, "tipos": tipos, "linea": linea.pk if linea else None,
        "elemento": e.get("_indice") if e else None, "antes": antes, "ahora": ahora,
        "diferencia": _txt(diferencia), "donde": donde, "avisos": avisos or [], "aplicar": True,
    }  # fmt: skip


def comparar(documento) -> dict:
    """Las filas de la comparación del documento (ya revisado) con su versión."""
    version = documento.version
    elementos = [{**e, "_indice": i} for i, e in enumerate(documento.lectura["elementos"])]
    capitulos_doc, suyos = _capitulos_del_documento(elementos)
    capitulos_version = list(Capitulo.objects.filter(version=version))
    por_pk = {c.pk: c for c in capitulos_version}
    casados = _casar_capitulos(capitulos_doc, capitulos_version)
    lineas = [ln for ln in Linea.objects.filter(version=version).order_by("pk") if de_cliente(ln)]
    partidas_doc = [(i, e) for i, e in enumerate(elementos)
                    if e["tipo"] == "partida" and e.get("incluir")]  # fmt: skip

    def capitulo_doc(i):
        padre = suyos[i]
        while padre is not None and padre not in capitulos_doc:
            padre = suyos[padre]
        return padre

    def donde_doc(i):
        padre = capitulo_doc(i)
        if padre is None:
            return "(sin capítulo)"
        codigo, titulo, _ = capitulos_doc[padre]
        return f"{codigo} {titulo}".strip()

    filas = []
    n = 0
    for i, (codigo, titulo, _) in capitulos_doc.items():
        capitulo = casados.get(i)
        if capitulo is not None and titulo and normalizar(titulo) != normalizar(capitulo.titulo):
            filas.append({
                "clave": f"f{n}", "tipos": [TEXTO], "capitulo": capitulo.pk, "linea": None,
                "elemento": i, "antes": {"codigo": capitulo.codigo, "resumen": capitulo.titulo},
                "ahora": {"codigo": codigo, "resumen": titulo}, "diferencia": "",
                "donde": f"{codigo} {titulo}".strip(), "avisos": [], "aplicar": True,
                "es_capitulo": True,
            })  # fmt: skip
            n += 1
    for i, linea in _casar_partidas(partidas_doc, lineas):
        e = elementos[i] if i is not None else None
        avisos = []
        if linea is None:
            fila = _fila(f"f{n}", [NUEVA], e=e, donde=donde_doc(i))
            padre = capitulo_doc(i)
            if padre is not None and padre not in casados:
                fila["avisos"].append("Su capítulo no está en la versión: se crea.")
        elif e is None:
            if linea.eliminada_cliente:
                continue  # ya estaba eliminada
            fila = _fila(f"f{n}", [ELIMINADA], linea=linea,
                         donde=etiqueta_capitulo(por_pk.get(linea.capitulo_id)))  # fmt: skip
            fila["diferencia"] = _txt(-(linea.medicion_cliente or 0))
        else:
            tipos = []
            if linea.medicion_cliente != _dec(e.get("medicion")):
                tipos.append(MEDICION_CAMBIADA)
                if linea.medicion_revisada is not None:
                    avisos.append(f"El cliente cambió la medición: revisa tu medición revisada "
                                  f"({es(linea.medicion_revisada, MEDICION)}).")  # fmt: skip
            texto = e.get("texto") or e.get("resumen") or ""
            unidad = unidades.unidad(e.get("unidad") or "")
            if (normalizar(linea.resumen) != normalizar(e.get("resumen") or "")
                    or normalizar(linea.descripcion_original or linea.resumen)
                    != normalizar(texto)):  # fmt: skip
                tipos.append(TEXTO)
            if unidad != linea.unidad:
                if TEXTO not in tipos:
                    tipos.append(TEXTO)
                antes, ahora = linea.unidad or "(sin unidad)", unidad or "(sin unidad)"
                avisos.append(f"Cambia la unidad: de {antes} a {ahora}; el precio puede dejar "
                              "de valer.")  # fmt: skip
            if linea.eliminada_cliente:
                avisos.append("Estaba eliminada por el cliente: vuelve.")
                if not tipos:
                    tipos.append(NUEVA)
            padre = capitulo_doc(i)
            suyo = casados.get(padre) if padre is not None else None
            if padre is not None and (suyo is None or suyo.pk != linea.capitulo_id):
                avisos.append(f"El cliente la tiene en el capítulo {donde_doc(i)}: se queda en el "
                              "suyo.")  # fmt: skip
            fila = _fila(f"f{n}", tipos or [IGUAL], linea=linea, e=e, avisos=avisos,
                         donde=etiqueta_capitulo(por_pk.get(linea.capitulo_id)))  # fmt: skip
            fila["recupera"] = linea.eliminada_cliente
        filas.append(fila)
        n += 1
    return {"version": version.pk, "filas": filas,
            "capitulos": {str(i): c.pk for i, c in casados.items()}}  # fmt: skip


def preparar(documento, actor) -> DocumentoCliente:
    """De la revisión a la comparación (sin tocar el presupuesto)."""
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        if documento.estado != DocumentoCliente.REVISAR or not documento.actualiza:
            raise ValidationError("Este documento no está listo para comparar.")
        _comprobar_version(documento.version)
        documento.comparacion = comparar(documento)
        documento.estado = DocumentoCliente.COMPARAR
        documento.modificado_por, documento._change_reason = actor, "Comparado con la versión"
        documento.save()
    return documento


def volver_a_revisar(documento, actor):
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        if documento.estado != DocumentoCliente.COMPARAR:
            raise ValidationError("Este documento no se está comparando.")
        documento.estado, documento.comparacion = DocumentoCliente.REVISAR, {}
        documento.modificado_por = actor
        documento.save()


def marcar(documento, cambios: dict) -> dict:
    """Aplica lo marcado y desmarcado en la comparación: {clave: {"aplicar": "on" | ""}}."""
    comparacion = documento.comparacion
    for fila in comparacion.get("filas", []):
        if fila["clave"] in cambios and "aplicar" in cambios[fila["clave"]]:
            fila["aplicar"] = cambios[fila["clave"]]["aplicar"] == "on"
    DocumentoCliente.objects.filter(pk=documento.pk).update(comparacion=comparacion)
    return comparacion


@dataclass
class Recuento:
    por_tipo: dict = field(default_factory=dict)

    def texto(self) -> str:
        nombres = {
            MEDICION_CAMBIADA: ("medición cambiada", "mediciones cambiadas"),
            TEXTO: ("texto cambiado", "textos cambiados"),
            NUEVA: ("nueva", "nuevas"),
            ELIMINADA: ("eliminada por el cliente", "eliminadas por el cliente"),
        }
        partes = [contar(self.por_tipo[t], *nombres[t]) for t in nombres if self.por_tipo.get(t)]
        return enumerar(partes) if partes else "sin cambios"


def recuento(filas, *, solo_marcadas=False) -> Recuento:
    r = Recuento()
    for fila in filas:
        if solo_marcadas and not fila.get("aplicar"):
            continue
        for tipo in fila["tipos"]:
            r.por_tipo[tipo] = r.por_tipo.get(tipo, 0) + 1
    return r


# ── 2. Aplicar en una versión nueva ────────────────────────────────────────────


def _comprobar_version(version):
    if version.presupuesto.estado == Presupuesto.ACEPTADO:
        raise ValidationError("El presupuesto está aceptado: sus mediciones ya no se actualizan.")
    if not version.editable:
        raise ValidationError(f"La versión {version} está {version.get_estado_display().lower()}: "
                              "no se puede actualizar.")  # fmt: skip
    ultima = version.presupuesto.versiones.aggregate(m=Max("numero"))["m"]
    if version.numero != ultima:
        raise ValidationError(f"La versión {version} ya no es la última.")


def _copia(objeto, actor, **cambios):
    datos = {f.attname: getattr(objeto, f.attname) for f in type(objeto)._meta.concrete_fields
             if f.attname not in CAMPOS_COPIA_FUERA}  # fmt: skip
    datos.update(creado_por_id=actor.pk, modificado_por_id=actor.pk, **cambios)
    return type(objeto)(**datos)


def _importe_con_medicion_nueva(linea):
    """Medición nueva y precio conservado: el importe es el precio por la medición nueva."""
    from .valoracion import CLASES_CON_PRECIO, medicion

    if linea.precio_ud is not None and linea.clase in CLASES_CON_PRECIO:
        m = medicion(linea)
        linea.importe = (
            None if m is None else (linea.precio_ud * m).quantize(Decimal("0.01"), ROUND_HALF_UP)
        )


def _detalle(datos, linea, actor, orden):
    return LineaMedicion(
        linea=linea, orden=orden, comentario=(datos.get("comentario") or "")[:255],
        **{c: _dec(datos.get(c)) for c in ("uds", "largo", "ancho", "alto", "parcial")},
        subtotal=bool(datos.get("subtotal")), creado_por=actor, modificado_por=actor,
    )  # fmt: skip


def aplicar(documento, actor):
    """Crea la versión nueva con lo marcado en la comparación. Devuelve la importación."""
    from . import documentos  # evita la importación circular

    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        if documento.estado != DocumentoCliente.COMPARAR:
            raise ValidationError("Este documento no está listo para crear la versión.")
        anterior = servicios._bloquear(documento.version)
        _comprobar_version(anterior)
        comparacion = documento.comparacion
        if comparacion.get("version") != anterior.pk:
            raise ValidationError("La versión ha cambiado: vuelve a comparar.")
        elementos = documento.lectura["elementos"]
        filas = [f for f in comparacion["filas"] if f.get("aplicar") or IGUAL in f["tipos"]]
        motivo = f"Versión nueva con el {documento.get_formato_display()} {documento.nombre}"
        motivo = motivo[:100]

        nueva = Version(presupuesto=anterior.presupuesto, numero=anterior.numero + 1,
                        anterior=anterior, documento_origen=documento, creado_por=actor,
                        modificado_por=actor)  # fmt: skip
        nueva._history_user, nueva._change_reason = actor, motivo
        nueva.save()
        from clausulas.presupuesto import copiar as copiar_clausulas

        copiar_clausulas(anterior, nueva, actor, motivo)

        # Capítulos, por niveles (el padre antes que los hijos), con los títulos cambiados
        titulos = {f["capitulo"]: f["ahora"]["resumen"][:255] for f in filas
                   if f.get("es_capitulo")}  # fmt: skip
        por_padre = {}
        for c in Capitulo.objects.filter(version=anterior):
            por_padre.setdefault(c.padre_id, []).append(c)
        copia_capitulo = {}
        tanda = por_padre.get(None, [])
        while tanda:
            copias = [_copia(c, actor, version_id=nueva.pk,
                             padre_id=copia_capitulo[c.padre_id].pk if c.padre_id else None,
                             titulo=titulos.get(c.pk, c.titulo)) for c in tanda]  # fmt: skip
            bulk_create_with_history(copias, Capitulo, batch_size=500, default_user=actor,
                                     default_change_reason=motivo)  # fmt: skip
            copia_capitulo.update({c.pk: copia for c, copia in zip(tanda, copias, strict=True)})
            tanda = [h for c in tanda for h in por_padre.get(c.pk, [])]

        # Líneas copiadas, con los cambios marcados
        viejas = list(Linea.objects.filter(version=anterior))
        por_linea = {f["linea"]: f for f in filas if f["linea"]}
        detalle_nuevo = {}  # pk de la línea vieja → detalle del documento
        detalle_nuevas = []  # [(línea nueva, detalle del documento)]
        copias = []
        for v in viejas:
            copia = _copia(v, actor, version_id=nueva.pk, linea_anterior_id=v.pk,
                           capitulo_id=copia_capitulo[v.capitulo_id].pk if v.capitulo_id
                           else None)  # fmt: skip
            fila = por_linea.get(v.pk)
            if fila is not None:
                e = elementos[fila["elemento"]] if fila["elemento"] is not None else None
                if ELIMINADA in fila["tipos"]:
                    copia.eliminada_cliente = True
                if e is not None:
                    copia.eliminada_cliente = False
                    copia.precio_referencia = _dec(e.get("precio"), 4)
                    if MEDICION_CAMBIADA in fila["tipos"]:
                        copia.medicion_cliente = _dec(e.get("medicion"))
                        _importe_con_medicion_nueva(copia)
                        detalle_nuevo[v.pk] = e.get("detalle") or []
                    if TEXTO in fila["tipos"]:
                        texto = e.get("texto") or ""
                        copia.resumen = (e.get("resumen") or texto[:255] or copia.resumen)[:255]
                        copia.descripcion_original = texto or copia.resumen
                        copia.unidad = unidades.unidad(e.get("unidad") or "")[:20]
            copias.append(copia)

        # Líneas nuevas, al final de su capítulo (que se crea si no está)
        ultimo = {}
        for objeto in [*copia_capitulo.values(), *copias]:
            padre = objeto.padre_id if isinstance(objeto, Capitulo) else objeto.capitulo_id
            ultimo[padre] = max(ultimo.get(padre, 0), objeto.orden)
        casados = {int(i): copia_capitulo[pk] for i, pk in comparacion["capitulos"].items()
                   if pk in copia_capitulo}  # fmt: skip
        suyos = pdf_cliente.padres(elementos)
        creados = {}

        def capitulo_para(i):
            """La copia del capítulo del documento `i` (o uno nuevo, con sus padres)."""
            if i is None:
                return None
            if i in casados:
                return casados[i]
            if i in creados:
                return creados[i]
            e = elementos[i]
            if e["tipo"] != "capitulo" or not e.get("incluir"):
                return capitulo_para(suyos[i])
            padre = capitulo_para(suyos[i])
            clave = padre.pk if padre else None
            ultimo[clave] = ultimo.get(clave, 0) + 1
            nuevo = Capitulo(version=nueva, padre=padre, orden=ultimo[clave],
                             codigo=(e.get("codigo") or "")[:40],
                             titulo=(e.get("resumen") or e.get("codigo") or "Capítulo")[:255],
                             creado_por=actor, modificado_por=actor)  # fmt: skip
            nuevo._history_user, nuevo._change_reason = actor, motivo
            nuevo.save()
            creados[i] = nuevo
            return nuevo

        nuevas = []
        orden_cliente = max([ln.orden_cliente or 0 for ln in viejas], default=0)
        for fila in filas:
            if fila["linea"] or NUEVA not in fila["tipos"]:
                continue
            e = elementos[fila["elemento"]]
            capitulo = capitulo_para(suyos[fila["elemento"]])
            clave = capitulo.pk if capitulo else None
            ultimo[clave] = ultimo.get(clave, 0) + 1
            orden_cliente += 1
            texto = e.get("texto") or ""
            codigo = (e.get("codigo") or "")[:40]
            resumen = e.get("resumen") or texto[:255] or codigo or "Línea"
            linea = Linea(
                version=nueva, capitulo=capitulo, orden=ultimo[clave], codigo=codigo,
                orden_cliente=orden_cliente, unidad=unidades.unidad(e.get("unidad") or "")[:20],
                resumen=resumen[:255], descripcion_original=texto or resumen,
                medicion_cliente=_dec(e.get("medicion")),
                precio_referencia=_dec(e.get("precio"), 4), creado_por=actor,
                modificado_por=actor,
            )  # fmt: skip
            nuevas.append(linea)
            detalle_nuevas.append((linea, e.get("detalle") or []))
        bulk_create_with_history([*copias, *nuevas], Linea, batch_size=500, default_user=actor,
                                 default_change_reason=motivo)  # fmt: skip

        # Líneas de medición: las de siempre, salvo donde cambia la medición o es nueva
        copia_de = {c.linea_anterior_id: c for c in copias}
        mediciones = []
        for m in LineaMedicion.objects.filter(linea__version=anterior).order_by("orden", "pk"):
            if m.linea_id not in detalle_nuevo:
                mediciones.append(_copia(m, actor, linea_id=copia_de[m.linea_id].pk))
        detalles = [(copia_de[pk], d) for pk, d in detalle_nuevo.items()] + detalle_nuevas
        for linea, detalle in detalles:
            mediciones += [_detalle(d, linea, actor, n) for n, d in enumerate(detalle, start=1)]
        bulk_create_with_history(mediciones, LineaMedicion, batch_size=1000, default_user=actor,
                                 default_change_reason=motivo)  # fmt: skip
        notas = [
            _copia(n, actor, linea_id=copia_de[n.linea_id].pk)
            for n in NotaLinea.objects.filter(linea__version=anterior).order_by("pk")
        ]
        bulk_create_with_history(notas, NotaLinea, batch_size=1000, default_user=actor,
                                 default_change_reason=motivo)  # fmt: skip
        # El descompuesto de cada línea (su valoración) pasa tal cual a la versión nueva
        recursos = [
            _copia(r, actor, linea_id=copia_de[r.linea_id].pk)
            for r in RecursoLinea.objects.filter(linea__version=anterior).order_by("orden", "pk")
        ]
        bulk_create_with_history(recursos, RecursoLinea, batch_size=1000, default_user=actor,
                                 default_change_reason=motivo)  # fmt: skip

        anterior.estado = Version.CERRADA
        anterior.modificado_por = actor
        anterior._history_user, anterior._change_reason = actor, f"Cerrada: sustituida por {nueva}"
        anterior.save()

        cambios = recuento(comparacion["filas"], solo_marcadas=True).texto()
        resumen = f"Versión {nueva}: {cambios}"
        importacion = importaciones.registrar(
            documentos.TIPOS_IMPORTACION[documento.formato], documento.nombre, actor,
            creados=[nueva], resumen=resumen,
        )  # fmt: skip
        documento.version = nueva
        documentos.terminar(documento, importacion, actor)
    return importacion


# ── 3. Deshacer ────────────────────────────────────────────────────────────────


def motivo_para_no_deshacer(documento) -> str:
    """Por qué no se puede deshacer la versión nueva ("" si se puede)."""
    importacion = documento.importacion
    nueva = documento.version
    if documento.estado != DocumentoCliente.IMPORTADO or importacion is None:
        return "No hay nada que deshacer."
    if not importaciones.se_puede_deshacer(importacion):
        return "Ha pasado el plazo para deshacerla."
    if nueva.anterior_id is None or nueva.documento_origen_id != documento.pk:
        return "Esta versión no la creó este documento."
    if nueva.presupuesto.versiones.filter(numero__gt=nueva.numero).exists():
        return f"Ya hay una versión posterior a la {nueva}."
    if not nueva.editable:
        return f"La versión {nueva} ya está {nueva.get_estado_display().lower()}."
    desde = importacion.creado_en
    lineas = Linea.objects.filter(version=nueva).values("pk")
    tocado = (
        Capitulo.history.filter(version_id=nueva.pk, history_date__gt=desde).exists()
        or Linea.history.filter(version_id=nueva.pk, history_date__gt=desde).exists()
        or LineaMedicion.history.filter(linea_id__in=lineas, history_date__gt=desde).exists()
        or NotaLinea.history.filter(linea_id__in=lineas, history_date__gt=desde).exists()
    )
    if tocado:
        return f"La versión {nueva} se ha cambiado después de crearla."
    otros = nueva.documentos.exclude(pk=documento.pk).exclude(estado=DocumentoCliente.CANCELADO)
    if otros.exists():
        return f"En la versión {nueva} se ha subido otro documento."
    return ""


@dataclass
class VersionDeshecha:
    nueva: str
    anterior: str

    def texto(self):
        return f"versión {self.nueva} borrada y versión {self.anterior} abierta otra vez"


def deshacer(documento, actor) -> VersionDeshecha:
    with transaction.atomic():
        documento = DocumentoCliente.objects.select_for_update().get(pk=documento.pk)
        nueva = Version.objects.select_for_update().get(pk=documento.version_id)
        motivo = motivo_para_no_deshacer(documento)
        if motivo:
            raise ValidationError(f"No se puede deshacer: {motivo}")
        anterior = nueva.anterior
        resultado = VersionDeshecha(str(nueva), str(anterior))
        texto = f"Deshecha la versión nueva del {documento.get_formato_display()}"[:100]
        nueva.documentos.update(version=anterior)
        documento.version = anterior
        documento.estado = DocumentoCliente.DESHECHO
        documento.modificado_por, documento._change_reason = actor, "Deshecho"
        documento.save()
        nueva._history_user, nueva._change_reason = actor, texto
        nueva.delete()  # se lleva sus capítulos, líneas y líneas de medición
        if anterior.estado == Version.CERRADA:
            anterior.estado = Version.ABIERTA
            anterior.modificado_por = actor
            anterior._history_user, anterior._change_reason = actor, texto
            anterior.save()
        importacion = documento.importacion
        importacion.deshecha_en, importacion.deshecha_por = timezone.now(), actor
        importacion.resumen_deshecha = resultado.texto()[:255]
        importacion.modificado_por = actor
        importacion.save()
    return resultado


# ── Comparar dos versiones ─────────────────────────────────────────────────────


def _importe(linea) -> Decimal | None:
    if linea is None or linea.medicion_cliente is None or linea.precio_referencia is None:
        return None
    return (linea.medicion_cliente * linea.precio_referencia).quantize(Decimal("0.01"),
                                                                        ROUND_HALF_UP)  # fmt: skip


@dataclass
class Grupo:
    """Un capítulo de la comparación, con sus filas y sus totales (sin las eliminadas)."""

    titulo: str
    filas: list = field(default_factory=list)
    total_a: Decimal = Decimal(0)
    total_b: Decimal = Decimal(0)

    @property
    def diferencia(self):
        return self.total_b - self.total_a


@dataclass
class Comparacion:
    a: Version
    b: Version
    grupos: list
    total_a: Decimal
    total_b: Decimal
    recuento: Recuento
    con_precios: bool

    @property
    def diferencia(self):
        return self.total_b - self.total_a


def comparar_versiones(a: Version, b: Version) -> Comparacion:
    """Compara la versión `a` (la de antes) con la `b`, línea a línea por el enlace de cada
    línea con aquella de la que se copió."""
    versiones = {v.pk: v for v in a.presupuesto.versiones.filter(numero__gte=a.numero,
                                                                 numero__lte=b.numero)}  # fmt: skip
    enlaces = dict(Linea.objects.filter(version_id__in=versiones)
                   .values_list("pk", "linea_anterior_id"))  # fmt: skip
    lineas_a = {ln.pk: ln for ln in Linea.objects.filter(version=a).select_related("capitulo")}
    lineas_b = list(Linea.objects.filter(version=b).select_related("capitulo"))

    def origen_en_a(pk):
        vistos = 0
        while pk is not None and pk not in lineas_a and vistos < len(versiones) + 1:
            pk, vistos = enlaces.get(pk), vistos + 1
        return pk if pk in lineas_a else None

    pares = []
    usadas = set()
    for lb in lineas_b:
        pa = origen_en_a(lb.pk)
        la = lineas_a.get(pa) if pa is not None else None
        if la is not None:
            usadas.add(la.pk)
        pares.append((la, lb))
    pares += [(la, None) for pk, la in lineas_a.items() if pk not in usadas]

    grupos, r = {}, Recuento()
    con_precios = False
    for la, lb in pares:
        tipos = []
        fuera_a = la is None or la.eliminada_cliente
        fuera_b = lb is None or lb.eliminada_cliente
        if fuera_b and not fuera_a:
            tipos.append(ELIMINADA)
        elif fuera_a and not fuera_b:
            tipos.append(NUEVA)
        elif fuera_a and fuera_b:
            continue  # eliminada en las dos
        else:
            if la.medicion_cliente != lb.medicion_cliente:
                tipos.append(MEDICION_CAMBIADA)
            if (normalizar(la.resumen) != normalizar(lb.resumen) or la.unidad != lb.unidad
                    or normalizar(la.descripcion_original)
                    != normalizar(lb.descripcion_original)):  # fmt: skip
                tipos.append(TEXTO)
        tipos = tipos or [IGUAL]
        for t in tipos:
            r.por_tipo[t] = r.por_tipo.get(t, 0) + 1
        linea = lb or la
        titulo = etiqueta_capitulo(linea.capitulo)
        grupo = grupos.setdefault(titulo, Grupo(titulo))
        importe_a = None if fuera_a else _importe(la)
        importe_b = None if fuera_b else _importe(lb)
        con_precios = con_precios or importe_a is not None or importe_b is not None
        grupo.total_a += importe_a or 0
        grupo.total_b += importe_b or 0
        medicion_a = None if la is None else la.medicion_cliente
        medicion_b = None if lb is None else lb.medicion_cliente
        diferencia = None
        if medicion_a is not None or medicion_b is not None:
            diferencia = (0 if fuera_b else medicion_b or 0) - (0 if fuera_a else medicion_a or 0)
        grupo.filas.append({
            "tipos": tipos, "etiquetas": [(t, NOMBRES[t]) for t in tipos],
            "codigo": linea.codigo, "resumen": linea.resumen,
            "resumen_antes": la.resumen if TEXTO in tipos and la.resumen != lb.resumen else "",
            "unidad_antes": la.unidad if TEXTO in tipos and la.unidad != lb.unidad else "",
            "unidad": linea.unidad, "medicion_a": medicion_a, "medicion_b": medicion_b,
            "diferencia": diferencia, "importe_a": importe_a, "importe_b": importe_b,
            "diferencia_importe": (importe_b or 0) - (importe_a or 0)
            if importe_a is not None or importe_b is not None else None,
            "eliminada_a": la is not None and la.eliminada_cliente,
            "eliminada_b": lb is not None and lb.eliminada_cliente,
        })  # fmt: skip
    lista = list(grupos.values())
    total_a = sum((g.total_a for g in lista), Decimal(0))
    total_b = sum((g.total_b for g in lista), Decimal(0))
    return Comparacion(a, b, lista, total_a, total_b, r, con_precios)
