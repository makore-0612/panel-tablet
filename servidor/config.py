"""Carga y validación de config.yaml."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

TOKEN_DE_EJEMPLO = "CAMBIAR-por-algo-largo"
LONGITUD_MINIMA_TOKEN = 24


class ErrorConfig(Exception):
    """Error al leer o validar config.yaml, con un mensaje listo para mostrar."""


class _Seccion(BaseModel):
    """Base de todas las secciones: rechaza claves desconocidas para atrapar errores de dedo."""

    model_config = ConfigDict(extra="forbid")


def _validar_ip_o_red(valor: str) -> str:
    """
    Revisa que un texto sea una IPv4 (192.168.42.10) o una red en notación CIDR (192.168.42.0/24).

    inputs:
    ----------
    valor (str): texto tal como viene en config.yaml.

    outputs
    ----------
    str: el mismo texto sin espacios, si es válido. Lanza ValueError si no lo es.
    """
    texto = valor.strip()
    try:
        red = ipaddress.ip_network(texto, strict=False)
    except ValueError as error:
        raise ValueError(f"'{valor}' no es una IP ni una red válida (ej. 192.168.42.0/24)") from error
    if red.version != 4:
        raise ValueError(f"'{valor}': por ahora solo se admite IPv4")
    return texto


class ConfigServidor(_Seccion):
    """Sección `servidor`: dónde escucha y quién puede entrar."""

    puerto: int = Field(default=8765, ge=1, le=65535)
    interfaces: list[str] = Field(min_length=1)
    token: str
    ips_permitidas: list[str] = Field(default_factory=list)

    @field_validator("interfaces", "ips_permitidas")
    @classmethod
    def _validar_lista_ips(cls, valores: list[str]) -> list[str]:
        """
        Valida cada IP o red de una lista.

        inputs:
        ----------
        valores (list[str]): IPs o redes CIDR.

        outputs
        ----------
        list[str]: la lista normalizada.
        """
        return [_validar_ip_o_red(v) for v in valores]

    @field_validator("token")
    @classmethod
    def _validar_token(cls, token: str) -> str:
        """
        Exige un token propio y suficientemente largo.

        inputs:
        ----------
        token (str): token escrito en config.yaml.

        outputs
        ----------
        str: el token sin espacios a los lados.
        """
        token = token.strip()
        if token == TOKEN_DE_EJEMPLO:
            raise ValueError("todavía tiene el valor de ejemplo; genera uno propio (ver README)")
        if len(token) < LONGITUD_MINIMA_TOKEN:
            raise ValueError(f"debe tener al menos {LONGITUD_MINIMA_TOKEN} caracteres")
        return token


class ConfigTerminal(_Seccion):
    """Sección `terminal` (fase 5). Es la única parte del panel que ejecuta comandos libres."""

    habilitada: bool = True
    shell: str = Field(default="powershell.exe", min_length=1)  # programa y argumentos, ej. "pwsh.exe -NoLogo"
    carpeta: str | None = None   # carpeta inicial; vacío = la carpeta del usuario


class ConfigAudio(_Seccion):
    """Sección `audio`. La salida se cambia con pycaw (IPolicyConfig), sin herramientas externas."""

    # Parte del nombre de la bocina Bluetooth (ej. "Hisense"). Si no está conectada, la tablet avisa.
    bocina: str = ""


class ConfigEntrada(_Seccion):
    """Sección `entrada`: trackpad y scroll."""

    # Calibrado para el diseño a 1024 px de ancho (1 px de la tablet = 1 px real de su pantalla).
    sensibilidad: float = Field(default=0.85, gt=0, le=10)
    # Exponente de la curva: 1 = sin aceleración; más alto = los movimientos rápidos llegan más lejos.
    aceleracion: float = Field(default=1.35, ge=1, le=3)
    # Píxeles de dedo (en la tablet) que equivalen a un "clic" de la rueda del mouse.
    scroll_px_por_paso: float = Field(default=64, gt=0, le=1000)
    scroll_natural: bool = True


PATRON_ID = r"^[a-z0-9_\-]+$"


class Lanzador(_Seccion):
    """
    Botón que abre algo en la PC. La tablet solo manda el `id`. Lleva exactamente uno de:
    `comando` (programa y argumentos), `url` (se abre en el navegador) o `abrir`
    (carpeta o archivo, con la app que Windows tenga asociada).
    """

    id: str = Field(min_length=1, pattern=PATRON_ID)
    nombre: str = Field(min_length=1)
    comando: list[str] | None = Field(default=None, min_length=1)
    url: str | None = None
    abrir: str | None = None
    carpeta: str | None = None  # carpeta de trabajo del comando

    @field_validator("url")
    @classmethod
    def _url_web(cls, valor: str | None) -> str | None:
        """
        inputs:
        ----------
        valor (str | None): URL del lanzador.

        outputs
        ----------
        str | None: la misma URL, si empieza con http:// o https://.
        """
        if valor is not None and not re.match(r"^https?://", valor):
            raise ValueError("la url debe empezar con http:// o https://")
        return valor

    @model_validator(mode="after")
    def _uno_solo(self) -> Lanzador:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        Lanzador: el mismo, si trae exactamente uno de comando, url o abrir.
        """
        definidos = [c for c in ("comando", "url", "abrir") if getattr(self, c) is not None]
        if len(definidos) != 1:
            raise ValueError("cada lanzador lleva exactamente uno de: comando, url, abrir")
        if self.carpeta is not None and self.comando is None:
            raise ValueError("'carpeta' solo aplica a lanzadores con 'comando'")
        return self


