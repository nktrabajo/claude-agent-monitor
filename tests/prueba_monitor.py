#!/usr/bin/env python3
"""Pruebas del monitor con PROCESOS REALES (propios de la prueba) y una carpeta ~/.claude falsa en /tmp.

El reloj del monitor se adelanta a mano: no hace falta esperar cinco minutos para ver un comando pegado.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from src.agentes import procesos  # noqa: E402
from src.agentes.recolector import CAIDO, ESPERA, LIBRE, PEGADO, TRABAJANDO, Recolector  # noqa: E402

SID = "aaaaaaaa-1111-2222-3333-444444444444"


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cam-")
        for c in ("sessions", "projects/-x", "trabajos", "tasks"):
            os.makedirs(os.path.join(self.d, c))
        self.adelanto, self.procs = 0, []
        self.r = Recolector(self.d, os.path.join(self.d, "trabajos"), lambda: time.time() + self.adelanto)
        self.jsonl = os.path.join(self.d, "projects/-x", SID + ".jsonl")
        # La "sesión": un python que lanza los comandos como hijos directos, igual que Claude Code.
        self.sesion = subprocess.Popen(
            [sys.executable, "-c", "import sys,subprocess\nfor l in sys.stdin:\n"
             " t,c=l.rstrip('\\n').split('|',1)\n"
             " subprocess.Popen(['bash','-c',': shell-snapshots/snapshot-x; '+c],stdin=subprocess.PIPE,"
             "stdout=open(t,'w'),stderr=subprocess.STDOUT)\n"],
            stdin=subprocess.PIPE, text=True, start_new_session=True)
        self.escribir_sesion("busy")

    def tearDown(self):
        try:
            os.killpg(self.sesion.pid, 9)       # solo el grupo que creó esta prueba
        except ProcessLookupError:
            pass
        self.sesion.stdin.close()
        self.sesion.wait()
        shutil.rmtree(self.d)

    def escribir_sesion(self, estatus, **mas):
        d = dict({"pid": self.sesion.pid, "sessionId": SID, "cwd": "/x/Proy", "name": "prueba", "status": estatus,
                  "startedAt": (time.time() - 5) * 1000, "statusUpdatedAt": time.time() * 1000,
                  "procStart": procesos.ticks_de_arranque(self.sesion.pid)}, **mas)
        json.dump(d, open(os.path.join(self.d, "sessions", "1.json"), "w"))

    def lanzar(self, tarea, comando):
        self.sesion.stdin.write("%s|%s\n" % (os.path.join(self.d, "tasks", tarea + ".output"), comando))
        self.sesion.stdin.flush()
        time.sleep(0.7)

    def anotar(self, *entradas, ruta=None):
        with open(ruta or self.jsonl, "a") as f:
            for e in entradas:
                f.write(json.dumps(e) + "\n")

    def uso(self, uid, nombre, entrada, t=None):
        return {"type": "assistant", "timestamp": iso(t or time.time()), "message": {"content": [
            {"type": "tool_use", "id": uid, "name": nombre, "input": entrada}]}}

    def resultado(self, uid, texto, t=None):
        return {"type": "user", "timestamp": iso(t or time.time()), "message": {"content": [
            {"type": "tool_result", "tool_use_id": uid, "content": texto}]}}

    def agente(self):
        return next(a for a in self.r.mirar() if a["sesion"] == SID)

    def seis_minutos(self):
        """Mira, deja pasar un momento real, adelanta el reloj y vuelve a mirar."""
        self.r.mirar()
        time.sleep(0.5)
        self.adelanto = 360
        return self.agente()


class Comandos(Base):
    def test_cat_sin_entrada_es_pegado(self):       # el caso real del 2026-12-21
        self.escribir_sesion("shell")
        self.anotar(self.uso("u1", "Bash", {"command": "cat > /tmp/x", "description": "La revisión"}),
                    self.resultado("u1", "Command running in background with ID: tfondo. Output"))
        self.lanzar("tfondo", "cat > /dev/null; echo fin")
        self.assertEqual(self.agente()["estado"], TRABAJANDO)
        a = self.seis_minutos()
        self.assertEqual(a["estado"], PEGADO)
        self.assertIn("espera una entrada", a["motivo"])
        self.assertEqual(a["comandos"][0]["titulo"], "La revisión")

    def test_el_que_usa_cpu_no_es_pegado(self):
        self.lanzar("t1", "while :; do :; done")
        a = self.seis_minutos()
        self.assertEqual((a["estado"], a["comandos"][0]["estado"]), (TRABAJANDO, "avanza"))

    def test_el_que_escribe_no_es_pegado(self):
        self.lanzar("t1", "while read -t 0.2 x; [ $? -gt 128 ]; do echo a; done; cat")
        self.assertEqual(self.seis_minutos()["comandos"][0]["estado"], "avanza")

    def test_uno_pegado_y_otro_que_avanza(self):
        self.lanzar("t1", "cat; true")
        self.lanzar("t2", "while :; do :; done")
        a = self.seis_minutos()
        self.assertEqual(a["estado"], PEGADO)
        self.assertIn("Otro sí avanza", a["motivo"])

    SERVIDOR = "python3 -c 'import socket,time; s=socket.create_server((\"127.0.0.1\",0)); time.sleep(99)'"

    def test_servidor_quieto_no_es_pegado(self):
        self.lanzar("t1", self.SERVIDOR + "; true")
        self.assertEqual(self.seis_minutos()["comandos"][0]["estado"], "servidor")

    def test_suite_pegada_con_servidor_si_es_pegada(self):
        self.lanzar("t1", self.SERVIDOR + " & cat <&0; true")
        # el cat hereda la entrada abierta que nunca llega
        self.assertEqual(self.seis_minutos()["comandos"][0]["estado"], "pegado")

    def test_esperar_el_candado_no_es_pegado(self):
        c = os.path.join(self.d, "candado")
        dueno = subprocess.Popen(["flock", c, "sleep", "60"], start_new_session=True)
        try:
            time.sleep(0.3)
            self.lanzar("t1", "flock %s true; true" % c)
            a = self.seis_minutos()
            self.assertEqual((a["estado"], a["comandos"][0]["estado"]), (TRABAJANDO, "turno"))
        finally:
            os.killpg(dueno.pid, 9)
            dueno.wait()

    def test_recien_abierto_no_acusa_sin_haber_observado(self):
        self.lanzar("t1", "cat; true")
        self.adelanto = 360
        self.assertEqual(self.agente()["comandos"][0]["estado"], "avanza")


class Estados(Base):
    def test_ocupado_y_callado(self):
        self.anotar(self.uso("u1", "Read", {"file_path": "/a"}))
        self.assertEqual(self.agente()["estado"], TRABAJANDO)
        self.adelanto = 11 * 60
        a = self.agente()
        self.assertEqual(a["estado"], PEGADO)
        self.assertIn("Dice estar ocupado", a["motivo"])

    def test_libre(self):
        self.escribir_sesion("idle")
        self.assertEqual(self.agente()["estado"], LIBRE)

    def test_libre_con_tarea_anotada_lo_dice(self):
        self.escribir_sesion("idle")
        json.dump({"en_curso": [{"id": 1, "que": "La tanda", "sesion": SID, "pid": self.sesion.pid, "desde": 1}]},
                  open(os.path.join(self.d, "trabajos", "P.json"), "w"))
        a = self.agente()
        self.assertEqual((a["estado"], a["tarea"]), (LIBRE, "La tanda"))
        self.assertIn("sigue anotada", a["motivo"])

    def test_pregunta_abierta(self):
        self.anotar(self.uso("u1", "AskUserQuestion", {"questions": [{"question": "¿Rojo o azul?"}]}))
        a = self.agente()
        self.assertEqual((a["estado"], a["motivo"]), (ESPERA, "¿Rojo o azul?"))

    def test_permiso(self):
        self.escribir_sesion("waiting")
        self.assertEqual(self.agente()["estado"], ESPERA)

    def test_caido(self):
        os.killpg(self.sesion.pid, 9)
        self.sesion.wait()
        self.escribir_sesion("busy", procStart="1", updatedAt=time.time() * 1000)
        self.assertEqual(self.agente()["estado"], CAIDO)

    def test_pid_reusado_por_otro_programa(self):
        self.escribir_sesion("busy", procStart="1", updatedAt=time.time() * 1000)
        self.assertEqual(self.agente()["estado"], CAIDO)

    def test_subagente_callado(self):
        self.anotar(self.uso("u1", "Agent", {"description": "Revisar"}))
        sub = os.path.join(self.d, "projects/-x", SID, "subagents")
        os.makedirs(sub)
        json.dump({"description": "Revisar", "agentType": "x"}, open(sub + "/agent-abc.meta.json", "w"))
        self.anotar(self.uso("s1", "Read", {"file_path": "/a"}), ruta=sub + "/agent-abc.jsonl")
        a = self.agente()
        self.assertEqual((a["estado"], a["subagentes"][0]["tarea"]), (TRABAJANDO, "Revisar"))
        self.adelanto = 11 * 60
        a = self.agente()
        self.assertEqual((a["estado"], a["subagentes"][0]["estado"]), (PEGADO, PEGADO))


class Lectura(Base):
    def test_archivo_enorme_y_linea_a_medias(self):
        self.anotar(*[{"type": "x", "r": "z" * 1000}] * 1500)
        self.anotar(self.uso("u1", "Bash", {"command": "ls"}), self.resultado("u1", "salió"))
        with open(self.jsonl, "a") as f:
            f.write('{"type":"assistant","mess')
        p = self.agente()["pasos"]
        self.assertEqual((len(p), p[0]["resultado"]), (1, "salió"))

    def test_archivos_rotos_no_lo_tumban(self):
        for r in ("sessions/2.json", "trabajos/Z.json"):
            open(os.path.join(self.d, r), "w").write("{roto")
        self.assertEqual(len(self.r.mirar()), 1)

    def test_no_escribe_nada(self):
        self.anotar(self.uso("u1", "Bash", {"command": "ls"}))

        def huella():
            return {os.path.join(b, f): hashlib.sha256(open(os.path.join(b, f), "rb").read()).hexdigest()
                    for b, _, fs in os.walk(self.d) for f in fs}
        antes = huella()
        self.r.mirar()
        self.assertEqual(antes, huella())


class Pantalla(Base):
    def test_abre_pinta_y_responde_al_clic(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtCore import QSettings, QUrl
        from PySide6.QtWidgets import QApplication
        QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, self.d)
        from src.ui import ventana as v
        app = QApplication.instance() or QApplication([])
        trab = v.Trabajador()
        trab.recolector = self.r
        otra = SID.replace("a", "b")
        os.makedirs(os.path.join(self.d, "projects/-y"))
        self.anotar(self.uso("u9", "Bash", {"command": "echo <b>otro</b>"}), self.resultado("u9", "salida-larga"),
                    ruta=os.path.join(self.d, "projects/-y", otra + ".jsonl"))
        with open(os.path.join(self.d, "sessions", "2.json"), "w") as f:
            json.dump({"pid": os.getpid(), "sessionId": otra, "name": "otra", "status": "idle", "cwd": "/y"}, f)
        w = v.Ventana(trab, avisar=lambda *_: None)     # una prueba no manda avisos de verdad
        try:
            w.show()
            fin = time.time() + 8
            while len(w.tarjetas) < 2 and time.time() < fin:
                app.processEvents()
                time.sleep(0.02)
            self.assertEqual(len(w.tarjetas), 2)
            w.tarjetas[otra].mousePressEvent(None)
            texto = w.detalle.toPlainText()
            self.assertIn("echo <b>otro</b>", texto)        # el texto de un comando no se interpreta como HTML
            self.assertNotIn("salida-larga", texto)
            w._enlace(QUrl("paso:u9"))
            self.assertIn("salida-larga", w.detalle.toPlainText())
            for tam, lado in (((1000, 1800), v.Qt.Vertical), ((1800, 1000), v.Qt.Horizontal)):
                w.resize(*tam)
                app.processEvents()
                self.assertEqual(w.division.orientation(), lado)
            self.assertGreaterEqual(len(w.recursos.puntos), 1)      # los gráficos de arriba miden el equipo real
            self.assertEqual(w.recursos.columnas, 5)
            w.ultima_foto = time.time() - 60
            w._pintar_resumen()
            self.assertIn("no logra leer", w.resumen.text())
        finally:
            w.close()
            w.ajustes.sync()        # si no, Qt lo escribe después de borrar la carpeta de la prueba


class Recursos(unittest.TestCase):
    """Los gráficos de CPU, RAM, swap, red y disco."""

    def test_mide_lo_que_de_verdad_se_escribe_en_disco(self):
        from src.equipo.medidor import Medidor
        carpeta = os.path.dirname(os.path.realpath(__file__))
        # En disco local: /tmp puede ser RAM y el proyecto puede estar en un montaje de red.
        carpeta = os.path.expanduser("~/.cache") if os.path.isdir(os.path.expanduser("~/.cache")) else carpeta
        m = Medidor()
        self.assertIsNone(m.medir()["escribe"])         # la primera no tiene con qué comparar
        with tempfile.NamedTemporaryFile(dir=carpeta) as f:
            f.write(os.urandom(40 << 20))
            f.flush()
            os.fsync(f.fileno())
            p = m.medir()
        self.assertGreater(p["escribe"], 1 << 20)
        self.assertTrue(0 < p["ram"] < 100 and 0 <= p["cpu"] <= 100)

    def test_velocidad_por_tiempo_real_y_sin_negativos(self):
        from src.equipo.medidor import Medidor
        reloj = iter([0.0, 10.0, 12.0])
        m = Medidor(lambda: next(reloj))
        cuentas = iter([(0, 0, 0, 0), (1000, 50, 0, 20), (400, 50, 0, 40)])
        m._contadores = lambda: next(cuentas)
        m.medir()
        p = m.medir()
        self.assertEqual([p[k] for k in ("baja", "sube", "escribe")], [100, 5, 2])  # 10 s sin medir, no 1
        p = m.medir()
        self.assertEqual([p[k] for k in ("baja", "escribe")], [0, 10])              # contador reiniciado

    def test_no_cuenta_dos_veces_la_vpn(self):
        from collections import namedtuple
        from src.equipo import medidor
        C = namedtuple("C", "a b")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "eth0", "device"))
            os.makedirs(os.path.join(d, "tun0"))
            c = {"eth0": C(10, 1), "tun0": C(9, 1), "lo": C(500, 500)}
            self.assertEqual(medidor._sumar(c, d, "a", "b", ("lo",)), (10, 1))
            # Una máquina sin tarjeta física (contenedor): lo que haya, menos el loopback.
            self.assertEqual(medidor._sumar({"veth0": C(3, 4), "lo": C(5, 5)}, d, "a", "b", ("lo",)), (3, 4))

    def test_avisa_una_vez_y_solo_con_peligro_sostenido(self):
        from src.equipo import alertas as al
        avisos = []
        v = al.Vigia(lambda k, p: avisos.append((k, p["t"])))
        reloj = [0]

        def pasar(segundos, cpu=10, ram=40, swap=0):
            for _ in range(segundos):
                v.mirar({"t": reloj[0], "cpu": cpu, "ram": ram, "swap": swap})
                reloj[0] += 1
        pasar(3, ram=95)
        pasar(5)
        self.assertEqual((avisos, v.nivel["ram"]), ([], al.NORMAL))     # un pico de 3 s no avisa
        pasar(60, ram=95)
        self.assertEqual([k for k, _ in avisos], ["ram"])               # y uno sostenido, una sola vez
        pasar(1, ram=87)
        self.assertEqual(v.nivel["ram"], al.ALARMA)                     # en el borde no parpadea
        pasar(20, ram=50)
        self.assertEqual((v.nivel["ram"], v.alarmas()), (al.NORMAL, []))
        pasar(60, ram=95)
        self.assertEqual(len(avisos), 1)                                # sube y baja: no repite antes de 5 min
        pasar(300, ram=95)
        self.assertEqual(len(avisos), 2)
        pasar(10, swap=85)
        self.assertEqual(avisos[-1][0], "swap")
        pasar(20)
        n = len(avisos)
        pasar(200, cpu=100)
        self.assertEqual((len(avisos), v.nivel["cpu"]), (n, al.AVISO))  # 3 min de CPU: amarillo, sin aviso
        pasar(1, cpu=60)                                                # un instante de respiro no cuenta
        pasar(130, cpu=100)
        self.assertEqual((avisos[-1][0], v.nivel["cpu"]), ("cpu", al.ALARMA))
        v.mirar({"t": reloj[0], "cpu": 0, "ram": 10, "swap": None})     # equipo sin swap

    def test_el_aviso_de_escritorio(self):
        from src.equipo import alertas as al
        with tempfile.TemporaryDirectory() as d:
            falso = os.path.join(d, "notify-send")
            with open(falso, "w") as f:
                f.write('#!/bin/sh\nprintf "%s\\n" "$@" > "$0.tmp"; mv "$0.tmp" "$0.visto"\n')
            os.chmod(falso, 0o755)
            antes, os.environ["PATH"] = os.environ["PATH"], d + ":" + os.environ["PATH"]
            try:
                al.avisar_escritorio("ram", {"ram": 93, "ram_usada": 58 * 1024 ** 3, "ram_total": 62 * 1024 ** 3})
                fin = time.time() + 15
                while not os.path.exists(falso + ".visto") and time.time() < fin:
                    time.sleep(0.05)
            finally:
                os.environ["PATH"] = antes
            with open(falso + ".visto") as f:
                visto = f.read()
        for parte in ("--urgency=critical", "93 % en uso", "Quedan 4,0 GB disponibles.", "Lo que más usa: "):
            self.assertIn(parte, visto)

    def test_textos_huecos_y_avisos(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtCore import QRectF
        from PySide6.QtWidgets import QApplication
        from src.ui import recursos as r
        app = QApplication.instance() or QApplication([])
        self.assertEqual([r.tamano(x) for x in (0, 2048, 1.5 * 1024 ** 2, 64 * 1024 ** 3, 1010 * 1024)],
                         ["0 B", "2 KB", "1,5 MB", "64,0 GB", "1,0 MB"])
        base = {"cpu": 5, "nucleos": 4, "ram": 50, "ram_usada": 1, "ram_total": 2, "swap": None, "swap_usada": 0,
                "swap_total": 0, "baja": None, "sube": None, "lee": 0, "escribe": 9e9}

        class Falso:
            fotos = [dict(base, t=0), dict(base, t=1), dict(base, t=30, ram=85), dict(base, t=31, ram=95), OSError("x"),
                     dict(base, t=200)]

            def medir(self):
                p = self.fotos.pop(0)
                if isinstance(p, Exception):
                    raise p
                return p
        avisos = []
        w = r.Recursos(Falso(), lambda k, p: avisos.append(k))
        w.reloj.stop()
        cpu, ram, swap, red, disco = w.graficos
        for _ in range(2):
            w.medir()
        self.assertEqual((ram.nivel, cpu.nivel), (r.AVISO, r.NORMAL))
        w.medir()
        self.assertEqual(len(cpu._tramos("cpu", QRectF(0, 0, 100, 40), 100)), 2)    # el hueco de 29 s corta la línea
        self.assertEqual(swap.valor(w.puntos[-1])[0][2], "no hay")
        self.assertGreaterEqual(disco.tope(), 9e9)
        self.assertEqual([r.tamano(r.escala(x, 128 * 1024)) for x in (0, 3e5, 5e6)], ["128 KB", "512 KB", "8,0 MB"])
        original, r.get_logger = r.get_logger, lambda: type("L", (), {"error": lambda *a: None})()
        try:
            w.medir()                                   # una lectura que falla no rompe la ventana
        finally:
            r.get_logger = original
        self.assertEqual(len(w.puntos), 4)
        w.medir()
        self.assertEqual(len(w.puntos), 1)              # lo de hace más de dos minutos se suelta
        for ancho, columnas in ((1800, 5), (500, 3)):
            w.resize(ancho, 200)
            w.show()
            app.processEvents()
            self.assertEqual(w.columnas, columnas)
            w.grab()
        w.close()


if __name__ == "__main__":
    unittest.main(warnings="ignore")
