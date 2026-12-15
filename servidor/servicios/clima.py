"""
Clima con Open-Meteo (no necesita API key). El servidor consulta cada 30 min y reparte el
resultado a las tablets. Solo se manda la latitud y longitud de `clima` en config.yaml.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.parse
import urllib.request
from typing import Any

from servidor.config import ConfigClima
from servidor.despachador import Conexion
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
INTERVALO = 30 * 60
REINTENTO = 5 * 60
LIMITE = 10.0
HORAS = 24

DESCRIPCIONES = {
    0: "Despejado", 1: "Mayormente despejado", 2: "Parcialmente nublado", 3: "Nublado",
    45: "Niebla", 48: "Niebla con escarcha",
    51: "Llovizna ligera", 53: "Llovizna", 55: "Llovizna intensa", 56: "Llovizna helada", 57: "Llovizna helada",
    61: "Lluvia ligera", 63: "Lluvia", 65: "Lluvia fuerte", 66: "Lluvia helada", 67: "Lluvia helada fuerte",
    71: "Nevada ligera", 73: "Nevada", 75: "Nevada fuerte", 77: "Granizo fino",
    80: "Chubascos ligeros", 81: "Chubascos", 82: "Chubascos fuertes", 85: "Chubascos de nieve", 86: "Chubascos de nieve",
    95: "Tormenta", 96: "Tormenta con granizo", 99: "Tormenta con granizo",
}


def url_consulta(config: ConfigClima) -> str:
    """
    inputs:
    ----------
    config (ConfigClima): ubicación.

    outputs
    ----------
    str: URL de Open-Meteo con lo que usa el panel (tiempos en segundos unix).
    """
    parametros = {
        "latitude": f"{config.latitud:.4f}",
        "longitude": f"{config.longitud:.4f}",
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day",
        "hourly": "temperature_2m,precipitation_probability",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset",
        "timezone": "auto",
        "timeformat": "unixtime",
        "forecast_days": "3",
    }
    return URL + "?" + urllib.parse.urlencode(parametros)


def descripcion(codigo: Any) -> str:
    """
    inputs:
    ----------
    codigo (Any): código WMO de Open-Meteo.

    outputs
    ----------
    str: descripción en español.
    """
    return DESCRIPCIONES.get(codigo, "—") if isinstance(codigo, int) else "—"


def interpretar(datos: dict[str, Any], ahora: float) -> dict[str, Any]:
    """
    Convierte la respuesta de Open-Meteo al formato de la tablet.

    inputs:
    ----------
    datos (dict[str, Any]): JSON de Open-Meteo (con timeformat=unixtime).
    ahora (float): hora actual en segundos unix (para tomar las próximas 24 h).

    outputs
    ----------
    dict[str, Any]: {"actual": {...}, "horas": [{hora, temp, lluvia}], "dias": [{...}],
    "actualizado"}. Tiempos en ms. Lanza KeyError/TypeError si la respuesta no tiene la forma.
    """
    actual = datos["current"]
    horas = datos["hourly"]
    inicio = int(ahora // 3600 * 3600)
    lista_horas = [
        {"hora": t * 1000, "temp": temp, "lluvia": lluvia}
        for t, temp, lluvia in zip(horas["time"], horas["temperature_2m"], horas["precipitation_probability"])
        if t >= inicio
    ][:HORAS]
    diarios = datos["daily"]
    dias = [
        {
            "fecha": diarios["time"][i] * 1000,
            "codigo": diarios["weather_code"][i],
            "descripcion": descripcion(diarios["weather_code"][i]),
            "max": diarios["temperature_2m_max"][i],
            "min": diarios["temperature_2m_min"][i],
            "lluvia": diarios["precipitation_probability_max"][i],
            "amanecer": diarios["sunrise"][i] * 1000,
            "atardecer": diarios["sunset"][i] * 1000,
        }
        for i in range(len(diarios["time"]))
    ]
    return {
        "actual": {
            "temp": actual["temperature_2m"],
            "sensacion": actual["apparent_temperature"],
            "humedad": actual["relative_humidity_2m"],
            "viento": actual["wind_speed_10m"],
            "codigo": actual["weather_code"],
            "descripcion": descripcion(actual["weather_code"]),
            "es_dia": bool(actual["is_day"]),
        },
        "horas": lista_horas,
        "dias": dias,
        "actualizado": int(ahora * 1000),
    }


def consultar(config: ConfigClima) -> dict[str, Any]:
    """
    inputs:
    ----------
    config (ConfigClima): ubicación.

    outputs
    ----------
    dict[str, Any]: clima interpretado (bloqueante; lanza OSError/ValueError si falla).
    """
    peticion = urllib.request.Request(url_consulta(config), headers={"User-Agent": "panel-tablet"})
    with urllib.request.urlopen(peticion, timeout=LIMITE) as respuesta:
        datos = json.loads(respuesta.read().decode("utf-8"))
    return interpretar(datos, time.time())


def registrar(nucleo: Nucleo) -> None:
    """
    Mensaje: "clima.estado" {disponible, error?, ...datos} al conectar y tras cada consulta.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    config = nucleo.config.clima
    estado: dict[str, Any] = {"disponible": False, "error": "Consultando..." if config.habilitado else "Desactivado en config.yaml"}

    async def ciclo() -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: consulta cada 30 min (o cada 5 si falló) y difunde.
        """
        nonlocal estado
        if not config.habilitado:
            return
        while True:
            try:
                datos = await asyncio.to_thread(consultar, config)
                estado = {"disponible": True, **datos}
                espera = INTERVALO
            except Exception as error:  # noqa: BLE001 - sin internet o respuesta rara
                log.warning("No se pudo consultar el clima: %s", error)
                # Se conservan los últimos datos buenos, con el error a la vista.
                estado = {**estado, "error": "Sin conexión con Open-Meteo"}
                espera = REINTENTO
            await nucleo.centro.difundir("clima.estado", estado)
            await asyncio.sleep(espera)

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None
        """
        await conexion.enviar("clima.estado", estado)

    nucleo.tareas.append(ciclo)
    nucleo.al_conectar.append(al_conectar)
