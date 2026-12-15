"""
Pantalla de descanso: manda a la tablet su configuración y, si está activado el cielo
estrellado, las posiciones de las estrellas más brillantes visibles desde la ubicación de
`clima` en este momento. La tablet solo dibuja puntos en un canvas.

El cálculo es el clásico (hora sideral → altitud/azimut) sobre un catálogo pequeño con
coordenadas J2000; sin precesión ni refracción, el error es de alrededor de 1°: de sobra para
un dibujo, y sin descargar efemérides.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from typing import Any

from servidor.despachador import Conexion
from servidor.servicios import Nucleo

log = logging.getLogger(__name__)

INTERVALO = 10 * 60   # en 10 min el cielo gira 2.5°: suficiente para un fondo

# (nombre, ascensión recta en horas, declinación en grados, magnitud). J2000.
ESTRELLAS: list[tuple[str, float, float, float]] = [
    ("Sirio", 6.7525, -16.716, -1.46), ("Canopo", 6.3992, -52.696, -0.74),
    ("Rigil Kentaurus", 14.6600, -60.834, -0.27), ("Arturo", 14.2610, 19.182, -0.05),
    ("Vega", 18.6156, 38.784, 0.03), ("Capella", 5.2782, 45.998, 0.08), ("Rigel", 5.2423, -8.202, 0.13),
    ("Proción", 7.6550, 5.225, 0.34), ("Achernar", 1.6286, -57.237, 0.46), ("Betelgeuse", 5.9195, 7.407, 0.50),
    ("Hadar", 14.0637, -60.373, 0.61), ("Altair", 19.8464, 8.868, 0.76), ("Acrux", 12.4433, -63.099, 0.77),
    ("Aldebarán", 4.5987, 16.509, 0.85), ("Antares", 16.4901, -26.432, 0.96), ("Espiga", 13.4199, -11.161, 0.97),
    ("Pólux", 7.7553, 28.026, 1.14), ("Fomalhaut", 22.9608, -29.622, 1.16), ("Deneb", 20.6905, 45.280, 1.25),
    ("Mimosa", 12.7954, -59.689, 1.25), ("Régulo", 10.1395, 11.967, 1.35), ("Adhara", 6.9771, -28.972, 1.50),
    ("Cástor", 7.5767, 31.888, 1.58), ("Shaula", 17.5601, -37.104, 1.62), ("Gacrux", 12.5194, -57.113, 1.63),
    ("Bellatrix", 5.4189, 6.350, 1.64), ("Elnath", 5.4382, 28.608, 1.65), ("Miaplacidus", 9.2200, -69.717, 1.68),
    ("Alnilam", 5.6036, -1.202, 1.69), ("Alnair", 22.1372, -46.961, 1.74), ("Alnitak", 5.6793, -1.943, 1.77),
    ("Alioth", 12.9005, 55.960, 1.77), ("Dubhe", 11.0621, 61.751, 1.79), ("Mirfak", 3.4054, 49.861, 1.79),
    ("Wezen", 7.1399, -26.393, 1.83), ("Kaus Australis", 18.4029, -34.385, 1.85), ("Avior", 8.3752, -59.510, 1.86),
    ("Alkaid", 13.7923, 49.313, 1.86), ("Sargas", 17.6219, -42.998, 1.87), ("Menkalinan", 5.9921, 44.948, 1.90),
    ("Atria", 16.8111, -69.028, 1.91), ("Alhena", 6.6285, 16.399, 1.93), ("Peacock", 20.4275, -56.735, 1.94),
    ("Polaris", 2.5303, 89.264, 1.98), ("Mirzam", 6.3783, -17.956, 1.98), ("Alphard", 9.4598, -8.659, 1.98),
    ("Hamal", 2.1196, 23.462, 2.00), ("Diphda", 0.7265, -17.987, 2.04), ("Nunki", 18.9211, -26.297, 2.05),
    ("Menkent", 14.1114, -36.370, 2.06), ("Alpheratz", 0.1398, 29.091, 2.06), ("Mirach", 1.1622, 35.621, 2.05),
    ("Saiph", 5.7959, -9.670, 2.07), ("Kochab", 14.8451, 74.156, 2.08), ("Rasalhague", 17.5822, 12.560, 2.08),
    ("Almach", 2.0650, 42.330, 2.10), ("Algol", 3.1361, 40.956, 2.12), ("Denebola", 11.8177, 14.572, 2.14),
    ("Navi", 0.9451, 60.717, 2.15), ("Mintaka", 5.5334, -0.299, 2.23), ("Mizar", 13.3988, 54.925, 2.23),
    ("Schedar", 0.6751, 56.537, 2.24), ("Caph", 0.1530, 59.150, 2.28), ("Dschubba", 16.0056, -22.622, 2.29),
    ("Larawag", 16.8361, -34.293, 2.29), ("Merak", 11.0307, 56.382, 2.37), ("Girtab", 17.7081, -39.030, 2.41),
    ("Phecda", 11.8972, 53.695, 2.44), ("Acrab", 16.0906, -19.806, 2.62), ("Ruchbah", 1.4302, 60.235, 2.68),
    ("Lesath", 17.5127, -37.296, 2.70), ("Imai", 12.2524, -58.749, 2.79), ("Paikauhale", 16.5980, -28.216, 2.82),
    ("Alniyat", 16.3531, -25.593, 2.88), ("Fang", 15.9809, -26.114, 2.89), ("Xamidimura", 16.8645, -38.047, 3.00),
    ("Iota Sco", 17.7930, -40.127, 3.00), ("Megrez", 12.2571, 57.033, 3.31), ("Eta Sco", 17.2025, -43.239, 3.33),
    ("Segin", 1.9066, 63.670, 3.37), ("Meissa", 5.5856, 9.934, 3.39), ("Zeta Sco", 16.9097, -42.362, 3.62),
]

CONSTELACIONES: dict[str, list[tuple[str, str]]] = {
    "Orión": [("Meissa", "Betelgeuse"), ("Meissa", "Bellatrix"), ("Betelgeuse", "Alnitak"),
              ("Bellatrix", "Mintaka"), ("Mintaka", "Alnilam"), ("Alnilam", "Alnitak"),
              ("Alnitak", "Saiph"), ("Mintaka", "Rigel")],
    "Osa Mayor": [("Dubhe", "Merak"), ("Merak", "Phecda"), ("Phecda", "Megrez"), ("Megrez", "Dubhe"),
                  ("Megrez", "Alioth"), ("Alioth", "Mizar"), ("Mizar", "Alkaid")],
    "Casiopea": [("Caph", "Schedar"), ("Schedar", "Navi"), ("Navi", "Ruchbah"), ("Ruchbah", "Segin")],
    "Cruz del Sur": [("Acrux", "Gacrux"), ("Mimosa", "Imai")],
    "Escorpión": [("Acrab", "Dschubba"), ("Dschubba", "Fang"), ("Dschubba", "Alniyat"), ("Alniyat", "Antares"),
                  ("Antares", "Paikauhale"), ("Paikauhale", "Larawag"), ("Larawag", "Xamidimura"),
                  ("Xamidimura", "Zeta Sco"), ("Zeta Sco", "Eta Sco"), ("Eta Sco", "Sargas"),
                  ("Sargas", "Iota Sco"), ("Iota Sco", "Girtab"), ("Girtab", "Shaula"), ("Shaula", "Lesath")],
}


def dia_juliano(segundos_unix: float) -> float:
    """
    inputs:
    ----------
    segundos_unix (float): instante en segundos desde 1970 (UTC).

    outputs
    ----------
    float: día juliano.
    """
    return segundos_unix / 86400.0 + 2440587.5


def tiempo_sideral_local(segundos_unix: float, longitud: float) -> float:
    """
    inputs:
    ----------
    segundos_unix (float): instante (UTC).
    longitud (float): longitud del observador en grados (este positivo).

    outputs
    ----------
    float: tiempo sideral local en grados [0, 360).
    """
    d = dia_juliano(segundos_unix) - 2451545.0
    return (280.46061837 + 360.98564736629 * d + longitud) % 360.0


def altitud_azimut(ar_horas: float, dec: float, latitud: float, tsl: float) -> tuple[float, float]:
    """
    inputs:
    ----------
    ar_horas (float): ascensión recta en horas.
    dec (float): declinación en grados.
    latitud (float): latitud del observador en grados.
    tsl (float): tiempo sideral local en grados.

    outputs
    ----------
    tuple[float, float]: (altitud, azimut) en grados; azimut desde el norte hacia el este.
    """
    h = math.radians(tsl - ar_horas * 15.0)
    d, f = math.radians(dec), math.radians(latitud)
    altitud = math.asin(math.sin(d) * math.sin(f) + math.cos(d) * math.cos(f) * math.cos(h))
    azimut = math.atan2(-math.sin(h) * math.cos(d), math.cos(f) * math.sin(d) - math.sin(f) * math.cos(d) * math.cos(h))
    return math.degrees(altitud), math.degrees(azimut) % 360.0


def cielo(latitud: float, longitud: float, segundos_unix: float) -> dict[str, Any]:
    """
    Proyecta las estrellas sobre el horizonte en un círculo unitario, como un mapa del cielo
    sostenido sobre la cabeza: cenit al centro, norte arriba y este a la izquierda.

    inputs:
    ----------
    latitud (float): latitud del observador.
    longitud (float): longitud del observador.
    segundos_unix (float): instante (UTC).

    outputs
    ----------
    dict[str, Any]: {"estrellas": [{"x", "y", "mag", "nombre"}], "lineas": [[i, j]], "calculado"}.
    x, y en [-1, 1]; solo estrellas sobre el horizonte; las líneas usan índices de esa lista.
    """
    tsl = tiempo_sideral_local(segundos_unix, longitud)
    estrellas = []
    indices: dict[str, int] = {}
    for nombre, ar, dec, mag in ESTRELLAS:
        alt, az = altitud_azimut(ar, dec, latitud, tsl)
        if alt <= 0:
            continue
        r = (90.0 - alt) / 90.0
        a = math.radians(az)
        indices[nombre] = len(estrellas)
        estrellas.append({"x": round(-r * math.sin(a), 4), "y": round(-r * math.cos(a), 4), "mag": mag, "nombre": nombre})
    lineas = [
        [indices[a], indices[b]]
        for pares in CONSTELACIONES.values() for a, b in pares
        if a in indices and b in indices
    ]
    return {"estrellas": estrellas, "lineas": lineas, "calculado": int(segundos_unix * 1000)}


def registrar(nucleo: Nucleo) -> None:
    """
    Mensajes: "descanso.config" {minutos, cielo} al conectar; "cielo.estrellas" al conectar y
    cada 10 min (si el cielo está activado).

    inputs:
    ----------
    nucleo (Nucleo): núcleo del servidor.

    outputs
    ----------
    None
    """
    config = nucleo.config.pantalla_descanso
    ubicacion = nucleo.config.clima

    def calcular() -> dict[str, Any]:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        dict[str, Any]: el cielo de este momento.
        """
        return cielo(ubicacion.latitud, ubicacion.longitud, time.time())

    async def ciclo() -> None:
        """
        inputs:
        ----------
        (ninguno)

        outputs
        ----------
        None: cada INTERVALO recalcula y difunde (si hay tablets).
        """
        if not config.cielo_estrellado:
            return
        while True:
            await asyncio.sleep(INTERVALO)
            if len(nucleo.centro):
                await nucleo.centro.difundir("cielo.estrellas", calcular())

    async def al_conectar(conexion: Conexion) -> None:
        """
        inputs:
        ----------
        conexion (Conexion): tablet recién conectada.

        outputs
        ----------
        None
        """
        await conexion.enviar("descanso.config", {"minutos": config.minutos, "cielo": config.cielo_estrellado})
        if config.cielo_estrellado:
            await conexion.enviar("cielo.estrellas", calcular())

    nucleo.tareas.append(ciclo)
    nucleo.al_conectar.append(al_conectar)
