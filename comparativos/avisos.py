"""Avisos sobre un tercero al compararlo o adjudicarle: su evaluación media por debajo del
umbral de la empresa (evaluaciones/servicios.py)."""


def de_tercero(tercero) -> list[str]:
    from evaluaciones.servicios import aviso

    texto = aviso(tercero)
    return [texto] if texto else []
