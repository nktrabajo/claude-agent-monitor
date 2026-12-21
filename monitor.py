#!/usr/bin/env python3
"""Claude Agent Monitor: qué está haciendo de verdad cada agente de Claude Code en este equipo.

    monitor.py                 abre la ventana
    monitor.py --texto [SEG]   lo mismo en la terminal; con SEG mira durante ese rato antes de contestar
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))


def en_texto(segundos):
    from src.agentes.recolector import NOMBRES, Recolector, duracion
    r = Recolector()
    t = time.time()
    agentes = r.mirar()
    while time.time() - t < segundos:
        time.sleep(2.5)
        agentes = r.mirar()
    for a in agentes:
        print("[%s] %s  id %s  pid %s  %s  (hace %s)" % (NOMBRES[a["estado"]], a["nombre"], a["id"], a["pid"],
                                                       a["proyecto"], duracion(time.time() - a["activo"])))
        for k in ("tarea", "haciendo", "motivo"):
            if a[k]:
                print("    %s: %s" % (k, a[k]))
        for c in a["comandos"]:
            print("    comando %s pid %s, abierto hace %s, quieto %s: %s" % (
                c["estado"], c["pid"], duracion(time.time() - c["desde"]), duracion(c["quieto"]), c["titulo"]))
        for s in a["subagentes"]:
            print("    subagente [%s] %s %s" % (NOMBRES[s["estado"]], s["id"][:8], s["tarea"]))


if __name__ == "__main__":
    if "--texto" in sys.argv:
        resto = sys.argv[sys.argv.index("--texto") + 1:]
        en_texto(float(resto[0]) if resto else 0)
    else:
        from src.ui.ventana import abrir
        sys.exit(abrir())
