"""Pruebas de la app: estáticos, /ping, filtro de IPs y WebSocket con token."""

from __future__ import annotations

from typing import Any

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


def recibir(ws: Any, tipo: str) -> dict[str, Any]:
    """
    Lee mensajes hasta encontrar uno del tipo pedido (salta los estados que mandan los servicios).

    inputs:
    ----------
    ws (Any): WebSocket de prueba.
    tipo (str): tipo de mensaje esperado.

    outputs
    ----------
    dict[str, Any]: el mensaje completo.
    """
    for _ in range(20):
        mensaje = ws.receive_json()
        if mensaje["tipo"] == tipo:
            return mensaje
    raise AssertionError(f"No llegó ningún mensaje '{tipo}'")


def test_ws_auth_y_ping(cliente: TestClient) -> None:
    with cliente.websocket_connect("/ws") as ws:
        ws.send_json({"tipo": "auth", "datos": {"token": TOKEN_PRUEBA}})
        hola = ws.receive_json()
        assert hola["tipo"] == "hola"
        servicios = hola["datos"]["servicios"]
        assert servicios == {
            "audio": True, "cielo": True, "clima": True, "conexion": True, "entrada": True, "entregas": True,
            "lanzadores": True, "media": True, "notas": True, "pomodoro": True, "ventanas": True,
            "portapapeles": True, "repos": True, "sistema": True, "terminal": True, "vigilante": True,
        }
        assert isinstance(hola["datos"]["zona"], int)

        # Al conectar, cada servicio manda su estado actual.
        assert "salidas" in recibir(ws, "audio.estado")["datos"]
        assert "smtc" in recibir(ws, "media.estado")["datos"]

        ws.send_json({"tipo": "ping", "datos": {"id": 7}})
        pong = recibir(ws, "pong")
        assert pong["datos"]["id"] == 7

        ws.send_json({"tipo": "no.existe", "datos": {}})
        assert recibir(ws, "error")["datos"] == {"accion": "no.existe", "mensaje": "Acción desconocida"}

        ws.send_json({"tipo": "audio.volumen", "datos": {"volumen": "fuerte"}})
        assert recibir(ws, "error")["datos"] == {"accion": "audio.volumen", "mensaje": "'volumen' debe ser un número"}

        ws.send_text("esto no es json")
        assert recibir(ws, "error")["datos"]["mensaje"] == "Mensaje con formato inválido"

        # La conexión sigue viva tras los errores.
        ws.send_json({"tipo": "ping", "datos": {"id": 8}})
        assert recibir(ws, "pong")["datos"]["id"] == 8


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
