"""Cuándo un recurso está en peligro, y el aviso de escritorio. La ventana pinta lo que diga `Vigia.nivel`."""
import shutil
import subprocess
import threading

import psutil

from ..core.logger import get_logger

NORMAL, AVISO, ALARMA = 0, 1, 2
# recurso: (% del amarillo, segundos seguidos, % del rojo, segundos seguidos). Solo el rojo manda aviso de escritorio.
LIMITES = {"ram": (80, 0, 90, 5), "swap": (50, 0, 80, 5), "cpu": (90, 60, 90, 300)}
MARGEN = 5                  # para salir de un nivel hay que bajar esto del límite: si no, parpadea
ENTRE_AVISOS = 300          # del mismo recurso, aunque suba y baje
SUAVE = 10                  # segundos: un bajón de un instante no borra cinco minutos de CPU al tope
NOMBRE = {"ram": "RAM", "swap": "Swap", "cpu": "CPU"}


class Vigia:
    """`mirar(foto)` después de cada lectura. `avisar(recurso, foto)` se llama una vez por episodio."""

    def __init__(self, avisar):
        self.avisar = avisar
        self.nivel = {k: NORMAL for k in LIMITES}
        self._desde = {(k, n): None for k in LIMITES for n in (AVISO, ALARMA)}
        self._avisado = {k: False for k in LIMITES}
        self._ultimo = {}
        self._cpu = self._t = None

    def mirar(self, p):
        t = p["t"]
        paso = 0 if self._t is None else t - self._t
        self._cpu = p["cpu"] if self._cpu is None else self._cpu + (p["cpu"] - self._cpu) * min(1, paso / SUAVE)
        self._t = t
        for k, (amarillo, seg_a, rojo, seg_r) in LIMITES.items():
            v = self._cpu if k == "cpu" else p[k]
            nivel = NORMAL
            for n, limite, segundos in ((AVISO, amarillo, seg_a), (ALARMA, rojo, seg_r)):
                desde = self._desde[k, n]
                if v is None or v < limite - (MARGEN if desde is not None else 0):
                    self._desde[k, n] = None
                    continue
                if desde is None:
                    desde = self._desde[k, n] = t
                if t - desde >= segundos:
                    nivel = n
            self.nivel[k] = nivel
            if nivel != ALARMA:
                self._avisado[k] = False
            elif not self._avisado[k] and t - self._ultimo.get(k, -ENTRE_AVISOS) >= ENTRE_AVISOS:
                self._avisado[k], self._ultimo[k] = True, t
                self.avisar(k, p)

    def alarmas(self):
        return [NOMBRE[k] for k, n in self.nivel.items() if n == ALARMA]


def _los_que_mas_usan(n=3):
    """La memoria por programa, sumando sus procesos."""
    suma = {}
    for q in psutil.process_iter(["name", "memory_info"]):
        if q.info["memory_info"]:
            suma[q.info["name"]] = suma.get(q.info["name"], 0) + q.info["memory_info"].rss
    return sorted(suma.items(), key=lambda x: -x[1])[:n]


def _gb(b):
    return ("%.1f GB" % (b / 1024 ** 3)).replace(".", ",")


def texto_aviso(recurso, p):
    if recurso == "cpu":
        return "CPU al tope", "Lleva %d minutos seguidos por encima del %d %%." % (LIMITES["cpu"][3] // 60, LIMITES["cpu"][2])
    if recurso == "ram":
        titulo = "Queda poca RAM: %.0f %% en uso" % p["ram"]
        cuerpo = "Quedan %s disponibles." % _gb(p["ram_total"] - p["ram_usada"])
    else:
        titulo = "El swap se está llenando: %.0f %%" % p["swap"]
        cuerpo = "Quedan %s de swap." % _gb(p["swap_total"] - p["swap_usada"])
    mas = ", ".join("%s (%s)" % (n, _gb(b)) for n, b in _los_que_mas_usan())
    return titulo, cuerpo + "\nLo que más usa: " + mas


def avisar_escritorio(recurso, p):
    """En otro hilo: con el equipo apretado, lanzar un programa puede tardar y la ventana no debe esperar."""
    def mandar():
        try:
            if not shutil.which("notify-send"):
                raise FileNotFoundError("falta notify-send (paquete libnotify-bin)")
            titulo, cuerpo = texto_aviso(recurso, p)
            # «critical» se queda en pantalla hasta cerrarlo y sale aun con «No molestar».
            subprocess.run(["notify-send", "--app-name=Claude Agent Monitor", "--icon=dialog-warning",
                            "--urgency=" + ("normal" if recurso == "cpu" else "critical"), "--", titulo, cuerpo],
                           timeout=30, check=True)
        except Exception as ex:                      # noqa: BLE001 — el color de la ventana avisa igual
            get_logger().error("No se pudo mandar el aviso", {"detalle": repr(ex)})
    threading.Thread(target=mandar, daemon=True).start()
