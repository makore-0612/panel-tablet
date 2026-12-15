"""
Terminal de la PC en la tablet: un shell (PowerShell por defecto) dentro de una pseudoconsola
(pywinpty / ConPTY), conectado por un WebSocket propio, `/ws/term`.

- Hay una sola sesión. Sobrevive a que la tablet se desconecte o recargue: al volver se le
  manda una "foto" de la pantalla y del historial y sigue donde estaba. La foto sale de un
  emulador de terminal en el servidor (pyte) que lee la misma salida que la tablet: repetir la
  salida cruda no sirve, porque ConPTY usa posiciones absolutas que dependen del tamaño.
- Si se conecta otra tablet, la anterior se desconecta de la terminal (código 4409).
- Es la única parte del panel que ejecuta comandos libres; se apaga con
  `terminal.habilitada: false` (el WebSocket responde 4403 sin abrir ningún shell).

Protocolo (JSON {"tipo", "datos"} en ambas direcciones):
    tablet → PC: auth {token, cols, filas} (primero), entrada {texto}, tam {cols, filas}, reiniciar
    PC → tablet: inicio {shell}, repeticion {texto}, salida {texto}, fin {codigo}, desactivada
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

import psutil
import pyte
from fastapi import WebSocket, WebSocketDisconnect

from servidor.config import ConfigTerminal
from servidor.seguridad import token_valido
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

CIERRE_PROTOCOLO = 4400
CIERRE_TOKEN_INVALIDO = 4401
CIERRE_DESACTIVADA = 4403
CIERRE_SIN_AUTENTICAR = 4408
CIERRE_SUSTITUIDA = 4409
ESPERA_AUTH = 5.0
CASTIGO_TOKEN = 1.0
LINEAS_HISTORIAL = 1000         # líneas de historial que se repiten al reconectar
ENTRADA_MAXIMA = 64 * 1024
PAUSA_ENVIO = 0.015             # junta la salida de ~15 ms en un solo mensaje
COLUMNAS = (20, 400)
FILAS = (5, 200)


def recortar(valor: Any, rango: tuple[int, int], defecto: int) -> int:
    """
    inputs:
    ----------
    valor (Any): número recibido de la tablet.
    rango (tuple[int, int]): mínimo y máximo permitidos.
    defecto (int): valor si no es un número.

    outputs
    ----------
    int: el valor como entero dentro del rango.
    """
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return defecto
    return max(rango[0], min(rango[1], int(valor)))


COLORES = ["black", "red", "green", "brown", "blue", "magenta", "cyan", "white"]


def codigo_color(color: str, fondo: bool) -> str:
    """
    Traduce un color de pyte a su parámetro SGR.

    inputs:
    ----------
    color (str): "default", un nombre ("red", "brightbrown"...) o hex "rrggbb" (256 colores y RGB).
    fondo (bool): True para el fondo, False para el texto.

    outputs
    ----------
    str: parámetro SGR ("31", "102", "38;2;255;0;0"...), o "" para el color por defecto.
    """
    if color == "default":
        return ""
    brillante = color.startswith("bright")
    nombre = color[len("bright"):] if brillante else color
    if nombre in COLORES:
        base = (100 if brillante else 40) if fondo else (90 if brillante else 30)
        return str(base + COLORES.index(nombre))
    if len(color) == 6:
        try:
            r, g, b = int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)
        except ValueError:
            return ""
        return f"{48 if fondo else 38};2;{r};{g};{b}"
    return ""


def sgr(caracter: Any) -> str:
    """
    inputs:
    ----------
    caracter (Any): pyte.screens.Char.

    outputs
    ----------
    str: secuencia que deja exactamente esos atributos (empieza reiniciando con 0).
    """
    partes = ["0"]
    for activo, codigo in ((caracter.bold, "1"), (caracter.italics, "3"), (caracter.underscore, "4"),
                           (caracter.blink, "5"), (caracter.reverse, "7"), (caracter.strikethrough, "9")):
        if activo:
            partes.append(codigo)
    for codigo in (codigo_color(caracter.fg, False), codigo_color(caracter.bg, True)):
        if codigo:
            partes.append(codigo)
    return "\x1b[" + ";".join(partes) + "m"


class Pantalla:
    """Emulador de terminal (pyte) con historial, alimentado con la misma salida que la tablet."""

    def __init__(self, cols: int, filas: int) -> None:
        """
        inputs:
        ----------
        cols (int): columnas.
        filas (int): filas.

        outputs
        ----------
        None
        """
        self.pantalla = pyte.HistoryScreen(cols, filas, history=LINEAS_HISTORIAL, ratio=0.5)
        self.flujo = pyte.Stream(self.pantalla)
        self.candado = threading.Lock()   # el hilo lector alimenta; el bucle toma la foto

    def alimentar(self, texto: str) -> None:
        """
        inputs:
        ----------
        texto (str): salida del shell.

        outputs
        ----------
        None
        """
        with self.candado:
            try:
                self.flujo.feed(texto)
            except Exception:  # noqa: BLE001 - una secuencia rara no debe tumbar la terminal
                log.debug("pyte no pudo interpretar parte de la salida", exc_info=True)

    def tamano(self, cols: int, filas: int) -> None:
        """
        inputs:
        ----------
        cols (int): columnas.
        filas (int): filas.

        outputs
        ----------
        None
        """
        with self.candado:
            self.pantalla.resize(lines=filas, columns=cols)

    @staticmethod
    def _linea(linea: Any, cols: int) -> str:
        """
        inputs:
        ----------
        linea (Any): fila de pyte (columna → Char).
        cols (int): ancho.

        outputs
        ----------
        str: la fila con sus colores como secuencias ANSI, sin espacios sobrantes al final.
        """
        caracteres = [linea[x] for x in range(cols)]
        while caracteres and caracteres[-1].data == " " and caracteres[-1].bg == "default" and not caracteres[-1].reverse:
            caracteres.pop()
        partes: list[str] = []
        anterior = None
        for caracter in caracteres:
            if caracter.data == "":
                continue   # segunda mitad de un carácter ancho
            atributos = sgr(caracter)
            if atributos != anterior:
                partes.append(atributos)
                anterior = atributos
            partes.append(caracter.data)
        return "".join(partes) + "\x1b[0m"

    def foto(self) -> str:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        str: secuencia que, escrita en una terminal limpia del mismo tamaño, reproduce el
        historial, la pantalla y la posición del cursor.
        """
        with self.candado:
            pantalla = self.pantalla
            cols = pantalla.columns
            lineas = [self._linea(l, cols) for l in pantalla.history.top]
            lineas += [self._linea(pantalla.buffer[y], cols) for y in range(pantalla.lines)]
            cursor = pantalla.cursor
            visible = "\x1b[?25l" if cursor.hidden else "\x1b[?25h"
            return "\x1b[0m" + "\r\n".join(lineas) + f"\x1b[{cursor.y + 1};{cursor.x + 1}H" + visible


