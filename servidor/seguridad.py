"""Token, lista de IPs permitidas y filtro ASGI que las aplica."""

from __future__ import annotations

import hmac
import ipaddress
import logging

from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger(__name__)


def token_valido(recibido: object, esperado: str) -> bool:
    """
    Compara el token en tiempo constante para no filtrar pistas por tiempos de respuesta.

    inputs:
    ----------
    recibido (object): lo que mandó la tablet (puede no ser texto).
    esperado (str): token de config.yaml.

    outputs
    ----------
    bool: True si coinciden exactamente.
    """
    if not isinstance(recibido, str):
        return False
    return hmac.compare_digest(recibido.encode("utf-8"), esperado.encode("utf-8"))


class ListaIPs:
    """IPs o redes permitidas. Una lista vacía permite a todos (y lo avisa en el log)."""

    def __init__(self, patrones: list[str]) -> None:
        """
        Prepara las redes a partir de los textos de config.yaml.

        inputs:
        ----------
        patrones (list[str]): IPs (192.168.42.129) o redes (192.168.42.0/24).

        outputs
        ----------
        None
        """
        self._redes = [ipaddress.ip_network(p, strict=False) for p in patrones]
        if not self._redes:
            log.warning("ips_permitidas está vacía: cualquier IP que llegue al servidor podrá conectarse.")

    def permite(self, ip: str | None) -> bool:
        """
        Dice si una IP de cliente puede entrar.

        inputs:
        ----------
        ip (str | None): IP del cliente; None si el servidor no la conoce.

        outputs
        ----------
        bool: True si está permitida.
        """
        if not self._redes:
            return True
        if ip is None:
            return False
        try:
            direccion = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(direccion in red for red in self._redes)


class FiltroIPs:
    """Middleware ASGI que corta HTTP y WebSocket de IPs no permitidas, antes de llegar a la app."""

    def __init__(self, app: ASGIApp, lista: ListaIPs) -> None:
        """
        inputs:
        ----------
        app (ASGIApp): aplicación a proteger.
        lista (ListaIPs): IPs permitidas.

        outputs
        ----------
        None
        """
        self.app = app
        self.lista = lista

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """
        Deja pasar la petición o la rechaza (403 en HTTP, cierre 1008 en WebSocket).

        inputs:
        ----------
        scope (Scope): datos de la conexión ASGI.
        receive (Receive): canal de entrada ASGI.
        send (Send): canal de salida ASGI.

        outputs
        ----------
        None
        """
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        cliente = scope.get("client")
        ip = cliente[0] if cliente else None
        if self.lista.permite(ip):
            await self.app(scope, receive, send)
            return

        log.warning("Conexión rechazada desde IP no permitida: %s", ip)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        cuerpo = b"IP no permitida"
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [(b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(cuerpo)).encode())],
            }
        )
        await send({"type": "http.response.body", "body": cuerpo})
