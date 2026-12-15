"""
Estado de los repos de git listados en config.yaml (`repos_git`): rama, archivos modificados,
commits adelantados o atrasados y el último commit. Desde la tablet solo se puede hacer
`fetch` y `pull --ff-only`: nada de commit ni push (eso se hace en la PC).
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from servidor.despachador import Conexion, DatoInvalido, Datos, leer_opcion, leer_texto
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

INTERVALO = 15.0              # cada cuánto se revisan los repos (solo con tablets conectadas)
LIMITE_ESTADO = 15.0          # segundos máximos para git status / git log
LIMITE_RED = 120.0            # segundos máximos para fetch y pull
ARCHIVOS_MAXIMOS = 40
CREAR_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ACCIONES = {
    "fetch": ["fetch", "--prune"],
    "pull": ["pull", "--ff-only"],
}


class ErrorGit(Exception):
    """git falló o tardó demasiado; el mensaje es su salida."""


def correr_git(ruta: str, argumentos: list[str], limite: float, con_errores: bool = False) -> str:
    """
    inputs:
    ----------
    ruta (str): carpeta del repo.
    argumentos (list[str]): argumentos de git (sin el "git").
    limite (float): segundos antes de rendirse.
    con_errores (bool): incluir también stderr (fetch y pull escriben ahí su resumen).

    outputs
    ----------
    str: salida de git. Lanza ErrorGit con el mensaje de git si falla.
    """
    entorno = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    comando = ["git", "--no-optional-locks", "-c", "core.quotepath=off", "-C", ruta, *argumentos]
    try:
        resultado = subprocess.run(
            comando,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=limite,
            env=entorno,
            creationflags=CREAR_SIN_VENTANA,
        )
    except subprocess.TimeoutExpired as error:
        raise ErrorGit(f"git {argumentos[0]} tardó más de {limite:.0f} s") from error
    except OSError as error:
        raise ErrorGit(f"No se pudo ejecutar git: {error}") from error
    salida = resultado.stdout.decode("utf-8", errors="replace")
    if resultado.returncode != 0:
        mensaje = resultado.stderr.decode("utf-8", errors="replace").strip() or salida.strip()
        raise ErrorGit(mensaje or f"git {argumentos[0]} terminó con código {resultado.returncode}")
    if con_errores:
        salida += resultado.stderr.decode("utf-8", errors="replace")
    return salida


def leer_estado(texto: str) -> dict[str, Any]:
    """
    Interpreta la salida de `git status --porcelain=v2 --branch`.

    inputs:
    ----------
    texto (str): salida de git.

    outputs
    ----------
    dict[str, Any]: {"rama", "upstream", "adelante", "atras", "archivos": [{"estado", "ruta"}],
    "total"}. `estado` son dos letras al estilo de `git status -s` ("M ", " M", "??", "UU"...).
    """
    estado: dict[str, Any] = {"rama": None, "upstream": None, "adelante": 0, "atras": 0, "archivos": [], "total": 0}
    for linea in texto.splitlines():
        if linea.startswith("# branch.head "):
            rama = linea[len("# branch.head "):]
            estado["rama"] = None if rama == "(detached)" else rama
        elif linea.startswith("# branch.upstream "):
            estado["upstream"] = linea[len("# branch.upstream "):]
        elif linea.startswith("# branch.ab "):
            adelante, atras = linea[len("# branch.ab "):].split()
            estado["adelante"], estado["atras"] = int(adelante), -int(atras)
        elif linea[:2] in ("1 ", "2 ", "u ", "? "):
            if linea.startswith("? "):
                codigo, ruta = "??", linea[2:]
            else:
                # Campos antes de la ruta: 1 → 8, 2 → 9 (más "ruta<TAB>original"), u → 10.
                campos = {"1": 8, "2": 9, "u": 10}[linea[0]]
                partes = linea.split(" ", campos)
                codigo, ruta = partes[1].replace(".", " "), partes[campos].split("\t")[0]
            estado["total"] += 1
            if len(estado["archivos"]) < ARCHIVOS_MAXIMOS:
                estado["archivos"].append({"estado": codigo, "ruta": ruta})
    return estado


def hace(segundos: float) -> str:
    """
    inputs:
    ----------
    segundos (float): tiempo transcurrido.

    outputs
    ----------
    str: "hace 5 min", "hace 3 h", "hace 2 d"...
    """
    segundos = max(0, segundos)
    for limite, divisor, unidad in ((60, 1, "s"), (3600, 60, "min"), (86400, 3600, "h"), (2592000, 86400, "d")):
        if segundos < limite:
            return f"hace {int(segundos // divisor)} {unidad}"
    return f"hace {int(segundos // 2592000)} meses"


class Repo:
    """Un repo de la lista de config.yaml."""

    def __init__(self, identificador: str, ruta: str) -> None:
        """
        inputs:
        ----------
        identificador (str): id con el que lo pide la tablet.
        ruta (str): carpeta del repo.

        outputs
        ----------
        None
        """
        self.id = identificador
        self.ruta = ruta
        self.nombre = Path(ruta).name or ruta
        self.ocupado: str | None = None          # "fetch" / "pull" mientras corre
        self.ultimo: dict[str, Any] | None = None  # resultado de la última acción
        self.datos: dict[str, Any] = {"error": "Sin revisar todavía"}

    def revisar(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: actualiza `datos` con el estado del repo, o con {"error"} si no se pudo leer.
        """
        if not os.path.isdir(self.ruta):
            self.datos = {"error": "La carpeta no existe"}
            return
        try:
            estado = leer_estado(correr_git(self.ruta, ["status", "--porcelain=v2", "--branch"], LIMITE_ESTADO))
            try:
                asunto, fecha, corto = correr_git(
                    self.ruta, ["log", "-1", "--format=%s%x1f%ct%x1f%h"], LIMITE_ESTADO
                ).strip().split("\x1f")
                estado["commit"] = {"asunto": asunto, "hace": hace(time.time() - int(fecha)), "hash": corto}
            except (ErrorGit, ValueError):
                estado["commit"] = None  # repo sin commits todavía
            self.datos = estado
        except ErrorGit as error:
            self.datos = {"error": str(error).splitlines()[-1] if str(error) else "git falló"}

    def accion(self, nombre: str) -> None:
        """
        inputs:
        ----------
        nombre (str): "fetch" o "pull".

        outputs
        ----------
        None: guarda el resultado en `ultimo` y vuelve a revisar el estado.
        """
        try:
            salida = correr_git(self.ruta, ACCIONES[nombre], LIMITE_RED, con_errores=True)
            lineas = [l.strip() for l in salida.splitlines() if l.strip()]
            texto = lineas[-1] if lineas else "sin cambios"
            self.ultimo = {"accion": nombre, "ok": True, "texto": texto, "hora": int(time.time() * 1000)}
        except ErrorGit as error:
            lineas = [l for l in str(error).splitlines() if l.strip()]
            self.ultimo = {
                "accion": nombre,
                "ok": False,
                "texto": " · ".join(lineas[-3:]) or "falló",
                "hora": int(time.time() * 1000),
            }
        self.revisar()

    def estado(self) -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: datos del repo más id, nombre, ruta, ocupado y último resultado.
        """
        return {"id": self.id, "nombre": self.nombre, "ruta": self.ruta, "ocupado": self.ocupado,
                "ultimo": self.ultimo, **self.datos}


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------


def registrar(nucleo: Nucleo) -> None:
    """
    Acciones:
        repos.revisar  {}                          → vuelve a leer todos los repos
        repos.accion   {"id", "accion": fetch|pull}
    Mensaje a las tablets: "repos.estado" {"repos": [...]} al conectar y cuando algo cambia.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None. Si no hay git en el PATH, el servicio se marca como no disponible.
    """
    if shutil.which("git") is None:
        raise RuntimeError("no se encontró git en el PATH")
    repos = {str(i): Repo(str(i), ruta) for i, ruta in enumerate(nucleo.config.repos_git)}
    candado = asyncio.Lock()   # una revisión completa a la vez
    pendientes: set[asyncio.Task[None]] = set()  # referencias para que las tareas no se recolecten
    registro = nucleo.despachador.registrar

    def estado() -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"repos": [estado de cada repo]}.
        """
        return {"repos": [r.estado() for r in repos.values()]}

    async def revisar_todos() -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: revisa todos los repos libres en un hilo y difunde el estado.
        """
        async with candado:
            for repo in repos.values():
                if repo.ocupado is None:
                    await asyncio.to_thread(repo.revisar)
        await nucleo.centro.difundir("repos.estado", estado())

    async def revisar(_d: Datos, _c: Conexion) -> None:
        """
        Acción repos.revisar.

        inputs:
        ----------
        _d (Datos): sin datos.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await revisar_todos()

    async def accion(datos: Datos, _c: Conexion) -> None:
        """
        Acción repos.accion: fetch o pull de un repo.

        inputs:
        ----------
        datos (Datos): {"id", "accion"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None: difunde el estado al empezar ("ocupado") y al terminar.
        """
        repo = repos.get(leer_texto(datos, "id", 10))
        if repo is None:
            raise DatoInvalido("Repo desconocido")
        nombre = leer_opcion(datos, "accion", ACCIONES)
        if repo.ocupado is not None:
            raise DatoInvalido(f"{repo.nombre}: ya está haciendo {repo.ocupado}")
        log.info("git %s en %s", nombre, repo.ruta)
        repo.ocupado = nombre
        await nucleo.centro.difundir("repos.estado", estado())
        try:
            await asyncio.to_thread(repo.accion, nombre)
        finally:
            repo.ocupado = None
        await nucleo.centro.difundir("repos.estado", estado())

    async def ciclo() -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: revisa los repos cada INTERVALO segundos mientras haya tablets conectadas.
        """
        while True:
            await asyncio.sleep(INTERVALO)
            if repos and len(nucleo.centro):
                try:
                    await revisar_todos()
                except Exception:
                    log.exception("Error al revisar los repos")

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None: le manda el estado que haya y pide una revisión en segundo plano (llega como
        "repos.estado" en cuanto termina; así la conexión no espera a git).
        """
        await conexion.enviar("repos.estado", estado())
        if repos:
            pendientes.add(asyncio.create_task(revisar_todos()))
            for tarea in list(pendientes):
                if tarea.done():
                    pendientes.discard(tarea)

    registro("repos.revisar", revisar)
    registro("repos.accion", accion)
    nucleo.tareas.append(ciclo)
    nucleo.al_conectar.append(al_conectar)
