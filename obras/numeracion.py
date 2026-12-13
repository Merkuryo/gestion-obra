"""Referencias de los documentos de obra, derivadas del código analítico:

    {TIPO}-{cliente}-{obra}[-{sección}][-{subcontrata}][-{orden}]

V (valorada propia), VS (valorada de subcontrata), PF (proforma emitida a una subcontrata),
PR (proforma recibida del cliente). El orden va con dos cifras como mínimo."""


def referencia(tipo: str, obra, seccion=None, subcontrata=None, orden: int | None = None) -> str:
    partes = [tipo]
    if obra.cliente.codigo_cliente:
        partes.append(obra.cliente.codigo_cliente)
    partes.append(obra.codigo)
    if seccion is not None:
        partes.append(seccion.codigo)
    if subcontrata is not None and subcontrata.codigo_subcontrata:
        partes.append(subcontrata.codigo_subcontrata)
    if orden is not None:
        partes.append(f"{orden:02d}")
    return "-".join(partes)
