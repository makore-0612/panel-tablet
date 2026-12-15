"""
Trackpad, scroll y teclado de la tablet hacia la PC, con pynput. Las llamadas corren en un único
hilo propio para conservar el orden de los eventos sin bloquear el servidor.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pynput.keyboard import Controller as Teclado
from pynput.keyboard import Key, KeyCode
from pynput.mouse import Button
from pynput.mouse import Controller as Raton

from servidor.config import ConfigEntrada
from servidor.despachador import Conexion, DatoInvalido, Datos, leer_numero, leer_opcion, leer_texto
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

DELTA_RUEDA = 120  # unidades de Windows por "clic" de rueda
DELTA_MAXIMO = 4000  # px por mensaje; más que eso es un error o un abuso
LARGO_MAXIMO_TEXTO = 2000

BOTONES = {"izq": Button.left, "der": Button.right, "medio": Button.middle}
TECLAS_ESPECIALES: dict[str, Key] = {
    "esc": Key.esc,
    "tab": Key.tab,
    "enter": Key.enter,
    "retroceso": Key.backspace,
    "suprimir": Key.delete,
    "espacio": Key.space,
    "arriba": Key.up,
    "abajo": Key.down,
    "izquierda": Key.left,
    "derecha": Key.right,
    "inicio": Key.home,
    "fin": Key.end,
    "repag": Key.page_up,
    "avpag": Key.page_down,
    **{f"f{n}": getattr(Key, f"f{n}") for n in range(1, 13)},
}
MODIFICADORES: dict[str, Key] = {"ctrl": Key.ctrl, "alt": Key.alt, "shift": Key.shift, "win": Key.cmd}


class CurvaPuntero:
    """Convierte deltas del dedo en píxeles de cursor, con aceleración y sin perder fracciones."""

    def __init__(self, sensibilidad: float, aceleracion: float) -> None:
        """
        inputs:
        ----------
        sensibilidad (float): multiplicador base.
        aceleracion (float): exponente de la curva (1 = lineal).

        outputs
        ----------
        None
        """
        self.sensibilidad = sensibilidad
        self.aceleracion = aceleracion
        self._resto_x = 0.0
        self._resto_y = 0.0

    def aplicar(self, dx: float, dy: float) -> tuple[int, int]:
        """
        Aplica la curva: ganancia = sensibilidad · rapidez^(aceleracion − 1), con la rapidez medida
        en px por cuadro. Debajo de 1 px la ganancia es lineal para no matar los movimientos finos.
        Las fracciones sobrantes se guardan para el siguiente movimiento.

        inputs:
        ----------
        dx (float): desplazamiento horizontal del dedo, en px de la tablet.
        dy (float): desplazamiento vertical del dedo, en px de la tablet.

        outputs
        ----------
        tuple[int, int]: píxeles enteros que se mueve el cursor.
        """
        rapidez = math.hypot(dx, dy)
        if rapidez == 0:
            return 0, 0
        ganancia = self.sensibilidad * max(rapidez, 1.0) ** (self.aceleracion - 1)
        x = dx * ganancia + self._resto_x
        y = dy * ganancia + self._resto_y
        entero_x, entero_y = int(x), int(y)  # trunca hacia cero
        self._resto_x, self._resto_y = x - entero_x, y - entero_y
        return entero_x, entero_y


class AcumuladorRueda:
    """Convierte px de dedo en unidades de rueda de Windows (120 = un clic), sin perder fracciones."""

    def __init__(self, px_por_paso: float, natural: bool) -> None:
        """
        inputs:
        ----------
        px_por_paso (float): px de dedo que equivalen a un clic de rueda.
        natural (bool): True = el contenido sigue al dedo, como en el celular.

        outputs
        ----------
        None
        """
        self.factor = DELTA_RUEDA / px_por_paso
        self.signo = 1 if natural else -1
        self._resto_x = 0.0
        self._resto_y = 0.0

    def aplicar(self, dx: float, dy: float) -> tuple[int, int]:
        """
        inputs:
        ----------
        dx (float): desplazamiento horizontal de los dos dedos, en px.
        dy (float): desplazamiento vertical de los dos dedos, en px.

        outputs
        ----------
        tuple[int, int]: (horizontal, vertical) en unidades de rueda. Vertical positivo = hacia arriba;
            horizontal positivo = hacia la derecha (convención de Windows).
        """
        # Natural: subir el dedo (dy < 0) hace bajar la vista → rueda negativa.
        y = self.signo * dy * self.factor + self._resto_y
        x = -self.signo * dx * self.factor + self._resto_x
        entero_x, entero_y = int(x), int(y)
        self._resto_x, self._resto_y = x - entero_x, y - entero_y
        return entero_x, entero_y


def tecla_de(nombre: str) -> Key | KeyCode:
    """
    Traduce el nombre que manda la tablet a una tecla de pynput.

    inputs:
    ----------
    nombre (str): tecla especial ("esc", "f5", ...) o un solo carácter ("c").

    outputs
    ----------
    Key | KeyCode: la tecla. Lanza DatoInvalido si no se reconoce.
    """
    if nombre in TECLAS_ESPECIALES:
        return TECLAS_ESPECIALES[nombre]
    if len(nombre) == 1 and nombre.isprintable():
        return KeyCode.from_char(nombre.lower())
    raise DatoInvalido(f"Tecla desconocida: '{nombre}'")


def _ajustar_dpi() -> None:
    """
    Hace al proceso consciente del DPI para que el cursor no se escale en monitores con zoom.

    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # por monitor
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


