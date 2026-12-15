"""Pruebas de la app: estáticos, /ping, filtro de IPs y WebSocket con token."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from servidor.config import Config
from servidor.main import CIERRE_PROTOCOLO, CIERRE_SIN_AUTENTICAR, CIERRE_TOKEN_INVALIDO, crear_app
from tests.conftest import TOKEN_PRUEBA

LOCAL = ("127.0.0.1", 50000)


@pytest.fixture
def cliente(config: Config) -> TestClient:
    app = crear_app(config, espera_auth=0.3, castigo_token=0)
    return TestClient(app, client=LOCAL)


def test_ping_http(cliente: TestClient) -> None:
    respuesta = cliente.get("/ping")
    assert respuesta.status_code == 200
    assert respuesta.json()["pong"] is True


def test_index_sin_cache(cliente: TestClient) -> None:
    respuesta = cliente.get("/")
    assert respuesta.status_code == 200
    assert "<title>Panel</title>" in respuesta.text
    assert respuesta.headers["cache-control"] == "no-cache"


def test_ip_no_permitida(config: Config) -> None:
    cliente = TestClient(crear_app(config), client=("192.168.100.50", 50000))
    assert cliente.get("/ping").status_code == 403
    with pytest.raises(WebSocketDisconnect) as error:
        with cliente.websocket_connect("/ws"):
            pass
    assert error.value.code == 1008


def test_ws_auth_y_ping(cliente: TestClient) -> None:
    with cliente.websocket_connect("/ws") as ws:
        ws.send_json({"tipo": "auth", "datos": {"token": TOKEN_PRUEBA}})
        hola = ws.receive_json()
        assert hola["tipo"] == "hola"
        assert hola["datos"]["servicios"]["conexion"] is True
        assert isinstance(hola["datos"]["zona"], int)

        ws.send_json({"tipo": "ping", "datos": {"id": 7}})
        pong = ws.receive_json()
        assert pong["tipo"] == "pong"
        assert pong["datos"]["id"] == 7

        ws.send_json({"tipo": "no.existe", "datos": {}})
        assert ws.receive_json() == {
            "tipo": "error",
            "datos": {"accion": "no.existe", "mensaje": "Acción desconocida"},
        }

        ws.send_text("esto no es json")
        assert ws.receive_json()["tipo"] == "error"

        # La conexión sigue viva tras los errores.
        ws.send_json({"tipo": "ping", "datos": {"id": 8}})
        assert ws.receive_json()["datos"]["id"] == 8


def test_ws_token_incorrecto(cliente: TestClient) -> None:
    with cliente.websocket_connect("/ws") as ws:
        ws.send_json({"tipo": "auth", "datos": {"token": "x" * 24}})
        assert ws.receive_json()["tipo"] == "auth.error"
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_json()
    assert error.value.code == CIERRE_TOKEN_INVALIDO


def test_ws_primer_mensaje_no_es_auth(cliente: TestClient) -> None:
    with cliente.websocket_connect("/ws") as ws:
        ws.send_json({"tipo": "ping", "datos": {"id": 1}})
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_json()
    assert error.value.code == CIERRE_PROTOCOLO


def test_ws_sin_auth_se_cierra_por_tiempo(cliente: TestClient) -> None:
    with cliente.websocket_connect("/ws") as ws:
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_json()
    assert error.value.code == CIERRE_SIN_AUTENTICAR
