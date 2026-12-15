"""
Entregas (tareas con fecha límite) guardadas en `datos/entregas.json`. La tablet las muestra
ordenadas por fecha con cuenta regresiva; en rojo las que vencen en menos de 48 h.
Las fechas se escriben en la hora local de la PC.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from servidor.despachador import Conexion, DatoInvalido, Datos, leer_texto
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

ARCHIVO = Path(__file__).resolve().parents[2] / "datos" / "entregas.json"
MAXIMO = 200
PATRON_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$")


def leer_fecha(texto: str) -> datetime:
    """
    inputs:
    ----------
    texto (str): "AAAA-MM-DD" o "AAAA-MM-DDTHH:MM" (hora local; sin hora = 23:59).

    outputs
    ----------
    datetime: fecha con la zona horaria local. Lanza DatoInvalido si no es válida.
    """
    if not PATRON_FECHA.match(texto):
        raise DatoInvalido("Fecha inválida (usa AAAA-MM-DD y, opcional, HH:MM)")
    if "T" not in texto:
        texto += "T23:59"
    try:
        return datetime.fromisoformat(texto).astimezone()
    except ValueError as error:
        raise DatoInvalido(f"Fecha inválida: {error}") from error


class Entregas:
    """Lista de entregas con guardado atómico."""

    def __init__(self, archivo: Path) -> None:
        """
        inputs:
        ----------
        archivo (Path): JSON donde se guardan.

        outputs
        ----------
        None: carga lo que haya (descarta entradas dañadas).
        """
        self.archivo = archivo
        self.lista: list[dict[str, str]] = []
        try:
            datos = json.loads(archivo.read_text(encoding="utf-8"))
            for e in datos.get("entregas", []):
                try:
                    leer_fecha(e["fecha"])
                    self.lista.append({"id": str(e["id"]), "materia": str(e["materia"]),
                                       "titulo": str(e["titulo"]), "fecha": e["fecha"]})
                except (KeyError, TypeError, DatoInvalido):
                    log.warning("Entrega dañada en %s; se omite: %r", archivo.name, e)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as error:
            log.warning("No se pudieron leer las entregas (%s); se empieza vacío", error)

    def _guardar(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: escribe a un temporal y lo renombra.
        """
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps({"entregas": self.lista}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporal, self.archivo)

    def agregar(self, materia: str, titulo: str, fecha: str) -> None:
        """
        inputs:
        ----------
        materia (str): materia o proyecto.
        titulo (str): qué hay que entregar.
        fecha (str): fecha límite ("AAAA-MM-DD" o "AAAA-MM-DDTHH:MM").

        outputs
        ----------
        None. Lanza DatoInvalido si la fecha no sirve o ya hay demasiadas.
        """
        leer_fecha(fecha)
        if len(self.lista) >= MAXIMO:
            raise DatoInvalido(f"Ya hay {MAXIMO} entregas; borra algunas")
        self.lista.append({"id": uuid.uuid4().hex[:10], "materia": materia.strip(), "titulo": titulo.strip(),
                           "fecha": fecha})
        self._guardar()

    def quitar(self, identificador: str) -> None:
        """
        inputs:
        ----------
        identificador (str): id de la entrega.

        outputs
        ----------
        None. Lanza DatoInvalido si no existe.
        """
        antes = len(self.lista)
        self.lista = [e for e in self.lista if e["id"] != identificador]
        if len(self.lista) == antes:
            raise DatoInvalido("Esa entrega ya no existe")
        self._guardar()

    def estado(self) -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"entregas": [{id, materia, titulo, fecha, vence (ms)}]}, por fecha.
        """
        lista = [dict(e, vence=int(leer_fecha(e["fecha"]).timestamp() * 1000)) for e in self.lista]
        lista.sort(key=lambda e: e["vence"])
        return {"entregas": lista}


def registrar(nucleo: Nucleo, archivo: Path = ARCHIVO) -> None:
    """
    Acciones: entregas.agregar {materia, titulo, fecha}, entregas.quitar {id}.
    Mensaje: "entregas.estado" al conectar y en cada cambio.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.
    archivo (Path): dónde guardar (las pruebas usan una carpeta temporal).

    outputs
    ----------
    None
    """
    entregas = Entregas(archivo)

    async def agregar(datos: Datos, _c: Conexion) -> None:
        """
        Acción entregas.agregar.

        inputs:
        ----------
        datos (Datos): {materia, titulo, fecha}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        materia = leer_texto(datos, "materia", 60)
        titulo = leer_texto(datos, "titulo", 160)
        if not titulo.strip():
            raise DatoInvalido("Falta el título")
        await asyncio.to_thread(entregas.agregar, materia, titulo, leer_texto(datos, "fecha", 16))
        await nucleo.centro.difundir("entregas.estado", entregas.estado())

    async def quitar(datos: Datos, _c: Conexion) -> None:
        """
        Acción entregas.quitar.

        inputs:
        ----------
        datos (Datos): {id}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await asyncio.to_thread(entregas.quitar, leer_texto(datos, "id", 20))
        await nucleo.centro.difundir("entregas.estado", entregas.estado())

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None
        """
        await conexion.enviar("entregas.estado", entregas.estado())

    nucleo.despachador.registrar("entregas.agregar", agregar)
    nucleo.despachador.registrar("entregas.quitar", quitar)
    nucleo.al_conectar.append(al_conectar)
