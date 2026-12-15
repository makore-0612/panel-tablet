"""Pruebas de la fase 5: terminal por /ws/term con un PowerShell real (pywinpty)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from servidor.config import validar_config
from servidor.main import crear_app
from servidor.servicios import terminal as modulo_terminal
from servidor.servicios.terminal import (
    CIERRE_DESACTIVADA,
    CIERRE_SUSTITUIDA,
    CIERRE_TOKEN_INVALIDO,
    Pantalla,
    codigo_color,
    recortar,
)
from tests.conftest import TOKEN_PRUEBA, datos_config

LOCAL = ("127.0.0.1", 50000)


def app_con(terminal: dict[str, Any]) -> TestClient:
    """
    inputs:
    ----------
    terminal (dict[str, Any]): sección terminal de la config.

    outputs
    ----------
    TestClient: cliente de prueba (usar con `with` para que corran las tareas).
    """
    datos = datos_config()
    datos["terminal"] = terminal
    return TestClient(crear_app(validar_config(datos), castigo_token=0), client=LOCAL)


def auth(ws: Any, cols: int = 100, filas: int = 30, token: str = TOKEN_PRUEBA) -> None:
    """
    inputs:
    ----------
    ws (Any): WebSocket de prueba.
    cols (int): columnas.
    filas (int): filas.
    token (str): token a mandar.

    outputs
    ----------
    None
    """
    ws.send_text(json.dumps({"tipo": "auth", "datos": {"token": token, "cols": cols, "filas": filas}}))


def mensaje(ws: Any) -> tuple[str, dict[str, Any]]:
    """
    inputs:
    ----------
    ws (Any): WebSocket de prueba.

    outputs
    ----------
    tuple[str, dict[str, Any]]: (tipo, datos) del siguiente mensaje.
    """
    m = json.loads(ws.receive_text())
    return m["tipo"], m["datos"]


def salida_hasta(ws: Any, buscado: str, limite: float = 30.0) -> str:
    """
    inputs:
    ----------
    ws (Any): WebSocket de prueba.
    buscado (str): texto que debe aparecer en la salida.
    limite (float): segundos máximos.

    outputs
    ----------
    str: toda la salida recibida hasta encontrarlo.
    """
    texto = ""
    fin = time.time() + limite
    while buscado not in texto:
        assert time.time() < fin, f"no llegó {buscado!r}; salida: {texto[-500:]!r}"
        tipo, datos = mensaje(ws)
        if tipo in ("salida", "repeticion"):
            texto += datos["texto"]
    return texto


def entrada(ws: Any, texto: str) -> None:
    """
    inputs:
    ----------
    ws (Any): WebSocket de prueba.
    texto (str): lo que se teclea.

    outputs
    ----------
    None
    """
    ws.send_text(json.dumps({"tipo": "entrada", "datos": {"texto": texto}}))


def test_recortar() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    assert recortar(50, (20, 400), 80) == 50
    assert recortar(5000, (20, 400), 80) == 400
    assert recortar(3.7, (1, 9), 2) == 3
    assert recortar("100", (20, 400), 80) == 80
    assert recortar(True, (20, 400), 80) == 80


def test_codigo_color() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    assert codigo_color("default", False) == ""
    assert codigo_color("red", False) == "31"
    assert codigo_color("brightbrown", False) == "93"
    assert codigo_color("blue", True) == "44"
    assert codigo_color("brightwhite", True) == "107"
    assert codigo_color("ff8000", False) == "38;2;255;128;0"
    assert codigo_color("zzzzzz", True) == ""


def test_foto_de_pantalla() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: la foto reproduce historial, colores y cursor, y se adapta a un tamaño nuevo.
    """
    pantalla = Pantalla(30, 4)
    pantalla.alimentar("\x1b[91mrojo\x1b[0m normal\r\n" + "\r\n".join(f"linea {i}" for i in range(6)) + "\r\nPS> ")
    foto = pantalla.foto()
    assert foto.startswith("\x1b[0m\x1b[0;91mrojo\x1b[0m")
    assert "linea 0" in foto and "linea 5" in foto       # historial + pantalla
    assert foto.endswith("\x1b[4;5H\x1b[?25h")           # cursor tras "PS> "

    # Al vuelo: otra pantalla limpia que recibe la foto queda igual que la original.
    copia = Pantalla(30, 4)
    copia.alimentar(foto)
    assert copia.pantalla.display == pantalla.pantalla.display
    assert (copia.pantalla.cursor.x, copia.pantalla.cursor.y) == (4, 3)

    pantalla.tamano(50, 10)
    assert pantalla.pantalla.columns == 50 and pantalla.pantalla.lines == 10


