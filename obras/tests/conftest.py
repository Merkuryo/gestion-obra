import pytest

from presupuestos.tests.conftest import cliente, nuevo_presupuesto  # noqa: F401


@pytest.fixture(autouse=True)
def coste_hora(monkeypatch):
    from decimal import Decimal

    from presupuestos import valoracion

    monkeypatch.setattr(valoracion, "coste_hora_vigente",
                        lambda: (Decimal("23.6250"), "calculado"))  # fmt: skip
