"""La ventana: la lista de agentes y, al hacer clic, lo más reciente de uno. Solo muestra; no toca a los agentes."""
import html
import os
import sys
import time

from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QIcon, QKeySequence, QPalette, QColor, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QScrollArea, QSplitter,
                               QTextBrowser, QVBoxLayout, QWidget)

from ..agentes.recolector import CAIDO, ESPERA, LIBRE, NOMBRES, PEGADO, TRABAJANDO, Recolector, cola_de_salida, duracion
from ..core.logger import get_logger
from .recursos import Recursos

CADA_MS = 2500
SIN_NOTICIAS = 15           # si el recolector no contesta en este rato, la ventana lo dice: no puede mentir ella también

FONDO, TARJETA, ELEGIDA, BORDE = "#14171c", "#1d2128", "#28303c", "#2e3540"
TEXTO, TENUE = "#e8ebf0", "#9aa4b2"
COLOR = {TRABAJANDO: "#4cc38a", ESPERA: "#f2c14e", PEGADO: "#ff6b6b", LIBRE: "#aab4c2", CAIDO: "#7d8794"}
PLURALES = {TRABAJANDO: "Trabajando", ESPERA: "Te esperan", PEGADO: "Posibles pegados", LIBRE: "Libres", CAIDO: "Caídos"}
COLOR_COMANDO = {"avanza": COLOR[TRABAJANDO], "pegado": COLOR[PEGADO], "turno": COLOR[ESPERA],
                 "servidor": TENUE, "vigilante": TENUE}
NOMBRE_COMANDO = {"avanza": "avanza", "pegado": "posible pegado", "turno": "espera su turno",
                  "servidor": "servidor abierto", "vigilante": "vigilante"}


def e(t):
    return html.escape(str(t or ""))


