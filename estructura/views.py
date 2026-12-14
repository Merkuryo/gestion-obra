import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from core.listas import Columna, preparar_lista
from core.numeros import numero_o_none
from core.permisos import (
    ConPermiso,
    puede,
    puede_editar,
    puede_ver,
    puede_ver_margenes,
    puede_ver_nominas,
)

from . import calendario, servicios
from .formularios import CalendarioForm, GastoForm, NominaForm, OtrosCostesForm, PersonalForm
from .models import (
    NOMBRES_MES,
    PARTE_CIERRE,
    PARTE_ESTRUCTURA,
    PARTE_PERSONAL,
    CalendarioLaboral,
    CierreMensual,
    GastoEstructura,
    Personal,
    RegistroCosteHora,
)

MIGA = ("Costes", "/costes/")


def _fecha(texto):
    try:
        return datetime.date.fromisoformat(texto)
    except (TypeError, ValueError):
        return None


# ── Coste hora ─────────────────────────────────────────────────────────────────


class CosteHora(ConPermiso, View):
    """El coste hora en tiempo real de hoy (o de otra fecha), su desglose y su evolución."""

    modulo = PARTE_CIERRE

    def get(self, request):
        hoy = timezone.localdate()
        fecha = _fecha(request.GET.get("fecha")) or hoy
        ve_importes = puede(request.user, PARTE_CIERRE, "ver_importes")
        coste = (servicios.coste_hora_vigente(usuario=request.user) if fecha == hoy
                 else servicios.coste_hora_a_fecha(fecha))  # fmt: skip
        ve_historial = puede_ver_margenes(request.user, PARTE_CIERRE)
        contexto = {
            "fecha": fecha, "hoy": hoy, "coste": coste, "ve_importes": ve_importes,
            "ve_desglose": ve_importes and puede_ver(request.user, PARTE_ESTRUCTURA),
            "aviso": servicios.aviso_desviacion(coste) if ve_importes and fecha == hoy else None,
            "evolucion": servicios.evolucion(12, hoy) if ve_importes else [],
            "historial_coste": RegistroCosteHora.objects.select_related("creado_por")[:30]
            if ve_historial and ve_importes else None,
            "migas": [MIGA, ("Coste hora", "")],
        }  # fmt: skip
        return render(request, "estructura/coste_hora.html", contexto)


# ── Fichas sencillas (gastos, personal y calendario) ───────────────────────────


class Ficha(ConPermiso, View):
    """Alta (sin pk) y ficha con historial. Quien no puede editar la parte, solo la ve."""

    modelo = formulario = None
    nombre_lista = titulo_lista = titulo_nuevo = activo = ""

    def objeto(self, pk):
        return get_object_or_404(self.modelo, pk=pk) if pk else None

    def formulario_de(self, request, objeto, editable):
        datos = (request.POST,) if request.method == "POST" else ()
        return self.formulario(*datos, instance=objeto, solo_lectura=not editable,
                               usuario=request.user)  # fmt: skip

    def extra(self, request, objeto):
        return {}

    def _pintar(self, request, form, objeto, **extra):
        url_lista = reverse(f"estructura:{self.nombre_lista}")
        migas = [MIGA, (self.titulo_lista, url_lista), (str(objeto or self.titulo_nuevo), "")]
        contexto = {"form": form, "objeto": objeto, "titulo": str(objeto or self.titulo_nuevo),
                    "url_lista": url_lista, "migas": migas, "activo": self.activo,
                    **self.extra(request, objeto), **extra}  # fmt: skip
        return render(request, "estructura/ficha.html", contexto)

    def get(self, request, pk=None):
        objeto = self.objeto(pk)
        editable = puede_editar(request.user, self.modulo)
        if objeto is None and not editable:
            raise PermissionDenied
        return self._pintar(request, self.formulario_de(request, objeto, editable), objeto)

    def post(self, request, pk=None):
        objeto = self.objeto(pk)
        form = self.formulario_de(request, objeto, True)
        if form.is_valid():
            try:
                guardado = self.guardar(form, request.user)
            except ValidationError as error:
                _errores(form, error)
            else:
                messages.success(request, f"{guardado} guardado.")
                return redirect(request.path if pk else
                                reverse(f"estructura:{self.nombre_lista}"))  # fmt: skip
        return self._pintar(request, form, objeto)


def _errores(form, error):
    if hasattr(error, "error_dict"):
        for campo, mensajes in error.message_dict.items():
            form.add_error(campo if campo in form.fields else None, mensajes)
    else:
        form.add_error(None, error.messages)


