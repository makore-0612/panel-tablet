"""Pruebas de la fase 3: métricas, vigilante de procesos y seguimiento de logs."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from servidor.config import ErrorConfig, LogVigilado, validar_config
from servidor.despachador import DatoInvalido
from servidor.servicios.sistema import Muestreador, buscar_temperatura_cpu
from servidor.servicios.vigilante import (
    LogSeguido,
    VigilanteProcesos,
    duracion_legible,
    extraer_punto,
    nombres_de_series,
)
from tests.conftest import datos_config

# ---------- Temperatura (LibreHardwareMonitor) ----------


def _sensor(texto: str, valor: str, sensor: str) -> dict:
    return {"Text": texto, "Value": valor, "SensorId": sensor, "Children": []}


def test_temperatura_prefiere_tctl() -> None:
    arbol = {
        "Children": [
            {
                "Text": "AMD Ryzen 7 1700X",
                "Children": [
                    _sensor("Core #1", "51,5 °C", "/amdcpu/0/temperature/3"),
                    _sensor("Core (Tctl/Tdie)", "47,3 °C", "/amdcpu/0/temperature/2"),
                ],
            },
            _sensor("GPU Core", "60.0 °C", "/gpu-nvidia/0/temperature/0"),
        ]
    }
    assert buscar_temperatura_cpu(arbol) == 47.3


def test_temperatura_sin_sensores_de_cpu() -> None:
    assert buscar_temperatura_cpu({"Children": [_sensor("GPU Core", "60 °C", "/gpu-nvidia/0/temperature/0")]}) is None


def test_muestreador_real() -> None:
    muestreador = Muestreador("")  # sin LibreHardwareMonitor
    muestreador.muestra()
    estado = muestreador.muestra()
    assert 0 <= estado["cpu"]["total"] <= 100
    assert len(estado["cpu"]["nucleos"]) == os.cpu_count()
    assert estado["ram"]["total"] > 0
    assert estado["temp_cpu"] is None
    assert len(muestreador.series()["cpu"]) == 2


# ---------- Utilidades ----------


def test_duracion_legible() -> None:
    assert duracion_legible(42) == "42 s"
    assert duracion_legible(12 * 60 + 5) == "12 min"
    assert duracion_legible(3600 + 5 * 60) == "1 h 05 min"


def test_series_y_puntos() -> None:
    regex = re.compile(r"epoch (?P<epoch>\d+).*loss ([\d.]+)")
    assert nombres_de_series(regex) == ["epoch", "g2"]
    assert extraer_punto(regex, "epoch 3/10 - loss 0.25") == [3.0, 0.25]
    assert extraer_punto(regex, "cargando datos") is None


# ---------- Logs ----------


def _log(tmp_path: Path, **extra: str) -> LogVigilado:
    return LogVigilado(id="prueba", nombre="Prueba", ruta=str(tmp_path / "*.log"), **extra)


def test_log_lineas_parciales_regex_y_aviso(tmp_path: Path) -> None:
    archivo = tmp_path / "run1.log"
    archivo.write_text("inicio\nepoch 1 loss 0.9\nfin\n", encoding="utf-8")
    seguido = LogSeguido(_log(tmp_path, regex=r"epoch (?P<epoch>\d+) loss (?P<loss>[\d.]+)", aviso_regex="fin"))

    reiniciado, lineas, puntos, avisos = seguido.actualizar()
    assert reiniciado and lineas == ["inicio", "epoch 1 loss 0.9", "fin"]
    assert puntos == [[1.0, 0.9]]
    assert avisos == []  # las líneas que ya estaban no disparan avisos

    with archivo.open("a", encoding="utf-8") as f:
        f.write("epoch 2 loss 0.5\nprogreso 10%\rprogreso 100%\nmedia lin")
    reiniciado, lineas, puntos, _ = seguido.actualizar()
    assert not reiniciado
    assert lineas == ["epoch 2 loss 0.5", "progreso 100%"]  # tqdm: solo lo último tras \r
    assert puntos == [[2.0, 0.5]]

    with archivo.open("a", encoding="utf-8") as f:
        f.write("ea\nfin del entrenamiento\n")
    _, lineas, _, avisos = seguido.actualizar()
    assert lineas == ["media linea", "fin del entrenamiento"]
    assert avisos == ["fin del entrenamiento"]
    assert seguido.instantanea()["series"] == ["epoch", "loss"]


def test_log_sigue_al_mas_reciente_y_truncado(tmp_path: Path) -> None:
    viejo = tmp_path / "a.log"
    viejo.write_text("viejo\n", encoding="utf-8")
    seguido = LogSeguido(_log(tmp_path))
    assert seguido.actualizar()[1] == ["viejo"]

    nuevo = tmp_path / "b.log"
    nuevo.write_text("nuevo\n", encoding="utf-8")
    os.utime(nuevo, (time.time() + 5, time.time() + 5))
    reiniciado, lineas, _, _ = seguido.actualizar()
    assert reiniciado and lineas == ["nuevo"]

    nuevo.write_text("x\n", encoding="utf-8")  # más corto que antes: se reescribió
    os.utime(nuevo, (time.time() + 6, time.time() + 6))
    reiniciado, lineas, _, _ = seguido.actualizar()
    assert reiniciado and lineas == ["x"]


def test_log_inexistente(tmp_path: Path) -> None:
    seguido = LogSeguido(_log(tmp_path))
    assert seguido.actualizar() == (False, [], [], [])
    assert seguido.instantanea()["ruta"] is None


def test_config_regex() -> None:
    datos = datos_config()
    datos["vigilante"] = {"logs": [{"id": "a", "nombre": "A", "ruta": "x.log", "regex": "sin grupos"}]}
    with pytest.raises(ErrorConfig, match="grupos de captura"):
        validar_config(datos)
    datos["vigilante"]["logs"][0]["regex"] = "epoch (\\d+"
    with pytest.raises(ErrorConfig, match="regex inválida"):
        validar_config(datos)


# ---------- Procesos ----------


def test_vigilar_proceso_real_por_pid_y_nombre() -> None:
    hijo = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        vigilante = VigilanteProcesos()
        vigilante.vigilar_pid(hijo.pid)
        assert vigilante.revisar() == []
        assert any(p["pid"] == hijo.pid for p in vigilante.listar("python"))
        hijo.kill()
        hijo.wait()
        terminados = vigilante.revisar()
        assert [t["pid"] for t in terminados] == [hijo.pid]
        assert vigilante.vigilados == {}
    finally:
        hijo.kill()

    with pytest.raises(DatoInvalido):
        vigilante.vigilar_pid(hijo.pid)
    with pytest.raises(DatoInvalido):
        vigilante.vigilar_nombre("no-existe-este-proceso.exe")
