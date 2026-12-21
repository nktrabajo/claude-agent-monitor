"""La fila de gráficos de arriba: CPU, RAM, swap, red y disco, los últimos dos minutos."""
from collections import deque

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGridLayout, QToolTip, QWidget

from ..core.logger import get_logger
from ..equipo.alertas import ALARMA, AVISO, NORMAL, Vigia, avisar_escritorio
from ..equipo.medidor import Medidor

CADA_MS = 1000
VENTANA = 120               # segundos que se ven
HUECO = 5                   # sin lecturas por más de esto, la línea se corta: no se inventa lo que pasó en medio

TARJETA, BORDE, TEXTO, TENUE = "#1d2128", "#2e3540", "#e8ebf0", "#9aa4b2"
COLOR_NIVEL = {AVISO: "#f2c14e", ALARMA: "#ff6b6b"}
FONDO_NIVEL = {NORMAL: TARJETA, AVISO: "#2b2820", ALARMA: "#3a2126"}
UNO, DOS = "#3987e5", "#199e70"         # validados entre sí y contra TARJETA, también para daltonismo


def tamano(b):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if b < 1000 or u == "TB":
            decimales = 0 if u in ("B", "KB") or b >= 100 else 1
            return ("%.*f %s" % (decimales, b, u)).replace(".", ",")
        b /= 1024


def velocidad(b):
    return "—" if b is None else tamano(b) + "/s"


def escala(maximo, piso):
    """El tope del eje: se va duplicando desde el piso, para que no baile en cada lectura."""
    while piso < maximo:
        piso *= 2
    return piso


