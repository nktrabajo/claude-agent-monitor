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
        w = v.Ventana(trab)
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
            w.ultima_foto = time.time() - 60
            w._pintar_resumen()
            self.assertIn("no logra leer", w.resumen.text())
        finally:
            w.close()
            w.ajustes.sync()        # si no, Qt lo escribe después de borrar la carpeta de la prueba


if __name__ == "__main__":
    unittest.main(warnings="ignore")