def test_token_incorrecto(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    inputs:
    ----------
    monkeypatch (pytest.MonkeyPatch): para quitar la espera de castigo.

    outputs
    ----------
    None
    """
    monkeypatch.setattr(modulo_terminal, "CASTIGO_TOKEN", 0)
    with app_con({}) as cliente, cliente.websocket_connect("/ws/term") as ws:
        auth(ws, token="x" * 24)
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_text()
        assert error.value.code == CIERRE_TOKEN_INVALIDO


def test_desactivada() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: responde "desactivada" y cierra con 4403, sin abrir ningún shell.
    """
    with app_con({"habilitada": False}) as cliente, cliente.websocket_connect("/ws/term") as ws:
        auth(ws)
        assert mensaje(ws)[0] == "desactivada"
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_text()
        assert error.value.code == CIERRE_DESACTIVADA


def test_powershell_real(tmp_path: Path) -> None:
    """
    inputs:
    ----------
    tmp_path (Path): carpeta inicial del shell.

    outputs
    ----------
    None: escribe, cambia de tamaño, reconecta con repetición, sustituye la tablet, ve el
    código de salida y reinicia.
    """
    shell = "powershell.exe -NoLogo -NoProfile"
    with app_con({"shell": shell, "carpeta": str(tmp_path)}) as cliente:
        with cliente.websocket_connect("/ws/term") as ws:
            auth(ws)
            assert mensaje(ws) == ("inicio", {"shell": shell})
            entrada(ws, "echo ('ho' + 'la ñandú')\r")
            salida_hasta(ws, "hola ñandú")
            entrada(ws, "'dir=' + (Split-Path -Leaf (Get-Location))\r")
            salida_hasta(ws, "dir=" + tmp_path.name)   # arrancó en terminal.carpeta
            ws.send_text(json.dumps({"tipo": "tam", "datos": {"cols": 123, "filas": 40}}))
            entrada(ws, "'ancho=' + $Host.UI.RawUI.WindowSize.Width\r")
            salida_hasta(ws, "ancho=123")

        # Vuelve: la sesión sigue y recibe lo anterior.
        with cliente.websocket_connect("/ws/term") as ws:
            auth(ws, cols=123, filas=40)
            tipo, datos = mensaje(ws)
            assert tipo == "repeticion"
            assert "hola ñandú" in datos["texto"]

            # Otra tablet se conecta: esta se queda fuera con 4409.
            with cliente.websocket_connect("/ws/term") as otra:
                auth(otra, cols=123, filas=40)
                assert mensaje(otra)[0] == "repeticion"
                with pytest.raises(WebSocketDisconnect) as error:
                    while True:
                        ws.receive_text()
                assert error.value.code == CIERRE_SUSTITUIDA

                entrada(otra, "exit 3\r")
                while True:
                    tipo, datos = mensaje(otra)
                    if tipo == "fin":
                        break
                assert datos["codigo"] == 3

                otra.send_text(json.dumps({"tipo": "reiniciar", "datos": {"cols": 90, "filas": 20}}))
                while mensaje(otra)[0] != "inicio":
                    pass
                entrada(otra, "'otra ' + 'vez'\r")
                salida_hasta(otra, "otra vez")