class Grafico(QWidget):
    """Una tarjeta. `series` son (clave, color, marca); con `piso` el eje se ajusta solo, sin él va de 0 a 100 %."""

    def __init__(self, titulo, series, puntos, piso=None):
        super().__init__()
        self.titulo, self.series, self.puntos, self.piso = titulo, series, puntos, piso
        self.raton, self.nivel = None, NORMAL
        self.setMouseTracking(True)
        self._alto()

    def _alto(self):
        self.setFixedHeight(int(QFontMetricsF(self.font()).height() * 2 + 62))
        self.setMinimumWidth(120)

    def changeEvent(self, ev):
        if ev.type() == QEvent.FontChange:
            self._alto()
        super().changeEvent(ev)

    # ------------------------------------------------------------- qué dice
    def tope(self):
        if self.piso is None:
            return 100
        return escala(max((p[k] or 0 for p in self.puntos for k, _, _ in self.series), default=0), self.piso)

    def derecha(self):
        """El dato de contexto, junto al título."""
        if not self.puntos:
            return ""
        p = self.puntos[-1]
        if self.titulo == "CPU":
            return "%d núcleos" % p["nucleos"]
        if self.piso is None:
            total = p[self.series[0][0] + "_total"]
            return "de " + tamano(total) if total else ""
        return "tope " + velocidad(self.tope())

    def valor(self, p):
        """Lo que se lee en grande: lista de (marca, color de la marca, texto, color del texto)."""
        if p is None:
            return [("", UNO, "midiendo…", TENUE)]
        k = self.series[0][0]
        if self.piso is not None:
            return [(m, c, velocidad(p[s]), TEXTO) for s, c, m in self.series]
        if p[k] is None:
            return [("", UNO, "no hay", TENUE)]
        texto = "%.0f %%" % p[k]
        if k != "cpu":
            texto += " · " + tamano(p[k + "_usada"])
        return [("", UNO, texto, TEXTO)]

    # ------------------------------------------------------------- dibujo
    def _zona(self):
        return QRectF(12, QFontMetricsF(self.font()).height() * 2 + 14, self.width() - 24, 38)

    def _x(self, z, t):
        return z.right() - (self.puntos[-1]["t"] - t) / VENTANA * z.width()

    def _tramos(self, clave, z, tope):
        tramos, antes = [], None
        for p in self.puntos:
            if p[clave] is None:
                antes = None
                continue
            q = QPointF(self._x(z, p["t"]), z.bottom() - min(1, p[clave] / tope) * z.height())
            if antes is None or p["t"] - antes > HUECO:
                tramos.append([])
            tramos[-1].append(q)
            antes = p["t"]
        return tramos

    def paintEvent(self, _):
        d = QPainter(self)
        d.setRenderHint(QPainter.Antialiasing)
        grueso = 2 if self.nivel else 1
        d.setPen(QPen(QColor(COLOR_NIVEL.get(self.nivel, BORDE)), grueso))
        d.setBrush(QColor(FONDO_NIVEL[self.nivel]))
        d.drawRoundedRect(QRectF(self.rect()).adjusted(grueso / 2, grueso / 2, -grueso / 2, -grueso / 2), 6, 6)
        fuerte, m = QFont(self.font()), QFontMetricsF(self.font())
        fuerte.setBold(True)
        ancho, alto = self.width() - 24, m.height()
        d.setFont(fuerte)
        d.setPen(QColor(TEXTO))
        d.drawText(QRectF(12, 6, ancho, alto), Qt.AlignLeft, self.titulo)
        libre = ancho - QFontMetricsF(fuerte).horizontalAdvance(self.titulo) - 8
        d.setFont(self.font())
        d.setPen(QColor(TENUE))
        d.drawText(QRectF(12, 6, ancho, alto), Qt.AlignRight, m.elidedText(self.derecha(), Qt.ElideRight, libre))
        partes = self.valor(self.puntos[-1] if self.puntos else None)
        if self.nivel:                      # el color nunca va solo: también la señal ⚠
            partes = [(m_, c_, "⚠ " + t_, COLOR_NIVEL[self.nivel]) for m_, c_, t_, _ in partes]
        x, cada = 12, ancho / len(partes)
        for marca, cm, texto, ct in partes:
            corrido = 0
            if marca:
                d.setPen(QColor(cm))
                d.drawText(QPointF(x, 8 + alto + m.ascent()), marca)
                corrido = m.horizontalAdvance(marca + " ")
            d.setPen(QColor(ct))
            d.drawText(QPointF(x + corrido, 8 + alto + m.ascent()), m.elidedText(texto, Qt.ElideRight, cada - corrido))
            x += cada

        z = self._zona()
        d.setPen(QPen(QColor(BORDE), 1))
        d.drawLine(z.bottomLeft(), z.bottomRight())
        d.drawLine(z.topLeft(), z.topRight())
        if not self.puntos:
            return
        tope = self.tope()
        d.setClipRect(z.adjusted(0, -2, 0, 2))
        for clave, color, _ in self.series:
            for tramo in self._tramos(clave, z, tope):
                linea = QPainterPath(tramo[0])
                for q in tramo[1:]:
                    linea.lineTo(q)
                if len(self.series) == 1:
                    area = QPainterPath(linea)
                    area.lineTo(tramo[-1].x(), z.bottom())
                    area.lineTo(tramo[0].x(), z.bottom())
                    relleno = QColor(color)
                    relleno.setAlpha(45)
                    d.fillPath(area, relleno)
                d.setPen(QPen(QColor(color), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                d.setBrush(Qt.NoBrush)
                d.drawPath(linea)
        p = self._cerca()
        if p:
            x = self._x(z, p["t"])
            d.setPen(QPen(QColor(TENUE), 1))
            d.drawLine(QPointF(x, z.top()), QPointF(x, z.bottom()))

    # -------------------------------------------------------------- ratón
    def _cerca(self):
        """La lectura que está bajo el ratón, si hay una cerca."""
        if self.raton is None or not self.puntos:
            return None
        z = self._zona()
        p = min(self.puntos, key=lambda p: abs(self._x(z, p["t"]) - self.raton))
        return p if abs(self._x(z, p["t"]) - self.raton) < 12 else None

    def mouseMoveEvent(self, ev):
        self.raton = ev.position().x()
        p = self._cerca()
        if p:
            QToolTip.showText(ev.globalPosition().toPoint(), "Hace %.0f s: %s" % (
                self.puntos[-1]["t"] - p["t"], "  ".join((m + " " + t).strip() for m, _, t, _ in self.valor(p))), self)
        else:
            QToolTip.hideText()
        self.update()

    def leaveEvent(self, ev):
        self.raton = None
        self.update()
        super().leaveEvent(ev)


class Recursos(QWidget):
    def __init__(self, medidor=None, avisar=avisar_escritorio):
        super().__init__()
        self.puntos = deque()
        self.medidor, self._fallo = medidor or Medidor(), None
        self.vigia = Vigia(avisar)
        self.graficos = [
            Grafico("CPU", [("cpu", UNO, "")], self.puntos),
            Grafico("RAM", [("ram", UNO, "")], self.puntos),
            Grafico("Swap", [("swap", UNO, "")], self.puntos),
            Grafico("Red", [("baja", UNO, "↓"), ("sube", DOS, "↑")], self.puntos, piso=128 * 1024),
            Grafico("Disco", [("lee", UNO, "L"), ("escribe", DOS, "E")], self.puntos, piso=1024 * 1024)]
        self.graficos[3].setAccessibleDescription("↓ baja, ↑ sube")
        self.graficos[4].setAccessibleDescription("L lee, E escribe")
        self.rejilla = QGridLayout(self)
        self.rejilla.setContentsMargins(0, 0, 0, 0)
        self.rejilla.setSpacing(8)
        self.columnas = 0
        self._acomodar()
        self.reloj = QTimer(self, interval=CADA_MS, timeout=self.medir)
        self.reloj.start()
        self.medir()

    def medir(self):
        try:
            p = self.medidor.medir()
        except Exception as ex:                      # noqa: BLE001 — sin lecturas la línea se corta y queda en el log
            if repr(ex) != self._fallo:
                self._fallo = repr(ex)
                get_logger().error("No se pudieron leer los recursos", {"detalle": repr(ex)})
            return
        self._fallo = None
        self.puntos.append(p)
        while p["t"] - self.puntos[0]["t"] > VENTANA + 2:
            self.puntos.popleft()
        self.vigia.mirar(p)
        for g in self.graficos:
            g.nivel = self.vigia.nivel.get(g.series[0][0], NORMAL)
            g.update()

    def _acomodar(self):
        # Los cinco en una fila; si con esta letra no caben los textos, en dos.
        ancho = QFontMetricsF(self.font()).horizontalAdvance("↓ 88,8 MB/s ↑ 88,8 MB/s") + 30
        columnas = 5 if self.width() >= 5 * ancho + 32 else 3
        if columnas != self.columnas:
            self.columnas = columnas
            for i, g in enumerate(self.graficos):
                self.rejilla.addWidget(g, i // columnas, i % columnas)
            for c in range(5):
                self.rejilla.setColumnStretch(c, 1 if c < columnas else 0)

    def resizeEvent(self, ev):
        self._acomodar()
        super().resizeEvent(ev)

    def changeEvent(self, ev):
        if ev.type() == QEvent.FontChange and hasattr(self, "columnas"):
            self._acomodar()
        super().changeEvent(ev)