class ComandoGuardado(_Seccion):
    """Comando que corre en segundo plano y cuya salida se ve en la tablet (fase 4)."""

    id: str = Field(min_length=1, pattern=PATRON_ID)
    nombre: str = Field(min_length=1)
    comando: list[str] = Field(min_length=1)
    carpeta: str | None = None


class Snippet(_Seccion):
    """Texto frecuente que se escribe con un toque (fase 4)."""

    nombre: str = Field(min_length=1)
    texto: str = Field(min_length=1)


class ConfigPortapapeles(_Seccion):
    """Sección `portapapeles` (fase 4). El historial vive solo en memoria, nunca en disco."""

    historial: bool = True
    maximo: int = Field(default=30, ge=1, le=200)


class ConfigSistema(_Seccion):
    """Sección `sistema` (fase 3)."""

    # data.json del servidor web de LibreHardwareMonitor, para la temperatura del CPU. "" = no usarlo.
    temperatura_url: str = "http://127.0.0.1:8085/data.json"


def _compilar_regex(patron: str | None, grupos_minimos: int) -> str | None:
    """
    Revisa que una regex de config.yaml compile y tenga suficientes grupos.

    inputs:
    ----------
    patron (str | None): regex, o None si no se usa.
    grupos_minimos (int): grupos de captura requeridos.

    outputs
    ----------
    str | None: el mismo patrón. Lanza ValueError si no sirve.
    """
    if patron is None:
        return None
    try:
        compilada = re.compile(patron)
    except re.error as error:
        raise ValueError(f"regex inválida: {error}") from error
    if not grupos_minimos <= compilada.groups <= 6:
        raise ValueError(f"la regex debe tener entre {grupos_minimos} y 6 grupos de captura (tiene {compilada.groups})")
    return patron


class LogVigilado(_Seccion):
    """Archivo de log que la tablet puede seguir. La tablet solo manda el `id`."""

    id: str = Field(min_length=1, pattern=r"^[a-z0-9_\-]+$")
    nombre: str = Field(min_length=1)
    # Ruta al archivo. Puede llevar comodines (ej. "C:/runs/*.log"): se sigue el más reciente.
    ruta: str = Field(min_length=1)
    # Regex con grupos numéricos para graficar (ej. "epoch (?P<epoch>\\d+).*loss (?P<loss>[\\d.]+)").
    regex: str | None = None
    # Si una línea nueva coincide con esta regex, la tablet avisa (ej. "Training finished").
    aviso_regex: str | None = None

    @field_validator("regex")
    @classmethod
    def _validar_regex(cls, patron: str | None) -> str | None:
        """
        inputs:
        ----------
        patron (str | None): regex de métricas.

        outputs
        ----------
        str | None: el patrón validado (necesita al menos un grupo).
        """
        return _compilar_regex(patron, 1)

    @field_validator("aviso_regex")
    @classmethod
    def _validar_aviso(cls, patron: str | None) -> str | None:
        """
        inputs:
        ----------
        patron (str | None): regex de aviso.

        outputs
        ----------
        str | None: el patrón validado.
        """
        return _compilar_regex(patron, 0)


class ConfigVigilante(_Seccion):
    """Sección `vigilante` (fase 3)."""

    logs: list[LogVigilado] = Field(default_factory=list)

    @field_validator("logs")
    @classmethod
    def _ids_unicos(cls, logs: list[LogVigilado]) -> list[LogVigilado]:
        """
        inputs:
        ----------
        logs (list[LogVigilado]): logs configurados.

        outputs
        ----------
        list[LogVigilado]: la misma lista, si no hay ids repetidos.
        """
        ids = [log.id for log in logs]
        repetidos = {i for i in ids if ids.count(i) > 1}
        if repetidos:
            raise ValueError(f"ids repetidos: {', '.join(sorted(repetidos))}")
        return logs


class ConfigClima(_Seccion):
    """Sección `clima` (fase 6). La ubicación también sirve para calcular el cielo estrellado."""

    habilitado: bool = True   # consultar Open-Meteo (manda latitud y longitud, nada más)
    latitud: float = Field(default=19.35, ge=-90, le=90)
    longitud: float = Field(default=-99.16, ge=-180, le=180)


