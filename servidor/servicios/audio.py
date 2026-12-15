"""
Audio con pycaw: volumen maestro, mezclador por app, salida predeterminada y micrófono.
Todas las llamadas COM corren en un único hilo propio que inicializa COM una sola vez.
"""

from __future__ import annotations

import asyncio
import logging
import warnings
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, TypeVar

import comtypes
from pycaw.constants import DEVICE_STATE, AudioSessionState, EDataFlow, ERole
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

from servidor.despachador import Conexion, DatoInvalido, Datos, leer_numero, leer_texto
from servidor.servicios import Nucleo
from servidor.servicios._sondeo import Sondeo

log = logging.getLogger(__name__)

T = TypeVar("T")
ID_SISTEMA = "sistema"


@dataclass(frozen=True)
class SesionLeida:
    """Datos de una sesión de audio de Windows (una app puede tener varias)."""

    id: str
    nombre: str
    volumen: float
    silencio: bool


def nombre_de_proceso(nombre_exe: str | None) -> tuple[str, str]:
    """
    Convierte el nombre del ejecutable en (id, nombre visible) para agrupar sesiones de la misma app.

    inputs:
    ----------
    nombre_exe (str | None): ej. "Spotify.exe"; None para los sonidos del sistema (PID 0).

    outputs
    ----------
    tuple[str, str]: ej. ("spotify", "Spotify").
    """
    if not nombre_exe:
        return ID_SISTEMA, "Sistema"
    base = nombre_exe[:-4] if nombre_exe.lower().endswith(".exe") else nombre_exe
    return base.lower(), base[:1].upper() + base[1:]


def agrupar_sesiones(sesiones: list[SesionLeida]) -> list[dict[str, Any]]:
    """
    Junta las sesiones de una misma app (Chrome abre varias) en una sola fila del mezclador.

    inputs:
    ----------
    sesiones (list[SesionLeida]): sesiones activas leídas de Windows.

    outputs
    ----------
    list[dict[str, Any]]: filas {"id", "nombre", "volumen" (0–100), "silencio"}, con "Sistema" al final.
    """
    filas: dict[str, dict[str, Any]] = {}
    for sesion in sesiones:
        if sesion.id in filas:
            continue
        filas[sesion.id] = {
            "id": sesion.id,
            "nombre": sesion.nombre,
            "volumen": round(sesion.volumen * 100),
            "silencio": sesion.silencio,
        }
    return sorted(filas.values(), key=lambda f: (f["id"] == ID_SISTEMA, f["nombre"].lower()))


