"""Propuestas del asistente en la app: la lista del presupuesto y la del banco (con aceptar y
rechazar por lote) y la ficha de cada una (ver, editar antes de aceptar, aceptar, rechazar,
deshacer). La lógica está en conector/propuestas.py.

Las ve quien ve su parte (presupuestos, o banco si no van a un presupuesto); las resuelve
quien podría haberlas propuesto (conector.propuestas.motivo_sin_permiso)."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from catalogos.models import Partida, Recurso
from core.numeros import leer_numero
from core.permisos import puede, puede_ver, ve_presupuesto
from presupuestos.models import NotaLinea, Presupuesto

from . import propuestas
from .models import Propuesta

MAX_RESUELTAS = 50
CIFRAS = ("precio", "rendimiento", "factor", "merma_pct")


def _coma(valor) -> str:
    return "" if valor in (None, "") else str(valor).replace(".", ",")


def resumen(p) -> str:
    """Lo propuesto en una línea."""
    d = p.datos
    if p.tipo == Propuesta.PARTIDA:
        return f"Enlazar con {d['codigo']} {d['resumen']} ({d['banco']})"
    if p.tipo == Propuesta.NOTA:
        return f"{'Aviso' if d['tipo'] == NotaLinea.AVISO else 'Nota'}: {d['texto']}"
    lineas = len(d.get("lineas", []))
    return (f"Partida {d['codigo']} {d['resumen']} ({d['unidad']}) con {lineas} línea"
            f"{'s' if lineas != 1 else ''} de descompuesto")  # fmt: skip


def _fila(p, usuario):
    return {"propuesta": p, "resumen": resumen(p), "avisos": propuestas.avisos(p),
            "resuelve": propuestas.puede_resolver(usuario, p)}  # fmt: skip


def _lote(request, lista):
    """Aceptar o rechazar las marcadas, una a una (las que no se pueden, se dicen)."""
    accion = request.POST.get("accion")
    marcadas = lista.filter(pk__in=[p for p in request.POST.getlist("propuestas") if p.isdigit()],
                            estado=Propuesta.PENDIENTE)  # fmt: skip
    hechas, fallos = 0, []
    for p in marcadas.select_related("linea__version"):
        try:
            if accion == "aceptar":
                propuestas.aceptar(p, request.user)
            elif accion == "rechazar":
                propuestas.rechazar(p, request.user, request.POST.get("motivo", ""))
            else:
                continue
            hechas += 1
        except (PermissionError, ValidationError) as error:
            texto = str(error) if isinstance(error, PermissionError) else " ".join(error.messages)
            fallos.append(f"{resumen(p)}: {texto}")
    if hechas:
        hecho = "aceptada" if accion == "aceptar" else "rechazada"
        messages.success(request, f"{hechas} propuesta{'s' if hechas != 1 else ''} {hecho}"
                                  f"{'s' if hechas != 1 else ''}.")  # fmt: skip
    for fallo in fallos:
        messages.error(request, fallo)
    if not hechas and not fallos:
        messages.info(request, "No has marcado ninguna propuesta pendiente.")


def _pintar_lista(request, lista, contexto):
    pendientes = [_fila(p, request.user) for p in lista.filter(estado=Propuesta.PENDIENTE)
                  .select_related("linea__version", "token", "creado_por")]  # fmt: skip
    resueltas = list(lista.exclude(estado=Propuesta.PENDIENTE)
                     .select_related("linea", "resuelta_por")[:MAX_RESUELTAS])  # fmt: skip
    return render(request, "conector/propuestas.html", {
        **contexto, "pendientes": pendientes,
        "resueltas": [{"propuesta": p, "resumen": resumen(p)} for p in resueltas],
        "resuelve_alguna": any(f["resuelve"] for f in pendientes),
    })  # fmt: skip


class PropuestasPresupuesto(View):
    def dispatch(self, request, pk):
        if not request.user.is_authenticated:
            return redirect(f"{reverse('login')}?next={request.path}")
        self.presupuesto = get_object_or_404(Presupuesto, pk=pk)
        if not ve_presupuesto(request.user, self.presupuesto):
            raise PermissionDenied
        self.lista = Propuesta.objects.filter(presupuesto=self.presupuesto)
        return super().dispatch(request, pk)

    def get(self, request, pk):
        ficha = reverse("presupuestos:presupuesto", args=[pk])
        return _pintar_lista(request, self.lista, {
            "titulo": f"Propuestas del asistente · {self.presupuesto}",
            "presupuesto": self.presupuesto,
            "migas": [("Presupuestos", "/presupuestos/"), (str(self.presupuesto), ficha),
                      ("Propuestas del asistente", "")],
        })  # fmt: skip

    def post(self, request, pk):
        _lote(request, self.lista)
        return redirect("conector:propuestas_presupuesto", pk=pk)


class PropuestasBanco(View):
    def dispatch(self, request):
        if not request.user.is_authenticated:
            return redirect(f"{reverse('login')}?next={request.path}")
        if not puede_ver(request.user, "banco"):
            raise PermissionDenied
        self.lista = Propuesta.objects.filter(presupuesto__isnull=True)
        return super().dispatch(request)

    def get(self, request):
        return _pintar_lista(request, self.lista, {
            "titulo": "Propuestas del asistente · Banco de precios", "banco": True,
            "migas": [("Banco de precios", "/banco/"), ("Propuestas del asistente", "")],
        })  # fmt: skip

    def post(self, request):
        _lote(request, self.lista)
        return redirect("conector:propuestas_banco")


# ── Ficha ──────────────────────────────────────────────────────────────────────


def _lineas_del_formulario(datos_post, actuales) -> list:
    """Las líneas del descompuesto tal como vienen del formulario (con coma decimal)."""
    lineas = []
    for n in range(len(actuales)):
        prefijo = f"l-{n}-"
        if datos_post.get(prefijo + "quitar"):
            continue
        linea = {"recurso_id": actuales[n].get("recurso_id")}
        campos = ["rendimiento", "factor", "merma_pct"]
        if not linea["recurso_id"]:
            campos += ["codigo", "tipo", "unidad", "resumen", "precio", "fecha_precio",
                       "fuente_precio"]  # fmt: skip
        for campo in campos:
            valor = datos_post.get(prefijo + campo, "")
            if campo in CIFRAS:
                try:
                    numero = leer_numero(valor)
                except ValueError as error:
                    raise ValidationError(f"En la línea {n + 1}: {error}") from None
                valor = None if numero is None else str(numero)
            linea[campo] = valor
        lineas.append(linea)
    return lineas


def _datos_del_formulario(propuesta, post) -> dict:
    if propuesta.tipo == Propuesta.PARTIDA:
        return {"partida_id": post.get("partida_id")}
    if propuesta.tipo == Propuesta.NOTA:
        return {"tipo": post.get("tipo_nota"), "texto": post.get("texto")}
    return {"codigo": post.get("codigo"), "unidad": post.get("unidad"),
            "resumen": post.get("resumen"), "texto": post.get("texto", ""),
            "lineas": _lineas_del_formulario(post, propuesta.datos.get("lineas", []))}  # fmt: skip


CAMPOS_FILA = (
    "codigo",
    "tipo",
    "unidad",
    "resumen",
    "precio",
    "fecha_precio",
    "fuente_precio",
    "rendimiento",
    "factor",
    "merma_pct",
)


def _como_se_escribio(propuesta, post) -> dict:
    """Lo del formulario tal como se escribió, para volver a enseñarlo si no vale."""
    if propuesta.tipo == Propuesta.PARTIDA:
        return {"partida_id": post.get("partida_id")}
    if propuesta.tipo == Propuesta.NOTA:
        return {"tipo": post.get("tipo_nota"), "texto": post.get("texto", "")}
    lineas = []
    for n, actual in enumerate(propuesta.datos.get("lineas", [])):
        prefijo = f"l-{n}-"
        fila = {**actual, "quitar": bool(post.get(prefijo + "quitar"))}
        fila.update({c: post[prefijo + c] for c in CAMPOS_FILA if prefijo + c in post})
        lineas.append(fila)
    return {"codigo": post.get("codigo", ""), "unidad": post.get("unidad", ""),
            "resumen": post.get("resumen", ""), "texto": post.get("texto", ""),
            "lineas": lineas}  # fmt: skip


def _partida_creada(p):
    """La partida del banco que dejó la propuesta aceptada (la creada o la enlazada), si existe."""
    if p.estado != Propuesta.ACEPTADA:
        return None
    pk = p.resultado.get("partida") if p.tipo == Propuesta.DESCOMPUESTO \
        else p.datos.get("partida_id") if p.tipo == Propuesta.PARTIDA else None  # fmt: skip
    return Partida.objects.select_related("banco").filter(pk=pk).first() if pk else None


class FichaPropuesta(View):
    def dispatch(self, request, pk):
        if not request.user.is_authenticated:
            return redirect(f"{reverse('login')}?next={request.path}")
        self.propuesta = get_object_or_404(
            Propuesta.objects.select_related("presupuesto", "linea__version",
                                             "linea__partida_banco__banco", "token",
                                             "creado_por", "resuelta_por"), pk=pk)  # fmt: skip
        if not puede_ver(request.user, self.propuesta.parte_permisos):
            raise PermissionDenied
        presupuesto = self.propuesta.presupuesto
        if presupuesto is not None and not ve_presupuesto(request.user, presupuesto):
            raise PermissionDenied
        return super().dispatch(request, pk)

    def _volver(self):
        p = self.propuesta
        if p.presupuesto_id:
            return reverse("conector:propuestas_presupuesto", args=[p.presupuesto_id])
        return reverse("conector:propuestas_banco")

    def _pintar(self, request, escrito=None, error="", status=200):
        """`escrito`: lo del formulario tal como se escribió (si no valía)."""
        p, usuario = self.propuesta, request.user
        datos = escrito or p.datos
        resuelve = propuestas.puede_resolver(usuario, p)
        partida = None
        if p.tipo == Propuesta.PARTIDA:
            elegida = str(datos.get("partida_id") or "")
            if elegida.isdigit():
                partida = Partida.objects.select_related("banco").filter(pk=int(elegida)).first()
        ve_importes = puede(usuario, "banco", "ver_importes")
        recursos = {
            r.pk: r
            for r in Recurso.objects.filter(
                pk__in=[d["recurso_id"] for d in datos.get("lineas", []) if d.get("recurso_id")]
            )
        }
        lineas = []
        for n, d in enumerate(datos.get("lineas", [])):
            fila = {c: d.get(c) or "" for c in CAMPOS_FILA}
            if not escrito:
                fila.update({c: _coma(d.get(c)) for c in CIFRAS})
            recurso = recursos.get(d.get("recurso_id"))
            lineas.append({**fila, "recurso_id": d.get("recurso_id"), "banco": d.get("banco", ""),
                           "quitar": d.get("quitar", False), "pre": f"l-{n}",
                           "precio_recurso": recurso.precio if recurso else None,
                           "fecha_recurso": recurso.fecha_precio if recurso else None})  # fmt: skip
        coste, sin_precio = None, []
        if p.tipo == Propuesta.DESCOMPUESTO and ve_importes:
            coste, sin_precio = propuestas.coste_por_unidad(
                datos.get("lineas", []), {pk: r.precio for pk, r in recursos.items()}
            )
        precio_proyectista = None
        if p.linea and puede(usuario, "presupuestos", "ver_importes"):
            precio_proyectista = p.linea.precio_referencia
        diferencia = propuestas.diferencia_pct(coste, precio_proyectista)
        texto = "" if diferencia is None else propuestas.texto_diferencia(diferencia)
        volver = self._volver()
        migas = ([("Presupuestos", "/presupuestos/"),
                  (str(p.presupuesto), reverse("presupuestos:presupuesto",
                                               args=[p.presupuesto_id]))]
                 if p.presupuesto_id else [("Banco de precios", "/banco/")])  # fmt: skip
        return render(request, "conector/propuesta.html", {
            "p": p, "datos": datos, "lineas": lineas, "partida": partida, "error": error,
            "resumen": resumen(p), "avisos": propuestas.avisos(p), "resuelve": resuelve,
            "editable": resuelve and p.pendiente,
            "ve_importes": ve_importes, "coste": coste, "sin_precio": sin_precio,
            "precio_proyectista": precio_proyectista, "creada": _partida_creada(p),
            "diferencia": diferencia,
            "texto_diferencia": texto,
            "vuelve": resuelve and p.estado in (Propuesta.DESHECHA, Propuesta.RECHAZADA)
            and (p.linea is None or p.linea.version.editable),
            "no_deshacer": propuestas.motivo_para_no_deshacer(p),
            "plazo": propuestas.plazo(p) if p.resuelta_en else None,
            "tipos_recurso": Recurso.TIPOS, "tipos_nota": NotaLinea.TIPOS,
            "volver": volver,
            "migas": [*migas, ("Propuestas del asistente", volver), (f"Propuesta {p.pk}", "")],
        }, status=status)  # fmt: skip

    def get(self, request, pk):
        return self._pintar(request)

    def post(self, request, pk):
        p, accion = self.propuesta, request.POST.get("accion")
        try:
            datos = None
            if accion in ("guardar", "aceptar") and propuestas.puede_resolver(request.user, p):
                datos = _datos_del_formulario(p, request.POST)
            if accion == "guardar":
                propuestas.guardar(p, datos, request.user)
                messages.success(request, "Cambios guardados: la propuesta sigue pendiente.")
                return redirect("conector:propuesta", pk=pk)
            if accion == "aceptar":
                propuestas.aceptar(p, request.user, datos)
                messages.success(request, f"Propuesta aceptada: {resumen(p)}.")
            elif accion == "rechazar":
                propuestas.rechazar(p, request.user, request.POST.get("motivo", ""))
                messages.success(request, "Propuesta rechazada.")
            elif accion == "deshacer":
                propuestas.deshacer(p, request.user, request.POST.get("motivo", ""))
                messages.success(request, "Propuesta deshecha: todo queda como estaba.")
                return redirect("conector:propuesta", pk=pk)
            elif accion == "pendiente":
                propuestas.volver_a_pendiente(p, request.user)
                messages.success(request, "La propuesta vuelve a estar pendiente: corrígela y "
                                          "acéptala otra vez.")  # fmt: skip
                return redirect("conector:propuesta", pk=pk)
            else:
                return redirect("conector:propuesta", pk=pk)
        except PermissionError:
            raise PermissionDenied from None
        except ValidationError as error:
            escrito = _como_se_escribio(p, request.POST) if accion in ("guardar", "aceptar") \
                else None  # fmt: skip
            return self._pintar(request, escrito, " ".join(error.messages), status=422)
        return redirect(self._volver())
