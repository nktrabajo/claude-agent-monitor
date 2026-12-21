#!/usr/bin/env python3
"""Abre la ventana con agentes INVENTADOS, para probar la interfaz o hacer capturas sin mostrar datos propios.

    python3 tools/demo.py                       la ventana
    python3 tools/demo.py --capturas CARPETA    guarda horizontal.png y vertical.png y termina
"""
import atexit
import math
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from PySide6.QtCore import QObject, QSettings, Signal, Slot  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

DIR = tempfile.mkdtemp(prefix="cam-demo-")
atexit.register(shutil.rmtree, DIR, ignore_errors=True)
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, DIR)
from src.ui import ventana  # noqa: E402

T0 = time.time()


def paso(i, herramienta, titulo, hace, tardo=2, completo="", resultado="", **mas):
    return dict({"id": "p%d" % i, "herramienta": herramienta, "titulo": titulo, "completo": completo or titulo,
                 "inicio": T0 - hace, "fin": None if tardo is None else T0 - hace + tardo, "error": False,
                 "resultado": resultado, "fondo": False}, **mas)


def comando(estado, titulo, pid, desde, quieto, salida, motivo="", procesos=2, cpu=0):
    ruta = os.path.join(DIR, "%d.output" % pid)
    with open(ruta, "w") as f:
        f.write(salida)
    return {"estado": estado, "titulo": titulo, "completo": titulo, "pid": pid, "desde": T0 - desde, "quieto": quieto,
            "salida": ruta, "motivo": motivo, "procesos": procesos, "cpu": cpu, "puertos": []}


def agente(n, nombre, estado, proyecto, activo, **mas):
    sid = "%08x-0000-4000-8000-000000000000" % (0x1f3a9c00 + n * 7919)
    return dict({"sesion": sid, "id": sid[:8], "pid": 41200 + n * 137, "nombre": nombre, "estado": estado,
                 "proyecto": proyecto, "carpeta": "/home/ana/" + proyecto, "activo": T0 - activo,
                 "segundo_plano": False, "tarea": "", "tarea_anotada": False, "pedido": "", "motivo": "", "haciendo": "",
                 "comandos": [], "subagentes": [], "pasos": [], "dicho": "", "dicho_en": 0, "arranque": 0}, **mas)


AGENTES = [
    agente(1, "pagos-api", "pegado", "tienda-api", 3400, segundo_plano=True, tarea="Migrar los cobros a la API nueva",
           motivo="Un comando lleva 56 min sin avanzar: «cat» espera una entrada que no llega",
           pedido="Corre la suite completa y dime si algo falla",
           comandos=[comando("pegado", "Corregir la prueba y correr la suite completa", 41902, 3420, 3390,
                             "tests/test_cobros.py ........ 42 passed in 0.71s\n",
                             "«cat» espera una entrada que no llega")],
           dicho="La suite completa está corriendo en segundo plano. Le aviso cuando termine.", dicho_en=T0 - 3400,
           pasos=[paso(1, "Read", "tests/test_cobros.py", 3600, 0),
                  paso(2, "Edit", "tests/test_cobros.py", 3500, 0),
                  paso(3, "Bash", "Corregir la prueba y correr la suite completa", 3420, 0, fondo=True)]),
    agente(2, "Elegir base de datos", "espera", "inventario", 240, pedido="Prepara el módulo de existencias",
           motivo="¿Uso SQLite o PostgreSQL para las existencias?"),
    agente(3, "Rediseño del panel", "trabajando", "panel-web", 2, tarea="Panel nuevo de ventas",
           haciendo="Bash: Compilar y revisar el panel",
           subagentes=[{"id": "a51c02d9e", "tarea": "Revisar accesibilidad", "estado": "trabajando", "terminado": False,
                        "activo": T0 - 4, "callado": 4, "trans": {"pasos": []}},
                       {"id": "a7be4410f", "tarea": "Buscar textos sin traducir", "estado": "libre", "terminado": True,
                        "activo": T0 - 130, "callado": 130, "trans": {"pasos": []}}]),
    agente(4, "Notas de la versión", "libre", "docs", 5400, pedido="Escribe las notas de la versión 2.4"),
    agente(5, "Importar clientes", "caido", "inventario", 21000, tarea="Importar clientes desde CSV",
           motivo="Su proceso ya no existe, pero su tarea sigue anotada como en curso"),
]


class Demo(QObject):
    foto = Signal(list)

    @Slot()
    def mirar(self):
        self.foto.emit(AGENTES)


class MedidorDemo:
    """Dos minutos de recursos inventados: una prueba pesada que llena la RAM y termina."""
    n = 0

    def medir(self):
        i, self.n = self.n, self.n + 1
        onda = (math.sin(i / 3.1) + math.sin(i / 1.7) + 2) / 4
        carga = min(1, i / 85) if i < 95 else .35
        gb = 1024 ** 3
        return {"t": float(i), "cpu": 18 + 60 * carga * (.6 + .4 * onda), "nucleos": 8, "ram": 30 + 54 * carga,
                "ram_usada": (30 + 54 * carga) / 100 * 32 * gb, "ram_total": 32 * gb, "swap": 4 + 9 * carga,
                "swap_usada": (4 + 9 * carga) / 100 * 8 * gb, "swap_total": 8 * gb, "baja": 3.2e6 * onda ** 3,
                "sube": 6e5 * (1 - onda), "lee": 2.1e7 * onda ** 4, "escribe": 4.4e7 * carga * (1 - onda) ** 2}


def main():
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    v = ventana.Ventana(Demo(), medidor=MedidorDemo(), avisar=lambda *_: None)
    for _ in range(118):
        v.recursos.medir()
    v.show()
    if "--capturas" not in sys.argv:
        return app.exec()
    destino = sys.argv[sys.argv.index("--capturas") + 1]
    for nombre, w, h in (("horizontal", 1300, 760), ("vertical", 900, 1300)):
        v.resize(w, h)
        fin = time.time() + 1.5
        while time.time() < fin:
            app.processEvents()
            time.sleep(0.02)
        v.grab().save(os.path.join(destino, nombre + ".png"))
    v.close()
    v.ajustes.sync()
    return 0


if __name__ == "__main__":
    sys.exit(main())
