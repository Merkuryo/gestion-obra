"""Numeración, alta, condiciones heredables y árbol de capítulos y líneas."""

import threading
from datetime import date
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.db import connection

from condiciones.servicios import condiciones_efectivas, normalizar_dias_fijos, resolver_condicion
from presupuestos import servicios
from presupuestos.models import Capitulo, ContadorDiario, Linea, Presupuesto, Version

# ── Numeración ─────────────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_numeracion_del_dia():
    dia = date(2026, 10, 13)
    numeros = [servicios.numerar_presupuesto(dia) for _ in range(3)]
    assert numeros == ["20261013", "20261013-1", "20261013-2"]
    assert servicios.numerar_presupuesto(date(2026, 10, 14)) == "20261014"
    assert ContadorDiario.objects.get(fecha=dia).ultimo == 3


def _en_otro_hilo(funcion):
    """Ejecuta `funcion` en un hilo con su propia conexión (fuera de la transacción del test,
    como otra petición)."""
    resultado = {}

    def ejecutar():
        try:
            resultado["valor"] = funcion()
        except Exception as error:  # noqa: BLE001
            resultado["error"] = error
        finally:
            connection.close()

    hilo = threading.Thread(target=ejecutar)
    hilo.start()
    hilo.join()
    if "error" in resultado:
        raise resultado["error"]
    return resultado.get("valor")


