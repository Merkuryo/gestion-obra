"""Pantallas de compras: pedidos por obra con sus albaranes y el cuadre a tres bandas, facturas
del proveedor contra albaranes, y artículos con sus tarifas. La lógica está en servicios.py."""

import datetime
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.numeros import numero_o_none
from core.permisos import ConPermiso, puede, solo_asignadas
from obras.models import Obra
from terceros.models import Tercero

from . import servicios
from .formularios import ArchivoForm, ArticuloForm, LineaPedidoForm, TarifaForm
from .models import (
    PARTE_BANCO,
    PARTE_COMPRAS,
    PARTE_FACTURAS,
    Albaran,
    Articulo,
    FacturaProveedor,
    LineaPedido,
    PedidoCompra,
    TarifaProveedor,
)

MIGAS = [("Compras", "/compras/")]


def _avisar(request, error):
    messages.warning(request, " ".join(error.messages))


def _fecha(texto):
    try:
        return datetime.date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def _pagina(request, plantilla, contexto):
    """Las páginas del módulo, con lo que necesita su menú."""
    contexto.setdefault("ve_facturas", puede(request.user, PARTE_FACTURAS, "ver"))
    contexto.setdefault("ve_articulos", puede(request.user, PARTE_BANCO, "ver"))
    return render(request, plantilla, contexto)


def _pedidos_visibles(usuario):
    consulta = PedidoCompra.objects.select_related("obra", "proveedor")
    if solo_asignadas(usuario, PARTE_COMPRAS):
        consulta = consulta.filter(obra__asignados=usuario)
    return consulta


def _obras_para_comprar(usuario):
    obras = Obra.objects.filter(estado__in=servicios.ESTADOS_OBRA_ABIERTA).order_by("codigo")
    if solo_asignadas(usuario, PARTE_COMPRAS, "editar"):
        obras = obras.filter(asignados=usuario)
    return obras


def _proveedores():
    return Tercero.objects.filter(es_proveedor=True, activo=True).order_by("razon_social")


# ── Pedidos ────────────────────────────────────────────────────────────────────


class Pedidos(ConPermiso, View):
    modulo = PARTE_COMPRAS

    def get(self, request):
        usuario = request.user
        pedidos = _pedidos_visibles(usuario).prefetch_related("lineas")
        estado = request.GET.get("estado", "")
        if estado in dict(PedidoCompra.ESTADOS):
            pedidos = pedidos.filter(estado=estado)
        else:
            estado = ""
        q = request.GET.get("q", "").strip()
        if q:
            pedidos = pedidos.filter(Q(numero__icontains=q) | Q(obra__codigo__icontains=q)
                                     | Q(obra__nombre__icontains=q)
                                     | Q(proveedor__razon_social__icontains=q))  # fmt: skip
        pedidos = list(pedidos.order_by("-fecha", "-pk")[:300])
        for pedido in pedidos:
            pedido.ve_importes = puede(usuario, PARTE_COMPRAS, "ver_importes", pedido.obra)
            pedido.total = sum((linea.importe for linea in pedido.lineas.all()), Decimal("0"))
        return _pagina(request, "compras/pedidos.html", {
            "pedidos": pedidos, "estados": PedidoCompra.ESTADOS, "estado": estado, "q": q,
            "crea": puede(usuario, PARTE_COMPRAS, "editar"),
            "migas": [("Compras", "")],
        })  # fmt: skip


