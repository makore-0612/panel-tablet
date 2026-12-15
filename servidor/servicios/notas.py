"""
Notas rápidas: un texto que se edita en la tablet y se guarda en `datos/notas.json`.
Si hay varias tablets, todas ven la última versión guardada.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from servidor.despachador import Conexion, DatoInvalido, Datos
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

ARCHIVO = Path(__file__).resolve().parents[2] / "datos" / "notas.json"
LARGO_MAXIMO = 200_000


class Notas:
    """El texto de las notas y su guardado atómico en disco."""

    def __init__(self, archivo: Path) -> None:
        """
        inputs:
        ----------
        archivo (Path): JSON donde se guardan.

        outputs
        ----------
        None: carga lo que haya (o empieza vacío si no existe o está dañado).
        """
        self.archivo = archivo
        self.texto = ""
        self.actualizado = 0
        try:
            datos = json.loads(archivo.read_text(encoding="utf-8"))
            self.texto = str(datos.get("texto", ""))
            self.actualizado = int(datos.get("actualizado", 0))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as error:
            log.warning("No se pudieron leer las notas (%s); se empieza vacío", error)

    def guardar(self, texto: str) -> None:
        """
        Escribe a un archivo temporal y lo renombra, para que un apagón no deje el JSON a medias.

        inputs:
        ----------
        texto (str): texto nuevo.

        outputs
        ----------
        None
        """
        self.texto = texto
        self.actualizado = int(time.time() * 1000)
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.archivo.with_suffix(".tmp")
        temporal.write_text(
            json.dumps({"texto": texto, "actualizado": self.actualizado}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        os.replace(temporal, self.archivo)

    def estado(self) -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"texto", "actualizado" (ms)}.
        """
        return {"texto": self.texto, "actualizado": self.actualizado}


def registrar(nucleo: Nucleo, archivo: Path = ARCHIVO) -> None:
    """
    Acción: notas.guardar {"texto"}. Mensaje a las tablets: "notas.estado" {texto, actualizado}.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.
    archivo (Path): dónde guardar (las pruebas usan una carpeta temporal).

    outputs
    ----------
    None
    """
    notas = Notas(archivo)

    async def guardar(datos: Datos, conexion: Conexion) -> None:
        """
        Acción notas.guardar.

        inputs:
        ----------
        datos (Datos): {"texto"} (puede ser vacío).
        conexion (Conexion): tablet que lo manda.

        outputs
        ----------
        None: guarda y difunde a todas las tablets (si no cambió, solo le confirma a quien mandó).
        """
        texto = datos.get("texto")
        if not isinstance(texto, str) or len(texto) > LARGO_MAXIMO:
            raise DatoInvalido(f"Las notas deben ser texto de hasta {LARGO_MAXIMO} caracteres")
        if texto == notas.texto:
            await conexion.enviar("notas.estado", notas.estado())
            return
        await asyncio.to_thread(notas.guardar, texto)
        await nucleo.centro.difundir("notas.estado", notas.estado())

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None: le manda las notas.
        """
        await conexion.enviar("notas.estado", notas.estado())

    nucleo.despachador.registrar("notas.guardar", guardar)
    nucleo.al_conectar.append(al_conectar)