@pytest.mark.django_db
def test_numeracion_concurrente_veinte_a_la_vez():
    """20 altas a la vez, cada una en su conexión: 20 números distintos y seguidos. Cada hilo
    confirma su transacción (como una petición real), así que al final se limpia a mano."""
    dia = date(2026, 11, 30)
    numeros, errores = [], []
    salida = threading.Barrier(20)

    def numerar():
        try:
            salida.wait()
            numeros.append(servicios.numerar_presupuesto(dia))
        except Exception as error:  # noqa: BLE001
            errores.append(error)
        finally:
            connection.close()

    try:
        hilos = [threading.Thread(target=numerar) for _ in range(20)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        assert errores == []
        assert len(numeros) == 20 and len(set(numeros)) == 20
        assert sorted(numeros, key=lambda n: int(n.partition("-")[2] or 0)) == (
            ["20261130"] + [f"20261130-{n}" for n in range(1, 20)]
        )
    finally:
        _en_otro_hilo(lambda: ContadorDiario.objects.filter(fecha=dia).delete())


# ── Alta ───────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_alta_copia_los_valores_de_la_empresa(empresa, nuevo_presupuesto):
    empresa.validez_dias_defecto = 45
    empresa.pct_financiero_defecto = D("1.50")
    empresa.tipo_iva = 10
    empresa.save()
    p = nuevo_presupuesto()
    assert (p.estado, p.validez_dias, p.pct_financiero) == ("borrador", 45, D("1.50"))
    assert p.tipo_iva == 10
    assert nuevo_presupuesto(tipo_iva=4).tipo_iva == 4
    assert p.numero and p.versiones.count() == 1
    assert (p.version_actual.numero, p.version_actual.estado, str(p.version_actual)) == (
        1, "abierta", p.numero)  # fmt: skip
    # Cambiar la empresa después no cambia el presupuesto
    empresa.validez_dias_defecto = 15
    empresa.save()
    p.refresh_from_db()
    assert p.validez_dias == 45


@pytest.mark.django_db
def test_alta_pide_tipo_y_cliente(empresa, nuevo_presupuesto, nuevo_tercero):
    with pytest.raises(ValidationError, match="estudio o una obra en firme"):
        nuevo_presupuesto(tipo="")
    proveedor = nuevo_tercero("Maderas Sur SL", es_cliente=False, es_proveedor=True)
    with pytest.raises(ValidationError, match="papel de cliente"):
        nuevo_presupuesto(cliente=proveedor)


# ── Condiciones heredables ─────────────────────────────────────────────────────


@pytest.mark.django_db
def test_resolver_condicion_obra_cliente_empresa(empresa, nuevo_presupuesto, cliente):
    empresa.forma_pago = "transferencia"
    empresa.plazo_pago_dias = 60
    empresa.save()
    p = nuevo_presupuesto()
    # Todo heredado de la empresa
    assert resolver_condicion(p, "forma_pago") == ("transferencia", "empresa")
    assert resolver_condicion(p, "regimen_iva") == ("isp", "empresa")  # ISP por defecto
    assert resolver_condicion(p, "orden_retencion_iva") == ("base", "empresa")
    assert resolver_condicion(p, "pct_retencion_garantia") == (None, "")  # sin definir
    # Condición especial del cliente
    cliente.forma_pago = "confirming"
    cliente.pct_retencion_garantia = D("5.00")
    cliente.save()
    p.refresh_from_db()
    assert resolver_condicion(p, "forma_pago") == ("confirming", "cliente")
    assert resolver_condicion(cliente, "forma_pago") == ("confirming", "cliente")
    assert resolver_condicion(p, "pct_retencion_garantia") == (D("5.00"), "cliente")
    # Condición especial de la obra prevista
    p.forma_pago = "pagare"
    p.plazo_pago_dias = 90
    p.save()
    assert resolver_condicion(p, "forma_pago") == ("pagare", "obra")
    # Cambiar el cliente no toca la condición especial de la obra
    cliente.forma_pago = "recibo"
    cliente.save()
    p.refresh_from_db()
    assert resolver_condicion(p, "forma_pago") == ("pagare", "obra")
    efectivas = {c.campo: c for c in condiciones_efectivas(p)}
    assert efectivas["plazo_pago_dias"].texto == "90 días"
    assert efectivas["plazo_pago_dias"].texto_origen == "especial de la obra"
    assert (
        "Supera el plazo máximo de pago configurado (60 días)" in efectivas["plazo_pago_dias"].aviso
    )
    assert efectivas["pct_retencion_garantia"].texto == "5 %"
    assert efectivas["forma_pago"].texto == "Pagaré"
    with pytest.raises(ValueError):
        resolver_condicion(p, "no_existe")


def test_dias_de_pago_fijos():
    assert normalizar_dias_fijos("25 y 10") == "10,25"
    assert normalizar_dias_fijos("10, 25, 10") == "10,25"
    assert normalizar_dias_fijos("Ninguno") == "ninguno"
    assert normalizar_dias_fijos("") == ""
    with pytest.raises(ValueError, match="del 1 al 31"):
        normalizar_dias_fijos("10, 40")


# ── Árbol de capítulos y líneas ────────────────────────────────────────────────


def _forma(version):
    """El árbol como texto: «C1[L1,C2[L2]]»."""

    def texto(nodos):
        partes = []
        for n in nodos:
            nombre = n.objeto.codigo or n.objeto.pk
            partes.append(f"{nombre}[{texto(n.hijos)}]" if n.es_capitulo else str(nombre))
        return ",".join(partes)

    return texto(servicios.arbol(version))


@pytest.mark.django_db
def test_arbol_anadir_mover_sangrar_sacar_borrar(version, gerente):
    c1 = servicios.nuevo_capitulo(version, gerente, codigo="C1", titulo="Albañilería")
    l1 = servicios.nueva_linea(version, gerente, dentro_de=c1, codigo="L1", resumen="Tabique")
    l2 = servicios.nueva_linea(version, gerente, dentro_de=c1, codigo="L2", resumen="Enlucido")
    c2 = servicios.nuevo_capitulo(version, gerente, codigo="C2", titulo="Pintura")
    l3 = servicios.nueva_linea(version, gerente, despues_de=l1, codigo="L3", resumen="Rozas")
    assert _forma(version) == "C1[L1,L3,L2],C2[]"
    servicios.mover(l2, "arriba", gerente)
    assert _forma(version) == "C1[L1,L2,L3],C2[]"
    with pytest.raises(ValidationError, match="primero"):
        servicios.mover(Linea.objects.get(pk=l1.pk), "arriba", gerente)
    # Sangrar: dentro del capítulo de encima; si encima hay una línea, no se puede
    with pytest.raises(ValidationError, match="encima tiene que haber un capítulo"):
        servicios.sangrar(Linea.objects.get(pk=l2.pk), gerente)
    servicios.sangrar(Capitulo.objects.get(pk=c2.pk), gerente)
    assert _forma(version) == "C1[L1,L2,L3,C2[]]"
    servicios.mover(Capitulo.objects.get(pk=c2.pk), "arriba", gerente)
    assert _forma(version) == "C1[L1,L2,C2[],L3]"
    servicios.sangrar(Linea.objects.get(pk=l3.pk), gerente)
    assert _forma(version) == "C1[L1,L2,C2[L3]]"
    # Sacar: queda detrás de su capítulo
    servicios.sacar(Linea.objects.get(pk=l3.pk), gerente)
    assert _forma(version) == "C1[L1,L2,C2[],L3]"
    servicios.sacar(Capitulo.objects.get(pk=c2.pk), gerente)
    assert _forma(version) == "C1[L1,L2,L3],C2[]"
    with pytest.raises(ValidationError, match="primer nivel"):
        servicios.sacar(Capitulo.objects.get(pk=c2.pk), gerente)
    # Borrar un capítulo se lleva lo de dentro
    servicios.borrar(Capitulo.objects.get(pk=c1.pk), gerente)
    assert _forma(version) == "C2[]" and not Linea.objects.filter(version=version).exists()
    assert Linea.history.filter(id=l1.pk, history_type="-").exists()


@pytest.mark.django_db
def test_lineas_unidad_clase_y_descripcion_original(version, gerente):
    linea = servicios.nueva_linea(
        version, gerente, codigo="01.01", unidad="M2", resumen="Tabique",
        descripcion_original="Texto del cliente", medicion_cliente=D("12.5"),
    )  # fmt: skip
    assert linea.unidad == "m²" and linea.clase == "incluida"
    linea.descripcion_original = "Otro texto"
    linea.descripcion_trabajo = "Tabique de ladrillo"
    linea.unidad = "M.L."
    linea.clase = Linea.EXCLUIDA
    linea.motivo = "Lo hace otro gremio"
    servicios.guardar_linea(linea, gerente)
    linea.refresh_from_db()
    assert linea.descripcion_original == "Texto del cliente"  # intocable
    assert (linea.unidad, linea.clase) == ("ml", "excluida")
    assert linea.descripcion_trabajo == "Tabique de ladrillo"
    linea.clase = "rara"
    with pytest.raises(ValidationError):
        servicios.guardar_linea(linea, gerente)


@pytest.mark.django_db
def test_linea_desde_el_banco_avisa_si_la_unidad_no_coincide(version, gerente):
    from catalogos import servicios as catalogos
    from catalogos.models import Partida

    partida = Partida.objects.create(banco=catalogos.banco_propio(), codigo="P-1", unidad="m²",
                                     resumen="Pintura plástica", texto="Dos manos")  # fmt: skip
    linea = servicios.nueva_linea(version, gerente, unidad="ml")
    guardada = servicios.guardar_linea(linea, gerente, partida=partida)
    linea.refresh_from_db()
    assert (linea.resumen, linea.descripcion_trabajo) == ("Pintura plástica", "Dos manos")
    assert linea.origen == "banco" and linea.partida_banco == partida
    assert "va en m² y la línea en ml" in guardada.aviso
    otra = servicios.nueva_linea(version, gerente)
    assert servicios.guardar_linea(otra, gerente, partida=partida).aviso == ""
    otra.refresh_from_db()
    assert otra.unidad == "m²"


@pytest.mark.django_db
def test_version_cerrada_no_se_toca(version, gerente):
    linea = servicios.nueva_linea(version, gerente)
    Version.objects.filter(pk=version.pk).update(estado=Version.ENVIADA)
    acciones = [
        lambda: servicios.nueva_linea(version, gerente),
        lambda: servicios.borrar(Linea.objects.get(pk=linea.pk), gerente),
        lambda: servicios.mover(Linea.objects.get(pk=linea.pk), "abajo", gerente),
    ]
    for accion in acciones:
        with pytest.raises(ValidationError, match="está enviada"):
            accion()


@pytest.mark.django_db
def test_terceros_con_presupuestos_no_se_eliminan(nuevo_presupuesto, cliente, nuevo_contacto):
    contacto = nuevo_contacto("Ana Ruiz", tercero=cliente)
    assert not contacto.tiene_documentos()
    nuevo_presupuesto(contacto=contacto)
    assert cliente.tiene_documentos() and contacto.tiene_documentos()


@pytest.mark.django_db
def test_cabecera_asigna_el_contacto_sin_empresa(nuevo_presupuesto, cliente, nuevo_contacto,
                                                 nuevo_tercero, gerente):  # fmt: skip
    p = nuevo_presupuesto()
    libre = nuevo_contacto("Luis Gil")
    p.contacto = libre
    servicios.guardar_cabecera(p, gerente, asignar_contacto=True)
    libre.refresh_from_db()
    assert libre.tercero == cliente
    otra = nuevo_tercero("Reformas Peñalara", es_cliente=True)
    p.contacto = nuevo_contacto("Eva Sanz", tercero=otra)
    with pytest.raises(ValidationError, match="otra empresa"):
        servicios.guardar_cabecera(p, gerente)
    assert Presupuesto.objects.count() == 1