class Sesion:
    """
    Un shell en una pseudoconsola. Un hilo lee su salida y la entrega al bucle de asyncio
    por `al_recibir(texto)`; cuando el shell termina llama `al_terminar(codigo)`.
    """

    def __init__(self, config: ConfigTerminal, cols: int, filas: int, bucle: asyncio.AbstractEventLoop,
                 generacion: int, al_recibir: Any, al_terminar: Any) -> None:
        """
        inputs:
        ----------
        config (ConfigTerminal): shell y carpeta inicial.
        cols (int): columnas iniciales.
        filas (int): filas iniciales.
        bucle (asyncio.AbstractEventLoop): bucle al que se entregan los datos.
        generacion (int): número de esta sesión; viaja con cada aviso para descartar los de
            una sesión vieja que lleguen tarde tras reiniciar.
        al_recibir (Any): función(generacion, texto) que se llama en el bucle con cada salida.
        al_terminar (Any): función(generacion, codigo) que se llama en el bucle al terminar.

        outputs
        ----------
        None: arranca el shell (bloqueante, ~0.1 s). Lanza OSError si no se pudo.
        """
        from winpty import PtyProcess

        carpeta = config.carpeta or str(Path.home())
        if not os.path.isdir(carpeta):
            log.warning("terminal.carpeta no existe (%s); se usa la carpeta del usuario", carpeta)
            carpeta = str(Path.home())
        try:
            self.proceso = PtyProcess.spawn(config.shell, cwd=carpeta, dimensions=(filas, cols))
        except Exception as error:  # pywinpty lanza tipos variados
            raise OSError(f"No se pudo abrir '{config.shell}': {error}") from error
        self.cols, self.filas = cols, filas
        self.pantalla = Pantalla(cols, filas)
        self.vivo = True
        self.bucle = bucle
        self.generacion = generacion
        self.al_recibir = al_recibir
        self.al_terminar = al_terminar
        log.info("Terminal abierta: %s (PID %s, %dx%d)", config.shell, self.proceso.pid, cols, filas)
        threading.Thread(target=self._leer, name="terminal", daemon=True).start()

    def _leer(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: lee hasta que el shell cierra la consola y luego avisa con su código de salida.
        """
        try:
            while True:
                texto = self.proceso.read(16384)
                if texto:
                    self.pantalla.alimentar(texto)
                    self.bucle.call_soon_threadsafe(self.al_recibir, self.generacion, texto)
        except (EOFError, OSError):
            pass
        except Exception:
            log.exception("Error leyendo la terminal")
        self.vivo = False
        codigo = None
        try:
            self.proceso.wait()
            codigo = self.proceso.exitstatus
        except Exception:  # noqa: BLE001 - el código de salida es solo informativo
            pass
        log.info("La terminal terminó (código %s)", codigo)
        self.bucle.call_soon_threadsafe(self.al_terminar, self.generacion, codigo)

    def escribir(self, texto: str) -> None:
        """
        inputs:
        ----------
        texto (str): teclas o texto para el shell.

        outputs
        ----------
        None
        """
        if self.vivo:
            self.proceso.write(texto)

    def tamano(self, cols: int, filas: int) -> None:
        """
        inputs:
        ----------
        cols (int): columnas.
        filas (int): filas.

        outputs
        ----------
        None: ajusta la pseudoconsola (ConPTY redibuja la pantalla).
        """
        if self.vivo and (cols, filas) != (self.cols, self.filas):
            self.cols, self.filas = cols, filas
            self.proceso.setwinsize(filas, cols)
            self.pantalla.tamano(cols, filas)

    def cerrar(self) -> None:
        """
        Termina el shell y lo que haya lanzado (un script de Python que siga corriendo, etc.).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        try:
            familia = psutil.Process(self.proceso.pid).children(recursive=True)
        except psutil.Error:
            familia = []
        for proceso in familia:
            try:
                proceso.kill()
            except psutil.Error:
                pass
        try:
            self.proceso.terminate(force=True)
        except Exception:  # noqa: BLE001 - ya pudo haber terminado
            pass


class Terminal:
    """La sesión única, la tablet que la está viendo y lo que falta mandarle."""

    def __init__(self, config: ConfigTerminal) -> None:
        """
        inputs:
        ----------
        config (ConfigTerminal): sección terminal de config.yaml.

        outputs
        ----------
        None
        """
        self.config = config
        self.sesion: Sesion | None = None
        self.cliente: WebSocket | None = None
        self.pendientes: list[tuple[str, Any]] = []   # mensajes por mandar, en orden
        self.hay_pendientes = asyncio.Event()
        self.candado = asyncio.Lock()                   # abrir/cerrar sesión, uno a la vez
        self.generacion = 0

    def _recibir(self, generacion: int, texto: str) -> None:
        """
        inputs:
        ----------
        generacion (int): sesión de la que viene.
        texto (str): salida nueva del shell (se llama en el bucle de asyncio).

        outputs
        ----------
        None: la deja lista para mandar (si es de la sesión actual).
        """
        if generacion != self.generacion:
            return
        self.pendientes.append(("salida", texto))
        self.hay_pendientes.set()

    def _termino(self, generacion: int, codigo: int | None) -> None:
        """
        inputs:
        ----------
        generacion (int): sesión de la que viene.
        codigo (int | None): código de salida del shell.

        outputs
        ----------
        None: avisa a la tablet (después de la última salida), si es de la sesión actual.
        """
        if generacion != self.generacion:
            return
        self.pendientes.append(("fin", codigo))
        self.hay_pendientes.set()

    async def emisor(self) -> None:
        """
        Manda a la tablet lo pendiente, juntando la salida de unos milisegundos en un mensaje
        (la tablet es lenta; muchos mensajes chicos la saturan).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: corre mientras vive el servidor; al apagar cierra el shell.
        """
        try:
            while True:
                await self.hay_pendientes.wait()
                await asyncio.sleep(PAUSA_ENVIO)
                self.hay_pendientes.clear()
                mensajes, self.pendientes = self.pendientes, []
                juntos: list[tuple[str, Any]] = []
                for tipo, dato in mensajes:
                    if tipo == "salida" and juntos and juntos[-1][0] == "salida":
                        juntos[-1] = ("salida", juntos[-1][1] + dato)
                    else:
                        juntos.append((tipo, dato))
                cliente = self.cliente
                if cliente is None:
                    continue
                for tipo, dato in juntos:
                    contenido = {"texto": dato} if tipo == "salida" else {"codigo": dato}
                    try:
                        await cliente.send_text(json.dumps({"tipo": tipo, "datos": contenido}))
                    except Exception:  # noqa: BLE001 - la tablet se fue; el receptor limpia
                        break
        finally:
            if self.sesion is not None:
                self.sesion.cerrar()

    async def abrir(self, cols: int, filas: int) -> None:
        """
        inputs:
        ----------
        cols (int): columnas.
        filas (int): filas.

        outputs
        ----------
        None: cierra la sesión anterior (si hay) y abre un shell nuevo.
        """
        async with self.candado:
            if self.sesion is not None:
                await asyncio.to_thread(self.sesion.cerrar)
            self.generacion += 1
            self.pendientes = []
            bucle = asyncio.get_running_loop()
            self.sesion = await asyncio.to_thread(
                Sesion, self.config, cols, filas, bucle, self.generacion, self._recibir, self._termino
            )

    async def repeticion(self, cols: int, filas: int) -> str:
        """
        inputs:
        ----------
        cols (int): columnas de la tablet que vuelve.
        filas (int): filas de la tablet que vuelve.

        outputs
        ----------
        str: foto de la pantalla, ya al tamaño de la tablet. Lo pendiente de mandar se descarta
        porque ya viene en la foto.
        """
        assert self.sesion is not None
        await asyncio.to_thread(self.sesion.tamano, cols, filas)
        self.pendientes = [p for p in self.pendientes if p[0] != "salida"]
        return self.sesion.pantalla.foto()


def registrar(nucleo: Nucleo) -> None:
    """
    Registra el WebSocket `/ws/term`. Si `terminal.habilitada` es false, el WebSocket existe
    pero solo responde "desactivada" (después del token) y cierra con 4403.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None. Si falta pywinpty, el servicio se marca como no disponible.
    """
    config = nucleo.config.terminal
    if config.habilitada:
        import winpty  # noqa: F401 - falla aquí (y no al abrir) si no está instalado
    terminal = Terminal(config)
    token = nucleo.config.servidor.token

    async def enviar(websocket: WebSocket, tipo: str, datos: dict[str, Any] | None = None) -> None:
        """
        inputs:
        ----------
        websocket (WebSocket): conexión.
        tipo (str): tipo de mensaje.
        datos (dict[str, Any] | None): contenido.

        outputs
        ----------
        None
        """
        await websocket.send_text(json.dumps({"tipo": tipo, "datos": datos or {}}))

    def leer(texto: str) -> tuple[str, dict[str, Any]] | None:
        """
        inputs:
        ----------
        texto (str): mensaje crudo.

        outputs
        ----------
        tuple[str, dict[str, Any]] | None: (tipo, datos), o None si no tiene el formato.
        """
        try:
            mensaje = json.loads(texto)
        except ValueError:
            return None
        if not isinstance(mensaje, dict) or not isinstance(mensaje.get("tipo"), str):
            return None
        datos = mensaje.get("datos") or {}
        return (mensaje["tipo"], datos) if isinstance(datos, dict) else None

    @nucleo.rutas.websocket("/ws/term")
    async def ws_terminal(websocket: WebSocket) -> None:
        """
        WebSocket de la terminal.

        inputs:
        ----------
        websocket (WebSocket): conexión entrante (ya pasó el filtro de IPs).

        outputs
        ----------
        None
        """
        ip = websocket.client.host if websocket.client else None
        await websocket.accept()
        try:
            primero = leer(await asyncio.wait_for(websocket.receive_text(), timeout=ESPERA_AUTH))
        except TimeoutError:
            await websocket.close(code=CIERRE_SIN_AUTENTICAR)
            return
        except WebSocketDisconnect:
            return
        if primero is None or primero[0] != "auth":
            await websocket.close(code=CIERRE_PROTOCOLO)
            return
        if not token_valido(primero[1].get("token"), token):
            log.warning("Token incorrecto en la terminal desde %s", ip)
            await asyncio.sleep(CASTIGO_TOKEN)
            await websocket.close(code=CIERRE_TOKEN_INVALIDO)
            return
        if not config.habilitada:
            await enviar(websocket, "desactivada")
            await websocket.close(code=CIERRE_DESACTIVADA)
            return

        cols = recortar(primero[1].get("cols"), COLUMNAS, 80)
        filas = recortar(primero[1].get("filas"), FILAS, 24)
        anterior = terminal.cliente
        terminal.cliente = websocket
        if anterior is not None:
            try:
                await anterior.close(code=CIERRE_SUSTITUIDA)
            except Exception:  # noqa: BLE001 - ya estaba cerrada
                pass
        log.info("Terminal: tablet conectada desde %s (%dx%d)", ip, cols, filas)

        try:
            if terminal.sesion is None or not terminal.sesion.vivo:
                await terminal.abrir(cols, filas)
                await enviar(websocket, "inicio", {"shell": config.shell})
            else:
                await enviar(websocket, "repeticion", {"texto": await terminal.repeticion(cols, filas)})
            while True:
                mensaje = leer(await websocket.receive_text())
                if mensaje is None:
                    continue
                tipo, datos = mensaje
                sesion = terminal.sesion
                if tipo == "entrada" and sesion is not None:
                    texto = datos.get("texto")
                    if isinstance(texto, str) and 0 < len(texto) <= ENTRADA_MAXIMA:
                        await asyncio.to_thread(sesion.escribir, texto)
                elif tipo == "tam" and sesion is not None:
                    await asyncio.to_thread(
                        sesion.tamano,
                        recortar(datos.get("cols"), COLUMNAS, sesion.cols),
                        recortar(datos.get("filas"), FILAS, sesion.filas),
                    )
                elif tipo == "reiniciar":
                    log.info("Terminal reiniciada desde la tablet")
                    await terminal.abrir(
                        recortar(datos.get("cols"), COLUMNAS, 80), recortar(datos.get("filas"), FILAS, 24)
                    )
                    await enviar(websocket, "inicio", {"shell": config.shell})
        except WebSocketDisconnect:
            pass
        except OSError as error:
            log.warning("Terminal: %s", error)
            try:
                await enviar(websocket, "fin", {"codigo": None, "error": str(error)})
                await websocket.close()
            except Exception:  # noqa: BLE001
                pass
        finally:
            if terminal.cliente is websocket:
                terminal.cliente = None
            log.info("Terminal: tablet desconectada (%s)", ip)

    nucleo.tareas.append(terminal.emisor)
