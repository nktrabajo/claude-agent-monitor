"""Registro de errores.

- Directorio: ~/Logs/
- Un archivo POR EJECUCIÓN: ClaudeAgentMonitor-YYYY-MM-DD_HH-MM-SS.txt
- Línea: [YYYY-MM-DD HH:MM:SS] [LEVEL] Mensaje | {"contexto":"json"}
- El archivo se crea recién al PRIMER log (sin logs vacíos).
"""
import json
import os
from datetime import datetime

LOG_DIR = os.path.join(os.path.expanduser("~"), "Logs")

_logger = None


class Logger:
    def __init__(self, prefijo="ClaudeAgentMonitor", consola=False):
        self.prefijo = prefijo
        self.consola = consola
        self._path = None

    def _archivo(self):
        if self._path is None:
            os.makedirs(LOG_DIR, exist_ok=True)
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            self._path = os.path.join(LOG_DIR, f"{self.prefijo}-{ts}.txt")
        return self._path

    def _log(self, nivel, mensaje, contexto=None):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        linea = f"[{ts}] [{nivel}] {mensaje}"
        if contexto is not None:
            linea += " | " + json.dumps(contexto, ensure_ascii=False, default=str)
        with open(self._archivo(), "a", encoding="utf-8") as f:
            f.write(linea + "\n")
        if self.consola:
            print(linea)

    def info(self, mensaje, contexto=None):
        self._log("INFO", mensaje, contexto)

    def warning(self, mensaje, contexto=None):
        self._log("WARNING", mensaje, contexto)

    def error(self, mensaje, contexto=None):
        self._log("ERROR", mensaje, contexto)


def get_logger(consola=False):
    global _logger
    if _logger is None:
        _logger = Logger(consola=consola)
    return _logger
