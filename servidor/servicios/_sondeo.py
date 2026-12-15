"""Sondeo periódico de un estado que se difunde a las tablets solo cuando cambia."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from servidor.despachador import Centro, Conexion

log = logging.getLogger(__name__)

# Segundos máximos para una lectura: si un servicio se cuelga, no debe congelar a nadie más.
LIMITE_LECTURA = 5.0


class Sondeo:
    """Lee un estado cada `intervalo` segundos (solo si hay tablets conectadas) y lo difunde si cambió."""

    def __init__(
        self, centro: Centro, tipo: str, leer: Callable[[], Awaitable[dict[str, Any]]], intervalo: float = 1.0
    ) -> None:
        """
        inputs:
        ----------
        centro (Centro): conexiones activas.
        tipo (str): tipo del mensaje que se difunde (ej. "audio.estado").
        leer (Callable[[], Awaitable[dict[str, Any]]]): corrutina que obtiene el estado actual.
        intervalo (float): segundos entre lecturas.

        outputs
        ----------
        None
        """
        self.centro = centro
        self.tipo = tipo
        self.leer = leer
        self.intervalo = intervalo
        self.ultimo: dict[str, Any] | None = None
        self._fallos_seguidos = 0

    async def refrescar(self) -> None:
        """
        Lee el estado ahora y lo difunde si es distinto del último enviado.

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        estado = await asyncio.wait_for(self.leer(), timeout=LIMITE_LECTURA)
        if estado != self.ultimo:
            self.ultimo = estado
            await self.centro.difundir(self.tipo, estado)

    async def tarea(self) -> None:
        """
        Bucle para `nucleo.tareas`. Un error se registra (sin inundar el log) y el bucle sigue.

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: corre hasta que se cancela al apagar el servidor.
        """
        while True:
            if len(self.centro):
                try:
                    await self.refrescar()
                    self._fallos_seguidos = 0
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - un fallo no debe matar el sondeo
                    self._fallos_seguidos += 1
                    if self._fallos_seguidos in (1, 10) or self._fallos_seguidos % 300 == 0:
                        log.exception("Fallo al leer '%s' (%d seguidos)", self.tipo, self._fallos_seguidos)
            await asyncio.sleep(self.intervalo)

    async def al_conectar(self, conexion: Conexion) -> None:
        """
        Manda el estado a una tablet recién conectada, para que no espere al siguiente cambio.

        inputs:
        ----------
        conexion (Conexion): tablet nueva.

        outputs
        ----------
        None
        """
        try:
            self.ultimo = await asyncio.wait_for(self.leer(), timeout=LIMITE_LECTURA)
        except Exception:  # noqa: BLE001 - incluye TimeoutError: la tablet sigue sin este estado
            log.exception("Fallo al leer '%s' para una tablet nueva", self.tipo)
            return
        await conexion.enviar(self.tipo, self.ultimo)
