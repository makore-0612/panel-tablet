"""
Vigilante: avisa en la tablet cuando termina un proceso, y sigue archivos de log (definidos en
config.yaml) mostrando sus últimas líneas y graficando las métricas que extrae una regex.
"""

from __future__ import annotations

import asyncio
import glob
import logging
import os
import re
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psutil

from servidor.config import LogVigilado
from servidor.despachador import Conexion, DatoInvalido, Datos, leer_numero, leer_texto
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

INTERVALO = 1.0
LINEAS_GUARDADAS = 200
LINEAS_INICIALES = 60          # líneas que se mandan al abrir un log
PUNTOS_GUARDADOS = 1000
LECTURA_INICIAL = 4 * 2**20    # al abrir un log se leen como mucho sus últimos 4 MB
LECTURA_POR_CICLO = 2**20      # y luego como mucho 1 MB nuevo por segundo
LARGO_MAXIMO_LINEA = 400
PROCESOS_EN_LISTA = 60
IGNORADOS = {"system idle process", "system", "registry", "memory compression", "idle"}


def duracion_legible(segundos: float) -> str:
    """
    inputs:
    ----------
    segundos (float): duración.

    outputs
    ----------
    str: ej. "45 s", "12 min", "1 h 05 min".
    """
    segundos = int(segundos)
    if segundos < 60:
        return f"{segundos} s"
    minutos = segundos // 60
    if minutos < 60:
        return f"{minutos} min"
    return f"{minutos // 60} h {minutos % 60:02d} min"


# ---------------------------------------------------------------------------
# Procesos
# ---------------------------------------------------------------------------


class VigilanteProcesos:
    """Procesos vigilados, por PID (ese proceso exacto) o por nombre (todos los que se llamen así)."""

    def __init__(self) -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None
        """
        self.vigilados: dict[str, dict[str, Any]] = {}
        self._cpu_listo = False

    def listar(self, filtro: str) -> list[dict[str, Any]]:
        """
        Procesos en ejecución, ordenados por CPU y luego por memoria (bloqueante).

        inputs:
        ----------
        filtro (str): texto que debe contener el nombre ("" = todos).

        outputs
        ----------
        list[dict[str, Any]]: [{"pid", "nombre", "cpu" (%), "mem" (MB)}], como mucho 60.
        """
        if not self._cpu_listo:
            # psutil mide el CPU entre dos llamadas: la primera vez se ceba y se espera un momento.
            for proceso in psutil.process_iter(["cpu_percent"]):
                pass
            time.sleep(0.5)
            self._cpu_listo = True
        nucleos = psutil.cpu_count() or 1
        filtro = filtro.lower()
        lista = []
        for proceso in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            info = proceso.info
            nombre = info.get("name") or ""
            if not nombre or info["pid"] == 0 or nombre.lower() in IGNORADOS:
                continue
            if filtro and filtro not in nombre.lower():
                continue
            memoria = info.get("memory_info")
            lista.append(
                {
                    "pid": info["pid"],
                    "nombre": nombre,
                    "cpu": round((info.get("cpu_percent") or 0) / nucleos, 1),
                    "mem": round(memoria.rss / 2**20) if memoria else 0,
                }
            )
        lista.sort(key=lambda p: (-p["cpu"], -p["mem"]))
        return lista[:PROCESOS_EN_LISTA]

    def vigilar_pid(self, pid: int) -> None:
        """
        inputs:
        ----------
        pid (int): proceso a vigilar.

        outputs
        ----------
        None: lanza DatoInvalido si el proceso ya no existe.
        """
        try:
            proceso = psutil.Process(pid)
            nombre, creado = proceso.name(), proceso.create_time()
        except psutil.Error as error:
            raise DatoInvalido(f"El proceso {pid} ya no existe") from error
        self.vigilados[f"pid-{pid}"] = {
            "id": f"pid-{pid}", "tipo": "pid", "pid": pid, "nombre": nombre, "creado": creado, "desde": time.time(),
        }

    def vigilar_nombre(self, nombre: str) -> None:
        """
        inputs:
        ----------
        nombre (str): nombre del ejecutable (ej. "python.exe"); avisa cuando ya no quede ninguno.

        outputs
        ----------
        None: lanza DatoInvalido si no hay ninguno corriendo.
        """
        cuantos = self._contar(nombre)
        if not cuantos:
            raise DatoInvalido(f"No hay ningún proceso '{nombre}' corriendo")
        clave = f"nombre-{nombre.lower()}"
        self.vigilados[clave] = {"id": clave, "tipo": "nombre", "pid": None, "nombre": nombre, "creado": None, "desde": time.time()}

    def _contar(self, nombre: str) -> int:
        """
        inputs:
        ----------
        nombre (str): nombre del ejecutable.

        outputs
        ----------
        int: cuántos procesos con ese nombre hay.
        """
        nombre = nombre.lower()
        return sum(1 for p in psutil.process_iter(["name"]) if (p.info.get("name") or "").lower() == nombre)

    def _sigue_vivo(self, vigilado: dict[str, Any]) -> bool:
        """
        inputs:
        ----------
        vigilado (dict[str, Any]): entrada de `vigilados`.

        outputs
        ----------
        bool: True si el proceso sigue corriendo. Por PID se compara la hora de creación,
            porque Windows reutiliza los PID.
        """
        if vigilado["tipo"] == "nombre":
            return self._contar(vigilado["nombre"]) > 0
        try:
            return psutil.Process(vigilado["pid"]).create_time() == vigilado["creado"]
        except psutil.Error:
            return False

    def revisar(self) -> list[dict[str, Any]]:
        """
        Quita los procesos que terminaron (bloqueante).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        list[dict[str, Any]]: los que terminaron desde la última revisión.
        """
        terminados = [v for v in list(self.vigilados.values()) if not self._sigue_vivo(v)]
        for vigilado in terminados:
            self.vigilados.pop(vigilado["id"], None)
        return terminados

    def estado(self) -> list[dict[str, Any]]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        list[dict[str, Any]]: vigilados para la tablet: [{"id", "tipo", "pid", "nombre", "desde" (ms)}].
        """
        return [
            {"id": v["id"], "tipo": v["tipo"], "pid": v["pid"], "nombre": v["nombre"], "desde": int(v["desde"] * 1000)}
            for v in self.vigilados.values()
        ]


