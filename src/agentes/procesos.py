"""Lo que dicen los PROCESOS reales de un agente: es la parte que no depende de lo que el agente cuente.

Cada comando que lanza Claude Code (herramienta Bash) corre en un shell propio, hijo directo del proceso de la sesión,
y su salida va a un archivo .../tasks/<id>.output. Con eso se sabe qué comandos están abiertos y si avanzan.
"""
import os
import re
import time

import psutil

MARCA_SHELL = "shell-snapshots/snapshot-"
RE_SALIDA = re.compile(r"/tasks/([A-Za-z0-9_-]+)\.output$")

# Hay que haber mirado un comando al menos este rato antes de decir que no usa CPU.
OBSERVACION_MINIMA = 45

MOTIVOS = (
    (("stream_read", "pipe_read", "wait_woken", "n_tty_read", "fifo_open"), "espera una entrada que no llega"),
    (("flock", "locks_lock"), "espera un candado (otro lo tiene)"),
    (("tcp", "inet_", "sk_wait", "skb_"), "espera una respuesta de red"),
    (("poll", "select", "futex", "epoll"), "espera un evento o la red"),
    (("nanosleep",), "está en una pausa (sleep)"),
    (("rpc_", "fuse", "request_wait", "io_schedule"), "espera un disco o carpeta de red"),
)


def ticks_de_arranque(pid):
    """El campo 22 de /proc/PID/stat: distingue un proceso de otro que reusó su número."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def sesion_viva(pid, arranque=None):
    actual = ticks_de_arranque(int(pid or 0))
    return actual is not None and (not arranque or str(arranque) == actual)


def _archivo_de_salida(pid):
    for fd in (1, 2):
        try:
            ruta = os.readlink("/proc/%d/fd/%d" % (pid, fd))
        except OSError:
            continue
        m = RE_SALIDA.search(ruta)
        if m:
            return m.group(1), ruta
    return None, None


def _wchan(pid):
    try:
        with open("/proc/%d/wchan" % pid) as f:
            return f.read().strip()
    except OSError:
        return ""


def _motivo(procesos):
    """Por qué no avanza, mirando dónde está dormido el último proceso de la cadena."""
    for p in reversed(_hojas(procesos)):
        w = _wchan(p.pid)
        try:
            nombre = p.name()
        except psutil.Error:
            continue
        for claves, texto in MOTIVOS:
            if any(c in w for c in claves):
                return "«%s» %s" % (nombre, texto)
        return "«%s» detenido" % nombre
    return ""


def _hojas(procesos):
    con_hijos = set()
    for p in procesos:
        try:
            con_hijos.add(p.ppid())
        except psutil.Error:
            pass
    return [p for p in procesos if p.pid not in con_hijos]


def _puertos(procesos):
    """Los puertos, si el comando ES un servidor: todo lo que está al final de la cadena escucha. Una suite de pruebas
    que además levanta un servidor no cuenta: si se pega, tiene que salir en rojo."""
    puertos = set()
    for p in _hojas(procesos):
        try:
            conexiones = getattr(p, "net_connections", None) or p.connections     # psutil < 6 usa el nombre viejo
            suyos = {c.laddr.port for c in conexiones(kind="tcp") if c.status == psutil.CONN_LISTEN}
        except (psutil.Error, OSError):
            suyos = set()
        if not suyos:
            return []
        puertos |= suyos
    return sorted(puertos)


class Vigia:
    """Recuerda la última vez que cada comando mostró actividad (CPU, disco, salida o procesos nuevos)."""

    def __init__(self, reloj=time.time):
        self.reloj = reloj
        self._vistos = {}

    def comandos(self, pid_sesion):
        salida = []
        try:
            hijos = psutil.Process(pid_sesion).children()
        except psutil.Error:
            return salida
        for h in hijos:
            try:
                if MARCA_SHELL in " ".join(h.cmdline()):
                    salida.append(self._medir(h))
            except (psutil.Error, OSError):
                continue            # terminó mientras se miraba
        return sorted(salida, key=lambda c: c["desde"])

    def _medir(self, shell):
        ahora = self.reloj()
        arbol = [shell] + shell.children(recursive=True)
        huella, cpu, nacido = [], 0.0, shell.create_time()
        for p in arbol:
            try:
                t = p.cpu_times()
                cpu += t.user + t.system
                try:
                    io = p.io_counters()
                    es = (io.read_chars, io.write_chars)
                except (psutil.Error, OSError):
                    es = ()
                huella.append((p.pid, t.user, t.system, es))
                nacido = max(nacido, p.create_time())
            except psutil.Error:
                continue
        tarea, ruta = _archivo_de_salida(shell.pid)
        tam, escrito = 0, 0
        if ruta:
            try:
                st = os.stat(ruta)
                tam, escrito = st.st_size, st.st_mtime
            except OSError:
                pass
        huella = (tuple(sorted(huella)), tam, escrito)

        clave = (shell.pid, shell.create_time())
        v = self._vistos.get(clave)
        if v is None:
            # Al abrir el monitor no se sabe del pasado: lo más reciente que dejó rastro es la salida o un proceso.
            v = self._vistos[clave] = {"huella": huella, "activo": max(nacido, escrito), "desde": ahora}
        elif v["huella"] != huella:
            v["huella"], v["activo"] = huella, ahora
        v["visto"] = ahora
        return {
            "pid": shell.pid, "tarea": tarea, "salida": ruta, "desde": shell.create_time(), "cpu": cpu,
            "procesos": len(arbol), "quieto": max(0.0, ahora - v["activo"]), "observado": ahora - v["desde"],
            "motivo": _motivo(arbol), "puertos": _puertos(arbol),
        }

    def olvidar_viejos(self):
        limite = self.reloj() - 60
        self._vistos = {k: v for k, v in self._vistos.items() if v["visto"] > limite}