class NuevoPedido(ConPermiso, View):
    modulo = PARTE_COMPRAS
    metodos_escritura = ()

    def _pintar(self, request, datos, errores=()):
        return _pagina(request, "compras/pedido_nuevo.html", {
            "obras": _obras_para_comprar(request.user), "proveedores": _proveedores(),
            "datos": datos, "errores": errores, "hoy": datetime.date.today(),
            "migas": [*MIGAS, ("Pedido nuevo", "")],
        })  # fmt: skip

    def get(self, request):
        if not puede(request.user, PARTE_COMPRAS, "editar"):
            raise PermissionDenied
        return self._pintar(request, request.GET)

    def post(self, request):
        datos = request.POST
        obra = _obras_para_comprar(request.user).filter(pk=datos.get("obra") or 0).first()
        proveedor = _proveedores().filter(pk=datos.get("proveedor") or 0).first()
        if obra is None or proveedor is None:
            return self._pintar(request, datos, ["Elige la obra y el proveedor."])
        try:
            pedido = servicios.crear_pedido(
                obra, proveedor, request.user, _fecha(datos.get("fecha")), datos.get("notas", "")
            )
        except ValidationError as error:
            return self._pintar(request, datos, error.messages)
        if datos.get("entrega_prevista"):
            pedido.entrega_prevista = _fecha(datos.get("entrega_prevista"))
            pedido.save(update_fields=["entrega_prevista"])
        messages.success(request, "Pedido en borrador: añade sus líneas y envíalo.")
        return redirect("compras:pedido", pk=pedido.pk)


def _pedido(request, pk):
    pedido = get_object_or_404(PedidoCompra.objects.select_related("obra", "proveedor"), pk=pk)
    if not puede(request.user, PARTE_COMPRAS, "ver", pedido.obra):
        raise Http404
    return pedido


class FichaPedido(ConPermiso, View):
    modulo = PARTE_COMPRAS

    def get(self, request, pk, form_linea=None):
        pedido = _pedido(request, pk)
        usuario, obra = request.user, pedido.obra
        edita = puede(usuario, PARTE_COMPRAS, "editar", obra)
        recibe = puede(usuario, PARTE_COMPRAS, "crear", obra)
        if form_linea is None and edita and pedido.editable:
            form_linea = LineaPedidoForm(obra=obra, usuario=usuario)
        filas = servicios.cuadre(pedido)
        ve_importes = puede(usuario, PARTE_COMPRAS, "ver_importes", obra)
        return _pagina(request, "compras/pedido.html", {
            "pedido": pedido, "obra": obra, "filas": filas,
            "total": sum((f.linea.importe for f in filas), Decimal("0")),
            "diferencias": [d for f in filas for d in f.diferencias],
            "albaranes": pedido.albaranes.prefetch_related("lineas__linea_pedido",
                                                           "lineas__facturadas"),
            "form_linea": form_linea, "edita": edita, "recibe": recibe,
            "ve_importes": ve_importes,
            "recibe_ahora": recibe and pedido.estado in (PedidoCompra.ENVIADO,
                                                         PedidoCompra.PARCIAL),
            "hoy": datetime.date.today(), "form_archivo": ArchivoForm(usuario=usuario),
            "migas": [*MIGAS, (str(obra), reverse("obras:obra", args=[obra.pk])
                               + "?pestana=compras"), (pedido.numero or "Pedido en borrador", "")],
        })  # fmt: skip


class AccionPedido(ConPermiso, View):
    modulo = PARTE_COMPRAS
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk, accion):
        pedido = _pedido(request, pk)
        datos, usuario = request.POST, request.user
        try:
            if accion == "linea":
                if not puede(usuario, PARTE_COMPRAS, "editar", pedido.obra):
                    raise PermissionDenied
                form = LineaPedidoForm(datos, obra=pedido.obra, usuario=usuario,
                                       instance=LineaPedido(pedido=pedido))  # fmt: skip
                if not form.is_valid():
                    return FichaPedido().get(request, pk, form_linea=form)
                servicios.guardar_linea(pedido, form.instance, usuario)
                messages.success(request, "Línea añadida.")
            elif accion == "quitar":
                linea = get_object_or_404(LineaPedido, pk=datos.get("linea") or 0, pedido=pedido)
                servicios.quitar_linea(linea, usuario)
                messages.success(request, "Línea quitada.")
            elif accion == "enviar":
                pedido = servicios.enviar(pedido, usuario)
                messages.success(request, f"Pedido enviado: {pedido.numero}.")
            elif accion == "anular":
                servicios.anular(pedido, usuario, datos.get("motivo", ""))
                messages.success(request, "Pedido anulado.")
            elif accion == "cerrar":
                servicios.cerrar(pedido, usuario)
                messages.success(request, "Pedido cerrado: no se espera recibir más.")
            elif accion == "albaran":
                cantidades = {}
                for linea in pedido.lineas.all():
                    texto = datos.get(f"recibido-{linea.pk}", "").strip()
                    if texto:
                        valor = numero_o_none(texto)
                        if valor is None:
                            raise ValidationError(f"Cantidad sin entender en «{linea}».")
                        cantidades[linea.pk] = valor
                fecha = _fecha(datos.get("fecha"))
                if fecha is None:
                    raise ValidationError("Escribe la fecha del albarán.")
                _, avisos = servicios.registrar_albaran(
                    pedido, datos.get("numero", ""), fecha, cantidades, usuario,
                    datos.get("notas", ""), request.FILES.get("archivo"))  # fmt: skip
                messages.success(request, "Albarán registrado.")
                for aviso in avisos:
                    messages.warning(request, aviso)
            else:
                raise Http404
        except ValidationError as error:
            _avisar(request, error)
        return redirect("compras:pedido", pk=pk)