# ---------------------------------------------------------------------------
# Logs
# ---------------------------------------------------------------------------


def nombres_de_series(regex: re.Pattern[str]) -> list[str]:
    """
    inputs:
    ----------
    regex (re.Pattern[str]): regex de métricas.

    outputs
    ----------
    list[str]: nombre de cada grupo en orden (los grupos sin nombre se llaman g1, g2, ...).
    """
    por_numero = {numero: nombre for nombre, numero in regex.groupindex.items()}
    return [por_numero.get(i, f"g{i}") for i in range(1, regex.groups + 1)]


def extraer_punto(regex: re.Pattern[str], linea: str) -> list[float | None] | None:
    """
    inputs:
    ----------
    regex (re.Pattern[str]): regex de métricas.
    linea (str): línea del log.

    outputs
    ----------
    list[float | None] | None: un valor por grupo (None si ese grupo no es número), o None si no coincide.
    """
    coincidencia = regex.search(linea)
    if not coincidencia:
        return None
    punto: list[float | None] = []
    for texto in coincidencia.groups():
        try:
            punto.append(float(texto) if texto is not None else None)
        except ValueError:
            punto.append(None)
    return punto if any(v is not None for v in punto) else None


class LogSeguido:
    """Un log de config.yaml: lee lo nuevo cada segundo, conserva las últimas líneas y los puntos de la regex."""

    def __init__(self, config: LogVigilado) -> None:
        """
        inputs:
        ----------
        config (LogVigilado): entrada de `vigilante.logs`.

        outputs
        ----------
        None
        """
        self.config = config
        self.regex = re.compile(config.regex) if config.regex else None
        self.aviso = re.compile(config.aviso_regex) if config.aviso_regex else None
        self.series = nombres_de_series(self.regex) if self.regex else []
        self.ruta: str | None = None
        self.posicion = 0
        self.resto = ""
        self.lineas: deque[str] = deque(maxlen=LINEAS_GUARDADAS)
        self.puntos: deque[list[float | None]] = deque(maxlen=PUNTOS_GUARDADOS)

    def _ruta_actual(self) -> str | None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        str | None: el archivo a seguir (el más reciente si la ruta lleva comodines), o None si no existe.
        """
        ruta = os.path.expanduser(self.config.ruta)
        if glob.has_magic(ruta):
            candidatos = [r for r in glob.glob(ruta) if os.path.isfile(r)]
            return max(candidatos, key=os.path.getmtime) if candidatos else None
        return ruta if os.path.isfile(ruta) else None

    def _reiniciar(self, ruta: str | None) -> None:
        """
        inputs:
        ----------
        ruta (str | None): nuevo archivo a seguir.

        outputs
        ----------
        None
        """
        self.ruta = ruta
        self.resto = ""
        self.lineas.clear()
        self.puntos.clear()
        self.posicion = 0
        if ruta:
            self.posicion = max(0, os.path.getsize(ruta) - LECTURA_INICIAL)

    def actualizar(self) -> tuple[bool, list[str], list[list[float | None]], list[str]]:
        """
        Lee lo que se agregó al log desde la última vez (bloqueante).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        tuple: (reiniciado, líneas nuevas, puntos nuevos, líneas que coinciden con aviso_regex).
            Si reiniciado es True, la tablet debe pedir/recibir la instantánea completa.
        """
        ruta = self._ruta_actual()
        reiniciado = ruta != self.ruta
        if not reiniciado and ruta and os.path.getsize(ruta) < self.posicion:
            reiniciado = True  # el archivo se truncó o se reescribió
        if reiniciado:
            self._reiniciar(ruta)
        if not self.ruta:
            return reiniciado, [], [], []

        with open(self.ruta, "rb") as archivo:
            archivo.seek(self.posicion)
            datos = archivo.read(LECTURA_INICIAL if reiniciado else LECTURA_POR_CICLO)
            self.posicion = archivo.tell()
        texto = self.resto + datos.decode("utf-8", errors="replace")
        partes = texto.split("\n")
        self.resto = partes.pop()  # la última línea puede estar a medias
        if reiniciado and self.posicion > len(datos):
            partes = partes[1:]  # se empezó a leer a mitad de archivo: la primera línea está cortada

        nuevas, puntos, avisos = [], [], []
        for parte in partes:
            # Las barras de progreso (tqdm) reescriben la línea con \r: nos quedamos con lo último.
            linea = parte.rstrip("\r").rsplit("\r", 1)[-1][:LARGO_MAXIMO_LINEA]
            nuevas.append(linea)
            if self.regex:
                punto = extraer_punto(self.regex, linea)
                if punto:
                    puntos.append(punto)
            if self.aviso and not reiniciado and self.aviso.search(linea):
                avisos.append(linea)  # al abrir el log no se avisa de líneas viejas
        self.lineas.extend(nuevas)
        self.puntos.extend(puntos)
        return reiniciado, nuevas, puntos, avisos

    def instantanea(self) -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"id", "nombre", "ruta", "series", "lineas" (últimas 60), "puntos" (hasta 1000)}.
        """
        return {
            "id": self.config.id,
            "nombre": self.config.nombre,
            "ruta": self.ruta,
            "series": self.series,
            "lineas": list(self.lineas)[-LINEAS_INICIALES:],
            "puntos": list(self.puntos),
        }


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------


