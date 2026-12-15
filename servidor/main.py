"""App FastAPI del panel: estáticos, /ping, /ws con token y arranque del servidor."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from servidor import VERSION
from servidor.config import Config, ErrorConfig, cargar_config
from servidor.despachador import AccionDesconocida, Centro, Conexion, DatoInvalido, Despachador
from servidor.red import abrir_sockets, ips_locales, resolver_interfaces
from servidor.seguridad import FiltroIPs, ListaIPs, token_valido
from servidor.servicios import Nucleo, cargar_servicios
from servidor.servicios.conexion import hora_ms, zona_minutos

log = logging.getLogger("servidor")

RAIZ = Path(__file__).resolve().parent.parent
CARPETA_WEB = RAIZ / "web"

# Códigos de cierre propios del WebSocket (rango 4000–4999 reservado para aplicaciones).
CIERRE_TOKEN_INVALIDO = 4401
CIERRE_PROTOCOLO = 4400
CIERRE_SIN_AUTENTICAR = 4408

TAMANO_MAXIMO_MENSAJE = 64 * 1024
INTERVALO_RED = 5.0  # s entre revisiones de las interfaces de red
LIMITE_GANCHO = 6.0  # s máximos de un gancho al conectar/desconectar


class EstaticosSinCache(StaticFiles):
    """Archivos de `web/` con `Cache-Control: no-cache`, para que la tablet vea los cambios sin limpiar caché."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        """
        inputs:
        ----------
        path (str): ruta pedida dentro de `web/`.
        scope (Scope): datos de la petición ASGI.

        outputs
        ----------
        Response: el archivo con el encabezado de caché ajustado.
        """
        respuesta = await super().get_response(path, scope)
        respuesta.headers["Cache-Control"] = "no-cache"
        return respuesta


def crear_app(config: Config, espera_auth: float = 5.0, castigo_token: float = 1.0) -> FastAPI:
    """
    Construye la aplicación con sus rutas, servicios y filtro de IPs.

    inputs:
    ----------
    config (Config): configuración validada.
    espera_auth (float): segundos que se espera el mensaje de autenticación antes de cerrar.
    castigo_token (float): segundos de espera tras un token incorrecto, para frenar intentos repetidos.

    outputs
    ----------
    FastAPI: aplicación lista para uvicorn.
    """
    nucleo = Nucleo(config=config, despachador=Despachador(), centro=Centro())
    cargar_servicios(nucleo)

    @asynccontextmanager
    async def ciclo_de_vida(_app: FastAPI) -> AsyncIterator[None]:
        """
        Arranca las tareas periódicas de los servicios y las cancela al apagar.

        inputs:
        ----------
        _app (FastAPI): la aplicación (no se usa).

        outputs
        ----------
        AsyncIterator[None]: contexto de vida del servidor.
        """
        tareas = [asyncio.create_task(tarea()) for tarea in nucleo.tareas]
        try:
            yield
        finally:
            for tarea in tareas:
                tarea.cancel()
            await asyncio.gather(*tareas, return_exceptions=True)

    app = FastAPI(
        title="Panel tablet",
        version=VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=ciclo_de_vida,
    )
    app.add_middleware(FiltroIPs, lista=ListaIPs(config.servidor.ips_permitidas))
    app.state.nucleo = nucleo
    app.include_router(nucleo.rutas)

    @app.get("/ping")
    async def ping_http() -> dict[str, object]:
        """
        Prueba rápida de que el servidor responde (sin token).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, object]: {"pong": True, "hora": hora de la PC en ms}.
        """
        return {"pong": True, "hora": hora_ms()}

    @app.websocket("/ws")
    async def ws_principal(websocket: WebSocket) -> None:
        """
        WebSocket principal. El primer mensaje debe ser {"tipo": "auth", "datos": {"token": ...}};
        después cada mensaje {"tipo", "datos"} se pasa al despachador.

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
            primero = await asyncio.wait_for(websocket.receive_text(), timeout=espera_auth)
        except TimeoutError:
            await websocket.close(code=CIERRE_SIN_AUTENTICAR)
            return
        except WebSocketDisconnect:
            return

        mensaje = _leer_mensaje(primero)
        if mensaje is None or mensaje[0] != "auth":
            await websocket.close(code=CIERRE_PROTOCOLO)
            return
        if not token_valido(mensaje[1].get("token"), config.servidor.token):
            log.warning("Token incorrecto desde %s", ip)
            await asyncio.sleep(castigo_token)
            await websocket.send_json({"tipo": "auth.error", "datos": {"mensaje": "Token incorrecto"}})
            await websocket.close(code=CIERRE_TOKEN_INVALIDO)
            return

        conexion = Conexion(websocket, ip)
        nucleo.centro.agregar(conexion)
        pantalla = mensaje[1].get("pantalla")
        if isinstance(pantalla, dict):
            log.info(
                "Tablet conectada desde %s (%d activas), pantalla %sx%s px a escala %s",
                ip, len(nucleo.centro), pantalla.get("ancho"), pantalla.get("alto"), pantalla.get("escala"),
            )
        else:
            log.info("Tablet conectada desde %s (%d activas)", ip, len(nucleo.centro))
        try:
            await conexion.enviar(
                "hola",
                {"version": VERSION, "servicios": nucleo.disponibles, "hora": hora_ms(), "zona": zona_minutos()},
            )
            for gancho in nucleo.al_conectar:
                try:
                    await asyncio.wait_for(gancho(conexion), timeout=LIMITE_GANCHO)
                except TimeoutError:
                    log.warning("Un servicio tardó más de %.0f s en saludar a la tablet; se omite.", LIMITE_GANCHO)
            while True:
                texto = await websocket.receive_text()
                await _atender(texto, conexion, nucleo.despachador)
        except WebSocketDisconnect:
            pass
        finally:
            nucleo.centro.quitar(conexion)
            for gancho in nucleo.al_desconectar:
                try:
                    await asyncio.wait_for(gancho(conexion), timeout=LIMITE_GANCHO)
                except Exception:  # noqa: BLE001
                    log.exception("Fallo en un gancho de desconexión")
            log.info("Tablet desconectada (%s)", ip)

    if CARPETA_WEB.is_dir():
        app.mount("/", EstaticosSinCache(directory=CARPETA_WEB, html=True), name="web")
    else:
        log.error("No existe la carpeta %s; no se servirá la interfaz.", CARPETA_WEB)
    return app


