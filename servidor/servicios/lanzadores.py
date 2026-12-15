"""
Lanzadores y comandos guardados, ambos definidos solo en config.yaml: la tablet manda un id,
nunca un comando.

- Un lanzador abre algo y se olvida de ello: un programa (en su propia ventana), una URL en el
  navegador o una carpeta o archivo con la app asociada.
- Un comando guardado corre en segundo plano sin ventana; su salida se junta y se manda a la
  tablet, y se puede detener (con todo y procesos hijos).
"""

from __future__ import annotations

import asyncio
import locale
import logging
import os
import shutil
import subprocess
import threading
import time
import webbrowser
from collections import deque
from typing import Any

import psutil

from servidor.config import ComandoGuardado, Lanzador
from servidor.despachador import Conexion, DatoInvalido, Datos, leer_texto
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

LINEAS_GUARDADAS = 300
LINEA_MAXIMA = 2000           # una línea más larga se corta (salidas binarias o sin saltos)
INTERVALO_ENVIO = 0.4         # cada cuánto se juntan y mandan las líneas nuevas
CREAR_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREAR_CONSOLA_NUEVA = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
GRUPO_NUEVO = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def resolver_programa(comando: list[str]) -> list[str]:
    """
    Busca el programa en el PATH respetando PATHEXT, para que `code` encuentre `code.cmd`
    (CreateProcess por sí solo solo prueba `.exe`).

    inputs:
    ----------
    comando (list[str]): programa y argumentos, tal como vienen de config.yaml.

    outputs
    ----------
    list[str]: el mismo comando con la ruta completa del programa. Lanza DatoInvalido si no existe.
    """
    programa = shutil.which(comando[0])
    if programa is None:
        raise DatoInvalido(f"No se encontró el programa '{comando[0]}'")
    return [programa, *comando[1:]]


def decodificar(datos: bytes) -> str:
    """
    Convierte la salida de un programa en texto. Casi todo sale en UTF-8, pero algunas
    herramientas de Windows usan la página de códigos local.

    inputs:
    ----------
    datos (bytes): bytes leídos.

    outputs
    ----------
    str: texto (los bytes inválidos se reemplazan).
    """
    try:
        return datos.decode("utf-8")
    except UnicodeDecodeError:
        return datos.decode(locale.getpreferredencoding(False) or "cp1252", errors="replace")


