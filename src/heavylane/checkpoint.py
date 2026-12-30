"""Punto de falla vacío. Producción no lo observa; el lanzador de tests lo reemplaza."""


def checkpoint(name: str) -> None:
    """No hace nada. El nombre identifica el punto para las pruebas de caída."""
    del name