def corto(t, n):
    t = " ".join(str(t or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


def hace(epoca):
    return "hace " + duracion(time.time() - epoca) if epoca else ""


class Trabajador(QObject):
    """Mira en otro hilo para que la ventana no se trabe si un disco tarda."""
    foto = Signal(list)

    def __init__(self):
        super().__init__()
        self.recolector = Recolector()
        self._ultimo_error = None

    @Slot()
    def mirar(self):
        try:
            self.foto.emit(self.recolector.mirar())
            self._ultimo_error = None
        except Exception as ex:                      # noqa: BLE001 — la ventana avisa sola con SIN_NOTICIAS
            if repr(ex) != self._ultimo_error:
                self._ultimo_error = repr(ex)
                import traceback
                get_logger().error("Falló una lectura", {"detalle": traceback.format_exc()})


class Tarjeta(QFrame):
    elegida = Signal(str)

    def __init__(self, sesion):
        super().__init__()
        self.sesion = sesion
        self.setObjectName("tarjeta")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(14, 10, 14, 10)
        self.texto = QLabel()
        self.texto.setTextFormat(Qt.RichText)
        self.texto.setWordWrap(True)
        self.texto.setStyleSheet("background:transparent")
        self.texto.setAttribute(Qt.WA_TransparentForMouseEvents)
        caja.addWidget(self.texto)

    def mousePressEvent(self, _):
        self.elegida.emit(self.sesion)

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.elegida.emit(self.sesion)
        else:
            super().keyPressEvent(ev)

    def pintar(self, a, activa):
        c = COLOR[a["estado"]]
        self.setStyleSheet("#tarjeta{background:%s;border:1px solid %s;border-left:5px solid %s;border-radius:6px}"
                           "#tarjeta:focus{border-top-color:%s;border-right-color:%s;border-bottom-color:%s}"
                           % (ELEGIDA if activa else TARJETA, BORDE, c, c, c, c))
        f = ["<table width='100%%' cellspacing='0' cellpadding='0'><tr><td><b style='font-size:large'>%s</b></td>"
             "<td align='right' style='color:%s'><b>● %s</b></td></tr></table>"
             % (e(corto(a["nombre"], 70)), c, NOMBRES[a["estado"]])]
        f.append("<span style='color:%s'>ID %s · PID %s · %s%s · última actividad %s</span>" % (
            TENUE, e(a["id"]), e(a["pid"]), e(a["proyecto"]), " · en segundo plano" if a["segundo_plano"] else "",
            hace(a["activo"])))
        if a["tarea"] and a["tarea"] != a["nombre"]:
            f.append("<b>Tarea:</b> " + e(corto(a["tarea"], 220)))
        elif not a["tarea"] and a["pedido"]:
            f.append("<b>Último pedido:</b> " + e(corto(a["pedido"], 160)))
        if a["haciendo"]:
            f.append("<b>Ahora:</b> " + e(corto(a["haciendo"], 180)))
        if a["motivo"]:
            f.append("<span style='color:%s'>%s</span>" % (c if a["estado"] in (PEGADO, ESPERA) else TENUE,
                                                            e(corto(a["motivo"], 260))))
        for s in a["subagentes"]:
            nombre = "Terminó" if s["terminado"] else NOMBRES[s["estado"]]
            f.append("&nbsp;&nbsp;↳ <span style='color:%s'>●</span> %s <span style='color:%s'>· %s · %s · %s</span>" % (
                COLOR[s["estado"]], e(corto(s["tarea"], 90)), TENUE, e(s["id"][:8]), nombre, hace(s["activo"])))
        nuevo = "<br>".join(f).replace("</table><br>", "</table>")
        if nuevo != self.texto.text():
            self.texto.setText(nuevo)
        self.setAccessibleName("%s, %s" % (a["nombre"], NOMBRES[a["estado"]]))


def _bloque(t, color=TEXTO):
    return ("<table width='100%%' cellpadding='7' cellspacing='0' bgcolor='#0e1014'><tr><td>"
            "<pre style='white-space:pre-wrap;color:%s;margin:0'>%s</pre></td></tr></table>" % (color, e(t)))


def _pasos_html(pasos, vivo, abiertos_vistos):
    f = []
    for p in reversed(pasos):
        if p["fin"] is None:
            marca, color = ("en curso desde " + hace(p["inicio"]), COLOR[TRABAJANDO]) if vivo else \
                ("quedó sin terminar", COLOR[CAIDO])
        elif p["fondo"] and not p["error"]:
            marca, color = "lanzado en segundo plano", TENUE
        elif p["error"]:
            marca, color = "falló", COLOR[PEGADO]
        else:
            marca, color = "terminó en " + duracion(p["fin"] - p["inicio"]), TENUE
        abierto = p["id"] in abiertos_vistos
        f.append("<p style='margin:7px 0 2px 0'><a href='paso:%s' style='color:%s;text-decoration:none'>%s "
                 "<span style='color:%s'>%s</span> <b>%s</b> %s</a> <span style='color:%s'>· %s</span></p>" % (
                     e(p["id"]), TEXTO, "▾" if abierto else "▸", TENUE,
                     time.strftime("%H:%M:%S", time.localtime(p["inicio"])), e(p["herramienta"]),
                     e(corto(p["titulo"], 130)), color, marca))
        if abierto:
            f.append(_bloque(p["completo"]))
            if p["resultado"]:
                f.append("<p style='margin:4px 0 2px 0;color:%s'>Resultado:</p>" % TENUE + _bloque(p["resultado"], "#c3cad5"))
    return "".join(f) or "<p style='color:%s'>Nada registrado todavía.</p>" % TENUE


def detalle_html(a, abiertos):
    c, vivo = COLOR[a["estado"]], a["estado"] != CAIDO
    f = ["<h2 style='margin:0'>%s</h2><p style='margin:3px 0;color:%s'><b>● %s</b></p>" % (
        e(a["nombre"]), c, NOMBRES[a["estado"]])]
    if a["motivo"]:
        f.append("<p style='margin:3px 0;color:%s'>%s</p>" % (c, e(a["motivo"])))
    f.append("<p style='margin:3px 0;color:%s'>Sesión %s · PID %s<br>%s</p>" % (TENUE, e(a["sesion"]), e(a["pid"]),
                                                                               e(a["carpeta"])))
    if a["tarea"]:
        f.append("<h3>Tarea anotada</h3><p>%s</p>" % e(a["tarea"]))
    if a["pedido"]:
        f.append("<h3>Último pedido</h3><p>%s</p>" % e(a["pedido"]))
    if a["comandos"]:
        f.append("<h3>Comandos abiertos ahora (%d)</h3>" % len(a["comandos"]))
        for k in a["comandos"]:
            col = COLOR_COMANDO[k["estado"]]
            f.append("<p style='margin:8px 0 2px 0'><span style='color:%s'><b>● %s</b></span> <b>%s</b><br>"
                     "<span style='color:%s'>PID %s · abierto %s · última señal %s · CPU usada %s · %d procesos%s</span></p>"
                     % (col, NOMBRE_COMANDO[k["estado"]], e(corto(k["titulo"], 160)), TENUE, k["pid"],
                        hace(k["desde"]), "ahora" if k["quieto"] < 5 else "hace " + duracion(k["quieto"]),
                        duracion(k["cpu"]), k["procesos"],
                        " · puerto " + ", ".join(map(str, k["puertos"])) if k["puertos"] else ""))
            if k["estado"] in ("pegado", "turno") and k["motivo"]:
                f.append("<p style='margin:2px 0;color:%s'>%s</p>" % (col, e(k["motivo"])))
            clave = "cmd%d" % k["pid"]
            f.append("<p style='margin:2px 0'><a href='paso:%s' style='color:%s'>%s</a></p>" % (
                clave, TENUE, "ocultar el comando" if clave in abiertos else "ver el comando completo"))
            if clave in abiertos:
                f.append(_bloque(k["completo"] or "(no se encontró)"))
            cola = cola_de_salida(k["salida"], 1500).strip()
            f.append(_bloque("\n".join(cola.splitlines()[-12:]) if cola else "(todavía no escribió nada)", "#c3cad5"))
    if a["dicho"]:
        f.append("<h3>Lo último que dijo <span style='color:%s;font-weight:normal'>· %s</span></h3>" % (
            TENUE, hace(a["dicho_en"])))
        f.append("<p style='white-space:pre-wrap'>%s</p>" % e(a["dicho"][:2500]))
    for s in a["subagentes"]:
        clave = "sub" + s["id"]
        f.append("<h3><a href='paso:%s' style='color:%s;text-decoration:none'>%s Subagente: %s</a> "
                 "<span style='color:%s;font-weight:normal'>· %s · %s</span></h3>" % (
                     e(clave), TEXTO, "▾" if clave in abiertos else "▸", e(s["tarea"]), COLOR[s["estado"]],
                     "Terminó" if s["terminado"] else NOMBRES[s["estado"]], hace(s["activo"])))
        if clave in abiertos:
            f.append(_pasos_html(s["trans"]["pasos"][-20:], not s["terminado"], abiertos))
    f.append("<h3>Lo más reciente que ejecutó</h3>" + _pasos_html(a["pasos"][-40:], vivo, abiertos))
    return "".join(f)


class Ventana(QWidget):
    pedir = Signal()

    def __init__(self, trabajador=None, **recursos):
        super().__init__()
        self.setWindowTitle("Claude Agent Monitor")
        self.ajustes = QSettings("ITCorp", "ClaudeAgentMonitor")
        self.agentes, self.tarjetas, self.elegido, self.abiertos = [], {}, None, set()
        self.ultima_foto, self._html, self._pendiente = time.time(), None, False

        self.resumen = QLabel()
        self.resumen.setTextFormat(Qt.RichText)
        self.resumen.setWordWrap(True)
        self.ver_caidos = QCheckBox("Ver caídos")
        self.ver_caidos.setChecked(self.ajustes.value("ver_caidos", True, bool))
        self.ver_caidos.toggled.connect(self._cambio_caidos)
        arriba = QHBoxLayout()
        arriba.addWidget(self.resumen, 1)
        arriba.addWidget(self.ver_caidos)

        self.lista = QWidget()
        self.caja = QVBoxLayout(self.lista)
        self.caja.setContentsMargins(0, 0, 6, 0)
        self.caja.setSpacing(8)
        self.caja.addStretch(1)
        rollo = QScrollArea()
        rollo.setWidgetResizable(True)
        rollo.setFrameShape(QFrame.NoFrame)
        rollo.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rollo.setWidget(self.lista)
        self.detalle = QTextBrowser()
        self.detalle.setOpenLinks(False)
        self.detalle.anchorClicked.connect(self._enlace)

        self.division = QSplitter()
        self.division.addWidget(rollo)
        self.division.addWidget(self.detalle)
        self.division.setChildrenCollapsible(False)
        fuera = QVBoxLayout(self)
        fuera.setContentsMargins(12, 10, 12, 12)
        self.recursos = Recursos(**recursos)
        fuera.addWidget(self.recursos)
        fuera.addLayout(arriba)
        fuera.addWidget(self.division, 1)

        self.setStyleSheet("QWidget{background:%s;color:%s} QTextBrowser{background:%s;border:1px solid %s;"
                           "border-radius:6px;padding:10px} QScrollBar:vertical{background:transparent;width:10px}"
                           "QScrollBar::handle:vertical{background:#465062;border-radius:4px;min-height:30px}"
                           "QScrollBar::add-line,QScrollBar::sub-line{height:0} QScrollBar::add-page,"
                           "QScrollBar::sub-page{background:transparent}" % (FONDO, TEXTO, TARJETA, BORDE))
        self.tam = int(self.ajustes.value("letra", 11))
        self._letra(0)
        for tecla, paso in (("Ctrl++", 1), ("Ctrl+=", 1), ("Ctrl+-", -1)):
            QShortcut(QKeySequence(tecla), self, activated=lambda p=paso: self._letra(p))
        if self.ajustes.value("ventana"):
            self.restoreGeometry(self.ajustes.value("ventana"))
        else:
            self.resize(1300, 850)

        self.hilo = QThread(self)
        self.trabajador = trabajador or Trabajador()
        self.trabajador.moveToThread(self.hilo)
        self.pedir.connect(self.trabajador.mirar)
        self.trabajador.foto.connect(self.recibir)
        self.hilo.start()
        self.reloj = QTimer(self, interval=CADA_MS, timeout=self._tic)
        self.reloj.start()
        self._tic()

    # ---------------------------------------------------------------- pulso
    def _tic(self):
        if not self._pendiente:
            self._pendiente = True
            self.pedir.emit()
        elif time.time() - self.ultima_foto > SIN_NOTICIAS:
            self._pintar_resumen()
        if time.time() - self.ultima_foto > 4 * SIN_NOTICIAS:
            self._pendiente = False         # la lectura anterior falló: se vuelve a intentar

    @Slot(list)
    def recibir(self, agentes):
        self._pendiente, self.ultima_foto, self.agentes = False, time.time(), agentes
        self._pintar()

    # -------------------------------------------------------------- pintura
    def _pintar_resumen(self):
        n = {}
        for a in self.agentes:
            n[a["estado"]] = n.get(a["estado"], 0) + 1
        partes = ["<span style='color:%s'>● <b>%d</b> %s</span>" % (COLOR[k], n[k], (NOMBRES if n[k] == 1 else PLURALES)[k].lower())
                  for k in (PEGADO, ESPERA, TRABAJANDO, LIBRE, CAIDO) if n.get(k)]
        edad = time.time() - self.ultima_foto
        if edad > SIN_NOTICIAS:
            partes.append("<b style='color:%s'>El monitor no logra leer desde hace %s: lo que se ve es viejo</b>"
                          % (COLOR[PEGADO], duracion(edad)))
        self.resumen.setText("&nbsp;&nbsp;&nbsp;".join(partes) or "No hay agentes abiertos")
        alarmas = self.recursos.vigia.alarmas()
        self.setWindowTitle(("⚠ %s · " % ", ".join(alarmas) if alarmas else "") +
                            ("(%d pegado) " % n[PEGADO] if n.get(PEGADO) else "") + "Claude Agent Monitor")

    def _pintar(self):
        self._pintar_resumen()
        visibles = [a for a in self.agentes if a["estado"] != CAIDO or self.ver_caidos.isChecked()]
        ids = [a["sesion"] for a in visibles]
        if self.elegido not in ids:
            self.elegido = ids[0] if ids else None
        for sid in set(self.tarjetas) - set(ids):
            t = self.tarjetas.pop(sid)
            self.caja.removeWidget(t)
            t.deleteLater()
        for i, a in enumerate(visibles):
            t = self.tarjetas.get(a["sesion"])
            if t is None:
                t = self.tarjetas[a["sesion"]] = Tarjeta(a["sesion"])
                t.texto.setFont(self.font())
                t.elegida.connect(self.elegir)
            if self.caja.indexOf(t) != i:
                self.caja.removeWidget(t)
                self.caja.insertWidget(i, t)
            t.pintar(a, a["sesion"] == self.elegido)
        self._pintar_detalle()

    def _pintar_detalle(self, arriba=False):
        a = next((x for x in self.agentes if x["sesion"] == self.elegido), None)
        nuevo = detalle_html(a, self.abiertos) if a else ""
        if nuevo == self._html or (not arriba and self.detalle.textCursor().hasSelection()):
            return                          # con texto seleccionado no se repinta: se perdería al copiar
        self._html = nuevo
        barra = self.detalle.verticalScrollBar()
        donde = 0 if arriba else barra.value()
        self.detalle.setHtml(nuevo)
        barra.setValue(donde)

    # ------------------------------------------------------------- acciones
    @Slot(str)
    def elegir(self, sesion):
        self.elegido = sesion
        for a in self.agentes:
            if a["sesion"] in self.tarjetas:
                self.tarjetas[a["sesion"]].pintar(a, a["sesion"] == sesion)
        self._pintar_detalle(arriba=True)

    def _enlace(self, url):
        self.abiertos ^= {url.toString().split(":", 1)[1]}
        cursor = self.detalle.textCursor()
        cursor.clearSelection()
        self.detalle.setTextCursor(cursor)
        self._pintar_detalle()

    def _cambio_caidos(self, si):
        self.ajustes.setValue("ver_caidos", si)
        self._pintar()

    def _letra(self, paso):
        self.tam = max(8, min(24, self.tam + paso))
        self.ajustes.setValue("letra", self.tam)
        f = self.font()
        f.setPointSize(self.tam)
        self.setFont(f)
        for w in self.findChildren(QWidget):
            w.setFont(f)
        self.detalle.document().setDefaultFont(f)

    def resizeEvent(self, ev):
        # En una pantalla vertical el detalle va abajo; en una horizontal, al lado.
        o = Qt.Vertical if self.height() > self.width() else Qt.Horizontal
        if self.division.orientation() != o or not self.division.property("puesta"):
            self.division.setProperty("puesta", True)
            self.division.setOrientation(o)
            total = self.height() if o == Qt.Vertical else self.width()
            self.division.setSizes([int(total * .45), int(total * .55)])
        super().resizeEvent(ev)

    def closeEvent(self, ev):
        self.ajustes.setValue("ventana", self.saveGeometry())
        self.reloj.stop()
        self.recursos.reloj.stop()
        self.hilo.quit()
        self.hilo.wait(3000)
        super().closeEvent(ev)


def abrir():
    app = QApplication(sys.argv)
    app.setApplicationName("claude-agent-monitor")
    app.setDesktopFileName("claude-agent-monitor")
    app.setStyle("Fusion")
    p = QPalette()
    for rol, col in ((QPalette.Window, FONDO), (QPalette.Base, TARJETA), (QPalette.WindowText, TEXTO),
                     (QPalette.Text, TEXTO), (QPalette.Button, TARJETA), (QPalette.ButtonText, TEXTO)):
        p.setColor(rol, QColor(col))
    app.setPalette(p)
    app.setWindowIcon(QIcon(os.path.join(os.path.dirname(__file__), "../../resources/monitor.svg")))
    v = Ventana()
    v.show()
    return app.exec()