class Salida:
    """
    Junta la salida de un proceso en líneas. Un `\\r` sin `\\n` (barras de progreso) reescribe
    la línea en curso en vez de crear una nueva.
    """

    def __init__(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        self.lineas: deque[str] = deque(maxlen=LINEAS_GUARDADAS)
        self.pendientes: list[str] = []
        self.en_curso = ""
        self.cambio_en_curso = False
        self.candado = threading.Lock()

    def agregar(self, texto: str) -> None:
        """
        inputs:
        ----------
        texto (str): pedazo de salida (puede cortar líneas a la mitad).

        outputs
        ----------
        None: separa líneas completas y actualiza la línea en curso.
        """
        with self.candado:
            partes = (self.en_curso + texto.replace("\r\n", "\n")).split("\n")
            self.en_curso = partes.pop()
            for parte in partes:
                linea = parte.split("\r")[-1][:LINEA_MAXIMA]
                self.lineas.append(linea)
                self.pendientes.append(linea)
            if "\r" in self.en_curso:
                self.en_curso = self.en_curso.split("\r")[-1]
            self.en_curso = self.en_curso[-LINEA_MAXIMA:]
            self.cambio_en_curso = True

    def cerrar(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: lo que quede en la línea en curso se vuelve una línea normal.
        """
        with self.candado:
            if self.en_curso:
                self.lineas.append(self.en_curso)
                self.pendientes.append(self.en_curso)
                self.en_curso = ""
            self.cambio_en_curso = True

    def tomar_nuevas(self) -> tuple[list[str], str | None]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        tuple[list[str], str | None]: líneas completas nuevas desde la última llamada, y la línea
        en curso si cambió (None si no).
        """
        with self.candado:
            nuevas, self.pendientes = self.pendientes, []
            en_curso = self.en_curso if self.cambio_en_curso else None
            self.cambio_en_curso = False
            return nuevas, en_curso

    def todo(self) -> list[str]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        list[str]: líneas guardadas más la línea en curso, si hay.
        """
        with self.candado:
            return list(self.lineas) + ([self.en_curso] if self.en_curso else [])


class Ejecucion:
    """Un comando guardado corriendo (o que ya terminó) y su salida."""

    def __init__(self, config: ComandoGuardado) -> None:
        """
        inputs:
        ----------
        config (ComandoGuardado): comando de config.yaml.

        outputs
        ----------
        None: arranca el proceso y un hilo que lee su salida. Lanza DatoInvalido si no arranca.
        """
        self.config = config
        self.salida = Salida()
        self.inicio = time.time()
        self.fin: float | None = None
        self.codigo: int | None = None
        self.detenido = False
        self.avisado = False      # ya se difundió que terminó
        entorno = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        try:
            self.proceso = subprocess.Popen(
                resolver_programa(config.comando),
                cwd=config.carpeta,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=entorno,
                creationflags=CREAR_SIN_VENTANA | GRUPO_NUEVO,
            )
        except OSError as error:
            raise DatoInvalido(f"No se pudo ejecutar '{config.nombre}': {error}") from error
        self.salida.agregar(f"$ {' '.join(config.comando)}\n")
        self.hilo = threading.Thread(target=self._leer, name=f"salida-{config.id}", daemon=True)
        self.hilo.start()

    def _leer(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: lee la salida hasta que el proceso la cierra y anota el código de salida.
        """
        flujo = self.proceso.stdout
        assert flujo is not None
        try:
            while True:
                pedazo = flujo.read1(8192)
                if not pedazo:
                    break
                self.salida.agregar(decodificar(pedazo))
        except (OSError, ValueError):
            pass
        self.codigo = self.proceso.wait()
        self.fin = time.time()
        self.salida.cerrar()

    @property
    def corriendo(self) -> bool:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        bool: True mientras el hilo lector no haya visto terminar el proceso.
        """
        return self.fin is None

    def detener(self) -> None:
        """
        Termina el proceso y todos sus hijos (un servidor suele lanzar subprocesos).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        if not self.corriendo:
            return
        self.detenido = True
        try:
            padre = psutil.Process(self.proceso.pid)
            familia = padre.children(recursive=True) + [padre]
        except psutil.NoSuchProcess:
            return
        for proceso in familia:
            try:
                proceso.terminate()
            except psutil.NoSuchProcess:
                pass
        _, vivos = psutil.wait_procs(familia, timeout=3)
        for proceso in vivos:
            try:
                proceso.kill()
            except psutil.NoSuchProcess:
                pass

    def estado(self) -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"corriendo", "codigo", "detenido", "inicio", "fin"} (tiempos en ms).
        """
        return {
            "corriendo": self.corriendo,
            "codigo": self.codigo,
            "detenido": self.detenido,
            "inicio": int(self.inicio * 1000),
            "fin": int(self.fin * 1000) if self.fin else None,
        }


def abrir_lanzador(lanzador: Lanzador) -> None:
    """
    Abre lo que diga el lanzador y regresa de inmediato (no espera a que el programa termine).

    inputs:
    ----------
    lanzador (Lanzador): lanzador de config.yaml.

    outputs
    ----------
    None. Lanza DatoInvalido si no se pudo abrir.
    """
    try:
        if lanzador.comando is not None:
            # Consola propia: los programas de consola (jupyter, servidores) se ven en la PC.
            subprocess.Popen(
                resolver_programa(lanzador.comando),
                cwd=lanzador.carpeta,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREAR_CONSOLA_NUEVA | GRUPO_NUEVO,
                close_fds=True,
            )
        elif lanzador.url is not None:
            if not webbrowser.open(lanzador.url):
                raise DatoInvalido("No se pudo abrir el navegador")
        elif lanzador.abrir is not None:
            if not os.path.exists(lanzador.abrir):
                raise DatoInvalido(f"No existe: {lanzador.abrir}")
            os.startfile(lanzador.abrir)  # type: ignore[attr-defined]  # solo existe en Windows
    except OSError as error:
        raise DatoInvalido(f"No se pudo abrir '{lanzador.nombre}': {error}") from error


def tipo_lanzador(lanzador: Lanzador) -> str:
    """
    inputs:
    ----------
    lanzador (Lanzador): lanzador de config.yaml.

    outputs
    ----------
    str: "comando", "url" o "abrir" (la tablet elige el ícono con esto).
    """
    if lanzador.comando is not None:
        return "comando"
    return "url" if lanzador.url is not None else "abrir"


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------


def registrar(nucleo: Nucleo) -> None:
    """
    Acciones:
        lanzador.abrir   {"id"}
        comando.correr   {"id"}
        comando.detener  {"id"}
        comando.salida   {"id"}  → responde "comando.salida" (completa) a quien pregunta
    Mensajes a las tablets: "lanzadores.lista" al conectar, "comando.estado" cuando algo arranca
    o termina, y "comando.lineas" {id, lineas, en_curso} con la salida nueva.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    lanzadores = {l.id: l for l in nucleo.config.lanzadores}
    comandos = {c.id: c for c in nucleo.config.comandos_guardados}
    ejecuciones: dict[str, Ejecucion] = {}
    registro = nucleo.despachador.registrar

    def lista() -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: lanzadores y comandos guardados, sin los comandos en sí.
        """
        return {
            "lanzadores": [
                {"id": l.id, "nombre": l.nombre, "tipo": tipo_lanzador(l)} for l in lanzadores.values()
            ],
            "comandos": [{"id": c.id, "nombre": c.nombre} for c in comandos.values()],
        }

    def estado() -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {id: estado de su última ejecución} (solo los que han corrido).
        """
        return {"ejecuciones": {i: e.estado() for i, e in ejecuciones.items()}}

    def buscar(tabla: dict[str, Any], datos: Datos) -> Any:
        """
        inputs:
        ----------
        tabla (dict[str, Any]): lanzadores o comandos, por id.
        datos (Datos): {"id"}.

        outputs
        ----------
        Any: el elemento. Lanza DatoInvalido si el id no está en config.yaml.
        """
        identificador = leer_texto(datos, "id", 100)
        if identificador not in tabla:
            raise DatoInvalido(f"No existe '{identificador}' en config.yaml")
        return tabla[identificador]

    async def abrir(datos: Datos, _c: Conexion) -> None:
        """
        Acción lanzador.abrir.

        inputs:
        ----------
        datos (Datos): {"id"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        lanzador = buscar(lanzadores, datos)
        log.info("Lanzador: %s", lanzador.nombre)
        await asyncio.to_thread(abrir_lanzador, lanzador)

    async def correr(datos: Datos, _c: Conexion) -> None:
        """
        Acción comando.correr: arranca un comando guardado (si no está corriendo ya).

        inputs:
        ----------
        datos (Datos): {"id"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        comando = buscar(comandos, datos)
        anterior = ejecuciones.get(comando.id)
        if anterior is not None and anterior.corriendo:
            raise DatoInvalido(f"'{comando.nombre}' ya está corriendo")
        log.info("Comando guardado: %s", comando.nombre)
        ejecuciones[comando.id] = await asyncio.to_thread(Ejecucion, comando)
        await nucleo.centro.difundir("comando.salida", {"id": comando.id, "lineas": []})
        await nucleo.centro.difundir("comando.estado", estado())

    async def detener(datos: Datos, _c: Conexion) -> None:
        """
        Acción comando.detener.

        inputs:
        ----------
        datos (Datos): {"id"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None: el estado nuevo se difunde cuando el hilo lector ve terminar el proceso.
        """
        comando = buscar(comandos, datos)
        ejecucion = ejecuciones.get(comando.id)
        if ejecucion is None or not ejecucion.corriendo:
            raise DatoInvalido(f"'{comando.nombre}' no está corriendo")
        log.info("Deteniendo: %s", comando.nombre)
        await asyncio.to_thread(ejecucion.detener)

    async def pedir_salida(datos: Datos, conexion: Conexion) -> None:
        """
        Acción comando.salida: la salida completa de un comando, a quien la pide.

        inputs:
        ----------
        datos (Datos): {"id"}.
        conexion (Conexion): tablet que la pide.

        outputs
        ----------
        None
        """
        comando = buscar(comandos, datos)
        ejecucion = ejecuciones.get(comando.id)
        lineas = ejecucion.salida.todo() if ejecucion else []
        await conexion.enviar("comando.salida", {"id": comando.id, "lineas": lineas})

    async def ciclo() -> None:
        """
        Junta la salida nueva de los comandos y avisa cuando uno termina.

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: corre hasta que se apaga el servidor; al apagar detiene lo que siga corriendo.
        """
        try:
            while True:
                await asyncio.sleep(INTERVALO_ENVIO)
                for identificador, ejecucion in list(ejecuciones.items()):
                    nuevas, en_curso = ejecucion.salida.tomar_nuevas()
                    if nuevas or en_curso is not None:
                        await nucleo.centro.difundir(
                            "comando.lineas", {"id": identificador, "lineas": nuevas, "en_curso": en_curso}
                        )
                    if not ejecucion.corriendo and not ejecucion.avisado:
                        ejecucion.avisado = True
                        log.info("Terminó '%s' con código %s", ejecucion.config.nombre, ejecucion.codigo)
                        await nucleo.centro.difundir("comando.estado", estado())
        finally:
            for ejecucion in ejecuciones.values():
                if ejecucion.corriendo:
                    log.info("Apagando: deteniendo '%s'", ejecucion.config.nombre)
                    ejecucion.detener()

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None: le manda la lista y el estado de los comandos.
        """
        await conexion.enviar("lanzadores.lista", lista())
        await conexion.enviar("comando.estado", estado())

    registro("lanzador.abrir", abrir)
    registro("comando.correr", correr)
    registro("comando.detener", detener)
    registro("comando.salida", pedir_salida)
    nucleo.tareas.append(ciclo)
    nucleo.al_conectar.append(al_conectar)