class FichaGasto(Ficha):
    modulo, modelo, formulario = PARTE_ESTRUCTURA, GastoEstructura, GastoForm
    nombre_lista, titulo_lista, titulo_nuevo, activo = "gastos", "Gastos de estructura", (
        "Nuevo gasto"), "gastos"  # fmt: skip

    def guardar(self, form, usuario):
        return servicios.guardar_gasto(form.save(commit=False), usuario)


class FichaPersonal(Ficha):
    modulo, modelo, formulario = PARTE_PERSONAL, Personal, PersonalForm
    nombre_lista, titulo_lista, titulo_nuevo, activo = "personal", "Personal", (
        "Nueva persona"), "personal"  # fmt: skip

    def guardar(self, form, usuario):
        return servicios.guardar_personal(form.save(commit=False), usuario,
                                          form.cleaned_data.get("coste_mensual"))  # fmt: skip

    def extra(self, request, objeto):
        from personal.views import datos_ficha_persona

        datos = datos_ficha_persona(request, objeto)
        if objeto is None or not puede_ver_nominas(request.user):
            return datos
        editable = puede_editar(request.user, self.modulo)
        nomina = NominaForm(usuario=request.user, solo_lectura=not editable,
                            initial={"vigente_desde": timezone.localdate()})  # fmt: skip
        return {
            **datos,
            "nominas": objeto.nominas.order_by("-vigente_desde"),
            "form_nomina": nomina,
        }


class NuevaNomina(ConPermiso, View):
    modulo = PARTE_PERSONAL
    http_method_names = ["post"]

    def post(self, request, pk):
        persona = get_object_or_404(Personal, pk=pk)
        if not puede_ver_nominas(request.user):
            raise PermissionDenied
        form = NominaForm(request.POST, usuario=request.user)
        if form.is_valid():
            try:
                servicios.cambiar_nomina(
                    persona,
                    form.cleaned_data["vigente_desde"],
                    form.cleaned_data["coste_mensual"],
                    request.user,
                )
            except ValidationError as error:
                messages.warning(request, " ".join(error.messages))
            else:
                messages.success(request, "Nómina guardada.")
        else:
            errores = [e for lista in form.errors.values() for e in lista]
            messages.warning(request, "Revisa la nómina: " + " ".join(errores))
        return redirect("estructura:persona", pk=pk)


class FichaCalendario(Ficha):
    modulo, modelo, formulario = PARTE_ESTRUCTURA, CalendarioLaboral, CalendarioForm
    nombre_lista, titulo_lista, titulo_nuevo, activo = "calendarios", "Calendario laboral", (
        "Nuevo calendario"), "calendarios"  # fmt: skip

    def formulario_de(self, request, objeto, editable):
        form = super().formulario_de(request, objeto, editable)
        if objeto and request.method != "POST":
            form.initial["dias"] = servicios.texto_dias(objeto)
            form.initial["vacaciones"] = calendario.texto_periodos(objeto)
        elif objeto is None and request.method != "POST":
            from empresa.models import Empresa

            empresa = Empresa.actual()
            form.initial.setdefault("anio", timezone.localdate().year)
            if empresa:
                form.initial.setdefault("jornada_horas", empresa.jornada_horas)
                form.initial.setdefault("dias_vacaciones", empresa.dias_vacaciones_convenio)
        return form

    def guardar(self, form, usuario):
        return servicios.guardar_calendario(form.save(commit=False), form.cleaned_data["dias"],
                                            usuario, form.cleaned_data["vacaciones"])  # fmt: skip

    def extra(self, request, objeto):
        if objeto is None:
            return {}
        resumen = servicios.Datos().calendarios.get(objeto.anio)
        oficiales = calendario.festivos_aplicables(objeto.anio)
        return {"resumen_calendario": resumen, "festivos_oficiales": oficiales}


# ── Listas ─────────────────────────────────────────────────────────────────────


def _vigencia(gasto):
    hoy = timezone.localdate()
    if gasto.vigente_desde > hoy:
        return ("Futuro", "info")
    if gasto.periodicidad != GastoEstructura.PUNTUAL and gasto.vigente_hasta and (
            gasto.vigente_hasta < hoy):  # fmt: skip
        return ("Terminado", "secondary")
    return ("Vigente", "success")


COLUMNAS_GASTOS = [
    Columna("concepto", "Concepto"),
    Columna("categoria", "Categoría", valor=lambda g: g.get_categoria_display()),
    Columna("periodicidad", "Periodicidad", valor=lambda g: g.get_periodicidad_display()),
    Columna("importe", "Importe", numerica=True),
    Columna("vigente_desde", "Desde"),
    Columna("vigente_hasta", "Estado", tipo="badge", valor=_vigencia, ordenable=False),
]


