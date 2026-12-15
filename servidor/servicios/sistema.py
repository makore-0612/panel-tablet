"""
Métricas del sistema: CPU, RAM, disco, red (psutil), GPU NVIDIA (pynvml) y temperatura del CPU
(opcional, desde el servidor web de LibreHardwareMonitor). Se muestrea cada segundo y se guardan
los últimos 60 s; la tablet solo dibuja.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psutil

from servidor.despachador import Conexion
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

try:
    import pynvml
except ImportError:
    pynvml = None

MUESTRAS = 60
INTERVALO = 1.0
SERIES = ("cpu", "ram", "gpu", "subida", "bajada", "lectura", "escritura", "temp_cpu", "temp_gpu")
NOMBRES_TEMP_CPU = ("Core (Tctl/Tdie)", "CPU Package", "Core (Tctl)", "Core (Tdie)", "CPU (Tctl/Tdie)")


def buscar_temperatura_cpu(arbol: dict[str, Any]) -> float | None:
    """
    Busca la temperatura del CPU en el data.json de LibreHardwareMonitor.

    inputs:
    ----------
    arbol (dict[str, Any]): JSON del servidor web (nodos con "Text", "Value", "Type", "SensorId", "Children").

    outputs
    ----------
    float | None: °C del sensor principal (Tctl/Tdie o Package), o el más alto del CPU; None si no hay.
    """
    candidatos: dict[str, float] = {}
    pendientes = [arbol]
    while pendientes:
        nodo = pendientes.pop()
        pendientes.extend(nodo.get("Children") or [])
        sensor = str(nodo.get("SensorId", ""))
        es_cpu = "/amdcpu/" in sensor or "/intelcpu/" in sensor
        if not es_cpu or "/temperature/" not in sensor:
            continue
        coincidencia = re.search(r"-?\d+(?:[.,]\d+)?", str(nodo.get("Value", "")))
        if coincidencia:
            candidatos[str(nodo.get("Text", ""))] = float(coincidencia.group().replace(",", "."))
    for nombre in NOMBRES_TEMP_CPU:
        if nombre in candidatos:
            return candidatos[nombre]
    return max(candidatos.values()) if candidatos else None


class LectorTemperatura:
    """Lee la temperatura del CPU de LibreHardwareMonitor cada pocos segundos, sin insistir si no está."""

    def __init__(self, url: str) -> None:
        """
        inputs:
        ----------
        url (str): URL del data.json.

        outputs
        ----------
        None
        """
        self.url = url
        self._ultima: float | None = None
        self._siguiente = 0.0
        self._avisado = False

    def leer(self) -> float | None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        float | None: °C, o None si LibreHardwareMonitor no responde. Si falla, reintenta en 30 s.
        """
        ahora = time.monotonic()
        if ahora < self._siguiente:
            return self._ultima
        try:
            with urllib.request.urlopen(self.url, timeout=0.5) as respuesta:
                self._ultima = buscar_temperatura_cpu(json.load(respuesta))
            self._siguiente = ahora + 2
        except (OSError, ValueError):
            if not self._avisado:
                log.info("Sin temperatura del CPU: LibreHardwareMonitor no responde en %s", self.url)
                self._avisado = True
            self._ultima = None
            self._siguiente = ahora + 30
        return self._ultima


