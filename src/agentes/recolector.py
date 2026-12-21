"""Junta procesos, transcripciones y `trabajos` y decide en qué está cada agente. No escribe nada en ningún lado."""
import glob
import json
import os
import re
import time

from . import procesos
from .transcripcion import Transcripciones

TRABAJANDO, ESPERA, PEGADO, LIBRE, CAIDO = "trabajando", "espera", "pegado", "libre", "caido"
NOMBRES = {TRABAJANDO: "Trabajando", ESPERA: "Te espera", PEGADO: "Posible pegado", LIBRE: "Libre", CAIDO: "Caído"}
ORDEN = {PEGADO: 0, ESPERA: 1, TRABAJANDO: 2, LIBRE: 3, CAIDO: 4}

COMANDO_QUIETO = 5 * 60         # un comando sin CPU, sin disco y sin salida
AGENTE_CALLADO = 10 * 60        # una sesión "ocupada" que no escribe nada y no tiene comandos: pensar puede tardar
CAIDO_RECIENTE = 24 * 3600      # una sesión muerta sin tarea anotada solo interesa el mismo día

PREGUNTAN = ("AskUserQuestion", "ExitPlanMode")
ESTADOS_ESPERA = ("waiting", "blocked", "requires_action", "needs_input")


def _json(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def duracion(seg):
    seg = int(max(0, seg))
    if seg < 60:
        return "%d s" % seg
    if seg < 3600:
        return "%d min" % (seg // 60)
    if seg < 86400:
        return "%d h %02d min" % (seg // 3600, seg % 3600 // 60)
    return "%d d %d h" % (seg // 86400, seg % 86400 // 3600)


class Recolector:
    def __init__(self, claude=None, trabajos=None, reloj=time.time):
        self.claude = claude or os.path.expanduser("~/.claude")
        self.dir_trabajos = trabajos or os.path.expanduser("~/.local/share/trabajos")
        self.reloj = reloj
        self.vigia = procesos.Vigia(reloj)
        self.trans = Transcripciones(self.claude)
        self._sin_nombre = {}

    # -------------------------------------------------------------- fuentes
    def _trabajos(self):
        por_sesion = {}
        for ruta in glob.glob(os.path.join(glob.escape(self.dir_trabajos), "*.json")):
            for t in _json(ruta).get("en_curso") or []:
                if isinstance(t, dict) and t.get("sesion"):
                    por_sesion.setdefault(t["sesion"], []).append(
                        dict(t, proyecto=os.path.basename(ruta)[:-len(".json")]))
        return por_sesion

    def _sesiones(self):
        for ruta in glob.glob(os.path.join(glob.escape(self.claude), "sessions", "*.json")):
            s = _json(ruta)
            if s.get("sessionId") and s.get("pid"):
                yield s

    # ------------------------------------------------------------- comandos
    def _comandos(self, pid, sesion, trans, subs):
        comandos = self.vigia.comandos(pid)
        abiertos = [(p, None) for p in trans["abiertos"]]
        for s in subs:
            abiertos += [(p, s["id"]) for p in s["trans"]["abiertos"]]
        ahora = self.reloj()
        for c in comandos:
            cerca = [(abs(p["inicio"] - c["desde"]), i) for i, (p, _) in enumerate(abiertos)
                     if p["herramienta"] == "Bash" and abs(p["inicio"] - c["desde"]) < 5]
            c["dueno"], datos = None, None
            if cerca:
                p, c["dueno"] = abiertos.pop(min(cerca)[1])
                datos = {"titulo": p["titulo"], "completo": p["completo"], "herramienta": p["herramienta"]}
            elif c["tarea"] and self._sin_nombre.get(c["tarea"], 0) < ahora - 30:
                datos = self.trans.comando_de_tarea(sesion, c["tarea"])
                if not datos:
                    self._sin_nombre[c["tarea"]] = ahora
            datos = datos or {"titulo": "(comando sin identificar)", "completo": "", "herramienta": ""}
            c.update(datos)
            c["estado"] = self._estado_comando(c)
        return comandos

    @staticmethod
    def _estado_comando(c):
        if c["puertos"]:
            return "servidor"           # un servidor web de pruebas está quieto por naturaleza
        if c["herramienta"] == "Monitor":
            return "vigilante"
        if c["quieto"] < COMANDO_QUIETO or c["observado"] < procesos.OBSERVACION_MINIMA:
            return "avanza"
        if "candado" in c["motivo"]:
            return "turno"              # `trabajos pruebas` espera a otro; si el otro se pegó, el rojo sale en el otro
        return "pegado"

    # ----------------------------------------------------------- subagentes
    def _subagentes(self, sesion, arranque):
        ahora = self.reloj()
        subs = []
        for s in self.trans.subagentes(sesion, max(arranque, ahora - 6 * 3600)):
            if s["terminado"] and s["activo"] < ahora - 600:
                continue
            s["trans"] = self.trans.leer(s["ruta"])
            subs.append(s)
        return subs

    def _estado_subagentes(self, subs, comandos, ocupada):
        ahora, quedan = self.reloj(), []
        for s in subs:
            suyos = [c for c in comandos if c["dueno"] == s["id"]]
            callado = ahora - s["activo"]
            s["callado"] = callado
            if s["terminado"]:
                s["estado"] = LIBRE
            elif any(c["estado"] == "pegado" for c in suyos):
                s["estado"] = PEGADO
            elif suyos or callado < AGENTE_CALLADO:
                s["estado"] = TRABAJANDO
            elif ocupada:
                s["estado"] = PEGADO
            else:
                continue                # quedó sin cerrar en una sesión que ya siguió con otra cosa: se cortó
            quedan.append(s)
        return quedan

    # --------------------------------------------------------------- estado
    def _agente(self, s, trabajos):
        ahora = self.reloj()
        sid, pid = s["sessionId"], int(s["pid"])
        trans = self.trans.leer(self.trans.ruta(sid))
        arranque = (s.get("startedAt") or 0) / 1000.0
        trabajo = _json(os.path.join(self.claude, "jobs", str(s.get("jobId") or "-"), "state.json"))
        estatus = s.get("status") or ""
        ocupada = estatus == "busy"

        subs = self._subagentes(sid, arranque)
        comandos = self._comandos(pid, sid, trans, subs)
        subs = self._estado_subagentes(subs, comandos, ocupada)

        activo = max([trans["ultimo"], (s.get("statusUpdatedAt") or 0) / 1000.0]
                     + [x["activo"] for x in subs]
                     + [ahora - c["quieto"] for c in comandos if c["estado"] == "avanza"])
        callado = ahora - activo
        pegados = [c for c in comandos if c["estado"] == "pegado"]
        andando = [c for c in comandos if c["estado"] in ("avanza", "turno")]
        subs_vivos = [x for x in subs if x["estado"] == TRABAJANDO]
        subs_pegados = [x for x in subs if x["estado"] == PEGADO]
        pregunta = next((p for p in trans["abiertos"] if p["herramienta"] in PREGUNTAN), None)

        motivo = ""
        if pegados:
            estado = PEGADO
            c = max(pegados, key=lambda x: x["quieto"])
            motivo = "Un comando lleva %s sin avanzar: %s" % (duracion(c["quieto"]), c["motivo"] or "sin actividad")
            if len(pegados) > 1:
                motivo = "%d comandos sin avanzar. %s" % (len(pegados), motivo)
            if andando:
                motivo += ". Otros %d sí avanzan" % len(andando) if len(andando) > 1 else ". Otro sí avanza"
        elif subs_pegados:
            estado = PEGADO
            motivo = "El subagente «%s» lleva %s callado" % (subs_pegados[0]["tarea"],
                                                              duracion(subs_pegados[0]["callado"]))
        elif estatus in ESTADOS_ESPERA or (pregunta and estatus != "idle"):
            estado = ESPERA
            motivo = pregunta["completo"] if pregunta else (s.get("waitingFor") or "Necesita una respuesta o un permiso")
        elif ocupada:
            if callado > AGENTE_CALLADO and not andando:
                estado, motivo = PEGADO, "Dice estar ocupado, pero lleva %s sin hacer nada" % duracion(callado)
            else:
                estado = TRABAJANDO
        elif andando or subs_vivos:
            estado = TRABAJANDO
            motivo = "Espera a que termine lo que dejó corriendo"
        elif trabajo.get("tempo") == "blocked":
            estado, motivo = ESPERA, str(trabajo.get("needs") or trabajo.get("detail") or "")
        else:
            estado = LIBRE
            if trabajos:
                motivo = "No está haciendo nada, pero su tarea sigue anotada como en curso"
        if estado == TRABAJANDO and any(c["estado"] == "turno" for c in andando) and len(andando) == 1:
            motivo = "Espera su turno: otro agente tiene el candado"

        abierto = next((p for p in reversed(trans["abiertos"])), None)
        if estado in (LIBRE, CAIDO):
            haciendo = ""
        elif abierto and ocupada:
            haciendo = "%s: %s" % (abierto["herramienta"], abierto["titulo"])
        elif andando:
            haciendo = andando[-1]["titulo"]
        elif subs_vivos:
            haciendo = "Subagente: " + subs_vivos[0]["tarea"]
        else:
            haciendo = "Pensando o escribiendo" if ocupada and estado == TRABAJANDO else ""
        return self._ficha(s, trans, trabajos, estado=estado, motivo=motivo, haciendo=haciendo, activo=activo,
                           comandos=comandos, subagentes=subs, arranque=arranque)

    @staticmethod
    def _ficha(s, trans, trabajos, **mas):
        tarea = " · ".join(t.get("que", "") for t in trabajos)
        pedido = " ".join(trans["pedido"].split())
        cwd = s.get("cwd") or ""
        return dict({
            "sesion": s["sessionId"], "id": s["sessionId"][:8], "pid": s.get("pid"),
            "nombre": s.get("name") or "(sin nombre)", "carpeta": cwd,
            "proyecto": os.path.basename(cwd.rstrip("/")) or cwd,
            "segundo_plano": s.get("kind") == "bg",
            "tarea": tarea, "tarea_anotada": bool(tarea), "pedido": pedido[:400],
            "dicho": trans["dicho"], "dicho_en": trans["dicho_en"], "pasos": trans["pasos"],
        }, **mas)

    def _caido(self, s, trabajos):
        trans = self.trans.leer(self.trans.ruta(s["sessionId"]))
        activo = max(trans["ultimo"], (s.get("updatedAt") or 0) / 1000.0)
        if not trabajos and activo < self.reloj() - CAIDO_RECIENTE:
            return None
        motivo = "Su proceso ya no existe" + (", pero su tarea sigue anotada como en curso" if trabajos else "")
        return self._ficha(s, trans, trabajos, estado=CAIDO, motivo=motivo, haciendo="", activo=activo, comandos=[],
                           subagentes=[], arranque=0)

    def mirar(self):
        """La foto de ahora: lista de agentes, lo que pide atención primero."""
        trabajos, vivos, muertos = self._trabajos(), {}, {}
        for s in self._sesiones():
            if procesos.sesion_viva(s["pid"], s.get("procStart")):
                vivos[s["sessionId"]] = s
            else:
                muertos[s["sessionId"]] = s
        for sid, ts in trabajos.items():
            if sid in vivos or sid in muertos or not re.fullmatch(r"[0-9a-f-]{36}", sid):
                continue
            muertos[sid] = {"sessionId": sid, "pid": ts[0].get("pid"), "cwd": ts[0]["proyecto"],
                            "name": ts[0].get("que"), "updatedAt": max(t.get("desde") or 0 for t in ts) * 1000}
        agentes = [self._agente(s, trabajos.get(sid, [])) for sid, s in vivos.items()]
        agentes += [a for a in (self._caido(s, trabajos.get(sid, [])) for sid, s in muertos.items()
                                if sid not in vivos) if a]
        self.vigia.olvidar_viejos()
        return sorted(agentes, key=lambda a: (ORDEN[a["estado"]], -a["activo"]))


def cola_de_salida(ruta, maximo=3000):
    """El final de lo que escribió un comando abierto."""
    try:
        with open(ruta, "rb") as f:
            tam = f.seek(0, os.SEEK_END)
            f.seek(max(0, tam - maximo))
            return f.read().decode("utf-8", "replace")
    except (OSError, TypeError):
        return ""
