"""Servidor del panel de control táctil (tablet → PC)."""

import sys

VERSION = "1.0.0"

# comtypes (lo usa pycaw) inicializa COM en el hilo que lo importa, como STA por defecto. En un hilo
# STA sin bucle de mensajes de Windows, las operaciones async de WinRT (SMTC) nunca terminan y el
# servidor se queda colgado. Con 0 (COINIT_MULTITHREADED) el hilo principal queda en MTA.
# Tiene que fijarse antes de que cualquier módulo importe comtypes.
sys.coinit_flags = 0  # type: ignore[attr-defined]