class ControlAudio:
    """Acceso a pycaw desde un solo hilo con COM inicializado."""

    def __init__(self, bocina: str) -> None:
        """
        inputs:
        ----------
        bocina (str): parte del nombre de la bocina Bluetooth ("" = no vigilarla).

        outputs
        ----------
        None
        """
        self.bocina = bocina.strip()
        self._hilo = ThreadPoolExecutor(max_workers=1, thread_name_prefix="audio-com", initializer=comtypes.CoInitialize)

    async def _en_hilo(self, funcion: Callable[..., T], *argumentos: Any) -> T:
        """
        Ejecuta una función COM en el hilo de audio.

        inputs:
        ----------
        funcion (Callable[..., T]): función a ejecutar.
        *argumentos (Any): argumentos para la función.

        outputs
        ----------
        T: lo que regrese la función.
        """
        return await asyncio.get_running_loop().run_in_executor(self._hilo, funcion, *argumentos)

    # ---------- Lecturas (hilo COM) ----------

    def _salidas(self) -> list[Any]:
        """
        Lista las salidas de audio conectadas (hilo COM).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        list[Any]: dispositivos de pycaw en estado activo.
        """
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # pycaw avisa de propiedades raras de algunos drivers
            return AudioUtilities.GetAllDevices(EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value)

    def _id_predeterminado(self, flujo: EDataFlow) -> str | None:
        """
        Id del dispositivo predeterminado (hilo COM).

        inputs:
        ----------
        flujo (EDataFlow): eRender para salida, eCapture para micrófono.

        outputs
        ----------
        str | None: id del dispositivo, o None si no hay ninguno.
        """
        try:
            dispositivo = AudioUtilities.GetDeviceEnumerator().GetDefaultAudioEndpoint(flujo.value, ERole.eConsole.value)
        except comtypes.COMError:
            return None  # no hay ningún dispositivo de ese tipo
        return dispositivo.GetId()

    def _volumen_de(self, id_dispositivo: str) -> Any:
        """
        Control de volumen de un dispositivo (hilo COM).

        inputs:
        ----------
        id_dispositivo (str): id de Windows del dispositivo.

        outputs
        ----------
        Any: interfaz IAudioEndpointVolume.
        """
        dispositivo = AudioUtilities.GetDeviceEnumerator().GetDevice(id_dispositivo)
        interfaz = dispositivo.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
        return interfaz.QueryInterface(IAudioEndpointVolume)

    def _sesiones(self) -> list[tuple[SesionLeida, Any]]:
        """
        Lee las sesiones de audio vivas de la salida actual (hilo COM).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        list[tuple[SesionLeida, Any]]: cada sesión con su control ISimpleAudioVolume.
        """
        resultado = []
        try:
            sesiones = AudioUtilities.GetAllSessions()
        except comtypes.COMError:
            return []
        for sesion in sesiones:
            try:
                if sesion.State == AudioSessionState.Expired:
                    continue
                proceso = sesion.Process
                id_app, nombre = nombre_de_proceso(proceso.name() if proceso else None)
                volumen = sesion.SimpleAudioVolume
                leida = SesionLeida(id_app, nombre, volumen.GetMasterVolume(), bool(volumen.GetMute()))
            except Exception:  # noqa: BLE001 - el proceso pudo cerrarse mientras se leía
                continue
            resultado.append((leida, volumen))
        return resultado

    def _leer_estado(self) -> dict[str, Any]:
        """
        Arma el estado completo para la tablet (hilo COM).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"maestro", "apps", "salidas", "microfono", "bocina"}.
        """
        id_salida = self._id_predeterminado(EDataFlow.eRender)
        salidas = [
            {"id": d.id, "nombre": d.FriendlyName or "Sin nombre", "predeterminada": d.id == id_salida}
            for d in self._salidas()
        ]

        maestro = None
        if id_salida:
            volumen = self._volumen_de(id_salida)
            maestro = {"volumen": round(volumen.GetMasterVolumeLevelScalar() * 100), "silencio": bool(volumen.GetMute())}

        microfono = None
        id_mic = self._id_predeterminado(EDataFlow.eCapture)
        if id_mic:
            dispositivo = AudioUtilities.CreateDevice(AudioUtilities.GetDeviceEnumerator().GetDevice(id_mic))
            microfono = {"nombre": dispositivo.FriendlyName or "Micrófono", "silenciado": bool(self._volumen_de(id_mic).GetMute())}

        bocina = None
        if self.bocina:
            conectada = any(self.bocina.lower() in s["nombre"].lower() for s in salidas)
            bocina = {"nombre": self.bocina, "conectada": conectada}

        return {
            "maestro": maestro,
            "apps": agrupar_sesiones([leida for leida, _ in self._sesiones()]),
            "salidas": salidas,
            "microfono": microfono,
            "bocina": bocina,
        }

    # ---------- Cambios (hilo COM) ----------

    def _poner_maestro(self, volumen: float | None, silencio: bool | None) -> None:
        """
        Cambia el volumen o el silencio de la salida actual (hilo COM).

        inputs:
        ----------
        volumen (float | None): 0–100, o None para no cambiarlo.
        silencio (bool | None): nuevo silencio, o None para no cambiarlo.

        outputs
        ----------
        None
        """
        id_salida = self._id_predeterminado(EDataFlow.eRender)
        if not id_salida:
            raise DatoInvalido("No hay salida de audio")
        control = self._volumen_de(id_salida)
        if volumen is not None:
            control.SetMasterVolumeLevelScalar(volumen / 100, None)
        if silencio is not None:
            control.SetMute(silencio, None)

    def _alternar_silencio_maestro(self) -> None:
        """
        Silencia o reactiva la salida actual (hilo COM).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        id_salida = self._id_predeterminado(EDataFlow.eRender)
        if not id_salida:
            raise DatoInvalido("No hay salida de audio")
        control = self._volumen_de(id_salida)
        control.SetMute(not control.GetMute(), None)

    def _poner_app(self, id_app: str, volumen: float | None, alternar_silencio: bool) -> None:
        """
        Cambia el volumen o alterna el silencio de todas las sesiones de una app (hilo COM).

        inputs:
        ----------
        id_app (str): id de la fila del mezclador (ej. "chrome").
        volumen (float | None): 0–100, o None para no cambiarlo.
        alternar_silencio (bool): True para alternar el silencio.

        outputs
        ----------
        None: lanza DatoInvalido si la app ya no suena.
        """
        coincidencias = [(leida, control) for leida, control in self._sesiones() if leida.id == id_app]
        if not coincidencias:
            raise DatoInvalido(f"La app '{id_app}' ya no está sonando")
        silencio = not coincidencias[0][0].silencio
        for _, control in coincidencias:
            if volumen is not None:
                control.SetMasterVolume(volumen / 100, None)
            if alternar_silencio:
                control.SetMute(silencio, None)

    def _poner_salida(self, id_dispositivo: str) -> None:
        """
        Hace predeterminada una salida para todos los roles (hilo COM).

        inputs:
        ----------
        id_dispositivo (str): id de una salida activa.

        outputs
        ----------
        None: lanza DatoInvalido si ya no está conectada.
        """
        if id_dispositivo not in {d.id for d in self._salidas()}:
            raise DatoInvalido("Esa salida ya no está conectada")
        AudioUtilities.SetDefaultDevice(id_dispositivo, roles=[ERole.eConsole, ERole.eMultimedia, ERole.eCommunications])

    def _alternar_mic(self) -> None:
        """
        Silencia o activa el micrófono predeterminado (hilo COM).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: lanza DatoInvalido si no hay micrófono.
        """
        id_mic = self._id_predeterminado(EDataFlow.eCapture)
        if not id_mic:
            raise DatoInvalido("No hay micrófono")
        control = self._volumen_de(id_mic)
        control.SetMute(not control.GetMute(), None)

    # ---------- API async ----------

    async def leer_estado(self) -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"maestro", "apps", "salidas", "microfono", "bocina"} para la tablet.
        """
        return await self._en_hilo(self._leer_estado)

    async def ejecutar(self, funcion: Callable[..., None], *argumentos: Any) -> None:
        """
        Ejecuta un cambio en el hilo COM.

        inputs:
        ----------
        funcion (Callable[..., None]): uno de los métodos `_poner_*` / `_alternar_*`.
        *argumentos (Any): sus argumentos.

        outputs
        ----------
        None
        """
        await self._en_hilo(funcion, *argumentos)


