"""Carga y validación de config.yaml."""

from __future__ import annotations

import ipaddress
from pathlib import Path
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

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
    """Sección `terminal` (fase 5)."""

    habilitada: bool = True
    shell: str = "powershell.exe"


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


class Comando(_Seccion):
    """Lanzador o comando guardado: la tablet solo manda el `id`, nunca el comando."""

    id: str = Field(min_length=1, pattern=r"^[a-z0-9_\-]+$")
    nombre: str = Field(min_length=1)
    comando: list[str] = Field(min_length=1)


class Snippet(_Seccion):
    """Texto frecuente que se escribe con un toque (fase 4)."""

    nombre: str = Field(min_length=1)
    texto: str


class ConfigClima(_Seccion):
    """Sección `clima` (fase 6)."""

    latitud: float = Field(default=19.35, ge=-90, le=90)
    longitud: float = Field(default=-99.16, ge=-180, le=180)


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
    lanzadores: list[Comando] = Field(default_factory=list)
    comandos_guardados: list[Comando] = Field(default_factory=list)
    repos_git: list[str] = Field(default_factory=list)
    snippets: list[Snippet] = Field(default_factory=list)
    clima: ConfigClima = Field(default_factory=ConfigClima)
    pantalla_descanso: ConfigPantallaDescanso = Field(default_factory=ConfigPantallaDescanso)

    @field_validator("lanzadores", "comandos_guardados")
    @classmethod
    def _ids_unicos(cls, comandos: list[Comando]) -> list[Comando]:
        """
        Evita dos comandos con el mismo id, porque la tablet los pide por id.

        inputs:
        ----------
        comandos (list[Comando]): lanzadores o comandos guardados.

        outputs
        ----------
        list[Comando]: la misma lista, si no hay ids repetidos.
        """
        vistos: set[str] = set()
        for comando in comandos:
            if comando.id in vistos:
                raise ValueError(f"el id '{comando.id}' está repetido")
            vistos.add(comando.id)
        return comandos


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
