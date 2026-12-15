"""Pruebas del despachador de acciones."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from servidor.despachador import AccionDesconocida, Despachador


def test_registrar_y_despachar_sincrono_y_async() -> None:
    despachador = Despachador()
    llamadas: list[tuple[str, Any]] = []

    @despachador.accion("demo.sync")
    def sincrona(datos: dict[str, Any], conexion: Any) -> None:
        llamadas.append(("sync", datos["x"]))

    @despachador.accion("demo.async")
    async def asincrona(datos: dict[str, Any], conexion: Any) -> None:
        llamadas.append(("async", datos["x"]))

    asyncio.run(despachador.despachar("demo.sync", {"x": 1}, None))  # type: ignore[arg-type]
    asyncio.run(despachador.despachar("demo.async", {"x": 2}, None))  # type: ignore[arg-type]
    assert llamadas == [("sync", 1), ("async", 2)]
    assert despachador.tipos == ["demo.async", "demo.sync"]


def test_accion_repetida() -> None:
    despachador = Despachador()
    despachador.registrar("a", lambda d, c: None)
    with pytest.raises(ValueError):
        despachador.registrar("a", lambda d, c: None)


def test_accion_desconocida() -> None:
    with pytest.raises(AccionDesconocida):
        asyncio.run(Despachador().despachar("nada", {}, None))  # type: ignore[arg-type]
