"""Registro acción → función, y conexiones activas para mandar avisos a la tablet."""

from __future__ import annotations

import asyncio
import inspect
import logging
import math
from collections.abc import Awaitable, Callable, Collection
from typing import Any

from fastapi import WebSocket

log = logging.getLogger(__name__)

Datos = dict[str, Any]


class DatoInvalido(ValueError):
    """Un parámetro que mandó la tablet no tiene el tipo o valor esperado."""


def leer_numero(datos: Datos, clave: str, minimo: float, maximo: float, defecto: float | None = None) -> float:
    """
    Lee un número de los datos de una acción y lo recorta al rango permitido.

    inputs:
    ----------
    datos (Datos): parámetros recibidos.
    clave (str): nombre del parámetro.
    minimo (float): valor mínimo admitido.
    maximo (float): valor máximo admitido.
    defecto (float | None): valor si falta la clave; None la vuelve obligatoria.

    outputs
    ----------
    float: el número dentro de [minimo, maximo]. Lanza DatoInvalido si no es un número finito.
    """
    valor = datos.get(clave, defecto)
    if isinstance(valor, bool) or not isinstance(valor, int | float) or not math.isfinite(valor):
        raise DatoInvalido(f"'{clave}' debe ser un número")
    return min(max(float(valor), minimo), maximo)


def leer_texto(datos: Datos, clave: str, largo_maximo: int) -> str:
    """
    Lee un texto obligatorio con largo acotado.

    inputs:
    ----------
    datos (Datos): parámetros recibidos.
    clave (str): nombre del parámetro.
    largo_maximo (int): caracteres máximos.

    outputs
    ----------
    str: el texto. Lanza DatoInvalido si falta, no es texto o es demasiado largo.
    """
    valor = datos.get(clave)
    if not isinstance(valor, str):
        raise DatoInvalido(f"'{clave}' debe ser texto")
    if len(valor) > largo_maximo:
        raise DatoInvalido(f"'{clave}' es demasiado largo (máx. {largo_maximo})")
    return valor


def leer_opcion(datos: Datos, clave: str, opciones: Collection[str], defecto: str | None = None) -> str:
    """
    Lee un texto que debe ser una de las opciones permitidas.

    inputs:
    ----------
    datos (Datos): parámetros recibidos.
    clave (str): nombre del parámetro.
    opciones (Collection[str]): valores aceptados.
    defecto (str | None): valor si falta la clave; None la vuelve obligatoria.

    outputs
    ----------
    str: la opción elegida. Lanza DatoInvalido si no está entre las permitidas.
    """
    valor = datos.get(clave, defecto)
    if valor not in opciones:
        raise DatoInvalido(f"'{clave}' debe ser uno de: {', '.join(sorted(opciones))}")
    return valor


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
            """
            inputs:
            ----------
            manejador (Manejador): función a registrar.

            outputs
            ----------
            Manejador: la misma función, sin cambios.
            """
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