def _albaran(request, pk):
    albaran = get_object_or_404(Albaran.objects.select_related("pedido__obra"), pk=pk)
    if not puede(request.user, PARTE_COMPRAS, "ver", albaran.pedido.obra):
        raise Http404
    return albaran


class BorrarAlbaran(ConPermiso, View):
    modulo = PARTE_COMPRAS
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk):
        albaran = _albaran(request, pk)
        try:
            servicios.borrar_albaran(albaran, request.user)
            messages.success(request, "Albarán borrado.")
        except ValidationError as error:
            _avisar(request, error)
        return redirect("compras:pedido", pk=albaran.pedido_id)


class ArchivoAlbaran(ConPermiso, View):
    modulo = PARTE_COMPRAS

    def get(self, request, pk):
        albaran = _albaran(request, pk)
        if not albaran.archivo:
            raise Http404
        return FileResponse(albaran.archivo.open("rb"), as_attachment=False,
                            filename=albaran.archivo.name.rsplit("/", 1)[-1])  # fmt: skip


# ── Facturas del proveedor ─────────────────────────────────────────────────────


class Facturas(ConPermiso, View):
    modulo = PARTE_FACTURAS

    def get(self, request):
        facturas = FacturaProveedor.objects.select_related("proveedor")
        estado = request.GET.get("estado", "")
        if estado in dict(FacturaProveedor.ESTADOS):
            facturas = facturas.filter(estado=estado)
        else:
            estado = ""
        q = request.GET.get("q", "").strip()
        if q:
            facturas = facturas.filter(Q(numero__icontains=q)
                                       | Q(proveedor__razon_social__icontains=q))  # fmt: skip
        return _pagina(request, "compras/facturas.html", {
            "facturas": facturas.order_by("-fecha", "-pk")[:300], "estado": estado, "q": q,
            "estados": FacturaProveedor.ESTADOS,
            "crea": puede(request.user, PARTE_FACTURAS, "crear"),
            "ve_importes": puede(request.user, PARTE_FACTURAS, "ver_importes"),
            "migas": [*MIGAS, ("Facturas de proveedor", "")],
        })  # fmt: skip


