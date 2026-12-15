"""Fixtures compartidas."""

from __future__ import annotations

from typing import Any

import pytest

from servidor.config import Config, validar_config

TOKEN_PRUEBA = "0123456789abcdef01234567"


def datos_config(**servidor: Any) -> dict[str, Any]:
    """
    Arma un diccionario de config mínimo y válido, con cambios opcionales en `servidor`.

    inputs:
    ----------
    **servidor (Any): claves de la sección servidor a sobrescribir.

    outputs
    ----------
    dict[str, Any]: datos listos para validar_config.
    """
    base: dict[str, Any] = {
        "puerto": 8765,
        "interfaces": ["127.0.0.1"],
        "token": TOKEN_PRUEBA,
        "ips_permitidas": ["127.0.0.1"],
    }
    base.update(servidor)
    # Sin consultas a internet durante las pruebas.
    return {"servidor": base, "clima": {"habilitado": False}}


@pytest.fixture
def config() -> Config:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    Config: configuración válida que solo permite 127.0.0.1.
    """
    return validar_config(datos_config())