def _estado_persona(persona):
    hoy = timezone.localdate()
    if persona.fecha_alta > hoy:
        return ("Se incorpora", "info")
    if persona.fecha_baja and persona.fecha_baja <= hoy:
        return ("De baja", "secondary")
    return ("De alta", "success")


def _nombre_persona(persona):
    if persona.nombre_por_revisar:
        return f"{persona.nombre_completo} (nombre por revisar)"
    return persona.nombre_completo


COLUMNAS_PERSONAL = [
    Columna("nombre", "Nombre", valor=_nombre_persona),
    Columna("primer_apellido", "Apellidos", valor=lambda p: p.apellidos, en_tarjeta=False),
    Columna("categoria", "Categoría"),
    Columna(
        "tipo",
        "Tipo",
        valor=lambda p: (
            p.get_tipo_display() + (f" ({p.pct_obra:.0f} % obra)" if p.pct_obra is not None else "")
        ),
    ),
    Columna("fecha_alta", "Incorporación"),
    Columna("fecha_baja", "Estado", tipo="badge", valor=_estado_persona, ordenable=False),
]
COLUMNAS_CALENDARIOS = [
    Columna("anio", "Año", valor=lambda c: str(c.anio)),
    Columna("jornada_horas", "Jornada (h)", numerica=True),
    Columna("dias_vacaciones", "Vacaciones (días)", numerica=True, decimales=0),
]


class Lista(ConPermiso, View):
    modelo = None
    columnas = buscar_en = ()
    nombre_ficha = nombre_nuevo = titulo = texto_nuevo = activo = ""

    def get(self, request):
        lista = preparar_lista(request, self.modelo.objects.all(), self.columnas,
                               buscar_en=self.buscar_en, por_seccion=False,
                               url_fila=lambda o: reverse(f"estructura:{self.nombre_ficha}",
                                                          args=[o.pk]))  # fmt: skip
        contexto = {"lista": lista, "titulo": self.titulo, "activo": self.activo,
                    "url_nuevo": reverse(f"estructura:{self.nombre_nuevo}"),
                    "texto_nuevo": self.texto_nuevo, "migas": [MIGA, (self.titulo, "")],
                    "puede_crear": puede_editar(request.user, self.modulo)}  # fmt: skip
        return render(request, "estructura/lista.html", contexto)


class ListaGastos(Lista):
    modulo, modelo, columnas = PARTE_ESTRUCTURA, GastoEstructura, COLUMNAS_GASTOS
    buscar_en = ("concepto", "notas")
    nombre_ficha, nombre_nuevo, titulo, texto_nuevo, activo = (
        "gasto", "gasto_nuevo", "Gastos de estructura", "Nuevo gasto", "gastos")  # fmt: skip


class ListaPersonal(Lista):
    modulo, modelo, columnas = PARTE_PERSONAL, Personal, COLUMNAS_PERSONAL
    buscar_en = ("nombre", "primer_apellido", "segundo_apellido", "categoria")
    nombre_ficha, nombre_nuevo, titulo, texto_nuevo, activo = (
        "persona", "persona_nueva", "Personal", "Nueva persona", "personal")  # fmt: skip


class ListaCalendarios(Lista):
    modulo, modelo, columnas = PARTE_ESTRUCTURA, CalendarioLaboral, COLUMNAS_CALENDARIOS
    nombre_ficha, nombre_nuevo, titulo, texto_nuevo, activo = (
        "calendario",
        "calendario_nuevo",
        "Calendario laboral",
        "Nuevo año",
        "calendarios",
    )


# ── Festivos oficiales ─────────────────────────────────────────────────────────