class ConfigPomodoro(_Seccion):
    """Sección `pomodoro` (fase 6), en minutos."""

    trabajo: int = Field(default=25, ge=1, le=240)
    descanso: int = Field(default=5, ge=1, le=120)
    descanso_largo: int = Field(default=15, ge=1, le=120)
    ciclos_para_largo: int = Field(default=4, ge=1, le=12)   # pomodoros antes del descanso largo


class ConfigPantallaDescanso(_Seccion):
    """Sección `pantalla_descanso` (fase 6)."""

    minutos: int = Field(default=5, ge=1)
    cielo_estrellado: bool = True


class Config(_Seccion):
    """Configuración completa del panel."""

    servidor: ConfigServidor
    terminal: ConfigTerminal = Field(default_factory=ConfigTerminal)
    audio: ConfigAudio = Field(default_factory=ConfigAudio)
    entrada: ConfigEntrada = Field(default_factory=ConfigEntrada)
    sistema: ConfigSistema = Field(default_factory=ConfigSistema)
    vigilante: ConfigVigilante = Field(default_factory=ConfigVigilante)
    lanzadores: list[Lanzador] = Field(default_factory=list)
    comandos_guardados: list[ComandoGuardado] = Field(default_factory=list)
    repos_git: list[str] = Field(default_factory=list)
    snippets: list[Snippet] = Field(default_factory=list)
    portapapeles: ConfigPortapapeles = Field(default_factory=ConfigPortapapeles)
    clima: ConfigClima = Field(default_factory=ConfigClima)
    pantalla_descanso: ConfigPantallaDescanso = Field(default_factory=ConfigPantallaDescanso)
    pomodoro: ConfigPomodoro = Field(default_factory=ConfigPomodoro)

    @field_validator("lanzadores", "comandos_guardados")
    @classmethod
    def _ids_unicos(cls, comandos: list[Any]) -> list[Any]:
        """
        Evita dos comandos con el mismo id, porque la tablet los pide por id.

        inputs:
        ----------
        comandos (list[Any]): lanzadores o comandos guardados.

        outputs
        ----------
        list[Any]: la misma lista, si no hay ids repetidos.
        """
        vistos: set[str] = set()
        for comando in comandos:
            if comando.id in vistos:
                raise ValueError(f"el id '{comando.id}' está repetido")
            vistos.add(comando.id)
        return comandos

    @field_validator("repos_git")
    @classmethod
    def _repos_unicos(cls, repos: list[str]) -> list[str]:
        """
        inputs:
        ----------
        repos (list[str]): rutas de los repos de git.

        outputs
        ----------
        list[str]: la misma lista, si no hay rutas vacías ni repetidas.
        """
        normalizadas = [str(Path(r)).lower() for r in repos]
        if any(not r.strip() for r in repos):
            raise ValueError("hay una ruta vacía")
        if len(set(normalizadas)) != len(normalizadas):
            raise ValueError("hay un repo repetido")
        return repos


def _formatear_errores(error: ValidationError) -> str:
    """
    Convierte los errores de pydantic en líneas legibles del tipo `servidor.token: ...`.

    inputs:
    ----------
    error (ValidationError): error lanzado al validar.

    outputs
    ----------
    str: un error por línea.
    """
    lineas = []
    for detalle in error.errors():
        ruta = ".".join(str(parte) for parte in detalle["loc"]) or "(raíz)"
        mensaje = detalle["msg"].removeprefix("Value error, ")
        if detalle["type"] == "extra_forbidden":
            mensaje = "clave desconocida (¿error de dedo?)"
        elif detalle["type"] == "missing":
            mensaje = "falta este valor"
        lineas.append(f"  - {ruta}: {mensaje}")
    return "\n".join(lineas)


def validar_config(datos: object) -> Config:
    """
    Valida un diccionario ya leído del YAML.

    inputs:
    ----------
    datos (object): contenido del YAML (normalmente un dict).

    outputs
    ----------
    Config: configuración validada. Lanza ErrorConfig si algo está mal.
    """
    if not isinstance(datos, dict):
        raise ErrorConfig("config.yaml está vacío o no es un diccionario YAML.")
    try:
        return Config.model_validate(datos)
    except ValidationError as error:
        raise ErrorConfig("config.yaml tiene errores:\n" + _formatear_errores(error)) from error


def cargar_config(ruta: Path) -> Config:
    """
    Lee y valida el archivo de configuración.

    inputs:
    ----------
    ruta (Path): ruta a config.yaml.

    outputs
    ----------
    Config: configuración validada. Lanza ErrorConfig con un mensaje claro si falla.
    """
    if not ruta.exists():
        raise ErrorConfig(
            f"No existe {ruta}. Copia config.example.yaml a config.yaml y edítalo (ver README)."
        )
    try:
        datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ErrorConfig(f"{ruta} no es YAML válido: {error}") from error
    return validar_config(datos)
