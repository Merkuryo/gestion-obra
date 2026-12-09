from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.permisos import ConPermiso, puede_editar
from empresa.models import Seccion

from . import servicios
from .formularios import CategoriaForm, ClausulaForm
from .models import PARTE_CLAUSULAS, CategoriaClausula, Clausula

MIGA = ("Cláusulas", "/clausulas/")


def _errores(form, error):
    if hasattr(error, "error_dict"):
        for campo, mensajes in error.message_dict.items():
            form.add_error(campo if campo in form.fields else None, mensajes)
    else:
        form.add_error(None, error.messages)


class Biblioteca(ConPermiso, View):
    """Las cláusulas de la empresa por categoría, con filtro por sección y las desactivadas."""

    modulo = PARTE_CLAUSULAS

    def get(self, request):
        seccion = Seccion.objects.filter(pk=request.GET.get("seccion") or None).first()
        todas = request.GET.get("todas") == "1"
        contexto = {
            "bloques": servicios.biblioteca(seccion, solo_activas=not todas),
            "secciones": Seccion.objects.filter(activa=True), "seccion": seccion,
            "todas": todas, "edita": puede_editar(request.user, PARTE_CLAUSULAS),
            "variables": servicios.VARIABLES, "activo": "clausulas",
            "migas": [MIGA, ("Biblioteca", "")],
        }  # fmt: skip
        return render(request, "clausulas/biblioteca.html", contexto)


class Ficha(ConPermiso, View):
    """Alta y ficha con historial de una cláusula o de una categoría."""

    modulo = PARTE_CLAUSULAS
    modelo = formulario = None
    titulo_nuevo = ""

    def guardar(self, objeto, usuario):
        raise NotImplementedError

    def url_vuelta(self, objeto):
        return reverse("clausulas:biblioteca")

    def _pintar(self, request, form, objeto):
        titulo = str(objeto) if objeto else self.titulo_nuevo
        contexto = {"form": form, "objeto": objeto, "titulo": titulo, "activo": "clausulas",
                    "variables": servicios.VARIABLES if self.modelo is Clausula else None,
                    "url_vuelta": self.url_vuelta(objeto),
                    "migas": [MIGA, (titulo, "")]}  # fmt: skip
        return render(request, "clausulas/ficha.html", contexto)

    def _form(self, request, objeto, editable):
        datos = (request.POST,) if request.method == "POST" else ()
        initial = {}
        if objeto is None and self.modelo is Clausula:
            initial["categoria"] = request.GET.get("categoria")
            initial["seccion"] = None
        return self.formulario(*datos, instance=objeto, initial=initial,
                               solo_lectura=not editable, usuario=request.user)  # fmt: skip

    def get(self, request, pk=None):
        objeto = get_object_or_404(self.modelo, pk=pk) if pk else None
        editable = puede_editar(request.user, self.modulo)
        if objeto is None and not editable:
            raise PermissionDenied
        return self._pintar(request, self._form(request, objeto, editable), objeto)

    def post(self, request, pk=None):
        objeto = get_object_or_404(self.modelo, pk=pk) if pk else None
        form = self._form(request, objeto, True)
        if form.is_valid():
            try:
                guardado = self.guardar(form.save(commit=False), request.user)
            except ValidationError as error:
                _errores(form, error)
            else:
                messages.success(request, "Guardado.")
                return redirect(self.url_vuelta(guardado))
        return self._pintar(request, form, objeto)


class FichaClausula(Ficha):
    modelo, formulario, titulo_nuevo = Clausula, ClausulaForm, "Nueva cláusula"

    def guardar(self, objeto, usuario):
        return servicios.guardar_clausula(objeto, usuario)

    def url_vuelta(self, objeto):
        url = reverse("clausulas:biblioteca")
        return f"{url}#categoria-{objeto.categoria_id}" if objeto else url


class FichaCategoria(Ficha):
    modelo, formulario, titulo_nuevo = CategoriaClausula, CategoriaForm, "Nueva categoría"

    def guardar(self, objeto, usuario):
        return servicios.guardar_categoria(objeto, usuario)

    def url_vuelta(self, objeto):
        return reverse("clausulas:categorias")


class Categorias(ConPermiso, View):
    modulo = PARTE_CLAUSULAS

    def get(self, request):
        contexto = {"categorias": CategoriaClausula.objects.all(), "activo": "clausulas",
                    "edita": puede_editar(request.user, PARTE_CLAUSULAS),
                    "migas": [MIGA, ("Categorías", "")]}  # fmt: skip
        return render(request, "clausulas/categorias.html", contexto)


class Mover(ConPermiso, View):
    """Sube o baja una cláusula en su categoría (o una categoría)."""

    modulo = PARTE_CLAUSULAS
    http_method_names = ["post"]

    def post(self, request, pk, que, paso):
        if que not in ("clausula", "categoria") or paso not in ("subir", "bajar"):
            raise Http404
        modelo = Clausula if que == "clausula" else CategoriaClausula
        objeto = get_object_or_404(modelo, pk=pk)
        servicios.mover(objeto, -1 if paso == "subir" else 1)
        if modelo is Clausula:
            return redirect(f"{reverse('clausulas:biblioteca')}?{request.GET.urlencode()}"
                            f"#clausula-{objeto.pk}")  # fmt: skip
        return redirect("clausulas:categorias")


class Activar(ConPermiso, View):
    modulo = PARTE_CLAUSULAS
    http_method_names = ["post"]

    def post(self, request, pk):
        clausula = get_object_or_404(Clausula, pk=pk)
        activa = request.POST.get("activa") == "1"
        servicios.activar(clausula, activa, request.user)
        messages.success(request, "Cláusula activada." if activa else
                         "Cláusula desactivada: ya no se propone ni se puede añadir.")  # fmt: skip
        return redirect(f"{reverse('clausulas:biblioteca')}?{request.GET.urlencode()}"
                        f"#clausula-{clausula.pk}")  # fmt: skip