def registrar(nucleo: Nucleo) -> None:
    """
    Registra las acciones `vigilante.*` y el ciclo que revisa procesos y logs cada segundo.

    Acciones:
        vigilante.procesos {"filtro"}      → responde "vigilante.lista_procesos" a quien pregunta
        vigilante.vigilar  {"pid"} o {"nombre"}
        vigilante.quitar   {"id"}
    Mensajes a las tablets: "vigilante.estado", "vigilante.log" (completo), "vigilante.log_nuevo"
    (incremental) y "aviso" cuando algo termina.

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    procesos = VigilanteProcesos()
    logs = [LogSeguido(c) for c in nucleo.config.vigilante.logs]
    hilo = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vigilante")
    registro = nucleo.despachador.registrar

    async def en_hilo(funcion: Any, *argumentos: Any) -> Any:
        """
        inputs:
        ----------
        funcion (Any): función bloqueante.
        *argumentos (Any): sus argumentos.

        outputs
        ----------
        Any: lo que regrese la función.
        """
        return await asyncio.get_running_loop().run_in_executor(hilo, funcion, *argumentos)

    def estado() -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: {"procesos": vigilados, "logs": [{"id", "nombre"}]}.
        """
        return {
            "procesos": procesos.estado(),
            "logs": [{"id": l.config.id, "nombre": l.config.nombre} for l in logs],
        }

    async def avisar(titulo: str, texto: str) -> None:
        """
        inputs:
        ----------
        titulo (str): título del aviso.
        texto (str): detalle.

        outputs
        ----------
        None: lo registra en el log y lo difunde como "aviso".
        """
        log.info("Aviso: %s — %s", titulo, texto)
        await nucleo.centro.difundir("aviso", {"titulo": titulo, "texto": texto, "alerta": True})

    async def ciclo() -> None:
        """
        Revisa procesos vigilados y logs cada segundo (los logs, solo con tablets conectadas).

        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: corre hasta que se apaga el servidor.
        """
        # Cebar el CPU por proceso al arrancar (en Windows tarda ~3 s): así la primera
        # lista del selector llega rápido.
        try:
            await en_hilo(procesos.listar, "")
        except Exception:
            log.exception("No se pudo cebar la lista de procesos")
        while True:
            try:
                if procesos.vigilados:
                    terminados = await en_hilo(procesos.revisar)
                    for vigilado in terminados:
                        cuanto = duracion_legible(time.time() - vigilado["desde"])
                        que = f"{vigilado['nombre']} (PID {vigilado['pid']})" if vigilado["pid"] else f"todos los {vigilado['nombre']}"
                        await avisar("Proceso terminado", f"{que} terminó · vigilado durante {cuanto}")
                    if terminados:
                        await nucleo.centro.difundir("vigilante.estado", estado())
                if len(nucleo.centro):
                    for seguido in logs:
                        reiniciado, lineas, puntos, avisos = await en_hilo(seguido.actualizar)
                        if reiniciado:
                            await nucleo.centro.difundir("vigilante.log", seguido.instantanea())
                        elif lineas:
                            await nucleo.centro.difundir(
                                "vigilante.log_nuevo", {"id": seguido.config.id, "lineas": lineas[-LINEAS_INICIALES:], "puntos": puntos}
                            )
                        for linea in avisos:
                            await avisar(seguido.config.nombre, linea)
            except Exception:  # noqa: BLE001
                log.exception("Fallo en el ciclo del vigilante")
            await asyncio.sleep(INTERVALO)

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None: le manda el estado y la instantánea de cada log.
        """
        await conexion.enviar("vigilante.estado", estado())
        for seguido in logs:
            if seguido.ruta is None:
                await en_hilo(seguido.actualizar)
            await conexion.enviar("vigilante.log", seguido.instantanea())

    async def listar(datos: Datos, conexion: Conexion) -> None:
        """
        Acción vigilante.procesos: lista de procesos para elegir.

        inputs:
        ----------
        datos (Datos): {"filtro"} opcional.
        conexion (Conexion): tablet que pregunta (solo a ella se le responde).

        outputs
        ----------
        None
        """
        filtro = leer_texto(datos, "filtro", 100) if "filtro" in datos else ""
        await conexion.enviar("vigilante.lista_procesos", {"procesos": await en_hilo(procesos.listar, filtro)})

    async def vigilar(datos: Datos, _c: Conexion) -> None:
        """
        Acción vigilante.vigilar.

        inputs:
        ----------
        datos (Datos): {"pid"} para ese proceso exacto, o {"nombre"} para todos los que se llamen así.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        if "pid" in datos:
            await en_hilo(procesos.vigilar_pid, int(leer_numero(datos, "pid", 1, 2**32)))
        else:
            await en_hilo(procesos.vigilar_nombre, leer_texto(datos, "nombre", 260))
        await nucleo.centro.difundir("vigilante.estado", estado())

    async def quitar(datos: Datos, _c: Conexion) -> None:
        """
        Acción vigilante.quitar: deja de vigilar un proceso.

        inputs:
        ----------
        datos (Datos): {"id"} de la lista de vigilados.
        _c (Conexion): tablet que lo pide.

        outputs
        ----------
        None
        """
        procesos.vigilados.pop(leer_texto(datos, "id", 300), None)
        await nucleo.centro.difundir("vigilante.estado", estado())

    registro("vigilante.procesos", listar)
    registro("vigilante.vigilar", vigilar)
    registro("vigilante.quitar", quitar)
    nucleo.tareas.append(ciclo)
    nucleo.al_conectar.append(al_conectar)