class LectorGpu:
    """GPU NVIDIA con pynvml."""

    def __init__(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: lanza una excepción si no hay GPU NVIDIA o falta el driver.
        """
        if pynvml is None:
            raise ImportError("falta nvidia-ml-py")
        pynvml.nvmlInit()
        self.manija = pynvml.nvmlDeviceGetHandleByIndex(0)
        nombre = pynvml.nvmlDeviceGetName(self.manija)
        self.nombre = nombre.decode() if isinstance(nombre, bytes) else nombre

    def leer(self) -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"nombre", "uso" (%), "vram_usada", "vram_total" (MB), "temp" (°C), "ventilador" (%), "potencia" (W)}.
        """
        memoria = pynvml.nvmlDeviceGetMemoryInfo(self.manija)
        datos: dict[str, Any] = {
            "nombre": self.nombre,
            "uso": pynvml.nvmlDeviceGetUtilizationRates(self.manija).gpu,
            "vram_usada": memoria.used // 2**20,
            "vram_total": memoria.total // 2**20,
            "temp": pynvml.nvmlDeviceGetTemperature(self.manija, pynvml.NVML_TEMPERATURE_GPU),
            "ventilador": None,
            "potencia": None,
        }
        try:
            datos["ventilador"] = pynvml.nvmlDeviceGetFanSpeed(self.manija)
            datos["potencia"] = round(pynvml.nvmlDeviceGetPowerUsage(self.manija) / 1000)
        except pynvml.NVMLError:
            pass  # algunas tarjetas no reportan ventilador o potencia
        return datos


class Muestreador:
    """Toma una muestra por segundo y guarda el historial de cada serie."""

    def __init__(self, url_temperatura: str) -> None:
        """
        inputs:
        ----------
        url_temperatura (str): data.json de LibreHardwareMonitor ("" = sin temperatura del CPU).

        outputs
        ----------
        None
        """
        self.historial: dict[str, deque[float | None]] = {serie: deque(maxlen=MUESTRAS) for serie in SERIES}
        self.ultimo: dict[str, Any] | None = None
        self.temperatura = LectorTemperatura(url_temperatura) if url_temperatura else None
        try:
            self.gpu: LectorGpu | None = LectorGpu()
        except Exception as error:  # noqa: BLE001 - sin GPU NVIDIA la tarjeta queda "no disponible"
            log.info("GPU no disponible: %s", error)
            self.gpu = None
        psutil.cpu_percent(percpu=True)  # la primera llamada solo fija el punto de partida
        self._anterior = (time.monotonic(), psutil.net_io_counters(), psutil.disk_io_counters())
        self._discos: list[dict[str, Any]] = []
        self._discos_en = 0.0

    def _leer_discos(self) -> list[dict[str, Any]]:
        """
        Uso de cada unidad (se refresca cada 30 s: cambia despacio).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        list[dict[str, Any]]: [{"unidad": "C:", "uso" (%), "libre" (GB)}].
        """
        if time.monotonic() - self._discos_en < 30:
            return self._discos
        discos = []
        for particion in psutil.disk_partitions(all=False):
            if not particion.fstype:
                continue  # lector vacío
            try:
                uso = psutil.disk_usage(particion.mountpoint)
            except OSError:
                continue
            discos.append({"unidad": particion.mountpoint.rstrip("\\"), "uso": round(uso.percent), "libre": round(uso.free / 2**30)})
        self._discos, self._discos_en = discos, time.monotonic()
        return discos

    def muestra(self) -> dict[str, Any]:
        """
        Toma una muestra completa (bloqueante: corre en un hilo).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: estado actual para la tablet: {"cpu", "ram", "red", "disco", "gpu", "temp_cpu"}.
        """
        ahora = time.monotonic()
        red = psutil.net_io_counters()
        disco = psutil.disk_io_counters()
        antes, red_antes, disco_antes = self._anterior
        dt = max(ahora - antes, 0.001)
        self._anterior = (ahora, red, disco)

        nucleos = psutil.cpu_percent(percpu=True)
        memoria = psutil.virtual_memory()
        subida = max(0.0, (red.bytes_sent - red_antes.bytes_sent) / dt)
        bajada = max(0.0, (red.bytes_recv - red_antes.bytes_recv) / dt)
        lectura = escritura = 0.0
        if disco and disco_antes:
            lectura = max(0.0, (disco.read_bytes - disco_antes.read_bytes) / dt)
            escritura = max(0.0, (disco.write_bytes - disco_antes.write_bytes) / dt)

        gpu = None
        if self.gpu:
            try:
                gpu = self.gpu.leer()
            except Exception:  # noqa: BLE001
                log.debug("Fallo al leer la GPU", exc_info=True)
        temp_cpu = self.temperatura.leer() if self.temperatura else None

        estado = {
            "cpu": {"total": round(sum(nucleos) / len(nucleos), 1), "nucleos": [round(n) for n in nucleos]},
            "ram": {"uso": memoria.percent, "usada": round(memoria.used / 2**30, 1), "total": round(memoria.total / 2**30, 1)},
            "red": {"subida": round(subida), "bajada": round(bajada)},
            "disco": {"lectura": round(lectura), "escritura": round(escritura), "unidades": self._leer_discos()},
            "gpu": gpu,
            "temp_cpu": temp_cpu,
        }
        valores = {
            "cpu": estado["cpu"]["total"],
            "ram": memoria.percent,
            "gpu": gpu["uso"] if gpu else None,
            "subida": round(subida),
            "bajada": round(bajada),
            "lectura": round(lectura),
            "escritura": round(escritura),
            "temp_cpu": temp_cpu,
            "temp_gpu": gpu["temp"] if gpu else None,
        }
        for serie, valor in valores.items():
            self.historial[serie].append(valor)
        self.ultimo = estado
        return estado

    def series(self) -> dict[str, list[float | None]]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, list[float | None]]: últimos 60 valores de cada serie, del más viejo al más nuevo.
        """
        return {serie: list(valores) for serie, valores in self.historial.items()}


def registrar(nucleo: Nucleo) -> None:
    """
    Arranca el muestreo continuo, difunde `sistema.estado` cada segundo a las tablets y manda el
    historial completo (`sistema.historial`) a cada tablet que se conecta.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    muestreador = Muestreador(nucleo.config.sistema.temperatura_url)
    hilo = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sistema")

    async def tarea() -> None:
        """
        Muestrea siempre (es barato), así el historial ya está lleno cuando la tablet se conecta.

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: corre hasta que se apaga el servidor.
        """
        bucle = asyncio.get_running_loop()
        while True:
            inicio = bucle.time()
            try:
                estado = await bucle.run_in_executor(hilo, muestreador.muestra)
                if len(nucleo.centro):
                    await nucleo.centro.difundir("sistema.estado", estado)
            except Exception:  # noqa: BLE001
                log.exception("Fallo al muestrear el sistema")
            await asyncio.sleep(max(0.1, INTERVALO - (bucle.time() - inicio)))

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None: le manda el historial y el último estado.
        """
        await conexion.enviar("sistema.historial", {"intervalo": INTERVALO, "series": muestreador.series()})
        if muestreador.ultimo:
            await conexion.enviar("sistema.estado", muestreador.ultimo)

    nucleo.tareas.append(tarea)
    nucleo.al_conectar.append(al_conectar)