def _leer_mensaje(texto: str) -> tuple[str, dict[str, object]] | None:
    """
    Interpreta un mensaje JSON `{"tipo": str, "datos": dict}`.

    inputs:
    ----------
    texto (str): mensaje crudo del WebSocket.

    outputs
    ----------
    tuple[str, dict[str, object]] | None: (tipo, datos), o None si el formato es inválido.
    """
    try:
        mensaje = json.loads(texto)
    except ValueError:
        return None
    if not isinstance(mensaje, dict) or not isinstance(mensaje.get("tipo"), str):
        return None
    datos = mensaje.get("datos", {})
    if datos is None:
        datos = {}
    if not isinstance(datos, dict):
        return None
    return mensaje["tipo"], datos


async def _atender(texto: str, conexion: Conexion, despachador: Despachador) -> None:
    """
    Pasa un mensaje al despachador y avisa a la tablet si algo falla, sin cerrar la conexión.

    inputs:
    ----------
    texto (str): mensaje crudo.
    conexion (Conexion): tablet que lo mandó.
    despachador (Despachador): registro de acciones.

    outputs
    ----------
    None
    """
    mensaje = _leer_mensaje(texto)
    if mensaje is None:
        await conexion.enviar("error", {"mensaje": "Mensaje con formato inválido"})
        return
    tipo, datos = mensaje
    try:
        await despachador.despachar(tipo, datos, conexion)
    except AccionDesconocida:
        await conexion.enviar("error", {"accion": tipo, "mensaje": "Acción desconocida"})
    except DatoInvalido as error:
        await conexion.enviar("error", {"accion": tipo, "mensaje": str(error)})
    except WebSocketDisconnect:
        raise
    except Exception as error:  # noqa: BLE001 - un servicio que falla no debe tumbar la conexión
        log.exception("Error al atender '%s'", tipo)
        await conexion.enviar("error", {"accion": tipo, "mensaje": str(error)})


def _configurar_logging(detallado: bool, archivo: Path | None = None) -> None:
    """
    inputs:
    ----------
    detallado (bool): True para nivel DEBUG.
    archivo (Path | None): también escribir el log ahí (rota a 1 MB, guarda 3).

    outputs
    ----------
    None. Sin consola (pythonw) solo se escribe al archivo.
    """
    manejadores: list[logging.Handler] = []
    if sys.stderr is not None:
        manejadores.append(logging.StreamHandler())
    if archivo is not None:
        archivo.parent.mkdir(parents=True, exist_ok=True)
        manejadores.append(RotatingFileHandler(archivo, maxBytes=2**20, backupCount=3, encoding="utf-8"))
    logging.basicConfig(
        level=logging.DEBUG if detallado else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S" if archivo else "%H:%M:%S",
        handlers=manejadores or [logging.NullHandler()],
    )


