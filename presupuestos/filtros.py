"""Búsqueda y filtros de la lista de presupuestos: combinables, en la dirección (se guardan como
favoritos con su `?…`), con filtros rápidos y agrupación con totales.

`Filtros.desde(GET)` lee y valida los parámetros (lo que no vale se ignora); `aplicar` los
aplica sobre un queryset ya limitado por permisos; `agrupar` reparte el resultado."""

from __future__ import annotations

import datetime
from dataclasses import dataclass, fields
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from core.numeros import numero_o_none

from . import seguimiento
from .models import Linea, Presupuesto, Version

RAPIDOS = {
    "por_seguir": "Ofertas por seguir",
    "firme_sin_respuesta": "Obras en firme sin respuesta",
    "mios": "Mis presupuestos",
    "enviados_mes": "Enviados este mes",
}
AGRUPAR = {
    "cliente": "Cliente",
    "tipo": "Tipo",
    "estado": "Estado",
    "seccion": "Sección",
    "mes": "Mes",
    "responsable": "Responsable",
}
# Donde se busca cada palabra de «Buscar» (sin tildes ni mayúsculas); además, en el texto de
# las partidas de la versión actual
BUSCAR_EN = (
    "numero", "cliente__razon_social", "cliente__nombre_comercial", "obra_prevista_nombre",
    "obra_prevista_poblacion", "contacto__nombre", "responsable__first_name",
    "responsable__last_name", "responsable__username",
)  # fmt: skip


def _fecha(texto):
    try:
        return datetime.date.fromisoformat((texto or "").strip())
    except ValueError:
        return None


def _entero(texto):
    texto = (texto or "").strip()
    return int(texto) if texto.isdigit() else None


@dataclass
class Filtros:
    q: str = ""
    rapido: str = ""
    tipo: str = ""
    estado: str = ""
    cliente: int | None = None
    seccion: int | None = None
    responsable: int | None = None
    contacto: int | None = None
    licitacion: int | None = None
    obra: int | None = None
    poblacion: str = ""
    creado_desde: datetime.date | None = None
    creado_hasta: datetime.date | None = None
    envio_desde: datetime.date | None = None
    envio_hasta: datetime.date | None = None
    seguimiento_desde: datetime.date | None = None
    seguimiento_hasta: datetime.date | None = None
    importe_desde: Decimal | None = None
    importe_hasta: Decimal | None = None
    agrupar: str = ""

    @classmethod
    def desde(cls, datos) -> Filtros:
        g = datos.get
        return cls(
            q=g("q", "").strip(),
            rapido=g("rapido", "") if g("rapido", "") in RAPIDOS else "",
            tipo=g("tipo", "") if g("tipo", "") in dict(Presupuesto.TIPOS) else "",
            estado=g("estado", "") if g("estado", "") in dict(Presupuesto.ESTADOS) else "",
            cliente=_entero(g("cliente")), seccion=_entero(g("seccion")),
            responsable=_entero(g("responsable")), contacto=_entero(g("contacto")),
            licitacion=_entero(g("licitacion")), obra=_entero(g("obra")),
            poblacion=g("poblacion", "").strip(),
            creado_desde=_fecha(g("creado_desde")), creado_hasta=_fecha(g("creado_hasta")),
            envio_desde=_fecha(g("envio_desde")), envio_hasta=_fecha(g("envio_hasta")),
            seguimiento_desde=_fecha(g("seguimiento_desde")),
            seguimiento_hasta=_fecha(g("seguimiento_hasta")),
            importe_desde=numero_o_none(g("importe_desde", "")),
            importe_hasta=numero_o_none(g("importe_hasta", "")),
            agrupar=g("agrupar", "") if g("agrupar", "") in AGRUPAR else "",
        )  # fmt: skip

    @property
    def avanzados(self) -> bool:
        """Si hay algún filtro de los que van plegados en «Más filtros»."""
        sencillos = {"q", "rapido", "tipo", "estado", "cliente", "agrupar"}
        return any(getattr(self, f.name) not in ("", None) for f in fields(self)
                   if f.name not in sencillos)  # fmt: skip

    def aplicar(self, queryset, usuario, ve_importes: bool):
        hoy = timezone.localdate()
        if self.q:
            queryset = buscar(queryset, self.q)
        if self.rapido == "por_seguir":
            queryset = seguimiento.por_seguir(queryset, hoy)
        elif self.rapido == "firme_sin_respuesta":
            queryset = queryset.filter(tipo=Presupuesto.FIRME, estado=Presupuesto.ENVIADO)
        elif self.rapido == "mios":
            queryset = queryset.filter(responsable=usuario)
        elif self.rapido == "enviados_mes":
            inicio = hoy.replace(day=1)
            queryset = queryset.filter(_enviada_entre(inicio, hoy))
        exactos = {
            "tipo": self.tipo, "estado": self.estado, "cliente_id": self.cliente,
            "seccion_id": self.seccion, "responsable_id": self.responsable,
            "contacto_id": self.contacto, "licitacion_id": self.licitacion,
            "obra_id": self.obra,
        }  # fmt: skip
        queryset = queryset.filter(**{k: v for k, v in exactos.items() if v not in ("", None)})
        if self.poblacion:
            queryset = queryset.filter(obra_prevista_poblacion__unaccent__icontains=self.poblacion)
        if self.creado_desde:
            queryset = queryset.filter(fecha__gte=self.creado_desde)
        if self.creado_hasta:
            queryset = queryset.filter(fecha__lte=self.creado_hasta)
        if self.envio_desde or self.envio_hasta:
            queryset = queryset.filter(_enviada_entre(self.envio_desde, self.envio_hasta))
        if self.seguimiento_desde:
            queryset = queryset.filter(fecha_proximo_seguimiento__gte=self.seguimiento_desde)
        if self.seguimiento_hasta:
            queryset = queryset.filter(fecha_proximo_seguimiento__lte=self.seguimiento_hasta)
        # Sin «ver importes» no se filtra por importe (lo que no se ve no se busca)
        if ve_importes and self.importe_desde is not None:
            queryset = queryset.filter(importe_total__gte=self.importe_desde)
        if ve_importes and self.importe_hasta is not None:
            queryset = queryset.filter(importe_total__lte=self.importe_hasta)
        return queryset


