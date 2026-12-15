"""Detección de las IPs locales y elección de en cuáles escuchar."""

from __future__ import annotations

import ipaddress
import logging
import socket

import psutil

log = logging.getLogger(__name__)


def ips_locales() -> dict[str, str]:
    """
    Lista las IPv4 de la PC por adaptador de red.

    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    dict[str, str]: IP → nombre del adaptador (ej. "192.168.42.42" → "Ethernet 2").
    """
    resultado: dict[str, str] = {}
    for adaptador, direcciones in psutil.net_if_addrs().items():
        for direccion in direcciones:
            if direccion.family == socket.AF_INET:
                resultado[direccion.address] = adaptador
    return resultado


def resolver_interfaces(patrones: list[str], locales: dict[str, str]) -> list[str]:
    """
    Decide en qué IPs escuchar. Una red (192.168.42.0/24) toma todas las IPs locales que caen en ella,
    así no importa que la IP del anclaje USB cambie al reconectar. Una IP suelta se usa solo si existe.

    inputs:
    ----------
    patrones (list[str]): `servidor.interfaces` de config.yaml.
    locales (dict[str, str]): IPs locales, de ips_locales().

    outputs
    ----------
    list[str]: IPs en las que se puede escuchar, sin repetir y en orden.
    """
    elegidas: list[str] = []
    for patron in patrones:
        red = ipaddress.ip_network(patron, strict=False)
        if red.prefixlen == red.max_prefixlen:
            ip = str(red.network_address)
            if ip == "0.0.0.0":
                log.warning("Escuchando en 0.0.0.0: el panel queda expuesto en TODAS las redes de la PC.")
                candidatas = [ip]
            elif ip in locales or red.network_address.is_loopback:
                candidatas = [ip]
            else:
                log.warning("La IP %s de config.yaml no existe en esta PC; se omite.", ip)
                candidatas = []
        else:
            candidatas = [ip for ip in locales if ipaddress.ip_address(ip) in red]
            if not candidatas:
                log.warning("Ninguna IP local está en la red %s (¿anclaje USB desconectado?).", patron)
        for ip in candidatas:
            if ip not in elegidas:
                elegidas.append(ip)
    return elegidas


def abrir_sockets(ips: list[str], puerto: int) -> list[socket.socket]:
    """
    Abre un socket TCP por IP. Si una falla (puerto ocupado, IP que desapareció), sigue con las demás.

    inputs:
    ----------
    ips (list[str]): IPs donde escuchar.
    puerto (int): puerto TCP.

    outputs
    ----------
    list[socket.socket]: sockets ya enlazados, listos para uvicorn.
    """
    sockets: list[socket.socket] = []
    for ip in ips:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind((ip, puerto))
        except OSError as error:
            log.error("No se pudo escuchar en %s:%d (%s)", ip, puerto, error)
            sock.close()
            continue
        sockets.append(sock)
    return sockets