class NuevaFactura(ConPermiso, View):
    modulo = PARTE_FACTURAS
    metodos_escritura = ()

    def _pintar(self, request, datos, errores=()):
        proveedor = _proveedores().filter(pk=datos.get("proveedor") or 0).first()
        return _pagina(request, "compras/factura_nueva.html", {
            "proveedores": _proveedores(), "proveedor": proveedor, "datos": datos,
            "albaranes": servicios.albaranes_sin_facturar(proveedor) if proveedor else [],
            "elegidos": datos.getlist("albaranes") if hasattr(datos, "getlist") else [],
            "errores": errores, "form_archivo": ArchivoForm(usuario=request.user),
            "migas": [*MIGAS, ("Facturas de proveedor", reverse("compras:facturas")),
                      ("Factura nueva", "")],
        })  # fmt: skip

    def get(self, request):
        if not puede(request.user, PARTE_FACTURAS, "crear"):
            raise PermissionDenied
        return self._pintar(request, request.GET)

    def post(self, request):
        datos = request.POST
        proveedor = _proveedores().filter(pk=datos.get("proveedor") or 0).first()
        if proveedor is None:
            return self._pintar(request, datos, ["Elige el proveedor."])
        albaranes = list(servicios.albaranes_sin_facturar(proveedor).filter(
            pk__in=[p for p in datos.getlist("albaranes") if p.isdigit()]))  # fmt: skip
        fecha = _fecha(datos.get("fecha"))
        pct_iva = numero_o_none(datos.get("pct_iva", "21"))
        if fecha is None or pct_iva is None:
            return self._pintar(request, datos, ["Escribe la fecha y el IVA de la factura."])
        try:
            factura = servicios.registrar_factura(
                proveedor, datos.get("numero", ""), fecha, albaranes, request.user, pct_iva,
                datos.get("notas", ""), request.FILES.get("archivo"))  # fmt: skip
        except ValidationError as error:
            return self._pintar(request, datos, error.messages)
        messages.success(request, "Factura registrada: corrige las líneas con lo que dice.")
        return redirect("compras:factura", pk=factura.pk)


def _factura(pk):
    return get_object_or_404(FacturaProveedor.objects.select_related("proveedor"), pk=pk)


class FichaFactura(ConPermiso, View):
    modulo = PARTE_FACTURAS

    def get(self, request, pk):
        factura = _factura(pk)
        usuario = request.user
        lineas = factura.lineas.select_related("linea_albaran__albaran__pedido__obra",
                                               "linea_albaran__linea_pedido")  # fmt: skip
        for lf in lineas:
            lf.diferencias = servicios._diferencias_linea_factura(lf)
        return _pagina(request, "compras/factura.html", {
            "factura": factura, "lineas": lineas,
            "edita": factura.editable and puede(usuario, PARTE_FACTURAS, "editar"),
            "aprueba": puede(usuario, PARTE_FACTURAS, "aprobar"),
            "paga": factura.estado == FacturaProveedor.CONFORME
            and puede(usuario, PARTE_FACTURAS, "editar"),
            "ve_importes": puede(usuario, PARTE_FACTURAS, "ver_importes"),
            "hoy": datetime.date.today(),
            "migas": [*MIGAS, ("Facturas de proveedor", reverse("compras:facturas")),
                      (str(factura), "")],
        })  # fmt: skip


class AccionFactura(ConPermiso, View):
    modulo = PARTE_FACTURAS
    http_method_names = ["post"]
    metodos_escritura = ()

    def post(self, request, pk, accion):
        factura = _factura(pk)
        datos, usuario = request.POST, request.user
        try:
            if accion == "lineas":
                valores = {}
                for lf in factura.lineas.all():
                    cantidad = numero_o_none(datos.get(f"cantidad-{lf.pk}", ""))
                    precio = numero_o_none(datos.get(f"precio-{lf.pk}", ""))
                    if cantidad is None or precio is None:
                        raise ValidationError("Escribe la cantidad y el precio de cada línea.")
                    valores[lf.pk] = (cantidad, precio)
                pct_iva = numero_o_none(datos.get("pct_iva", ""))
                factura = servicios.guardar_lineas_factura(factura, valores, usuario, pct_iva)
                if factura.estado == FacturaProveedor.CONFORME:
                    messages.success(request, "Factura conforme: cuadra con pedidos y albaranes.")
                else:
                    messages.warning(request, "La factura tiene diferencias con pedidos o "
                                              "albaranes: revísalas.")  # fmt: skip
            elif accion == "aceptar":
                servicios.aceptar_diferencias(factura, usuario, datos.get("motivo", ""))
                messages.success(request, "Diferencias aceptadas: la factura queda conforme.")
            elif accion == "pagada":
                servicios.marcar_pagada(factura, usuario, _fecha(datos.get("fecha")))
                messages.success(request, "Factura marcada como pagada.")
            else:
                raise Http404
        except ValidationError as error:
            _avisar(request, error)
        return redirect("compras:factura", pk=pk)


