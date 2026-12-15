"""Pruebas de carga y validación de config.yaml."""

from __future__ import annotations

from pathlib import Path

import pytest

from servidor.config import ErrorConfig, cargar_config, validar_config
from tests.conftest import TOKEN_PRUEBA, datos_config

RAIZ = Path(__file__).resolve().parent.parent


def test_config_minima_valida() -> None:
    config = validar_config(datos_config())
    assert config.servidor.token == TOKEN_PRUEBA
    assert config.terminal.habilitada is True
    assert config.lanzadores == []


def test_ejemplo_rechazado_por_token_de_ejemplo() -> None:
    with pytest.raises(ErrorConfig, match="servidor.token: todavía tiene el valor de ejemplo"):
        cargar_config(RAIZ / "config.example.yaml")


def test_ejemplo_valido_con_token_propio(tmp_path: Path) -> None:
    texto = (RAIZ / "config.example.yaml").read_text(encoding="utf-8")
    ruta = tmp_path / "config.yaml"
    ruta.write_text(texto.replace("CAMBIAR-por-algo-largo", TOKEN_PRUEBA), encoding="utf-8")
    config = cargar_config(ruta)
    assert config.servidor.interfaces == ["192.168.42.0/24", "127.0.0.1"]
    assert [l.id for l in config.lanzadores] == ["vscode_proyecto", "jupyter", "github", "descargas"]


def test_token_corto() -> None:
    with pytest.raises(ErrorConfig, match="al menos 24"):
        validar_config(datos_config(token="corto"))


def test_ip_invalida() -> None:
    with pytest.raises(ErrorConfig, match="servidor.interfaces: '192.168.42.300' no es una IP"):
        validar_config(datos_config(interfaces=["192.168.42.300"]))


def test_interfaces_vacias() -> None:
    with pytest.raises(ErrorConfig, match="servidor.interfaces"):
        validar_config(datos_config(interfaces=[]))


def test_clave_desconocida() -> None:
    datos = datos_config()
    datos["servidr"] = {}
    with pytest.raises(ErrorConfig, match="servidr: clave desconocida"):
        validar_config(datos)


def test_ids_de_lanzador_repetidos() -> None:
    datos = datos_config()
    datos["lanzadores"] = [
        {"id": "a", "nombre": "A", "comando": ["x"]},
        {"id": "a", "nombre": "B", "comando": ["y"]},
    ]
    with pytest.raises(ErrorConfig, match="repetido"):
        validar_config(datos)


def test_archivo_inexistente(tmp_path: Path) -> None:
    with pytest.raises(ErrorConfig, match="config.example.yaml"):
        cargar_config(tmp_path / "no-existe.yaml")


def test_yaml_vacio(tmp_path: Path) -> None:
    ruta = tmp_path / "config.yaml"
    ruta.write_text("", encoding="utf-8")
    with pytest.raises(ErrorConfig, match="vacío"):
        cargar_config(ruta)
