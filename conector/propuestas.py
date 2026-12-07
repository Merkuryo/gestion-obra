"""Propuestas del asistente: lo que el asistente de IA del usuario propone por MCP y alguien
con permiso acepta (tal cual o editado), rechaza o, durante unos días, deshace en la app.

Tres tipos:
- **partida**: enlazar una línea del presupuesto con una partida del banco (como el selector
  del editor: `presupuestos.servicios.guardar_linea(partida=…)`);
- **descompuesto**: una partida nueva en el banco propio con sus recursos (los existentes, los
  de un banco externo copiados al propio, o recursos nuevos con su precio, la fecha del precio
  y su fuente); si es para una línea, la línea queda enlazada a ella;
- **nota**: una nota o un aviso en una línea (`presupuestos.NotaLinea`).

Para proponer hace falta poder aceptar: editar presupuestos (si va a una línea, en una versión
abierta) y, para un descompuesto, editar el banco y ver sus importes. Lo que se hace al
aceptar queda en el historial de cada cosa; deshacer solo vale si nada de eso se ha cambiado
después, como las importaciones (core/importaciones.py).
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from catalogos import calculos
from catalogos import servicios as catalogos
from catalogos.models import LineaDescompuesto, Partida, Recurso
from core import unidades
from core.importaciones import DIAS_PARA_DESHACER
from core.permisos import puede
from core.secciones import seccion_elegida
from presupuestos import servicios as presupuestos
from presupuestos.models import Linea, NotaLinea

from .models import Propuesta

ORIGEN = "Propuesta del asistente"
DIAS_PRECIO_VIEJO = 365  # un precio con más de 12 meses se avisa
MAX_LINEAS = 50
MAX_NOTA = 2000
CAMPOS_LINEA = ("partida_banco_id", "origen", "resumen", "unidad", "descripcion_trabajo")
TIPOS_RECURSO = {t for t, _ in Recurso.TIPOS}


# ── Permisos ───────────────────────────────────────────────────────────────────


def motivo_sin_permiso(usuario, tipo, linea=None) -> str:
    """Por qué el usuario no puede proponer ni aceptar esto ("" si puede)."""
    if linea is not None and not puede(usuario, "presupuestos", "editar"):
        return "Tu usuario no puede editar presupuestos."
    if tipo == Propuesta.DESCOMPUESTO:
        if not puede(usuario, "banco", "editar"):
            return "Tu usuario no puede editar el banco de precios."
        if not puede(usuario, "banco", "ver_importes"):
            return "Tu usuario no puede ver los importes del banco de precios."
    return ""


def puede_resolver(usuario, propuesta) -> bool:
    return not motivo_sin_permiso(usuario, propuesta.tipo, propuesta.linea)


# ── Lo propuesto: comprobar y dejarlo limpio ───────────────────────────────────


def _decimal(valor, que, *, minimo=None, mayor_que=None, maximo=None, defecto=None):
    if valor in (None, ""):
        if defecto is not None:
            return defecto
        raise ValidationError(f"Falta {que}.")
    try:
        numero = Decimal(str(valor).replace(",", "."))
    except InvalidOperation:
        raise ValidationError(f"{que.capitalize()} tiene que ser un número.") from None
    if not numero.is_finite():
        raise ValidationError(f"{que.capitalize()} tiene que ser un número.")
    if mayor_que is not None and numero <= mayor_que:
        raise ValidationError(f"{que.capitalize()} tiene que ser mayor que {mayor_que}.")
    if minimo is not None and numero < minimo:
        raise ValidationError(f"{que.capitalize()} no puede ser menor que {minimo}.")
    if maximo is not None and numero > maximo:
        raise ValidationError(f"{que.capitalize()} no puede ser mayor que {maximo}.")
    return numero


def _texto(valor, que, largo, obligatorio=True):
    texto = str(valor or "").strip()
    if obligatorio and not texto:
        raise ValidationError(f"Falta {que}.")
    if len(texto) > largo:
        raise ValidationError(f"{que.capitalize()} no puede pasar de {largo} caracteres.")
    return texto


def _fecha(valor, que):
    if not valor:
        raise ValidationError(f"Falta {que} (AAAA-MM-DD).")
    try:
        dia = date.fromisoformat(str(valor)[:10])
    except ValueError:
        raise ValidationError(f"{que.capitalize()} tiene que ser una fecha AAAA-MM-DD.") from None
    if dia > timezone.localdate():
        raise ValidationError(f"{que.capitalize()} no puede ser futura.")
    return dia


def _id(valor, que):
    try:
        return int(valor)
    except (TypeError, ValueError):
        raise ValidationError(f"{que.capitalize()} tiene que ser un id de la app.") from None


def _linea_descompuesto(n, datos) -> dict:
    """Una línea del descompuesto, limpia. Un recurso existente (`recurso_id`) o uno nuevo
    (código, tipo, unidad, resumen, precio, fecha y fuente del precio)."""
    donde = f"la línea {n} del descompuesto"
    if not isinstance(datos, dict):
        raise ValidationError(f"En {donde}: tiene que ser un objeto con sus campos.")
    try:
        limpia = {
            "rendimiento": str(_decimal(datos.get("rendimiento"), "el rendimiento", mayor_que=0)),
            "factor": str(_decimal(datos.get("factor"), "el factor", mayor_que=0,
                                   defecto=Decimal("1"))),
            "merma_pct": str(_decimal(datos.get("merma_pct"), "la merma", minimo=0, maximo=100,
                                      defecto=Decimal("0"))),
        }  # fmt: skip
        if datos.get("recurso_id") not in (None, ""):
            recurso = Recurso.objects.select_related("banco").filter(
                pk=_id(datos["recurso_id"], "el recurso")).first()  # fmt: skip
            if recurso is None:
                raise ValidationError(f"No existe el recurso con id {datos['recurso_id']}.")
            return {"recurso_id": recurso.pk, "codigo": recurso.codigo,
                    "resumen": recurso.resumen, "unidad": recurso.unidad,
                    "tipo": recurso.tipo, "banco": recurso.banco.nombre, **limpia}  # fmt: skip
        tipo = datos.get("tipo") or ""
        if tipo not in TIPOS_RECURSO:
            raise ValidationError(
                f"El tipo tiene que ser uno de: {', '.join(sorted(TIPOS_RECURSO))}."
            )
        return {
            "recurso_id": None, "codigo": _texto(datos.get("codigo"), "el código", 40),
            "tipo": tipo, "unidad": unidades.unidad(_texto(datos.get("unidad"), "la unidad", 20)),
            "resumen": _texto(datos.get("resumen"), "el resumen", 255),
            "precio": str(_decimal(datos.get("precio"), "el precio", minimo=0)),
            "fecha_precio": _fecha(datos.get("fecha_precio"), "la fecha del precio").isoformat(),
            "fuente_precio": _texto(datos.get("fuente_precio"), "la fuente del precio", 255),
            **limpia,
        }  # fmt: skip
    except ValidationError as error:
        raise ValidationError(f"En {donde}: {' '.join(error.messages)}") from None


def limpiar(tipo, datos) -> dict:
    """Lo propuesto, comprobado y normalizado (o ValidationError con lo que falla)."""
    datos = datos if isinstance(datos, dict) else {}
    if tipo == Propuesta.PARTIDA:
        partida = Partida.objects.select_related("banco").filter(
            pk=_id(datos.get("partida_id"), "la partida")).first()  # fmt: skip
        if partida is None:
            raise ValidationError(f"No existe la partida con id {datos.get('partida_id')}.")
        return {"partida_id": partida.pk, "codigo": partida.codigo, "resumen": partida.resumen,
                "unidad": partida.unidad, "banco": partida.banco.nombre}  # fmt: skip
    if tipo == Propuesta.NOTA:
        if datos.get("tipo", NotaLinea.NOTA) not in (NotaLinea.NOTA, NotaLinea.AVISO):
            raise ValidationError("El tipo de la nota tiene que ser «nota» o «aviso».")
        return {"tipo": datos.get("tipo") or NotaLinea.NOTA,
                "texto": _texto(datos.get("texto"), "el texto", MAX_NOTA)}  # fmt: skip
    if tipo == Propuesta.DESCOMPUESTO:
        lineas = datos.get("lineas")
        if not isinstance(lineas, list) or not lineas:
            raise ValidationError("El descompuesto necesita al menos una línea.")
        if len(lineas) > MAX_LINEAS:
            raise ValidationError(f"El descompuesto no puede tener más de {MAX_LINEAS} líneas.")
        return {
            "codigo": _texto(datos.get("codigo"), "el código de la partida", 40),
            "unidad": unidades.unidad(_texto(datos.get("unidad"), "la unidad de la partida", 20)),
            "resumen": _texto(datos.get("resumen"), "el resumen de la partida", 255),
            "texto": _texto(datos.get("texto"), "el texto largo", 5000, obligatorio=False),
            "lineas": [_linea_descompuesto(n, d) for n, d in enumerate(lineas, start=1)],
        }  # fmt: skip
    raise ValidationError("Tipo de propuesta desconocido.")


# ── Lo que cambia al editarla (para el historial) ──────────────────────────────

LARGO_MOTIVO = 100  # lo que cabe en el motivo del historial
NOMBRES = {"codigo": "código", "unidad": "unidad", "resumen": "resumen", "texto": "texto",
           "tipo": "tipo", "precio": "precio", "fecha_precio": "fecha del precio",
           "fuente_precio": "fuente", "rendimiento": "rendimiento", "factor": "factor",
           "merma_pct": "merma", "partida_id": "partida"}  # fmt: skip


def _cifra_igual(a, b) -> bool:
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except InvalidOperation:
        return a == b


def que_cambia(tipo, antes, despues) -> list[str]:
    """Lo que cambia entre dos versiones de lo propuesto, en palabras y sin valores (el
    historial lo ve quien no ve los precios): «rendimiento de MO-OF», «línea MT-YESO quitada»."""
    cambios = []
    for clave in ("partida_id", "tipo", "texto", "codigo", "unidad", "resumen"):
        if tipo == Propuesta.DESCOMPUESTO and clave in ("tipo", "partida_id"):
            continue
        if (antes.get(clave) or "") != (despues.get(clave) or ""):
            cambios.append(NOMBRES[clave])
    if tipo != Propuesta.DESCOMPUESTO:
        return cambios
    viejas, nuevas = antes.get("lineas", []), despues.get("lineas", [])
    # Con las mismas líneas, por su posición (el código de un recurso nuevo puede cambiar);
    # si se han quitado, por el recurso o el código
    if len(viejas) == len(nuevas):
        por_clave = dict(enumerate(nuevas))
        clave = {id(d): n for n, d in enumerate(viejas)}.get
    else:
        por_clave = {d.get("recurso_id") or d.get("codigo"): d for d in nuevas}
        clave = {id(d): d.get("recurso_id") or d.get("codigo") for d in viejas}.get
    for vieja in viejas:
        nueva = por_clave.pop(clave(id(vieja)), None)
        if nueva is None:
            cambios.append(f"línea {vieja.get('codigo')} quitada")
            continue
        for campo in ("codigo", "tipo", "unidad", "resumen", "precio", "fecha_precio",
                      "fuente_precio", "rendimiento", "factor", "merma_pct"):  # fmt: skip
            a, b = vieja.get(campo), nueva.get(campo)
            if campo in ("precio", "rendimiento", "factor", "merma_pct") and a and b:
                if _cifra_igual(a, b):
                    continue
            elif (a or "") == (b or ""):
                continue
            cambios.append(f"{NOMBRES[campo]} de {nueva.get('codigo')}")
    cambios += [f"línea {d.get('codigo')} añadida" for d in por_clave.values()]
    return cambios


def _motivo(principio, cambios) -> str:
    texto = f"{principio}: {', '.join(cambios)}"
    return texto if len(texto) <= LARGO_MOTIVO else texto[: LARGO_MOTIVO - 1] + "…"


# ── Coste del descompuesto propuesto ───────────────────────────────────────────


def precios_de(lineas) -> dict:
    """{recurso_id: precio} de los recursos existentes del descompuesto (una consulta)."""
    ids = [d["recurso_id"] for d in lineas if d.get("recurso_id")]
    return dict(Recurso.objects.filter(pk__in=ids).values_list("pk", "precio"))


def _numero(valor):
    try:
        return Decimal(str(valor).replace(",", ".")) if valor not in (None, "") else None
    except InvalidOperation:
        return None


def coste_por_unidad(lineas, precios=None) -> tuple[Decimal | None, list[str]]:
    """(coste por unidad de partida, códigos de las líneas sin precio), con la fórmula del
    banco (catalogos.calculos.precio_partida). Las líneas sin precio cuentan 0."""
    precios = precios_de(lineas) if precios is None else precios
    filas, sin_precio = [], []
    for d in lineas:
        if d.get("quitar"):
            continue
        precio = precios.get(d["recurso_id"]) if d.get("recurso_id") else _numero(d.get("precio"))
        if precio is None:
            sin_precio.append(d.get("codigo") or "?")
        filas.append((_numero(d.get("factor")) or Decimal("1"),
                      _numero(d.get("rendimiento")) or Decimal("0"),
                      _numero(d.get("merma_pct")) or Decimal("0"), precio))  # fmt: skip
    return calculos.precio_partida(filas), sin_precio


def diferencia_pct(coste, precio) -> int | None:
    """Cuánto pasa el coste (a 2 decimales, como se ve) del precio del proyectista, en % entero:
    16,22 frente a 6,53 → 148. None sin los dos o con el precio a 0."""
    if coste is None or not precio or precio <= 0:
        return None
    coste = Decimal(coste).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return int(((coste - precio) * 100 / precio).quantize(Decimal(1), ROUND_HALF_UP))


def texto_diferencia(pct: int) -> str:
    """148 → «+148 %»; -20 → «−20 %»."""
    signo = "+" if pct > 0 else "−" if pct < 0 else ""
    return f"{signo}{abs(pct)} %"


# ── Crear (desde MCP) ──────────────────────────────────────────────────────────


def _comprobar_linea(linea):
    if linea is not None and not linea.version.editable:
        raise ValidationError(f"La versión {linea.version} está "
                              f"{linea.version.get_estado_display().lower()}: no se le pueden "
                              "proponer cambios.")  # fmt: skip


@transaction.atomic
def crear(usuario, tipo, datos, *, linea=None, explicacion="", token=None) -> Propuesta:
    """Una propuesta pendiente. Si ya hay una pendiente igual (mismo tipo, línea y datos), se
    devuelve esa en vez de repetirla. Lanza PermissionError si el usuario no puede."""
    motivo = motivo_sin_permiso(usuario, tipo, linea)
    if motivo:
        raise PermissionError(motivo)
    _comprobar_linea(linea)
    datos = limpiar(tipo, datos)
    igual = Propuesta.objects.filter(tipo=tipo, linea=linea, estado=Propuesta.PENDIENTE,
                                     datos=datos).first()  # fmt: skip
    if igual is not None:
        return igual
    propuesta = Propuesta(
        tipo=tipo, linea=linea, presupuesto=linea.version.presupuesto if linea else None,
        datos=datos, explicacion=_texto(explicacion, "la explicación", 2000, obligatorio=False),
        token=token, creado_por=usuario, modificado_por=usuario,
    )  # fmt: skip
    propuesta._history_user, propuesta._change_reason = usuario, "Propuesta por el asistente"
    propuesta.save()
    return propuesta


# ── Avisos ─────────────────────────────────────────────────────────────────────


def avisos(propuesta) -> list[str]:
    """Lo que conviene mirar antes de aceptarla."""
    datos, salida = propuesta.datos, []
    linea = propuesta.linea
    if propuesta.tipo == Propuesta.DESCOMPUESTO:
        limite = timezone.localdate() - timedelta(days=DIAS_PRECIO_VIEJO)
        for d in datos.get("lineas", []):
            if d.get("fecha_precio") and date.fromisoformat(d["fecha_precio"]) < limite:
                fecha = date.fromisoformat(d["fecha_precio"]).strftime("%d/%m/%Y")
                salida.append(f"El precio de {d['codigo']} es del {fecha}: tiene más de 12 meses.")
        libre = catalogos.codigo_libre(Partida, datos.get("codigo", ""))
        # Solo mientras está pendiente: aceptada, el código ocupado es el de la partida creada
        if propuesta.pendiente and datos.get("codigo") and libre != datos["codigo"]:
            salida.append(f"El código {datos['codigo']} ya está en el banco propio: la partida "
                          f"se guardará como {libre}.")  # fmt: skip
    unidad = datos.get("unidad")
    if linea is not None and unidad is not None and propuesta.tipo != Propuesta.NOTA \
            and not unidades.misma_unidad(linea.unidad, unidad):  # fmt: skip
        salida.append(f"La línea va en {linea.unidad or 'sin unidad'} y la partida en "
                      f"{unidad or 'sin unidad'}.")  # fmt: skip
    if linea is not None and not linea.version.editable and propuesta.pendiente:
        salida.append(f"La versión {linea.version} ya no está abierta: no se puede aceptar.")
    return salida


# ── Aceptar, rechazar ──────────────────────────────────────────────────────────


def _resolver(propuesta, actor, estado, motivo="", razon=""):
    propuesta.estado, propuesta.resuelta_en, propuesta.resuelta_por = (
        estado, timezone.now(), actor)  # fmt: skip
    propuesta.motivo = motivo[:255]
    propuesta.modificado_por = actor
    propuesta._history_user = actor
    propuesta._change_reason = razon or dict(Propuesta.ESTADOS)[estado]
    propuesta.save()


def _bloquear(propuesta, actor):
    propuesta = Propuesta.objects.select_for_update(of=("self",)).select_related(
        "linea__version__presupuesto").get(pk=propuesta.pk)  # fmt: skip
    motivo = motivo_sin_permiso(actor, propuesta.tipo, propuesta.linea)
    if motivo:
        raise PermissionError(motivo)
    return propuesta


@transaction.atomic
def guardar(propuesta, datos, actor) -> Propuesta:
    """Cambia lo propuesto antes de aceptarlo (queda en el historial de la propuesta)."""
    propuesta = _bloquear(propuesta, actor)
    if not propuesta.pendiente:
        raise ValidationError(f"La propuesta ya está {propuesta.get_estado_display().lower()}.")
    nuevos = limpiar(propuesta.tipo, datos)
    cambios = que_cambia(propuesta.tipo, propuesta.datos, nuevos)
    if not cambios:
        return propuesta
    propuesta.datos = nuevos
    propuesta.modificado_por = actor
    propuesta._history_user = actor
    propuesta._change_reason = _motivo("Editada antes de aceptarla", cambios)
    propuesta.save()
    return propuesta


def _linea_antes(linea) -> dict:
    return {c: getattr(linea, c) for c in CAMPOS_LINEA}


def _enlazar(linea, partida, actor) -> dict:
    antes = _linea_antes(linea)
    presupuestos.guardar_linea(linea, actor, partida=partida)
    return {"linea": linea.pk, "antes": antes}


def _aceptar_descompuesto(propuesta, actor) -> dict:
    datos, linea = propuesta.datos, propuesta.linea
    creados, lineas = [], []
    for orden, d in enumerate(datos["lineas"]):
        if d.get("recurso_id"):
            recurso = Recurso.objects.select_related("banco").filter(pk=d["recurso_id"]).first()
            if recurso is None:
                raise ValidationError(f"El recurso {d['codigo']} ya no existe.")
            recurso, nuevo = catalogos.copiar_recurso_al_banco_propio(recurso, actor)
        else:
            recurso = Recurso(codigo=catalogos.codigo_libre(Recurso, d["codigo"]), tipo=d["tipo"],
                              unidad=d["unidad"], resumen=d["resumen"],
                              precio=Decimal(d["precio"]),
                              fecha_precio=date.fromisoformat(d["fecha_precio"]),
                              fuente_precio=d["fuente_precio"], origen=ORIGEN)  # fmt: skip
            catalogos.guardar_recurso(recurso, actor)
            nuevo = True
        if nuevo:
            creados.append(recurso.pk)
        lineas.append(LineaDescompuesto(recurso=recurso, orden=orden,
                                        factor=Decimal(d["factor"]),
                                        rendimiento=Decimal(d["rendimiento"]),
                                        merma_pct=Decimal(d["merma_pct"])))  # fmt: skip
    seccion = linea.version.presupuesto.seccion if linea else seccion_elegida(actor)
    partida = Partida(codigo=catalogos.codigo_libre(Partida, datos["codigo"]),
                      unidad=datos["unidad"], resumen=datos["resumen"], texto=datos["texto"],
                      seccion=seccion, origen=ORIGEN,
                      fecha_precio=timezone.localdate())  # fmt: skip
    partida = catalogos.guardar_partida(partida, lineas, [], actor)
    resultado = {"partida": partida.pk, "recursos": creados}
    if linea is not None:
        resultado |= _enlazar(linea, partida, actor)
    return resultado


@transaction.atomic
def aceptar(propuesta, actor, datos=None) -> Propuesta:
    """Hace lo propuesto (con `datos`, lo editado). PermissionError o ValidationError si no se
    puede."""
    propuesta = _bloquear(propuesta, actor)
    if not propuesta.pendiente:
        raise ValidationError(f"La propuesta ya está {propuesta.get_estado_display().lower()}.")
    antes = propuesta.datos
    propuesta.datos = limpiar(propuesta.tipo, antes if datos is None else datos)
    cambios = que_cambia(propuesta.tipo, antes, propuesta.datos) if datos is not None else []
    linea = propuesta.linea
    _comprobar_linea(linea)
    if propuesta.tipo == Propuesta.PARTIDA:
        partida = Partida.objects.get(pk=propuesta.datos["partida_id"])
        resultado = _enlazar(linea, partida, actor)
    elif propuesta.tipo == Propuesta.NOTA:
        nota = NotaLinea(linea=linea, tipo=propuesta.datos["tipo"],
                         texto=propuesta.datos["texto"], origen=NotaLinea.ASISTENTE,
                         creado_por=actor, modificado_por=actor)  # fmt: skip
        nota._change_reason = ORIGEN
        nota.save()
        resultado = {"nota": nota.pk}
    else:
        resultado = _aceptar_descompuesto(propuesta, actor)
    propuesta.resultado = resultado
    _resolver(propuesta, actor, Propuesta.ACEPTADA,
              razon=_motivo("Aceptada con cambios", cambios) if cambios else "")  # fmt: skip
    return propuesta


@transaction.atomic
def rechazar(propuesta, actor, motivo="") -> Propuesta:
    propuesta = _bloquear(propuesta, actor)
    if not propuesta.pendiente:
        raise ValidationError(f"La propuesta ya está {propuesta.get_estado_display().lower()}.")
    _resolver(propuesta, actor, Propuesta.RECHAZADA, motivo.strip())
    return propuesta


# ── Deshacer ───────────────────────────────────────────────────────────────────


def plazo(propuesta):
    return propuesta.resuelta_en + timedelta(days=DIAS_PARA_DESHACER)


def _linea_tocada(r, desde) -> str:
    linea = Linea.objects.select_related("version").filter(pk=r.get("linea")).first()
    if linea is None:
        return "La línea ya no existe."
    if not linea.version.editable:
        return f"La versión {linea.version} ya no está abierta."
    if Linea.history.filter(id=linea.pk, history_date__gt=desde).exists():
        return "La línea se ha cambiado después de aceptarla."
    return ""


def motivo_para_no_deshacer(propuesta) -> str:
    """Por qué no se puede deshacer ("" si se puede)."""
    if propuesta.estado != Propuesta.ACEPTADA:
        return "Solo se deshacen las propuestas aceptadas."
    if timezone.now() > plazo(propuesta):
        return f"Han pasado más de {DIAS_PARA_DESHACER} días desde que se aceptó."
    r, desde = propuesta.resultado, propuesta.resuelta_en
    if propuesta.tipo == Propuesta.NOTA:
        if not NotaLinea.objects.filter(pk=r.get("nota")).exists():
            return "La nota ya no existe."
        if NotaLinea.history.filter(id=r["nota"], history_date__gt=desde).exists():
            return "La nota se ha cambiado después de aceptarla."
        return ""
    if r.get("linea"):
        motivo = _linea_tocada(r, desde)
        if motivo:
            return motivo
    if propuesta.tipo == Propuesta.DESCOMPUESTO:
        pk, recursos = r.get("partida"), r.get("recursos", [])
        if not Partida.objects.filter(pk=pk).exists():
            return "La partida ya no existe."
        if (
            Partida.history.filter(id=pk, history_date__gt=desde).exists()
            or LineaDescompuesto.history.filter(partida_id=pk, history_date__gt=desde).exists()
            or Recurso.history.filter(id__in=recursos, history_date__gt=desde).exists()
        ):
            return "La partida o sus recursos se han cambiado después de aceptarla."
        if (
            LineaDescompuesto.objects.filter(auxiliar_id=pk).exists()
            or Linea.objects.filter(partida_banco_id=pk).exclude(pk=r.get("linea")).exists()
            or LineaDescompuesto.objects.filter(recurso_id__in=recursos)
            .exclude(partida_id=pk)
            .exists()
        ):
            return "La partida o sus recursos ya se usan en otro sitio."
    return ""  # fmt: skip


@transaction.atomic
def deshacer(propuesta, actor, motivo="") -> Propuesta:
    """Vuelve a dejarlo como estaba: borra lo creado y devuelve la línea a como estaba."""
    propuesta = Propuesta.objects.select_for_update().get(pk=propuesta.pk)
    permiso = motivo_sin_permiso(actor, propuesta.tipo, propuesta.linea)
    if permiso:
        raise PermissionError(permiso)
    no = motivo_para_no_deshacer(propuesta)
    if no:
        raise ValidationError(no)
    r = propuesta.resultado
    if r.get("linea"):
        linea = Linea.objects.get(pk=r["linea"])
        for campo, valor in r["antes"].items():
            setattr(linea, campo, valor)
        presupuestos.guardar_linea(linea, actor)
    if propuesta.tipo == Propuesta.NOTA:
        nota = NotaLinea.objects.get(pk=r["nota"])
        nota._history_user, nota._change_reason = actor, "Propuesta deshecha"
        nota.delete()
    if propuesta.tipo == Propuesta.DESCOMPUESTO:
        partida = Partida.objects.get(pk=r["partida"])
        partida._history_user, partida._change_reason = actor, "Propuesta deshecha"
        partida.delete()
        for recurso in Recurso.objects.filter(pk__in=r.get("recursos", [])):
            recurso._history_user, recurso._change_reason = actor, "Propuesta deshecha"
            recurso.delete()
    _resolver(propuesta, actor, Propuesta.DESHECHA, motivo.strip())
    return propuesta


# ── Volver a pendiente ─────────────────────────────────────────────────────────


@transaction.atomic
def volver_a_pendiente(propuesta, actor) -> Propuesta:
    """Una propuesta deshecha o rechazada vuelve a pendiente, para corregirla y aceptarla otra
    vez (lo que se hizo al aceptarla ya está deshecho)."""
    propuesta = _bloquear(propuesta, actor)
    if propuesta.estado not in (Propuesta.DESHECHA, Propuesta.RECHAZADA):
        raise ValidationError("Solo vuelven a pendiente las propuestas deshechas o rechazadas.")
    _comprobar_linea(propuesta.linea)
    propuesta.estado, propuesta.motivo, propuesta.resultado = Propuesta.PENDIENTE, "", {}
    propuesta.resuelta_en = propuesta.resuelta_por = None
    propuesta.modificado_por = actor
    propuesta._history_user, propuesta._change_reason = actor, "Vuelta a pendiente"
    propuesta.save()
    return propuesta
