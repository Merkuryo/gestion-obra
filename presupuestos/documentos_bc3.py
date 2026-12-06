"""Importar el BC3 del cliente a la versión abierta de un presupuesto. Comparte con el PDF y el
Excel (presupuestos/documentos.py) la revisión, la importación y el deshacer; no tiene pasos
previos: el BC3 trae el árbol, así que se lee al subirlo (en la misma petición, hasta `MAX_MB`)
y pasa directamente a la revisión (`importadores.bc3_cliente`).

Al importar, se puede guardar también como banco externo (con sus descompuestos), que no
forman parte del presupuesto.
"""

from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction

from importadores import bc3_cliente

from . import documentos, servicios
from .models import DocumentoCliente

MAX_MB = 20


def subir(version, fichero, actor, *, modo=DocumentoCliente.ANADIR) -> DocumentoCliente:
    """Lee el BC3 y lo deja en la revisión. ValidationError si no se puede leer o es un banco de
    precios."""
    contenido = fichero.read()
    fichero.seek(0)
    try:
        lectura, descompuestos = bc3_cliente.leer(contenido)
    except (bc3_cliente.Bc3Ilegible, bc3_cliente.NoEsPresupuesto) as error:
        raise ValidationError(str(error)) from error
    with transaction.atomic():
        version = servicios._bloquear(version)
        documentos._limpiar_antiguos()
        datos = {**lectura.como_dict(), "descompuestos": descompuestos}
        documento = DocumentoCliente(
            version=version, formato=DocumentoCliente.BC3, nombre=Path(fichero.name).name[:255],
            tamano=fichero.size, estado=DocumentoCliente.REVISAR, paso=DocumentoCliente.PARTIDAS,
            progreso=100, lectura=datos, modo=modo, creado_por=actor, modificado_por=actor,
        )  # fmt: skip
        documento.original.save(f"cliente-{version.presupuesto.numero}.bc3", fichero, save=False)
        documento._change_reason = "Subido"
        documento.save()
    return documento
