"""Pruebas de la fase 6: ventanas y energía, pomodoro, entregas, clima, cielo y arranque."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

import servidor.main as modulo_main
from servidor.config import ConfigPomodoro, validar_config
from servidor.despachador import DatoInvalido
from servidor.main import crear_app
from servidor.servicios.cielo import ESTRELLAS, altitud_azimut, cielo, tiempo_sideral_local
from servidor.servicios.clima import descripcion, interpretar, url_consulta
from servidor.servicios.entregas import Entregas, leer_fecha
from servidor.servicios.pomodoro import Pomodoro
from servidor.servicios.ventanas import ESPERA_APAGADO, Ventanas, comando_energia
from tests.conftest import TOKEN_PRUEBA, datos_config

LOCAL = ("127.0.0.1", 50000)

# ---------------------------------------------------------------------------
# Ventanas y energía
# ---------------------------------------------------------------------------


class TecladoFalso:
    """Anota lo que se presiona y suelta."""

    def __init__(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        self.eventos: list[tuple[str, Any]] = []

    def press(self, tecla: Any) -> None:
        """
        inputs:
        ----------
        tecla (Any): tecla de pynput.

        outputs
        ----------
        None
        """
        self.eventos.append(("press", tecla))

    def release(self, tecla: Any) -> None:
        """
        inputs:
        ----------
        tecla (Any): tecla de pynput.

        outputs
        ----------
        None
        """
        self.eventos.append(("release", tecla))


def test_atajo_mover_de_monitor() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: Win+Shift+→ se presiona en orden y se suelta al revés.
    """
    from pynput.keyboard import Key

    teclado = TecladoFalso()
    Ventanas(teclado=teclado, ejecutar=lambda c: 0).atajo("monitor_derecha")
    assert teclado.eventos == [
        ("press", Key.cmd), ("press", Key.shift), ("press", Key.right),
        ("release", Key.right), ("release", Key.shift), ("release", Key.cmd),
    ]
    teclado.eventos.clear()
    Ventanas(teclado=teclado, ejecutar=lambda c: 0).atajo("escritorio")
    assert teclado.eventos == [("press", Key.cmd), ("press", "d"), ("release", "d"), ("release", Key.cmd)]


def test_energia_con_shutdown_falso() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: reiniciar/apagar esperan ESPERA_APAGADO s; cancelar sin nada pendiente avisa.
    """
    ejecutados: list[list[str]] = []
    ventanas = Ventanas(teclado=TecladoFalso(), ejecutar=lambda c: ejecutados.append(c) or 0)
    ventanas.energia("apagar")
    ventanas.energia("reiniciar")
    assert ejecutados[0][:4] == ["shutdown", "/s", "/t", str(ESPERA_APAGADO)]
    assert ejecutados[1][:2] == ["shutdown", "/r"]
    assert comando_energia("cancelar") == ["shutdown", "/a"]
    con_error = Ventanas(teclado=TecladoFalso(), ejecutar=lambda c: 1116)
    with pytest.raises(DatoInvalido, match="nada que cancelar"):
        con_error.energia("cancelar")


def test_energia_exige_confirmacion() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: sin {"confirmado": true} el servidor no hace nada y responde error.
    """
    with TestClient(crear_app(validar_config(datos_config()), castigo_token=0), client=LOCAL) as cliente:
        with cliente.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"tipo": "auth", "datos": {"token": TOKEN_PRUEBA}}))
            for accion in ("bloquear", "apagar"):
                ws.send_text(json.dumps({"tipo": "energia", "datos": {"accion": accion}}))
                while True:
                    mensaje = json.loads(ws.receive_text())
                    if mensaje["tipo"] == "error":
                        break
                assert mensaje["datos"] == {"accion": "energia", "mensaje": "Falta confirmar la acción"}


# ---------------------------------------------------------------------------
# Pomodoro
# ---------------------------------------------------------------------------


