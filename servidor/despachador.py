"""Registro acción → función, y conexiones activas para mandar avisos a la tablet."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import WebSocket

log = logging.getLogger(__name__)

Datos = dict[str, Any]


class Conexion:
    """Una tablet conectada al WebSocket principal."""

    def __init__(self, websocket: WebSocket, ip: str | None) -> None:
        """
        inputs:
        ----------
        websocket (WebSocket): socket ya aceptado y autenticado.
        ip (str | None): IP del cliente, para el log.

        outputs
        ----------
        None
        """
        self.websocket = websocket
        self.ip = ip
        self._candado = asyncio.Lock()

    async def enviar(self, tipo: str, datos: Datos | None = None) -> None:
        """
        Manda un mensaje `{"tipo", "datos"}` a esta tablet. El candado evita mezclar envíos simultáneos.

        inputs:
        ----------
        tipo (str): tipo de mensaje (ej. "pong", "aviso").
        datos (Datos | None): contenido; None manda un diccionario vacío.

        outputs
        ----------
        None
        """
        async with self._candado:
            await self.websocket.send_json({"tipo": tipo, "datos": datos or {}})


Manejador = Callable[[Datos, Conexion], Awaitable[None] | None]


class AccionDesconocida(Exception):
    """La tablet pidió una acción que ningún servicio registró."""


class Despachador:
    """Asocia cada tipo de mensaje (ej. "media.play") con la función del servicio que lo atiende."""

    def __init__(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        self._acciones: dict[str, Manejador] = {}

    def registrar(self, tipo: str, manejador: Manejador) -> None:
        """
        Registra una acción. Dos servicios no pueden registrar el mismo tipo.

        inputs:
        ----------
        tipo (str): nombre de la acción, con prefijo del servicio (ej. "media.play").
        manejador (Manejador): función (síncrona o async) que recibe (datos, conexion).

        outputs
        ----------
        None
        """
        if tipo in self._acciones:
            raise ValueError(f"La acción '{tipo}' ya está registrada")
        self._acciones[tipo] = manejador

    def accion(self, tipo: str) -> Callable[[Manejador], Manejador]:
        """
        Versión decorador de `registrar`.

        inputs:
        ----------
        tipo (str): nombre de la acción.

        outputs
        ----------
        Callable[[Manejador], Manejador]: decorador que registra y devuelve la función intacta.
        """

        def decorar(manejador: Manejador) -> Manejador:
            self.registrar(tipo, manejador)
            return manejador

        return decorar

    @property
    def tipos(self) -> list[str]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        list[str]: acciones registradas, en orden alfabético.
        """
        return sorted(self._acciones)

    async def despachar(self, tipo: str, datos: Datos, conexion: Conexion) -> None:
        """
        Ejecuta la acción pedida por la tablet.

        inputs:
        ----------
        tipo (str): acción pedida.
        datos (Datos): parámetros de la acción.
        conexion (Conexion): tablet que la pidió, para poder responderle.

        outputs
        ----------
        None: lanza AccionDesconocida si nadie registró `tipo`.
        """
        manejador = self._acciones.get(tipo)
        if manejador is None:
            raise AccionDesconocida(tipo)
        resultado = manejador(datos, conexion)
        if inspect.isawaitable(resultado):
            await resultado


class Centro:
    """Conexiones activas, para difundir estado y avisos a todas las tablets."""

    def __init__(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        self._conexiones: set[Conexion] = set()

    def agregar(self, conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién autenticada.

        outputs
        ----------
        None
        """
        self._conexiones.add(conexion)

    def quitar(self, conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet que se desconectó.

        outputs
        ----------
        None
        """
        self._conexiones.discard(conexion)

    def __len__(self) -> int:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        int: número de tablets conectadas.
        """
        return len(self._conexiones)

    async def difundir(self, tipo: str, datos: Datos | None = None) -> None:
        """
        Manda un mensaje a todas las tablets. Una conexión que falla no detiene a las demás.

        inputs:
        ----------
        tipo (str): tipo de mensaje.
        datos (Datos | None): contenido.

        outputs
        ----------
        None
        """
        for conexion in list(self._conexiones):
            try:
                await conexion.enviar(tipo, datos)
            except Exception:  # noqa: BLE001 - una tablet caída no debe tumbar la difusión
                log.debug("No se pudo enviar '%s' a %s", tipo, conexion.ip, exc_info=True)
