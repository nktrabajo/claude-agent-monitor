"""Los recursos del equipo: CPU, RAM, swap, red y disco. Solo lee contadores del kernel (menos de 1 ms por lectura)."""
import os
import time

import psutil


def _fisicos(carpeta):
    """Los aparatos de verdad. Los virtuales (VPN, puentes, particiones, loop) contarían dos veces lo mismo."""
    try:
        return {n for n in os.listdir(carpeta) if os.path.exists(os.path.join(carpeta, n, "device"))}
    except OSError:
        return set()


def _sumar(contadores, carpeta, a, b, fuera=()):
    fisicos = _fisicos(carpeta) & set(contadores)
    usar = fisicos or {n for n in contadores if not n.startswith(tuple(fuera))}
    return sum(getattr(contadores[n], a) for n in usar), sum(getattr(contadores[n], b) for n in usar)


class Medidor:
    def __init__(self, reloj=time.monotonic):
        self.reloj, self._antes = reloj, None
        psutil.cpu_percent()                # la primera lectura de psutil no vale: solo marca desde dónde medir

    def _contadores(self):
        return (_sumar(psutil.net_io_counters(pernic=True) or {}, "/sys/class/net", "bytes_recv", "bytes_sent", ("lo",)) +
                _sumar(psutil.disk_io_counters(perdisk=True) or {}, "/sys/block", "read_bytes", "write_bytes",
                       ("loop", "ram", "zram", "dm-", "md")))

    def medir(self):
        """Una foto. Red y disco en bytes por segundo, o None en la primera (hace falta una anterior)."""
        t, cuenta = self.reloj(), self._contadores()
        vel = (None,) * 4
        if self._antes and t > self._antes[0]:
            # Un contador puede volver a cero (se quitó un disco o una tarjeta): eso no es velocidad negativa.
            vel = tuple(max(0, x - y) / (t - self._antes[0]) for x, y in zip(cuenta, self._antes[1]))
        self._antes = (t, cuenta)
        ram, swap = psutil.virtual_memory(), psutil.swap_memory()
        return {"t": t, "cpu": psutil.cpu_percent(), "nucleos": psutil.cpu_count() or 1,
                "ram": 100 * (ram.total - ram.available) / ram.total, "ram_usada": ram.total - ram.available,
                "ram_total": ram.total, "swap": swap.percent if swap.total else None, "swap_usada": swap.used,
                "swap_total": swap.total, "baja": vel[0], "sube": vel[1], "lee": vel[2], "escribe": vel[3]}
