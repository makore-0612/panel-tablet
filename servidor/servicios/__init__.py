"""
Servicios del panel. Cada módulo de esta carpeta define `registrar(nucleo: Nucleo) -> None`
y ahí registra sus acciones. Si un servicio no se puede cargar (falta una librería o una API
de Windows), se marca como no disponible y el resto sigue funcionando.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
from dataclasses import dataclass, field

from servidor.config import Config
from servidor.despachador import Centro, Despachador

log = logging.getLogger(__name__)


@dataclass
class Nucleo:
    """Lo que cada servicio recibe al registrarse."""

    config: Config
    despachador: Despachador
    centro: Centro
    disponibles: dict[str, bool] = field(default_factory=dict)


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
