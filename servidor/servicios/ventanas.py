"""
Ventanas y energía de la PC.

- Ventanas: atajos de Windows mandados con pynput (mover la ventana activa de monitor,
  maximizar, mostrar el escritorio, cambiar de escritorio virtual, Alt+Tab).
- Energía: bloquear, suspender, reiniciar y apagar. La tablet pide mantener presionado
  1 s y además manda {"confirmado": true}; reiniciar y apagar esperan ESPERA_APAGADO
  segundos para poder cancelarse.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import subprocess
from collections.abc import Callable
from typing import Any

from servidor.despachador import Conexion, DatoInvalido, Datos, leer_opcion
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

ESPERA_APAGADO = 10   # s antes de reiniciar o apagar (shutdown /t)
CREAR_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# atajo → (modificadores, tecla). Los nombres son de pynput.keyboard.Key, o un carácter.
ATAJOS: dict[str, tuple[list[str], str]] = {
    "monitor_izquierda": (["cmd", "shift"], "left"),
    "monitor_derecha": (["cmd", "shift"], "right"),
    "maximizar": (["cmd"], "up"),
    "escritorio": (["cmd"], "d"),
    "escritorio_izquierda": (["cmd", "ctrl"], "left"),
    "escritorio_derecha": (["cmd", "ctrl"], "right"),
    "alt_tab": (["alt"], "tab"),
}


def comando_energia(accion: str) -> list[str] | None:
    """
    inputs:
    ----------
    accion (str): "reiniciar", "apagar" o "cancelar".

    outputs
    ----------
    list[str] | None: comando de `shutdown` para esa acción, o None si no usa shutdown.
    """
    if accion == "reiniciar":
        return ["shutdown", "/r", "/t", str(ESPERA_APAGADO), "/c", "Reinicio pedido desde el panel"]
    if accion == "apagar":
        return ["shutdown", "/s", "/t", str(ESPERA_APAGADO), "/c", "Apagado pedido desde el panel"]
    if accion == "cancelar":
        return ["shutdown", "/a"]
    return None


class Ventanas:
    """Manda atajos de teclado y ejecuta las acciones de energía."""

    def __init__(self, teclado: Any = None, ejecutar: Callable[[list[str]], int] | None = None) -> None:
        """
        inputs:
        ----------
        teclado (Any): controlador de pynput (las pruebas pasan uno falso).
        ejecutar (Callable[[list[str]], int] | None): corre un comando y regresa su código
            (las pruebas pasan uno falso).

        outputs
        ----------
        None
        """
        if teclado is None:
            from pynput.keyboard import Controller

            teclado = Controller()
        self.teclado = teclado
        self.ejecutar = ejecutar or self._ejecutar

    @staticmethod
    def _ejecutar(comando: list[str]) -> int:
        """
        inputs:
        ----------
        comando (list[str]): programa y argumentos.

        outputs
        ----------
        int: código de salida.
        """
        return subprocess.run(comando, capture_output=True, timeout=15, creationflags=CREAR_SIN_VENTANA).returncode

    def atajo(self, nombre: str) -> None:
        """
        inputs:
        ----------
        nombre (str): clave de ATAJOS.

        outputs
        ----------
        None: presiona los modificadores, la tecla, y suelta todo en orden inverso.
        """
        from pynput.keyboard import Key

        modificadores, tecla = ATAJOS[nombre]
        teclas = [getattr(Key, m) for m in modificadores]
        final = getattr(Key, tecla) if len(tecla) > 1 else tecla
        for t in teclas:
            self.teclado.press(t)
        try:
            self.teclado.press(final)
            self.teclado.release(final)
        finally:
            for t in reversed(teclas):
                self.teclado.release(t)

    def energia(self, accion: str) -> None:
        """
        inputs:
        ----------
        accion (str): "bloquear", "suspender", "reiniciar", "apagar" o "cancelar".

        outputs
        ----------
        None. Lanza DatoInvalido si Windows lo rechaza.
        """
        if accion == "bloquear":
            if not ctypes.windll.user32.LockWorkStation():  # type: ignore[attr-defined]
                raise DatoInvalido("Windows no dejó bloquear la sesión")
        elif accion == "suspender":
            # SetSuspendState(hibernar=False, forzar=False, sin_eventos_de_despertar=False).
            if not ctypes.windll.powrprof.SetSuspendState(False, False, False):  # type: ignore[attr-defined]
                raise DatoInvalido("Windows no dejó suspender")
        else:
            comando = comando_energia(accion)
            assert comando is not None
            codigo = self.ejecutar(comando)
            if codigo != 0:
                if accion == "cancelar":
                    raise DatoInvalido("No había nada que cancelar")
                raise DatoInvalido(f"shutdown falló (código {codigo})")


def registrar(nucleo: Nucleo) -> None:
    """
    Acciones:
        ventana.atajo  {"atajo"}                              (ver ATAJOS)
        energia        {"accion", "confirmado": true}         bloquear|suspender|reiniciar|apagar|cancelar
    Mensaje: "energia.programada" {accion, segundos} a todas las tablets tras reiniciar/apagar,
    y "energia.cancelada" si se cancela.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    ventanas = Ventanas()
    registro = nucleo.despachador.registrar

    async def atajo(datos: Datos, _c: Conexion) -> None:
        """
        Acción ventana.atajo.

        inputs:
        ----------
        datos (Datos): {"atajo"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await asyncio.to_thread(ventanas.atajo, leer_opcion(datos, "atajo", ATAJOS))

    async def energia(datos: Datos, _c: Conexion) -> None:
        """
        Acción energia.

        inputs:
        ----------
        datos (Datos): {"accion", "confirmado": true}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        accion = leer_opcion(datos, "accion", ["bloquear", "suspender", "reiniciar", "apagar", "cancelar"])
        if accion != "cancelar" and datos.get("confirmado") is not True:
            raise DatoInvalido("Falta confirmar la acción")
        log.warning("Energía: %s (pedido desde la tablet)", accion)
        if accion == "suspender":
            await asyncio.sleep(0.5)   # que la tablet alcance a recibir la respuesta
        await asyncio.to_thread(ventanas.energia, accion)
        if accion in ("reiniciar", "apagar"):
            await nucleo.centro.difundir("energia.programada", {"accion": accion, "segundos": ESPERA_APAGADO})
        elif accion == "cancelar":
            await nucleo.centro.difundir("energia.cancelada", {})

    registro("ventana.atajo", atajo)
    registro("energia", energia)
