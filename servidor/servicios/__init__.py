"""
Servicios del panel. Cada módulo de esta carpeta define `registrar(nucleo: Nucleo) -> None`
y ahí registra sus acciones, tareas periódicas, rutas HTTP y ganchos de conexión. Si un servicio
no se puede cargar (falta una librería o una API de Windows), se marca como no disponible y el
resto sigue funcionando.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from fastapi import APIRouter

from servidor.config import Config
from servidor.despachador import Centro, Conexion, Despachador

log = logging.getLogger(__name__)

Tarea = Callable[[], Awaitable[None]]
Gancho = Callable[[Conexion], Awaitable[None]]


@dataclass
class Nucleo:
    """Lo que cada servicio recibe al registrarse."""

    config: Config
    despachador: Despachador
    centro: Centro
    disponibles: dict[str, bool] = field(default_factory=dict)
    # Corrutinas que corren mientras vive el servidor (ej. sondear el estado cada segundo).
    tareas: list[Tarea] = field(default_factory=list)
    # Se llaman con cada tablet recién autenticada (ej. mandarle el estado actual).
    al_conectar: list[Gancho] = field(default_factory=list)
    # Se llaman cuando una tablet se va (ej. soltar un botón del mouse que quedó presionado).
    al_desconectar: list[Gancho] = field(default_factory=list)
    # Rutas HTTP extra de los servicios (ej. la carátula del disco).
    rutas: APIRouter = field(default_factory=APIRouter)


def cargar_servicios(nucleo: Nucleo) -> None:
    """
    Importa cada módulo de `servidor/servicios/` y llama a su `registrar`.

    inputs:
    ----------
    nucleo (Nucleo): despachador, config y conexiones compartidos.

    outputs
    ----------
    None: anota en `nucleo.disponibles` qué servicios cargaron bien.
    """
    for modulo_info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        nombre = modulo_info.name
        if nombre.startswith("_"):
            continue
        try:
            modulo = importlib.import_module(f"{__name__}.{nombre}")
            registrar = getattr(modulo, "registrar", None)
            if registrar is None:
                log.warning("El servicio '%s' no tiene función registrar(); se omite.", nombre)
                continue
            registrar(nucleo)
        except Exception as error:  # noqa: BLE001 - degradar con gracia
            log.warning("Servicio '%s' no disponible: %s", nombre, error)
            nucleo.disponibles[nombre] = False
        else:
            nucleo.disponibles[nombre] = True