class Entrada:
    """Mouse y teclado de la PC, manejados desde un hilo propio."""

    def __init__(self, config: ConfigEntrada) -> None:
        """
        inputs:
        ----------
        config (ConfigEntrada): sensibilidad, aceleración y scroll.

        outputs
        ----------
        None
        """
        _ajustar_dpi()
        self.raton = Raton()
        self.teclado = Teclado()
        self.curva = CurvaPuntero(config.sensibilidad, config.aceleracion)
        self.rueda = AcumuladorRueda(config.scroll_px_por_paso, config.scroll_natural)
        self.presionados: set[Button] = set()
        self._hilo = ThreadPoolExecutor(max_workers=1, thread_name_prefix="entrada")

    async def ejecutar(self, funcion: Callable[..., None], *argumentos: Any) -> None:
        """
        inputs:
        ----------
        funcion (Callable[..., None]): método bloqueante a ejecutar en el hilo de entrada.
        *argumentos (Any): sus argumentos.

        outputs
        ----------
        None
        """
        await asyncio.get_running_loop().run_in_executor(self._hilo, funcion, *argumentos)

    def mover(self, dx: float, dy: float) -> None:
        """
        inputs:
        ----------
        dx (float): delta horizontal del dedo.
        dy (float): delta vertical del dedo.

        outputs
        ----------
        None
        """
        x, y = self.curva.aplicar(dx, dy)
        if x or y:
            self.raton.move(x, y)

    def desplazar(self, dx: float, dy: float) -> None:
        """
        inputs:
        ----------
        dx (float): delta horizontal de dos dedos.
        dy (float): delta vertical de dos dedos.

        outputs
        ----------
        None
        """
        x, y = self.rueda.aplicar(dx, dy)
        # pynput multiplica por 120 y trunca: se suma medio paso para que la división no pierda 1 unidad.
        if y:
            self.raton.scroll(0, (y + math.copysign(0.5, y)) / DELTA_RUEDA)
        if x:
            self.raton.scroll((x + math.copysign(0.5, x)) / DELTA_RUEDA, 0)

    def clic(self, boton: Button, veces: int) -> None:
        """
        inputs:
        ----------
        boton (Button): botón del mouse.
        veces (int): 1 = clic, 2 = doble clic.

        outputs
        ----------
        None
        """
        self.raton.click(boton, veces)

    def presionar(self, boton: Button) -> None:
        """
        inputs:
        ----------
        boton (Button): botón a mantener presionado (para arrastrar).

        outputs
        ----------
        None
        """
        self.raton.press(boton)
        self.presionados.add(boton)

    def soltar(self, boton: Button) -> None:
        """
        inputs:
        ----------
        boton (Button): botón a soltar.

        outputs
        ----------
        None
        """
        self.raton.release(boton)
        self.presionados.discard(boton)

    def soltar_todo(self) -> None:
        """
        Suelta los botones que quedaron presionados (ej. si la tablet se desconecta a media arrastrada).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        for boton in list(self.presionados):
            self.soltar(boton)

    def escribir(self, texto: str) -> None:
        """
        Escribe texto con eventos Unicode, así respeta acentos y ñ sin importar la distribución del teclado.

        inputs:
        ----------
        texto (str): texto a escribir.

        outputs
        ----------
        None
        """
        self.teclado.type(texto)

    def tecla(self, tecla: Key | KeyCode, modificadores: list[Key]) -> None:
        """
        Pulsa una tecla, opcionalmente con modificadores (ej. Ctrl+C).

        inputs:
        ----------
        tecla (Key | KeyCode): tecla principal.
        modificadores (list[Key]): teclas que se mantienen presionadas mientras tanto.

        outputs
        ----------
        None
        """
        presionadas: list[Key] = []
        try:
            for modificador in modificadores:
                self.teclado.press(modificador)
                presionadas.append(modificador)
            self.teclado.tap(tecla)
        finally:
            for modificador in reversed(presionadas):
                self.teclado.release(modificador)


def _leer_modificadores(datos: Datos) -> list[Key]:
    """
    inputs:
    ----------
    datos (Datos): parámetros con "modificadores" opcional (lista de "ctrl", "alt", "shift", "win").

    outputs
    ----------
    list[Key]: modificadores sin repetir. Lanza DatoInvalido si alguno no se reconoce.
    """
    nombres = datos.get("modificadores", [])
    if not isinstance(nombres, list) or len(nombres) > 4:
        raise DatoInvalido("'modificadores' debe ser una lista corta")
    teclas: list[Key] = []
    for nombre in nombres:
        if nombre not in MODIFICADORES:
            raise DatoInvalido(f"Modificador desconocido: '{nombre}'")
        if MODIFICADORES[nombre] not in teclas:
            teclas.append(MODIFICADORES[nombre])
    return teclas


def registrar(nucleo: Nucleo) -> None:
    """
    Registra las acciones `trackpad.*` y `teclado.*`, y suelta los botones si la tablet se desconecta.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    entrada = Entrada(nucleo.config.entrada)
    registro = nucleo.despachador.registrar

    def leer_delta(datos: Datos) -> tuple[float, float]:
        """
        inputs:
        ----------
        datos (Datos): {"dx", "dy"}.

        outputs
        ----------
        tuple[float, float]: los deltas acotados.
        """
        return (
            leer_numero(datos, "dx", -DELTA_MAXIMO, DELTA_MAXIMO, 0),
            leer_numero(datos, "dy", -DELTA_MAXIMO, DELTA_MAXIMO, 0),
        )

    async def mover(datos: Datos, _c: Conexion) -> None:
        """
        Acción trackpad.mover: mueve el cursor.

        inputs:
        ----------
        datos (Datos): {"dx", "dy"} en px del dedo.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await entrada.ejecutar(entrada.mover, *leer_delta(datos))

    async def desplazar(datos: Datos, _c: Conexion) -> None:
        """
        Acción trackpad.scroll: rueda del mouse.

        inputs:
        ----------
        datos (Datos): {"dx", "dy"} en px de dos dedos.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await entrada.ejecutar(entrada.desplazar, *leer_delta(datos))

    async def clic(datos: Datos, _c: Conexion) -> None:
        """
        Acción trackpad.clic.

        inputs:
        ----------
        datos (Datos): {"boton": izq|der|medio, "veces": 1–3}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        boton = BOTONES[leer_opcion(datos, "boton", BOTONES, "izq")]
        await entrada.ejecutar(entrada.clic, boton, int(leer_numero(datos, "veces", 1, 3, 1)))

    async def presionar(datos: Datos, _c: Conexion) -> None:
        """
        Acción trackpad.presionar: mantiene un botón (arrastrar).

        inputs:
        ----------
        datos (Datos): {"boton"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await entrada.ejecutar(entrada.presionar, BOTONES[leer_opcion(datos, "boton", BOTONES, "izq")])

    async def soltar(datos: Datos, _c: Conexion) -> None:
        """
        Acción trackpad.soltar.

        inputs:
        ----------
        datos (Datos): {"boton"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await entrada.ejecutar(entrada.soltar, BOTONES[leer_opcion(datos, "boton", BOTONES, "izq")])

    async def escribir(datos: Datos, _c: Conexion) -> None:
        """
        Acción teclado.texto: escribe texto Unicode.

        inputs:
        ----------
        datos (Datos): {"texto"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await entrada.ejecutar(entrada.escribir, leer_texto(datos, "texto", LARGO_MAXIMO_TEXTO))

    async def tecla(datos: Datos, _c: Conexion) -> None:
        """
        Acción teclado.tecla: una tecla con modificadores opcionales.

        inputs:
        ----------
        datos (Datos): {"tecla", "modificadores": [ctrl|alt|shift|win]}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await entrada.ejecutar(entrada.tecla, tecla_de(leer_texto(datos, "tecla", 20)), _leer_modificadores(datos))

    async def al_desconectar(_c: Conexion) -> None:
        """
        Suelta los botones del mouse si la tablet se fue a media arrastrada.

        inputs:
        ----------
        _c (Conexion): tablet que se desconectó.

        outputs
        ----------
        None
        """
        await entrada.ejecutar(entrada.soltar_todo)

    registro("trackpad.mover", mover)
    registro("trackpad.scroll", desplazar)
    registro("trackpad.clic", clic)
    registro("trackpad.presionar", presionar)
    registro("trackpad.soltar", soltar)
    registro("teclado.texto", escribir)
    registro("teclado.tecla", tecla)
    nucleo.al_desconectar.append(al_desconectar)
