"""
Pomodoro: el estado vive en el servidor, así que no se pierde si la tablet se recarga o se
duerme. La tablet solo dibuja: recibe la hora de fin (en el reloj de la PC) y cuenta sola.

Ciclo: trabajo → descanso → trabajo → ... y cada `ciclos_para_largo` pomodoros, un descanso
largo. Al terminar una fase se avisa (pitido y destello) y la siguiente espera a que se toque
Iniciar.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from servidor.config import ConfigPomodoro
from servidor.despachador import Conexion, Datos
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

NOMBRES = {"trabajo": "Trabajo", "descanso": "Descanso", "descanso_largo": "Descanso largo"}


class Pomodoro:
    """Máquina de estados del pomodoro. Tiempos en segundos (float) del reloj dado."""

    def __init__(self, config: ConfigPomodoro, reloj: Callable[[], float] = time.time) -> None:
        """
        inputs:
        ----------
        config (ConfigPomodoro): duraciones en minutos.
        reloj (Callable[[], float]): hora actual en segundos (las pruebas lo controlan).

        outputs
        ----------
        None: empieza detenido, en la fase de trabajo.
        """
        self.config = config
        self.reloj = reloj
        self.completados = 0
        self._preparar("trabajo")

    def duracion(self, fase: str) -> int:
        """
        inputs:
        ----------
        fase (str): "trabajo", "descanso" o "descanso_largo".

        outputs
        ----------
        int: duración de la fase en segundos.
        """
        return {"trabajo": self.config.trabajo, "descanso": self.config.descanso,
                "descanso_largo": self.config.descanso_largo}[fase] * 60

    def _preparar(self, fase: str) -> None:
        """
        inputs:
        ----------
        fase (str): fase nueva.

        outputs
        ----------
        None: la deja detenida y completa.
        """
        self.fase = fase
        self.estado = "detenido"
        self.restante = float(self.duracion(fase))
        self.fin: float | None = None

    def siguiente_fase(self) -> str:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        str: la fase que sigue a la actual (contando el pomodoro actual si es de trabajo).
        """
        if self.fase != "trabajo":
            return "trabajo"
        return "descanso_largo" if (self.completados + 1) % self.config.ciclos_para_largo == 0 else "descanso"

    def iniciar(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: empieza o reanuda la cuenta.
        """
        if self.estado != "corriendo":
            self.estado = "corriendo"
            self.fin = self.reloj() + self.restante

    def pausar(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        if self.estado == "corriendo" and self.fin is not None:
            self.restante = max(0.0, self.fin - self.reloj())
            self.estado = "pausado"
            self.fin = None

    def saltar(self) -> None:
        """
        Termina la fase actual sin esperar (un trabajo saltado no cuenta como completado).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        siguiente = self.siguiente_fase()
        self._preparar(siguiente)

    def reiniciar(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: vuelve al primer trabajo, sin pomodoros completados.
        """
        self.completados = 0
        self._preparar("trabajo")

    def revisar(self) -> str | None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        str | None: la fase que acaba de terminar (y ya se pasó a la siguiente), o None.
        """
        if self.estado != "corriendo" or self.fin is None or self.reloj() < self.fin:
            return None
        terminada = self.fase
        siguiente = self.siguiente_fase()
        if terminada == "trabajo":
            self.completados += 1
        self._preparar(siguiente)
        return terminada

    def estado_dict(self) -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"fase", "nombre", "estado", "fin" (ms, solo corriendo), "restante" (s),
        "duracion" (s), "completados", "ciclos_para_largo", "siguiente"}.
        """
        restante = self.restante if self.fin is None else max(0.0, self.fin - self.reloj())
        return {
            "fase": self.fase,
            "nombre": NOMBRES[self.fase],
            "estado": self.estado,
            "fin": int(self.fin * 1000) if self.fin is not None else None,
            "restante": round(restante),
            "duracion": self.duracion(self.fase),
            "completados": self.completados,
            "ciclos_para_largo": self.config.ciclos_para_largo,
            "siguiente": NOMBRES[self.siguiente_fase()],
        }


def registrar(nucleo: Nucleo) -> None:
    """
    Acciones: pomodoro.iniciar, pomodoro.pausar, pomodoro.saltar, pomodoro.reiniciar (sin datos).
    Mensajes: "pomodoro.estado" al conectar y en cada cambio; "aviso" (con alerta) al terminar
    una fase.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    pomodoro = Pomodoro(nucleo.config.pomodoro)

    async def difundir() -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        await nucleo.centro.difundir("pomodoro.estado", pomodoro.estado_dict())

    def accion(metodo: Callable[[], None]) -> Callable[[Datos, Conexion], Any]:
        """
        inputs:
        ----------
        metodo (Callable[[], None]): método del pomodoro.

        outputs
        ----------
        Callable[[Datos, Conexion], Any]: manejador que lo llama y difunde el estado.
        """
        async def manejador(_d: Datos, _c: Conexion) -> None:
            """
            inputs:
            ----------
            _d (Datos): sin datos.
            _c (Conexion): tablet que lo pide.

            outputs
            ----------
            None
            """
            metodo()
            await difundir()

        return manejador

    async def ciclo() -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: revisa cada medio segundo si terminó la fase y avisa.
        """
        while True:
            await asyncio.sleep(0.5)
            terminada = pomodoro.revisar()
            if terminada is None:
                continue
            estado = pomodoro.estado_dict()
            minutos = estado["duracion"] // 60
            log.info("Pomodoro: terminó %s", NOMBRES[terminada])
            await difundir()
            await nucleo.centro.difundir("aviso", {
                "titulo": f"Terminó: {NOMBRES[terminada].lower()}",
                "texto": f"Sigue {estado['nombre'].lower()} de {minutos} min. Toca Iniciar en el pomodoro.",
                "alerta": True,
            })

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None
        """
        await conexion.enviar("pomodoro.estado", pomodoro.estado_dict())

    for nombre in ("iniciar", "pausar", "saltar", "reiniciar"):
        nucleo.despachador.registrar(f"pomodoro.{nombre}", accion(getattr(pomodoro, nombre)))
    nucleo.tareas.append(ciclo)
    nucleo.al_conectar.append(al_conectar)