class ArchivoFactura(ConPermiso, View):
    modulo = PARTE_FACTURAS

    def get(self, request, pk):
        factura = _factura(pk)
        if not factura.archivo:
            raise Http404
        return FileResponse(factura.archivo.open("rb"), as_attachment=False,
                            filename=factura.archivo.name.rsplit("/", 1)[-1])  # fmt: skip


# ── Artículos y tarifas ────────────────────────────────────────────────────────


class Articulos(ConPermiso, View):
    modulo = PARTE_BANCO

    def get(self, request):
        articulos = Articulo.objects.prefetch_related("tarifas__proveedor")
        q = request.GET.get("q", "").strip()
        if q:
            articulos = articulos.filter(Q(codigo__icontains=q) | Q(descripcion__icontains=q))
        if not request.GET.get("todos"):
            articulos = articulos.filter(activo=True)
        hoy = datetime.date.today()
        filas = [(a, servicios.comparar_tarifas(a, hoy)) for a in articulos[:300]]
        return _pagina(request, "compras/articulos.html", {
            "filas": filas, "q": q, "todos": bool(request.GET.get("todos")),
            "edita": puede(request.user, PARTE_BANCO, "editar"),
            "ve_importes": puede(request.user, PARTE_BANCO, "ver_importes"),
            "migas": [*MIGAS, ("Artículos y tarifas", "")],
        })  # fmt: skip


class FichaArticulo(ConPermiso, View):
    modulo = PARTE_BANCO
    metodos_escritura = ()

    def _pintar(self, request, articulo, form, form_tarifa=None):
        usuario = request.user
        edita = puede(usuario, PARTE_BANCO, "editar")
        if form_tarifa is None and edita and articulo.pk:
            form_tarifa = TarifaForm(usuario=usuario, initial={"desde": datetime.date.today()})
        return _pagina(request, "compras/articulo.html", {
            "articulo": articulo, "form": form, "form_tarifa": form_tarifa, "edita": edita,
            "tarifas": articulo.tarifas.select_related("proveedor") if articulo.pk else [],
            "vigentes": servicios.comparar_tarifas(articulo) if articulo.pk else [],
            "ve_importes": puede(usuario, PARTE_BANCO, "ver_importes"),
            "url_lista": reverse("compras:articulos"),
            "migas": [*MIGAS, ("Artículos y tarifas", reverse("compras:articulos")),
                      (str(articulo) if articulo.pk else "Artículo nuevo", "")],
        })  # fmt: skip

    def _articulo(self, pk):
        return get_object_or_404(Articulo, pk=pk) if pk else Articulo()

    def get(self, request, pk=None):
        articulo = self._articulo(pk)
        edita = puede(request.user, PARTE_BANCO, "editar")
        if not articulo.pk and not edita:
            raise PermissionDenied
        form = ArticuloForm(instance=articulo, usuario=request.user, solo_lectura=not edita)
        return self._pintar(request, articulo, form)

    def post(self, request, pk=None):
        articulo = self._articulo(pk)
        if not puede(request.user, PARTE_BANCO, "editar"):
            raise PermissionDenied
        form = ArticuloForm(request.POST, instance=articulo, usuario=request.user)
        if form.is_valid():
            try:
                articulo = servicios.guardar_articulo(form.instance, request.user)
            except ValidationError as error:
                form.add_error(None, error.messages)
            else:
                messages.success(request, "Artículo guardado.")
                return redirect("compras:articulo", pk=articulo.pk)
        return self._pintar(request, articulo, form)


class NuevaTarifa(ConPermiso, View):
    modulo = PARTE_BANCO
    http_method_names = ["post"]

    def post(self, request, pk):
        articulo = get_object_or_404(Articulo, pk=pk)
        form = TarifaForm(request.POST, usuario=request.user,
                          instance=TarifaProveedor(articulo=articulo))  # fmt: skip
        if form.is_valid():
            try:
                servicios.guardar_tarifa(form.instance, request.user)
            except ValidationError as error:
                form.add_error(None, error.messages)
            else:
                messages.success(request, "Tarifa guardada.")
                return redirect("compras:articulo", pk=pk)
        ficha = ArticuloForm(instance=articulo, usuario=request.user)
        return FichaArticulo()._pintar(request, articulo, ficha, form)