def _enviada_entre(desde, hasta):
    """Alguna versión del presupuesto enviada entre esas fechas (incluidas)."""
    versiones = Version.objects.filter(presupuesto=OuterRef("pk"), fecha_envio__isnull=False)
    if desde:
        versiones = versiones.filter(fecha_envio__date__gte=desde)
    if hasta:
        versiones = versiones.filter(fecha_envio__date__lte=hasta)
    return Q(Exists(versiones))


def buscar(queryset, q: str):
    """Cada palabra en alguno de los datos del presupuesto (número, cliente, obra prevista,
    población, contacto, responsable; sin tildes) o en el texto de alguna partida de su versión
    actual (resumen, descripción del cliente o de trabajo) con la búsqueda de texto completo de
    PostgreSQL: en español, sin tildes y por la raíz («ladrillos» encuentra «ladrillo»). Las
    palabras vacías («de», «con»…) no cuentan, salvo que no haya otras."""
    from django.contrib.postgres.search import SearchQuery, SearchVector

    from catalogos.busqueda import CONFIGURACION, _vacias, palabras

    from .models import Version as V

    ultima = (V.objects.filter(presupuesto=OuterRef(OuterRef("pk"))).order_by("-numero")
              .values("pk")[:1])  # fmt: skip
    lista = palabras(q)
    vacias = _vacias(lista)
    utiles = [p for p in lista if p not in vacias] or lista
    texto = SearchVector("resumen", "descripcion_original", "descripcion_trabajo",
                         config=CONFIGURACION)  # fmt: skip
    for palabra in utiles:
        condicion = Q()
        for campo in BUSCAR_EN:
            condicion |= Q(**{f"{campo}__unaccent__icontains": palabra})
        if palabra not in vacias:
            en_partidas = Linea.objects.filter(version=ultima).annotate(texto=texto).filter(
                texto=SearchQuery(palabra, config=CONFIGURACION, search_type="plain"))  # fmt: skip
            condicion |= Q(Exists(en_partidas))
        queryset = queryset.filter(condicion)
    return queryset.distinct()


@dataclass
class Grupo:
    clave: str
    titulo: str
    presupuestos: list  # filas de la lista
    importe: Decimal

    @property
    def num(self) -> int:
        return len(self.presupuestos)


def _clave(presupuesto, agrupar):
    if agrupar == "cliente":
        return str(presupuesto.cliente_id), str(presupuesto.cliente)
    if agrupar == "tipo":
        return presupuesto.tipo, presupuesto.get_tipo_display()
    if agrupar == "estado":
        return presupuesto.estado, presupuesto.get_estado_display()
    if agrupar == "seccion":
        return str(presupuesto.seccion_id or ""), str(presupuesto.seccion or "Sin sección")
    if agrupar == "mes":
        return presupuesto.fecha.strftime("%Y-%m"), presupuesto.fecha.strftime("%m/%Y")
    responsable = presupuesto.responsable
    nombre = (responsable.get_full_name() or responsable.username) if responsable else ""
    return str(presupuesto.responsable_id or ""), nombre or "Sin responsable"


def agrupar(filas, agrupar_por: str) -> list[Grupo]:
    """Las filas de la lista (core.listas: {"objeto": presupuesto, …}) por grupos, cada uno
    con su importe sumado (el importe de la lista: solo lo que cuenta)."""
    grupos: dict[str, Grupo] = {}
    for fila in filas:
        p = fila["objeto"]
        clave, titulo = _clave(p, agrupar_por)
        grupo = grupos.setdefault(clave, Grupo(clave, titulo, [], Decimal("0")))
        grupo.presupuestos.append(fila)
        grupo.importe += getattr(p, "importe_total", None) or Decimal("0")
    if agrupar_por == "mes":  # los meses, del más reciente al más antiguo
        return sorted(grupos.values(), key=lambda g: g.clave, reverse=True)
    return sorted(grupos.values(), key=lambda g: g.titulo.lower())


def kanban(presupuestos) -> list[tuple[str, str, list]]:
    """[(estado, nombre, [presupuestos])] en el orden de los estados, con todas las columnas."""
    columnas = {estado: [] for estado, _ in Presupuesto.ESTADOS}
    for p in presupuestos:
        columnas[p.estado].append(p)
    return [(estado, nombre, columnas[estado]) for estado, nombre in Presupuesto.ESTADOS]
