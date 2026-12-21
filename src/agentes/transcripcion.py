"""Lo que quedó ESCRITO de cada sesión (~/.claude/projects/<carpeta>/<sesión>.jsonl). Solo se lee.

Los archivos llegan a 100 MB: siempre se lee el final, y solo cuando cambiaron.
"""
import glob
import json
import mmap
import os
import re
from datetime import datetime

COLA = 1024 * 1024
MAX_TEXTO = 6000


def a_epoca(marca):
    try:
        return datetime.fromisoformat(marca.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return 0.0


def _texto(contenido):
    if isinstance(contenido, str):
        return contenido
    if isinstance(contenido, list):
        return "\n".join(b.get("text", "") if b.get("type") == "text" else "[%s]" % b.get("type", "?")
                         for b in contenido if isinstance(b, dict))
    return ""


def resumir_entrada(nombre, entrada):
    """(título corto, texto completo) de una llamada a una herramienta."""
    e = entrada if isinstance(entrada, dict) else {}
    completo = e.get("command") or e.get("file_path") or e.get("prompt") or e.get("pattern") or e.get("url") \
        or e.get("query") or (json.dumps(e, ensure_ascii=False) if e else "")
    if nombre == "AskUserQuestion":
        completo = "\n".join(q.get("question", "") for q in e.get("questions") or [] if isinstance(q, dict))
    completo = str(completo)
    titulo = e.get("description") or (completo.strip().splitlines() or [""])[0]
    return str(titulo)[:200], completo[:MAX_TEXTO]


def leer_cola(ruta, cola=COLA):
    with open(ruta, "rb") as f:
        tam = f.seek(0, os.SEEK_END)
        f.seek(max(0, tam - cola))
        datos = f.read()
    lineas = datos.split(b"\n")
    if tam > cola:
        lineas = lineas[1:]         # la primera viene cortada
    for l in lineas:
        if l.strip():
            try:
                d = json.loads(l)
            except ValueError:
                continue            # la última puede estar a medio escribir
            if isinstance(d, dict):
                yield d


def interpretar(entradas):
    pasos, por_id, arranques, dicho, dicho_en, ultimo, pedido = [], {}, {}, "", 0.0, 0.0, ""
    for d in entradas:
        tipo = d.get("type")
        if tipo == "call-started":      # cuándo arrancó de verdad (después del permiso, si lo hubo)
            arranques[d.get("toolUseId")] = a_epoca(d.get("timestamp"))
        if tipo not in ("assistant", "user"):
            continue
        t = a_epoca(d.get("timestamp"))
        ultimo = max(ultimo, t)
        contenido = (d.get("message") or {}).get("content")
        if tipo == "user" and isinstance(contenido, str) and not d.get("isMeta") \
                and not contenido.lstrip().startswith("<"):
            pedido = contenido[:MAX_TEXTO]
        for b in contenido if isinstance(contenido, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and tipo == "assistant" and b.get("text", "").strip():
                dicho, dicho_en = b["text"][:MAX_TEXTO], t
            elif b.get("type") == "tool_use":
                titulo, completo = resumir_entrada(b.get("name"), b.get("input"))
                p = {"id": b.get("id"), "herramienta": b.get("name") or "?", "titulo": titulo, "completo": completo,
                     "inicio": t, "fin": None, "error": False, "resultado": "",
                     "fondo": bool((b.get("input") or {}).get("run_in_background"))}
                pasos.append(p)
                por_id[p["id"]] = p
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in por_id:
                p = por_id[b["tool_use_id"]]
                p["fin"], p["error"] = t, bool(b.get("is_error"))
                p["resultado"] = _texto(b.get("content"))[-MAX_TEXTO:]
    for p in pasos:
        p["inicio"] = arranques.get(p["id"]) or p["inicio"]
    return {"pasos": pasos[-60:], "dicho": dicho, "dicho_en": dicho_en, "ultimo": ultimo, "pedido": pedido,
            "abiertos": [p for p in pasos if p["fin"] is None]}


VACIA = {"pasos": [], "dicho": "", "dicho_en": 0.0, "ultimo": 0.0, "pedido": "", "abiertos": []}


class Transcripciones:
    def __init__(self, claude):
        self.proyectos = os.path.join(claude, "projects")
        self._rutas, self._leidas, self._tareas, self._metas = {}, {}, {}, {}

    def ruta(self, sesion):
        r = self._rutas.get(sesion)
        if not r or not os.path.exists(r):
            hay = glob.glob(os.path.join(glob.escape(self.proyectos), "*", glob.escape(sesion) + ".jsonl"))
            r = self._rutas[sesion] = max(hay, key=os.path.getmtime) if hay else None
        return r

    def leer(self, ruta):
        if not ruta:
            return VACIA
        try:
            st = os.stat(ruta)
            sello = (st.st_size, st.st_mtime_ns)
            guardada = self._leidas.get(ruta)
            if not guardada or guardada[0] != sello:
                guardada = self._leidas[ruta] = (sello, interpretar(leer_cola(ruta)))
            return guardada[1]
        except OSError:
            return VACIA

    def subagentes(self, sesion, desde):
        """Los subagentes que tocaron algo después de `desde` (época), más recientes primero."""
        ruta = self.ruta(sesion)
        if not ruta:
            return []
        base = ruta[:-len(".jsonl")] + "/subagents"
        salida = []
        for meta in glob.glob(glob.escape(base) + "/**/agent-*.meta.json", recursive=True):
            jsonl = meta[:-len(".meta.json")] + ".jsonl"
            try:
                activo = os.stat(jsonl).st_mtime
                if activo < desde:
                    continue
                sello = os.stat(meta).st_mtime_ns
                if self._metas.get(meta, (None,))[0] != sello:
                    with open(meta) as f:
                        self._metas[meta] = (sello, json.load(f))
            except (OSError, ValueError):
                continue
            d = self._metas[meta][1]
            salida.append({"id": os.path.basename(jsonl)[len("agent-"):-len(".jsonl")], "ruta": jsonl,
                           "tarea": d.get("description") or "(sin descripción)", "tipo": d.get("agentType") or "",
                           "terminado": bool(d.get("finished")), "activo": activo})
        return sorted(salida, key=lambda s: -s["activo"])

    def comando_de_tarea(self, sesion, tarea):
        """Qué comando es la tarea de fondo `tarea`: se busca en toda la transcripción, una sola vez."""
        clave = (sesion, tarea)
        if clave in self._tareas:
            return self._tareas[clave]
        ruta = self.ruta(sesion)
        if not ruta:
            return None
        rutas = [ruta] + glob.glob(glob.escape(ruta[:-len(".jsonl")]) + "/subagents/**/agent-*.jsonl", recursive=True)
        for r in rutas:
            try:
                hallado = self._buscar(r, tarea)
            except (OSError, ValueError):
                continue
            if hallado:
                self._tareas[clave] = hallado
                return hallado
        return None

    @staticmethod
    def _buscar(ruta, tarea):
        with open(ruta, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            def linea(i):
                fin = m.find(b"\n", i)
                return m[m.rfind(b"\n", 0, i) + 1: fin if fin >= 0 else len(m)]
            marca = b"running in background with ID: " + tarea.encode()
            i = m.find(marca)
            if i < 0:                   # otra herramienta (Monitor) lo anuncia con otra frase
                marca = tarea.encode()
                i = m.find(marca)
            while i >= 0:
                encontrados = re.findall(rb'"tool_use_id":\s*"([^"]+)"', linea(i))
                for uid in encontrados:
                    j = m.find(uid)
                    while 0 <= j < i:
                        try:
                            d = json.loads(linea(j))
                        except ValueError:
                            d = {}
                        c = (d.get("message") or {}).get("content")
                        for b in c if isinstance(c, list) else []:
                            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id") == uid.decode():
                                titulo, completo = resumir_entrada(b.get("name"), b.get("input"))
                                return {"titulo": titulo, "completo": completo, "herramienta": b.get("name")}
                        j = m.find(uid, j + 1)
                i = m.find(marca, i + 1)
        return None