class FestivosOficiales(ConPermiso, View):
    """Festivos oficiales de un año (nacionales, autonómicos y locales): se cargan pegando la
    lista y se corrigen en la misma lista. Se marcan los que aplican a la empresa."""

    modulo = PARTE_ESTRUCTURA

    def dispatch(self, request, *args, **kwargs):
        if not 2000 <= kwargs["anio"] <= 2100:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def _pintar(self, request, anio, texto=None, errores=None):
        from empresa.models import Empresa

        aplican = {f.pk for f in calendario.festivos_aplicables(anio)}
        festivos = list(calendario.festivos_del_anio(anio))
        for festivo in festivos:
            festivo.aplica = festivo.pk in aplican
        contexto = {
            "anio": anio, "festivos": festivos, "empresa": Empresa.actual(),
            "texto": calendario.texto_festivos(anio) if texto is None else texto,
            "errores": errores or [], "editable": puede_editar(request.user, PARTE_ESTRUCTURA),
            "migas": [MIGA, ("Calendario laboral", reverse("estructura:calendarios")),
                      (f"Festivos oficiales de {anio}", "")],
        }  # fmt: skip
        return render(request, "estructura/festivos.html", contexto)

    def get(self, request, anio):
        return self._pintar(request, anio)

    def post(self, request, anio):
        texto = request.POST.get("festivos", "")
        try:
            calendario.guardar_festivos(anio, texto, request.user)
        except ValidationError as error:
            return self._pintar(request, anio, texto, error.messages)
        messages.success(request, f"Festivos oficiales de {anio} guardados.")
        return redirect("estructura:festivos", anio=anio)


# ── Cierre mensual ─────────────────────────────────────────────────────────────


def _mes_anterior(hoy):
    return (hoy.year, hoy.month - 1) if hoy.month > 1 else (hoy.year - 1, 12)


class ListaCierres(ConPermiso, View):
    modulo = PARTE_CIERRE

    def get(self, request):
        anio, mes = _mes_anterior(timezone.localdate())
        contexto = {
            "cierres": CierreMensual.objects.all(),
            "ve_importes": puede(request.user, PARTE_CIERRE, "ver_importes"),
            "puede_preparar": puede_editar(request.user, PARTE_CIERRE),
            "anterior": (anio, mes, f"{NOMBRES_MES[mes - 1]} de {anio}"),
            "migas": [MIGA, ("Cierres mensuales", "")],
        }
        return render(request, "estructura/cierres.html", contexto)


class FichaCierre(ConPermiso, View):
    """Ver un cierre; prepararlo o recalcularlo (con los otros costes), cerrarlo y reabrirlo."""

    modulo = PARTE_CIERRE

    def _pintar(self, request, cierre, form=None):
        editable = puede_editar(request.user, PARTE_CIERRE) and not cierre.cerrado
        form = form or OtrosCostesForm(instance=cierre, usuario=request.user,
                                       solo_lectura=not editable)  # fmt: skip
        ve_importes = puede(request.user, PARTE_CIERRE, "ver_importes")
        contexto = {
            "cierre": cierre, "form": form, "editable": editable, "ve_importes": ve_importes,
            "avisos": servicios.avisos_cierre(cierre),
            "ve_desglose": ve_importes and puede_ver(request.user, PARTE_ESTRUCTURA),
            "puede_cerrar": servicios.puede_cerrar(request.user),
            "secciones": _nombres_secciones(cierre.por_seccion),
            "migas": [MIGA, ("Cierres mensuales", reverse("estructura:cierres")),
                      (str(cierre), "")],
        }  # fmt: skip
        return render(request, "estructura/cierre.html", contexto)

    def get(self, request, anio, mes):
        cierre = get_object_or_404(CierreMensual, anio=anio, mes=mes)
        return self._pintar(request, cierre)

    def post(self, request, anio, mes):
        accion = request.POST.get("accion", "recalcular")
        cierre = CierreMensual.objects.filter(anio=anio, mes=mes).first()
        try:
            if accion == "cerrar":
                cierre = servicios.cerrar_mes(get_object_or_404(CierreMensual, anio=anio,
                                                                mes=mes), request.user)  # fmt: skip
                messages.success(request, f"{cierre} hecho: el mes queda cerrado.")
            elif accion == "reabrir":
                cierre = servicios.reabrir_mes(get_object_or_404(CierreMensual, anio=anio,
                                                                 mes=mes), request.user,
                                               request.POST.get("motivo", ""))  # fmt: skip
                messages.success(request, f"{cierre}: reabierto.")
            else:
                otros = numero_o_none(request.POST.get("otros_costes"))
                cierre = servicios.proponer_cierre(
                    anio, mes, request.user, otros, request.POST.get("nota_otros_costes")
                )
                messages.success(request, f"{cierre}: calculado con lo registrado.")
        except ValidationError as error:
            messages.warning(request, " ".join(error.messages))
            if cierre is None:
                return redirect("estructura:cierres")
        return redirect("estructura:cierre", anio=anio, mes=mes)


def _nombres_secciones(filas):
    from empresa.models import Seccion

    nombres = dict(Seccion.objects.values_list("pk", "codigo"))
    return [dict(f, nombre=nombres.get(f["seccion"], "Sin sección")) for f in filas]