def registrar(nucleo: Nucleo) -> None:
    """
    Registra las acciones `audio.*`, el sondeo de estado y el envío inicial a cada tablet.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    control = ControlAudio(nucleo.config.audio.bocina)
    sondeo = Sondeo(nucleo.centro, "audio.estado", control.leer_estado, intervalo=1.0)
    nucleo.tareas.append(sondeo.tarea)
    nucleo.al_conectar.append(sondeo.al_conectar)
    registro = nucleo.despachador.registrar

    async def volumen(datos: Datos, _c: Conexion) -> None:
        """
        Acción audio.volumen: volumen maestro.

        inputs:
        ----------
        datos (Datos): {"volumen": 0–100}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        # Los deslizadores mandan muchos cambios: no se refresca aquí, el sondeo lo recoge en ≤1 s.
        await control.ejecutar(control._poner_maestro, leer_numero(datos, "volumen", 0, 100), None)

    async def silencio(_d: Datos, _c: Conexion) -> None:
        """
        Acción audio.silencio: alterna el silencio maestro.

        inputs:
        ----------
        _d (Datos): sin parámetros.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await control.ejecutar(control._alternar_silencio_maestro)
        await sondeo.refrescar()

    async def app_volumen(datos: Datos, _c: Conexion) -> None:
        """
        Acción audio.app_volumen: volumen de una app.

        inputs:
        ----------
        datos (Datos): {"id", "volumen": 0–100}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await control.ejecutar(control._poner_app, leer_texto(datos, "id", 200), leer_numero(datos, "volumen", 0, 100), False)

    async def app_silencio(datos: Datos, _c: Conexion) -> None:
        """
        Acción audio.app_silencio: alterna el silencio de una app.

        inputs:
        ----------
        datos (Datos): {"id"}.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await control.ejecutar(control._poner_app, leer_texto(datos, "id", 200), None, True)
        await sondeo.refrescar()

    async def salida(datos: Datos, _c: Conexion) -> None:
        """
        Acción audio.salida: cambia la salida predeterminada.

        inputs:
        ----------
        datos (Datos): {"id"} de una salida activa.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await control.ejecutar(control._poner_salida, leer_texto(datos, "id", 500))
        await sondeo.refrescar()

    async def mic(_d: Datos, _c: Conexion) -> None:
        """
        Acción audio.mic: alterna el silencio del micrófono.

        inputs:
        ----------
        _d (Datos): sin parámetros.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        await control.ejecutar(control._alternar_mic)
        await sondeo.refrescar()

    registro("audio.volumen", volumen)
    registro("audio.silencio", silencio)
    registro("audio.app_volumen", app_volumen)
    registro("audio.app_silencio", app_silencio)
    registro("audio.salida", salida)
    registro("audio.mic", mic)