class Reloj:
    """Reloj controlado por la prueba."""

    def __init__(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        self.t = 1000.0

    def __call__(self) -> float:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        float: hora actual.
        """
        return self.t


def test_pomodoro_ciclo_completo() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: trabajo → descanso → ... → descanso largo tras 2 pomodoros; pausa conserva el tiempo.
    """
    reloj = Reloj()
    p = Pomodoro(ConfigPomodoro(trabajo=25, descanso=5, descanso_largo=15, ciclos_para_largo=2), reloj)
    assert p.estado_dict()["estado"] == "detenido"
    assert p.estado_dict()["restante"] == 25 * 60

    p.iniciar()
    reloj.t += 600
    p.pausar()
    assert p.estado_dict()["restante"] == 15 * 60
    reloj.t += 9999                      # en pausa no corre
    assert p.revisar() is None
    p.iniciar()
    assert p.estado_dict()["fin"] == int((reloj.t + 900) * 1000)
    reloj.t += 900
    assert p.revisar() == "trabajo"
    assert (p.fase, p.estado, p.completados) == ("descanso", "detenido", 1)

    p.iniciar()
    reloj.t += 300
    assert p.revisar() == "descanso"
    assert p.estado_dict()["siguiente"] == "Descanso largo"
    p.iniciar()
    reloj.t += 25 * 60
    assert p.revisar() == "trabajo"
    assert p.fase == "descanso_largo"
    assert p.estado_dict()["duracion"] == 15 * 60

    p.saltar()
    assert (p.fase, p.completados) == ("trabajo", 2)
    p.reiniciar()
    assert (p.fase, p.completados, p.estado) == ("trabajo", 0, "detenido")


def test_pomodoro_saltar_trabajo_no_cuenta() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    p = Pomodoro(ConfigPomodoro(), Reloj())
    p.saltar()
    assert (p.fase, p.completados) == ("descanso", 0)


# ---------------------------------------------------------------------------
# Entregas
# ---------------------------------------------------------------------------


def test_entregas(tmp_path: Path) -> None:
    """
    inputs:
    ----------
    tmp_path (Path): carpeta temporal de pytest.

    outputs
    ----------
    None: se ordenan por fecha, persisten, y una fecha sin hora vence a las 23:59.
    """
    archivo = tmp_path / "entregas.json"
    entregas = Entregas(archivo)
    entregas.agregar("Cálculo", "Tarea 5", "2027-03-10T08:00")
    entregas.agregar("Física", "Reporte", "2027-03-01")
    lista = Entregas(archivo).estado()["entregas"]
    assert [e["titulo"] for e in lista] == ["Reporte", "Tarea 5"]
    assert lista[0]["vence"] == int(datetime(2027, 3, 1, 23, 59).astimezone().timestamp() * 1000)
    entregas.quitar(lista[0]["id"])
    assert [e["titulo"] for e in Entregas(archivo).estado()["entregas"]] == ["Tarea 5"]
    with pytest.raises(DatoInvalido):
        entregas.quitar("no-existe")


@pytest.mark.parametrize("fecha", ["2027-13-01", "mañana", "2027-02-30", "2027-01-01T25:00", "2027-1-1"])
def test_fechas_invalidas(fecha: str) -> None:
    """
    inputs:
    ----------
    fecha (str): fecha mal escrita.

    outputs
    ----------
    None
    """
    with pytest.raises(DatoInvalido):
        leer_fecha(fecha)


def test_entregas_archivo_danado(tmp_path: Path) -> None:
    """
    inputs:
    ----------
    tmp_path (Path): carpeta temporal de pytest.

    outputs
    ----------
    None: un JSON roto empieza vacío; una entrada rota se omite y el resto sobrevive.
    """
    archivo = tmp_path / "entregas.json"
    archivo.write_text("{roto", encoding="utf-8")
    assert Entregas(archivo).lista == []
    archivo.write_text(json.dumps({"entregas": [
        {"id": "a", "materia": "M", "titulo": "Bien", "fecha": "2027-01-01"},
        {"id": "b", "titulo": "Sin materia ni fecha"},
        {"id": "c", "materia": "M", "titulo": "Fecha mala", "fecha": "ayer"},
    ]}), encoding="utf-8")
    assert [e["titulo"] for e in Entregas(archivo).lista] == ["Bien"]


# ---------------------------------------------------------------------------
# Clima
# ---------------------------------------------------------------------------


def test_url_clima_solo_manda_ubicacion() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    config = validar_config(datos_config()).clima
    url = url_consulta(config)
    assert url.startswith("https://api.open-meteo.com/v1/forecast?latitude=19.3500&longitude=-99.1600&")
    assert "timeformat=unixtime" in url


def test_interpretar_clima() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: toma 24 h desde la hora actual y traduce los códigos.
    """
    base = 1_800_000_000 - 1_800_000_000 % 3600
    datos = {
        "current": {"temperature_2m": 16.8, "apparent_temperature": 16.4, "relative_humidity_2m": 60,
                    "weather_code": 3, "wind_speed_10m": 0.9, "is_day": 0},
        "hourly": {"time": [base + h * 3600 for h in range(-5, 40)],
                   "temperature_2m": [float(h) for h in range(-5, 40)],
                   "precipitation_probability": [h % 100 for h in range(-5, 40)]},
        "daily": {"time": [base, base + 86400], "weather_code": [61, 95], "temperature_2m_max": [23.3, 21.7],
                  "temperature_2m_min": [9.4, 9.6], "precipitation_probability_max": [40, 80],
                  "sunrise": [base + 25000, base + 111000], "sunset": [base + 65000, base + 151000]},
    }
    clima = interpretar(datos, base + 1800)
    assert clima["actual"]["descripcion"] == "Nublado"
    assert clima["actual"]["es_dia"] is False
    assert len(clima["horas"]) == 24
    assert clima["horas"][0] == {"hora": base * 1000, "temp": 0.0, "lluvia": 0}
    assert [d["descripcion"] for d in clima["dias"]] == ["Lluvia ligera", "Tormenta"]
    assert descripcion(1234) == "—" and descripcion(None) == "—"


# ---------------------------------------------------------------------------
# Cielo
# ---------------------------------------------------------------------------


def test_polaris_a_la_altura_de_la_latitud() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: la Polar está a ~la latitud del observador, casi al norte, a cualquier hora.
    """
    ar, dec = next((e[1], e[2]) for e in ESTRELLAS if e[0] == "Polaris")
    for hora in range(0, 24, 6):
        t = datetime(2026, 12, 15, hora, tzinfo=timezone.utc).timestamp()
        alt, az = altitud_azimut(ar, dec, 19.35, tiempo_sideral_local(t, -99.16))
        assert abs(alt - 19.35) < 1.0
        assert az < 2 or az > 358


def test_sirio_culmina_al_sur_a_medianoche_de_enero() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: el 1 de enero a medianoche (CDMX), Sirio está cerca del meridiano, al sur, a ~54°.
    """
    ar, dec = next((e[1], e[2]) for e in ESTRELLAS if e[0] == "Sirio")
    t = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc).timestamp()
    alt, az = altitud_azimut(ar, dec, 19.35, tiempo_sideral_local(t, -99.16))
    assert 50 < alt < 55
    assert 160 < az < 200


def test_proyeccion_del_cielo() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: todas las estrellas caen dentro del círculo y las líneas apuntan a estrellas visibles.
    """
    resultado = cielo(19.35, -99.16, datetime(2026, 12, 15, 6, tzinfo=timezone.utc).timestamp())
    estrellas = resultado["estrellas"]
    assert 20 < len(estrellas) < len(ESTRELLAS)
    assert all(e["x"] ** 2 + e["y"] ** 2 <= 1.0001 for e in estrellas)
    assert all(0 <= i < len(estrellas) and 0 <= j < len(estrellas) for i, j in resultado["lineas"])
    nombres = {e["nombre"] for e in estrellas}
    assert {"Betelgeuse", "Rigel", "Sirio"} <= nombres     # Orión en diciembre
    assert "Vega" not in nombres                            # Vega bajo el horizonte a medianoche


# ---------------------------------------------------------------------------
# Arranque: vigilancia de interfaces
# ---------------------------------------------------------------------------


def test_vigilar_interfaces_pide_reinicio(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    inputs:
    ----------
    monkeypatch (pytest.MonkeyPatch): para simular que aparece la IP del anclaje USB.

    outputs
    ----------
    None
    """
    monkeypatch.setattr(modulo_main, "INTERVALO_RED", 0.01)
    monkeypatch.setattr(modulo_main, "ips_locales", lambda: {"127.0.0.1": "lo", "192.168.42.42": "Ethernet 2"})
    config = validar_config(datos_config(interfaces=["192.168.42.0/24", "127.0.0.1"]))

    class ServidorFalso:
        """Lo único que usa el vigilante de uvicorn.Server."""

        should_exit = False

    servidor = ServidorFalso()
    cambio = threading.Event()
    hilo = threading.Thread(target=modulo_main._vigilar_interfaces, args=(servidor, config, {"127.0.0.1"}, cambio))
    hilo.start()
    hilo.join(timeout=2)
    assert cambio.is_set() and servidor.should_exit is True
