"""
"Ahora suena" y controles de reproducción con las Global System Media Transport Controls (SMTC)
de Windows. Funciona con Spotify, navegadores, etc. Si SMTC no existe o la app no responde,
se usan las teclas multimedia (pynput).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from typing import Any

from fastapi import Response

from servidor.despachador import Conexion, Datos, Manejador
from servidor.servicios import Nucleo
from servidor.servicios._sondeo import Sondeo

log = logging.getLogger(__name__)

try:
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as GestorSMTC,
    )
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as EstadoReproduccion,
    )
    from winrt.windows.storage.streams import Buffer, InputStreamOptions
except ImportError as error:  # SMTC no disponible: solo teclas multimedia
    log.warning("SMTC no disponible (%s); la música funcionará solo con teclas multimedia.", error)
    GestorSMTC = None

try:
    from pynput.keyboard import Controller as Teclado
    from pynput.keyboard import Key
except ImportError:
    Teclado = None

TAMANO_MAXIMO_CARATULA = 2 * 1024 * 1024
NOMBRES_CONOCIDOS = {
    "msedge": "Edge",
    "chrome": "Chrome",
    "firefox": "Firefox",
    "spotify": "Spotify",
    "vlc": "VLC",
    "wmplayer": "Windows Media Player",
    "microsoft.zunemusic": "Reproductor multimedia",
}


def nombre_app(aumid: str) -> str:
    """
    Saca un nombre legible del identificador de app que da SMTC (AUMID).

    inputs:
    ----------
    aumid (str): ej. "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify", "chrome", "308046B0AF4A39CB".

    outputs
    ----------
    str: ej. "Spotify", "Chrome", "Firefox".
    """
    base = aumid.split("!")[-1].replace("\\", "/").rsplit("/", 1)[-1]
    if base.lower().endswith(".exe"):
        base = base[:-4]
    if re.fullmatch(r"[0-9A-F]{16}", base):
        return "Firefox"  # Firefox se registra con un hash de su ruta de instalación
    conocido = NOMBRES_CONOCIDOS.get(base.lower())
    if conocido:
        return conocido
    return base[:1].upper() + base[1:] if base else "Desconocida"


class Media:
    """Lee la sesión multimedia actual y la controla."""

    def __init__(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        self._gestor: Any = None
        self._teclado = Teclado() if Teclado else None
        self.caratula: bytes | None = None
        self.caratula_tipo = "image/png"
        self._clave_pista = ""
        self._intentos_caratula = 0

    async def _sesion(self) -> Any:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        Any: la sesión SMTC actual (o la primera que esté sonando), o None si no hay.
        """
        if GestorSMTC is None:
            return None
        if self._gestor is None:
            self._gestor = await GestorSMTC.request_async()
        actual = self._gestor.get_current_session()
        if actual is not None:
            return actual
        for sesion in self._gestor.get_sessions():
            if sesion.get_playback_info().playback_status == EstadoReproduccion.PLAYING:
                return sesion
        return None

    async def _leer_caratula(self, referencia: Any) -> None:
        """
        Lee la imagen de la carátula y la guarda en memoria para servirla por HTTP.

        inputs:
        ----------
        referencia (Any): IRandomAccessStreamReference de la miniatura.

        outputs
        ----------
        None
        """
        flujo = await referencia.open_read_async()
        tamano = min(flujo.size, TAMANO_MAXIMO_CARATULA)
        if tamano <= 0:
            return
        buffer = Buffer(tamano)
        leido = await flujo.read_async(buffer, buffer.capacity, InputStreamOptions.READ_AHEAD)
        self.caratula = bytes(leido)
        self.caratula_tipo = flujo.content_type or "image/png"

    async def leer_estado(self) -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"smtc", "app", "titulo", "artista", "album", "reproduciendo", "posicion",
            "duracion", "actualizado" (ms), "caratula" (URL o None)}. Sin sesión, "app" es None.
        """
        vacio: dict[str, Any] = {"smtc": GestorSMTC is not None, "app": None}
        sesion = await self._sesion()
        if sesion is None:
            return vacio

        propiedades = await sesion.try_get_media_properties_async()
        info = sesion.get_playback_info()
        linea = sesion.get_timeline_properties()
        aumid = sesion.source_app_user_model_id or ""

        clave = "|".join((aumid, propiedades.title or "", propiedades.artist or "", propiedades.album_title or ""))
        if clave != self._clave_pista:
            self._clave_pista = clave
            self.caratula = None
            self._intentos_caratula = 0
        # Algunas apps publican la carátula un momento después del título: se reintenta unas veces.
        if self.caratula is None and propiedades.thumbnail is not None and self._intentos_caratula < 3:
            self._intentos_caratula += 1
            try:
                await asyncio.wait_for(self._leer_caratula(propiedades.thumbnail), timeout=3)
            except Exception:  # noqa: BLE001
                log.debug("No se pudo leer la carátula", exc_info=True)

        caratula = None
        if self.caratula:
            caratula = "/media/caratula?v=" + hashlib.sha1(self.caratula).hexdigest()[:12]

        duracion = linea.end_time.total_seconds()
        return {
            **vacio,
            "app": nombre_app(aumid),
            "titulo": propiedades.title or "",
            "artista": propiedades.artist or "",
            "album": propiedades.album_title or "",
            "reproduciendo": info.playback_status == EstadoReproduccion.PLAYING,
            "posicion": linea.position.total_seconds() if duracion > 0 else None,
            "duracion": duracion if duracion > 0 else None,
            "actualizado": int(linea.last_updated_time.timestamp() * 1000) if duracion > 0 else None,
            "caratula": caratula,
        }

    async def controlar(self, accion: str) -> None:
        """
        Ejecuta play/pausa, siguiente o anterior. Primero por SMTC; si falla, con la tecla multimedia.

        inputs:
        ----------
        accion (str): "play_pausa", "siguiente" o "anterior".

        outputs
        ----------
        None
        """
        hecho = False
        try:
            sesion = await self._sesion()
            if sesion is not None:
                operacion = {
                    "play_pausa": sesion.try_toggle_play_pause_async,
                    "siguiente": sesion.try_skip_next_async,
                    "anterior": sesion.try_skip_previous_async,
                }[accion]
                hecho = bool(await operacion())
        except Exception:  # noqa: BLE001
            log.debug("SMTC falló en '%s'; se usa la tecla multimedia", accion, exc_info=True)
        if not hecho and self._teclado is not None:
            tecla = {"play_pausa": Key.media_play_pause, "siguiente": Key.media_next, "anterior": Key.media_previous}[accion]
            await asyncio.to_thread(self._teclado.tap, tecla)


def registrar(nucleo: Nucleo) -> None:
    """
    Registra las acciones `media.*`, el sondeo del "ahora suena" y la ruta de la carátula.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    if GestorSMTC is None and Teclado is None:
        raise ImportError("no hay SMTC ni pynput")
    media = Media()
    sondeo = Sondeo(nucleo.centro, "media.estado", media.leer_estado, intervalo=1.0)
    nucleo.tareas.append(sondeo.tarea)
    nucleo.al_conectar.append(sondeo.al_conectar)

    pendientes: set[asyncio.Task[None]] = set()

    async def refrescar_luego() -> None:
        """
        Refresca el estado un instante después: la app tarda en reflejar el cambio.

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        await asyncio.sleep(0.3)
        try:
            await sondeo.refrescar()
        except Exception:  # noqa: BLE001
            log.debug("No se pudo refrescar tras una acción", exc_info=True)

    def crear_accion(nombre: str) -> Manejador:
        """
        inputs:
        ----------
        nombre (str): acción de reproducción.

        outputs
        ----------
        Manejador: ejecuta la acción y programa el refresco sin detener los demás mensajes de la tablet.
        """

        async def manejador(_d: Datos, _c: Conexion) -> None:
            """
            Acción media.<nombre>.

            inputs:
            ----------
            _d (Datos): sin parámetros.
            _c (Conexion): tablet que lo pide.

            outputs
            ----------
            None
            """
            await media.controlar(nombre)
            tarea = asyncio.create_task(refrescar_luego())
            pendientes.add(tarea)
            tarea.add_done_callback(pendientes.discard)

        return manejador

    for nombre in ("play_pausa", "siguiente", "anterior"):
        nucleo.despachador.registrar(f"media.{nombre}", crear_accion(nombre))

    @nucleo.rutas.get("/media/caratula")
    async def caratula() -> Response:
        """
        Sirve la carátula actual. La URL lleva un hash, así que se puede guardar en caché.

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        Response: la imagen, o 404 si no hay.
        """
        if not media.caratula:
            return Response(status_code=404)
        return Response(media.caratula, media_type=media.caratula_tipo, headers={"Cache-Control": "max-age=86400"})
