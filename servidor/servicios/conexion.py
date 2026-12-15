"""Ping para medir la latencia y sincronizar el reloj de la tablet con el de la PC."""

from __future__ import annotations

import time

from servidor.despachador import Conexion, Datos
from servidor.servicios import Nucleo


def hora_ms() -> int:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    int: hora actual de la PC en milisegundos desde 1970 (UTC).
    """
    return int(time.time() * 1000)


def zona_minutos() -> int:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    int: diferencia de la hora local de la PC respecto a UTC, en minutos (ej. -360 en CDMX).
    """
    return time.localtime().tm_gmtoff // 60


async def ping(datos: Datos, conexion: Conexion) -> None:
    """
    Responde de inmediato con el mismo id y la hora de la PC.

    inputs:
    ----------
    datos (Datos): {"id": número de ping} que manda la tablet.
    conexion (Conexion): tablet a la que se responde.

    outputs
    ----------
    None: manda {"tipo": "pong", "datos": {"id", "hora"}}.
    """
    await conexion.enviar("pong", {"id": datos.get("id"), "hora": hora_ms()})


def registrar(nucleo: Nucleo) -> None:
    """
    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    nucleo.despachador.registrar("ping", ping)
