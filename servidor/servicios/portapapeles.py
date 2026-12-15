"""
Portapapeles de la PC: historial de los últimos textos copiados y snippets de config.yaml.
Pegar = poner el texto en el portapapeles y mandar Ctrl+V, así respeta acentos y ñ en
cualquier app.

El historial vive solo en memoria (nunca se escribe a disco) y se puede pausar. Además se
ignora lo que los gestores de contraseñas marcan como privado (KeePass, Bitwarden, 1Password
y el propio Windows usan los formatos "ExcludeClipboardContentFromMonitorProcessing" y
"CanIncludeInClipboardHistory").
"""

from __future__ import annotations

import asyncio
import ctypes
import itertools
import logging
import sys
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from typing import Any

from servidor.despachador import Conexion, DatoInvalido, Datos, leer_numero
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

INTERVALO = 0.5
VISTA_PREVIA = 300            # caracteres que se mandan a la tablet por elemento
TEXTO_MAXIMO = 100_000        # textos más largos no se guardan en el historial
ESPERA_RESTAURAR = 0.6        # tras pegar un snippet, cuánto esperar para devolver el portapapeles
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


class Portapapeles:
    """Acceso mínimo al portapapeles de Windows con ctypes. Usar siempre desde un mismo hilo."""

    def __init__(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None. Lanza RuntimeError fuera de Windows.
        """
        if sys.platform != "win32":
            raise RuntimeError("el portapapeles solo está implementado para Windows")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u, k = self.user32, self.kernel32
        u.OpenClipboard.argtypes, u.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
        u.CloseClipboard.argtypes, u.CloseClipboard.restype = [], wintypes.BOOL
        u.EmptyClipboard.argtypes, u.EmptyClipboard.restype = [], wintypes.BOOL
        u.GetClipboardData.argtypes, u.GetClipboardData.restype = [wintypes.UINT], wintypes.HANDLE
        u.SetClipboardData.argtypes, u.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
        u.IsClipboardFormatAvailable.argtypes, u.IsClipboardFormatAvailable.restype = [wintypes.UINT], wintypes.BOOL
        u.RegisterClipboardFormatW.argtypes, u.RegisterClipboardFormatW.restype = [wintypes.LPCWSTR], wintypes.UINT
        u.GetClipboardSequenceNumber.argtypes, u.GetClipboardSequenceNumber.restype = [], wintypes.DWORD
        k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
        k.GlobalLock.argtypes, k.GlobalLock.restype = [wintypes.HGLOBAL], wintypes.LPVOID
        k.GlobalUnlock.argtypes, k.GlobalUnlock.restype = [wintypes.HGLOBAL], wintypes.BOOL
        k.GlobalSize.argtypes, k.GlobalSize.restype = [wintypes.HGLOBAL], ctypes.c_size_t
        k.GlobalFree.argtypes, k.GlobalFree.restype = [wintypes.HGLOBAL], wintypes.HGLOBAL
        self.formato_excluir = u.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
        self.formato_historial = u.RegisterClipboardFormatW("CanIncludeInClipboardHistory")

    def secuencia(self) -> int:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        int: número que Windows incrementa con cada cambio del portapapeles (no hace falta abrirlo).
        """
        return int(self.user32.GetClipboardSequenceNumber())

    def _abrir(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None. Reintenta un momento si otra app lo tiene abierto; si no, lanza OSError.
        """
        for _ in range(20):
            if self.user32.OpenClipboard(None):
                return
            time.sleep(0.02)
        raise OSError("el portapapeles está ocupado por otra app")

    def _privado(self) -> bool:
        """
        inputs:
        ----------
        (ninguno; el portapapeles debe estar abierto)

        outputs
        ----------
        bool: True si la app que copió pidió que no se guarde (gestores de contraseñas).
        """
        if self.user32.IsClipboardFormatAvailable(self.formato_excluir):
            return True
        if self.user32.IsClipboardFormatAvailable(self.formato_historial):
            manija = self.user32.GetClipboardData(self.formato_historial)
            puntero = self.kernel32.GlobalLock(manija) if manija else None
            if puntero:
                try:
                    return ctypes.c_uint32.from_address(puntero).value == 0
                finally:
                    self.kernel32.GlobalUnlock(manija)
        return False

    def leer(self) -> tuple[str | None, bool]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        tuple[str | None, bool]: (texto o None si no hay texto, True si está marcado como privado).
        """
        self._abrir()
        try:
            privado = self._privado()
            if not self.user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return None, privado
            manija = self.user32.GetClipboardData(CF_UNICODETEXT)
            if not manija:
                return None, privado
            puntero = self.kernel32.GlobalLock(manija)
            if not puntero:
                return None, privado
            try:
                caracteres = self.kernel32.GlobalSize(manija) // 2
                return ctypes.wstring_at(puntero, caracteres).split("\0", 1)[0], privado
            finally:
                self.kernel32.GlobalUnlock(manija)
        finally:
            self.user32.CloseClipboard()

    def escribir(self, texto: str) -> None:
        """
        inputs:
        ----------
        texto (str): texto a poner en el portapapeles.

        outputs
        ----------
        None. Lanza OSError si Windows no lo acepta.
        """
        datos = texto.encode("utf-16-le") + b"\0\0"
        self._abrir()
        try:
            self.user32.EmptyClipboard()
            manija = self.kernel32.GlobalAlloc(GMEM_MOVEABLE, len(datos))
            if not manija:
                raise OSError("sin memoria para el portapapeles")
            puntero = self.kernel32.GlobalLock(manija)
            ctypes.memmove(puntero, datos, len(datos))
            self.kernel32.GlobalUnlock(manija)
            if not self.user32.SetClipboardData(CF_UNICODETEXT, manija):
                self.kernel32.GlobalFree(manija)  # si Windows no la tomó, sigue siendo nuestra
                raise OSError("Windows no aceptó el texto")
        finally:
            self.user32.CloseClipboard()


class Historial:
    """Últimos textos copiados, el más reciente primero. Sin repetidos."""

    def __init__(self, maximo: int) -> None:
        """
        inputs:
        ----------
        maximo (int): cuántos textos guardar.

        outputs
        ----------
        None
        """
        self.maximo = maximo
        self.elementos: OrderedDict[int, tuple[str, float]] = OrderedDict()
        self.contador = itertools.count(1)

    def agregar(self, texto: str) -> bool:
        """
        inputs:
        ----------
        texto (str): texto copiado.

        outputs
        ----------
        bool: True si el historial cambió. Si el texto ya estaba, sube al principio.
        """
        if not texto.strip() or len(texto) > TEXTO_MAXIMO:
            return False
        for identificador, (existente, _) in self.elementos.items():
            if existente == texto:
                if next(reversed(self.elementos)) == identificador:
                    return False
                del self.elementos[identificador]
                break
        self.elementos[next(self.contador)] = (texto, time.time())
        while len(self.elementos) > self.maximo:
            self.elementos.popitem(last=False)
        return True

    def texto(self, identificador: int) -> str:
        """
        inputs:
        ----------
        identificador (int): id del elemento.

        outputs
        ----------
        str: su texto. Lanza DatoInvalido si ya no está.
        """
        if identificador not in self.elementos:
            raise DatoInvalido("Ese texto ya no está en el historial")
        return self.elementos[identificador][0]

    def quitar(self, identificador: int | None) -> None:
        """
        inputs:
        ----------
        identificador (int | None): elemento a borrar, o None para borrar todo.

        outputs
        ----------
        None
        """
        if identificador is None:
            self.elementos.clear()
        else:
            self.elementos.pop(identificador, None)

    def lista(self) -> list[dict[str, Any]]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        list[dict[str, Any]]: [{"id", "vista", "largo", "hora"}], el más reciente primero.
        """
        return [
            {"id": i, "vista": texto[:VISTA_PREVIA], "largo": len(texto), "hora": int(hora * 1000)}
            for i, (texto, hora) in reversed(self.elementos.items())
        ]


def crear_pegador() -> Any:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    Any: función sin argumentos que manda Ctrl+V a la ventana activa (con pynput).
    """
    from pynput.keyboard import Controller, Key, KeyCode

    teclado = Controller()
    tecla_v = KeyCode.from_vk(0x56)  # por código virtual: funciona igual con cualquier distribución

    def pegar() -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: presiona y suelta Ctrl+V.
        """
        with teclado.pressed(Key.ctrl):
            teclado.press(tecla_v)
            teclado.release(tecla_v)

    return pegar


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------


def registrar(nucleo: Nucleo) -> None:
    """
    Acciones:
        portapapeles.pegar   {"id"}       copia ese texto del historial y lo pega (Ctrl+V)
        portapapeles.copiar  {"id"}       solo lo copia
        portapapeles.borrar  {"id"} o {}  borra uno o todo el historial
        portapapeles.pausa   {}           pausa o reanuda el historial
        snippet.pegar        {"id"}       pega un snippet y devuelve el portapapeles como estaba
    Mensajes: "portapapeles.estado" {habilitado, pausado, elementos} y "snippets.lista".

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    config = nucleo.config.portapapeles
    snippets = nucleo.config.snippets
    portapapeles = Portapapeles()
    pegar_teclas = crear_pegador()
    historial = Historial(config.maximo)
    hilo = ThreadPoolExecutor(max_workers=1, thread_name_prefix="portapapeles")
    estado_vivo = {"pausado": False, "propia": -1}  # propia: secuencia de lo que escribió el panel
    registro = nucleo.despachador.registrar

    async def en_hilo(funcion: Any, *argumentos: Any) -> Any:
        """
        inputs:
        ----------
        funcion (Any): función bloqueante que toca el portapapeles o el teclado.
        *argumentos (Any): sus argumentos.

        outputs
        ----------
        Any: lo que regrese la función.
        """
        return await asyncio.get_running_loop().run_in_executor(hilo, funcion, *argumentos)

    def estado() -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"habilitado", "pausado", "elementos"}.
        """
        return {
            "habilitado": config.historial,
            "pausado": estado_vivo["pausado"],
            "elementos": historial.lista() if config.historial else [],
        }

    async def difundir() -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: manda el estado a todas las tablets.
        """
        await nucleo.centro.difundir("portapapeles.estado", estado())

    def escribir_propio(texto: str) -> None:
        """
        inputs:
        ----------
        texto (str): texto que pone el panel.

        outputs
        ----------
        None: lo escribe y recuerda la secuencia para no volverlo a meter al historial.
        """
        portapapeles.escribir(texto)
        estado_vivo["propia"] = portapapeles.secuencia()

    def pegar_texto(texto: str, restaurar: bool) -> None:
        """
        inputs:
        ----------
        texto (str): texto a pegar.
        restaurar (bool): devolver después lo que había en el portapapeles (solo si era texto).

        outputs
        ----------
        None
        """
        anterior = portapapeles.leer()[0] if restaurar else None
        escribir_propio(texto)
        pegar_teclas()
        if anterior is not None:
            time.sleep(ESPERA_RESTAURAR)  # la app destino lee el portapapeles después del Ctrl+V
            escribir_propio(anterior)

    def leer_id(datos: Datos) -> int:
        """
        inputs:
        ----------
        datos (Datos): {"id"}.

        outputs
        ----------
        int: el id como entero.
        """
        return int(leer_numero(datos, "id", 0, 2**31))

    async def pegar(datos: Datos, _c: Conexion) -> None:
        """
        Acción portapapeles.pegar.

        inputs:
        ----------
        datos (Datos): {"id"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None: el texto queda en el portapapeles y sube al principio del historial.
        """
        texto = historial.texto(leer_id(datos))
        await en_hilo(pegar_texto, texto, False)
        if historial.agregar(texto):
            await difundir()

    async def copiar(datos: Datos, _c: Conexion) -> None:
        """
        Acción portapapeles.copiar.

        inputs:
        ----------
        datos (Datos): {"id"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        texto = historial.texto(leer_id(datos))
        await en_hilo(escribir_propio, texto)
        if historial.agregar(texto):
            await difundir()

    async def borrar(datos: Datos, _c: Conexion) -> None:
        """
        Acción portapapeles.borrar.

        inputs:
        ----------
        datos (Datos): {"id"} para uno, {} para todos.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        historial.quitar(leer_id(datos) if "id" in datos else None)
        await difundir()

    async def pausa(_d: Datos, _c: Conexion) -> None:
        """
        Acción portapapeles.pausa: alterna pausar/reanudar el historial.

        inputs:
        ----------
        _d (Datos): sin datos.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        estado_vivo["pausado"] = not estado_vivo["pausado"]
        if not estado_vivo["pausado"]:
            # Lo copiado durante la pausa no entra al reanudar.
            estado_vivo["propia"] = await en_hilo(portapapeles.secuencia)
        log.info("Historial del portapapeles %s", "en pausa" if estado_vivo["pausado"] else "reanudado")
        await difundir()

    async def pegar_snippet(datos: Datos, _c: Conexion) -> None:
        """
        Acción snippet.pegar.

        inputs:
        ----------
        datos (Datos): {"id"}: posición del snippet en config.yaml.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        indice = leer_id(datos)
        if indice >= len(snippets):
            raise DatoInvalido("Snippet desconocido")
        await en_hilo(pegar_texto, snippets[indice].texto, True)

    def revisar(ultima: int) -> tuple[int, str | None]:
        """
        inputs:
        ----------
        ultima (int): última secuencia vista.

        outputs
        ----------
        tuple[int, str | None]: secuencia actual y el texto nuevo a guardar (None si no hay que
        guardar nada: no cambió, lo puso el panel, no es texto o es privado).
        """
        actual = portapapeles.secuencia()
        if actual == ultima or actual == estado_vivo["propia"]:
            return actual, None
        texto, privado = portapapeles.leer()
        if privado:
            log.debug("Portapapeles privado: no se guarda")
            return actual, None
        return actual, texto

    async def ciclo() -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: revisa el portapapeles cada INTERVALO segundos y guarda los textos nuevos.
        """
        if not config.historial:
            return
        ultima = await en_hilo(portapapeles.secuencia)
        while True:
            await asyncio.sleep(INTERVALO)
            if estado_vivo["pausado"]:
                continue
            try:
                ultima, texto = await en_hilo(revisar, ultima)
            except OSError as error:
                log.debug("No se pudo leer el portapapeles: %s", error)
                continue
            if texto is not None and historial.agregar(texto):
                await difundir()

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None: le manda snippets e historial.
        """
        await conexion.enviar(
            "snippets.lista",
            {"snippets": [{"id": i, "nombre": s.nombre, "vista": s.texto[:VISTA_PREVIA]} for i, s in enumerate(snippets)]},
        )
        await conexion.enviar("portapapeles.estado", estado())

    registro("portapapeles.pegar", pegar)
    registro("portapapeles.copiar", copiar)
    registro("portapapeles.borrar", borrar)
    registro("portapapeles.pausa", pausa)
    registro("snippet.pegar", pegar_snippet)
    nucleo.tareas.append(ciclo)
    nucleo.al_conectar.append(al_conectar)
