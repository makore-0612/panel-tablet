"""Pruebas de la lógica pura de la fase 2 (sin tocar el mouse, el teclado ni el audio reales)."""

from __future__ import annotations

import pytest
from pynput.keyboard import Key, KeyCode

from servidor.despachador import DatoInvalido, leer_numero, leer_opcion, leer_texto
from servidor.servicios.audio import SesionLeida, agrupar_sesiones, nombre_de_proceso
from servidor.servicios.entrada import AcumuladorRueda, CurvaPuntero, tecla_de
from servidor.servicios.media import nombre_app

# ---------- Curva del puntero ----------


def test_curva_lineal_sin_aceleracion() -> None:
    curva = CurvaPuntero(sensibilidad=2, aceleracion=1)
    assert curva.aplicar(3, -4) == (6, -8)
    assert curva.aplicar(0, 0) == (0, 0)


def test_curva_acelera_movimientos_rapidos() -> None:
    lento = CurvaPuntero(1.6, 1.35).aplicar(2, 0)[0] / 2
    rapido = CurvaPuntero(1.6, 1.35).aplicar(40, 0)[0] / 40
    assert rapido > lento * 2


def test_curva_no_pierde_fracciones() -> None:
    curva = CurvaPuntero(sensibilidad=0.5, aceleracion=1)
    total = sum(curva.aplicar(1, 0)[0] for _ in range(10))
    assert total == 5  # 10 movimientos de 0.5 px suman 5 px aunque cada uno por separado sea < 1


def test_curva_negativos_simetricos() -> None:
    assert CurvaPuntero(1.6, 1.35).aplicar(-10, 0) == (-CurvaPuntero(1.6, 1.35).aplicar(10, 0)[0], 0)


# ---------- Rueda ----------


def test_rueda_natural() -> None:
    rueda = AcumuladorRueda(px_por_paso=40, natural=True)
    assert rueda.aplicar(0, -40) == (0, -120)  # subir el dedo baja la vista
    assert rueda.aplicar(-40, 0) == (120, 0)   # dedo a la izquierda: la vista va a la derecha


def test_rueda_tradicional() -> None:
    assert AcumuladorRueda(px_por_paso=40, natural=False).aplicar(0, -40) == (0, 120)


def test_rueda_acumula() -> None:
    rueda = AcumuladorRueda(px_por_paso=40, natural=True)
    assert sum(rueda.aplicar(0, 1)[1] for _ in range(40)) == 120


# ---------- Teclas ----------


def test_tecla_de() -> None:
    assert tecla_de("esc") == Key.esc
    assert tecla_de("f5") == Key.f5
    assert tecla_de("C") == KeyCode.from_char("c")
    with pytest.raises(DatoInvalido):
        tecla_de("borrar_disco")
    with pytest.raises(DatoInvalido):
        tecla_de("ab")


# ---------- Audio ----------


def test_nombre_de_proceso() -> None:
    assert nombre_de_proceso("Spotify.exe") == ("spotify", "Spotify")
    assert nombre_de_proceso("chrome.exe") == ("chrome", "Chrome")
    assert nombre_de_proceso(None) == ("sistema", "Sistema")


def test_agrupar_sesiones() -> None:
    filas = agrupar_sesiones(
        [
            SesionLeida("sistema", "Sistema", 1.0, False),
            SesionLeida("chrome", "Chrome", 0.5, True),
            SesionLeida("chrome", "Chrome", 0.9, False),
            SesionLeida("spotify", "Spotify", 0.333, False),
        ]
    )
    assert filas == [
        {"id": "chrome", "nombre": "Chrome", "volumen": 50, "silencio": True},
        {"id": "spotify", "nombre": "Spotify", "volumen": 33, "silencio": False},
        {"id": "sistema", "nombre": "Sistema", "volumen": 100, "silencio": False},
    ]


# ---------- Música ----------


def test_nombre_app() -> None:
    assert nombre_app("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify") == "Spotify"
    assert nombre_app("chrome") == "Chrome"
    assert nombre_app("MSEdge") == "Edge"
    assert nombre_app("308046B0AF4A39CB") == "Firefox"
    assert nombre_app("C:\\Programas\\vlc.exe") == "VLC"
    assert nombre_app("") == "Desconocida"


def test_smtc_no_se_cuelga_con_comtypes_cargado() -> None:
    """Regresión: comtypes dejaba el hilo en STA y las llamadas async de WinRT nunca terminaban."""
    import asyncio
    import sys

    import comtypes  # noqa: F401 - importarlo es justo lo que provocaba el cuelgue

    from servidor.servicios import media

    assert getattr(sys, "coinit_flags", None) == 0
    if media.GestorSMTC is None:
        pytest.skip("SMTC no disponible")
    gestor = asyncio.run(asyncio.wait_for(_pedir_gestor(media.GestorSMTC), timeout=5))
    assert gestor is not None


async def _pedir_gestor(clase: object) -> object:
    """
    inputs:
    ----------
    clase (object): GlobalSystemMediaTransportControlsSessionManager.

    outputs
    ----------
    object: el gestor de sesiones multimedia.
    """
    return await clase.request_async()  # type: ignore[attr-defined]


# ---------- Validación de datos ----------


def test_leer_numero() -> None:
    assert leer_numero({"v": 150}, "v", 0, 100) == 100
    assert leer_numero({}, "v", 0, 100, 7) == 7
    for malo in ({"v": "10"}, {"v": True}, {"v": float("nan")}, {"v": float("inf")}, {}):
        with pytest.raises(DatoInvalido):
            leer_numero(malo, "v", 0, 100)


def test_leer_texto_y_opcion() -> None:
    assert leer_texto({"t": "hola"}, "t", 10) == "hola"
    with pytest.raises(DatoInvalido):
        leer_texto({"t": "x" * 11}, "t", 10)
    assert leer_opcion({}, "b", {"izq", "der"}, "izq") == "izq"
    with pytest.raises(DatoInvalido):
        leer_opcion({"b": "otro"}, "b", {"izq", "der"})
