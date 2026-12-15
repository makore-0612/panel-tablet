"""Pruebas del token, la lista de IPs y la elección de interfaces."""

from __future__ import annotations

from servidor.red import resolver_interfaces
from servidor.seguridad import ListaIPs, token_valido


def test_token_valido() -> None:
    assert token_valido("abc", "abc")
    assert not token_valido("abd", "abc")
    assert not token_valido("", "abc")
    assert not token_valido(None, "abc")
    assert not token_valido(123, "abc")


def test_lista_ips_exactas_y_redes() -> None:
    lista = ListaIPs(["192.168.42.129", "10.0.0.0/8"])
    assert lista.permite("192.168.42.129")
    assert not lista.permite("192.168.42.130")
    assert lista.permite("10.20.30.40")
    assert not lista.permite(None)
    assert not lista.permite("testclient")


def test_lista_ips_vacia_permite_todo() -> None:
    assert ListaIPs([]).permite("8.8.8.8")


LOCALES = {
    "127.0.0.1": "Loopback",
    "192.168.100.196": "Ethernet",
    "192.168.42.42": "Ethernet 2",
}


def test_resolver_red_toma_la_ip_del_anclaje() -> None:
    assert resolver_interfaces(["192.168.42.0/24", "127.0.0.1"], LOCALES) == ["192.168.42.42", "127.0.0.1"]


def test_resolver_omite_ip_que_no_existe() -> None:
    assert resolver_interfaces(["192.168.42.10"], LOCALES) == []


def test_resolver_red_sin_coincidencias() -> None:
    sin_anclaje = {"127.0.0.1": "Loopback", "192.168.100.196": "Ethernet"}
    assert resolver_interfaces(["192.168.42.0/24"], sin_anclaje) == []


def test_resolver_sin_repetidos() -> None:
    assert resolver_interfaces(["192.168.42.42", "192.168.42.0/24"], LOCALES) == ["192.168.42.42"]