def _vigilar_interfaces(servidor: uvicorn.Server, config: Config, actuales: set[str], cambio: threading.Event) -> None:
    """
    Revisa cada INTERVALO_RED segundos si cambiaron las IPs donde hay que escuchar (por ejemplo,
    se conectó la tablet por USB después de arrancar). Si cambiaron, pide a uvicorn que se
    detenga para volver a abrir los sockets.

    inputs:
    ----------
    servidor (uvicorn.Server): servidor en marcha.
    config (Config): configuración (servidor.interfaces).
    actuales (set[str]): IPs resueltas al arrancar (aunque alguna no se haya podido abrir).
    cambio (threading.Event): se activa si hay que reiniciar.

    outputs
    ----------
    None: corre en un hilo hasta que el servidor se detiene.
    """
    while not servidor.should_exit:
        time.sleep(INTERVALO_RED)
        try:
            nuevas = set(resolver_interfaces(config.servidor.interfaces, ips_locales()))
        except Exception:  # noqa: BLE001 - un fallo leyendo la red no debe tumbar el servidor
            log.debug("No se pudieron leer las interfaces", exc_info=True)
            continue
        if nuevas != actuales:
            log.info("Cambiaron las interfaces (%s → %s); reabriendo sockets.",
                     ", ".join(sorted(actuales)) or "ninguna", ", ".join(sorted(nuevas)) or "ninguna")
            cambio.set()
            servidor.should_exit = True
            return


def main(argumentos: list[str] | None = None) -> int:
    """
    Punto de entrada: lee la config, elige interfaces, imprime las URLs y arranca uvicorn.
    Si después aparece o desaparece una interfaz configurada, vuelve a abrir los sockets.

    inputs:
    ----------
    argumentos (list[str] | None): argumentos de línea de comandos (None usa sys.argv).

    outputs
    ----------
    int: código de salida (0 bien, 1 error).
    """
    parser = argparse.ArgumentParser(description="Servidor del panel de control táctil.")
    parser.add_argument("--config", type=Path, default=RAIZ / "config.yaml", help="ruta a config.yaml")
    parser.add_argument("-v", "--detallado", action="store_true", help="log en nivel DEBUG")
    parser.add_argument("--log", type=Path, default=None, help="escribir también el log en este archivo")
    parser.add_argument("--esperar-red", action="store_true",
                        help="si todavía no hay ninguna interfaz, esperar en vez de salir (arranque automático)")
    opciones = parser.parse_args(argumentos)
    _configurar_logging(opciones.detallado, opciones.log)

    try:
        config = cargar_config(opciones.config)
    except ErrorConfig as error:
        log.error("%s", error)
        return 1

    avisado = False
    while True:
        locales = ips_locales()
        ips = resolver_interfaces(config.servidor.interfaces, locales)
        sockets = abrir_sockets(ips, config.servidor.puerto)
        if not sockets:
            mensaje = ("No hay ninguna interfaz donde escuchar. IPs de esta PC: %s. "
                       "Revisa servidor.interfaces en config.yaml o conecta el anclaje USB.")
            lista = ", ".join(f"{ip} ({nombre})" for ip, nombre in locales.items()) or "ninguna"
            if not opciones.esperar_red:
                log.error(mensaje, lista)
                return 1
            if not avisado:
                log.warning(mensaje + " Esperando...", lista)
                avisado = True
            time.sleep(INTERVALO_RED)
            continue
        avisado = False

        app = crear_app(config)
        log.info("Panel v%s. Abre en la tablet:", VERSION)
        for sock in sockets:
            ip, puerto = sock.getsockname()[:2]
            log.info("    http://%s:%d   (%s)", ip, puerto, locales.get(ip, "local"))

        servidor = uvicorn.Server(
            uvicorn.Config(app, log_config=None, access_log=False, ws_max_size=TAMANO_MAXIMO_MENSAJE)
        )
        cambio = threading.Event()
        threading.Thread(
            target=_vigilar_interfaces, args=(servidor, config, set(ips), cambio), name="red", daemon=True
        ).start()
        servidor.run(sockets=sockets)
        for sock in sockets:
            sock.close()
        if not cambio.is_set():
            return 0


if __name__ == "__main__":
    sys.exit(main())
