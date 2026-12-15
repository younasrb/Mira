"""
Widgets for the MIRA dashboard look.

Everything here is plain Qt painting (no images, no external assets): translucent
navy cards with a blue edge, vector icons, ring gauges, a procedural landscape for
the quote cards, and a large mic button. ui.py wires them to the assistant.

    mira_ui.init(C, qf)   must be called once, with ui.py's palette class and font
                           factory, before any widget is created.
"""
from __future__ import annotations

import math
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPolygonF, QRadialGradient)
from PyQt6.QtWidgets import QAbstractButton, QLabel, QLineEdit, QTextEdit, QWidget

C = None            # palette (ui.C)
qf = None           # font factory (ui._qf)


def init(palette, font_factory) -> None:
    global C, qf
    C, qf = palette, font_factory


def col(hexstr: str, a: int = 255) -> QColor:
    c = QColor(hexstr)
    c.setAlpha(a)
    return c


# ── vector icons (24 x 24 grid, drawn as strokes) ────────────────────────────
def _pts(*xy):
    return QPolygonF([QPointF(x, y) for x, y in zip(xy[0::2], xy[1::2])])


def draw_icon(p: QPainter, name: str, r: QRectF, color, width: float = 1.7, fill=None) -> None:
    """Draw icon `name` centred in rect r."""
    p.save()
    p.translate(r.center())
    s = min(r.width(), r.height()) / 24.0
    p.scale(s, s)
    p.translate(-12, -12)
    pen = QPen(QColor(color), width / 1.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    R = QRectF
    if name == "home":
        p.drawPolyline(_pts(3, 11, 12, 3, 21, 11))
        p.drawPolyline(_pts(5.5, 9.5, 5.5, 20, 18.5, 20, 18.5, 9.5))
        p.drawPolyline(_pts(10, 20, 10, 14, 14, 14, 14, 20))
    elif name == "chat":
        p.drawRoundedRect(R(3.5, 4, 17, 12.5), 3.5, 3.5)
        p.drawPolyline(_pts(8, 16.5, 8, 20.5, 12, 16.5))
    elif name == "mic":
        p.drawRoundedRect(R(9, 3, 6, 11), 3, 3)
        p.drawArc(R(5.5, 6.5, 13, 10), 180 * 16, 180 * 16)
        p.drawLine(QPointF(12, 16.5), QPointF(12, 20.5))
        p.drawLine(QPointF(8.5, 20.5), QPointF(15.5, 20.5))
    elif name == "grid":
        for x, y in ((4, 4), (14, 4), (4, 14), (14, 14)):
            p.drawRoundedRect(R(x, y, 6, 6), 1.6, 1.6)
    elif name == "cube":
        p.drawPolygon(_pts(12, 3, 20, 7.5, 20, 16.5, 12, 21, 4, 16.5, 4, 7.5))
        p.drawPolyline(_pts(4, 7.5, 12, 12, 20, 7.5))
        p.drawLine(QPointF(12, 12), QPointF(12, 21))
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(3.5, 7); path.lineTo(9, 7); path.lineTo(11, 9.2); path.lineTo(20.5, 9.2)
        path.lineTo(20.5, 19); path.lineTo(3.5, 19); path.closeSubpath()
        p.drawPath(path)
    elif name == "book":
        p.drawRoundedRect(R(3.5, 4, 17, 16), 2, 2)
        p.drawLine(QPointF(12, 4), QPointF(12, 20))
        p.drawLine(QPointF(6.5, 9), QPointF(9.5, 9)); p.drawLine(QPointF(6.5, 12), QPointF(9.5, 12))
        p.drawLine(QPointF(14.5, 9), QPointF(17.5, 9)); p.drawLine(QPointF(14.5, 12), QPointF(17.5, 12))
    elif name == "gear":
        p.drawEllipse(QPointF(12, 12), 3.2, 3.2)
        p.drawEllipse(QPointF(12, 12), 7.2, 7.2)
        for k in range(8):
            a = k * math.pi / 4
            p.drawLine(QPointF(12 + 7.2 * math.cos(a), 12 + 7.2 * math.sin(a)),
                       QPointF(12 + 9.6 * math.cos(a), 12 + 9.6 * math.sin(a)))
    elif name == "globe":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        p.drawEllipse(QPointF(12, 12), 3.8, 8.5)
        p.drawLine(QPointF(3.5, 12), QPointF(20.5, 12))
        p.drawArc(R(5, 5.5, 14, 6), 0, 180 * 16); p.drawArc(R(5, 12.5, 14, 6), 180 * 16, 180 * 16)
    elif name == "notepad":
        p.drawRoundedRect(R(5, 3.5, 14, 17), 2, 2)
        for y in (9, 12.5, 16):
            p.drawLine(QPointF(8, y), QPointF(16, y))
    elif name == "calc":
        p.drawRoundedRect(R(5, 3.5, 14, 17), 2.2, 2.2)
        p.drawRect(R(8, 6.5, 8, 3))
        for x, y in ((8.6, 13), (12, 13), (15.4, 13), (8.6, 16.6), (12, 16.6), (15.4, 16.6)):
            p.drawPoint(QPointF(x, y))
    elif name == "calendar":
        p.drawRoundedRect(R(4, 5.5, 16, 14.5), 2.2, 2.2)
        p.drawLine(QPointF(4, 10), QPointF(20, 10))
        p.drawLine(QPointF(8.5, 3.5), QPointF(8.5, 7.5)); p.drawLine(QPointF(15.5, 3.5), QPointF(15.5, 7.5))
    elif name == "cloudsun":
        p.drawEllipse(QPointF(8.5, 8.5), 3, 3)
        p.drawLine(QPointF(8.5, 2.6), QPointF(8.5, 3.6)); p.drawLine(QPointF(2.8, 8.5), QPointF(3.8, 8.5))
        path = QPainterPath()
        path.moveTo(8, 19.5); path.cubicTo(3.5, 19.5, 3.5, 13.5, 8.5, 13.5)
        path.cubicTo(9, 10.5, 15.5, 10.5, 16, 14); path.cubicTo(20.5, 13.5, 21.5, 19.5, 17, 19.5); path.closeSubpath()
        p.drawPath(path)
    elif name == "play":
        p.drawRoundedRect(R(3, 5.5, 18, 13, ), 3.4, 3.4)
        p.setBrush(QBrush(QColor(color)))
        p.drawPolygon(_pts(10, 9.2, 15.4, 12, 10, 14.8))
    elif name == "wave":
        for i, (x, h) in enumerate(((4, 5), (8, 11), (12, 17), (16, 11), (20, 5))):
            p.drawLine(QPointF(x, 12 - h / 2), QPointF(x, 12 + h / 2))
    elif name == "user":
        p.drawEllipse(QPointF(12, 8.5), 3.8, 3.8)
        p.drawArc(R(4.5, 13.5, 15, 13), 0, 180 * 16)
    elif name == "send":
        p.setBrush(QBrush(QColor(color)))
        p.drawPolygon(_pts(3.5, 11.5, 20.5, 4, 14, 20.5, 11.5, 13.5))
    elif name == "attach":
        path = QPainterPath()
        path.moveTo(8, 12.5); path.lineTo(13.5, 7); path.cubicTo(15.5, 5, 18.5, 8, 16.5, 10)
        path.lineTo(9.5, 17); path.cubicTo(7, 19.5, 3.5, 16, 6, 13.5); path.lineTo(12.5, 7)
        p.drawPath(path)
    elif name == "chevron":
        p.drawPolyline(_pts(9, 5.5, 15.5, 12, 9, 18.5))
    elif name == "more":
        p.setBrush(QBrush(QColor(color)))
        for x in (5.5, 12, 18.5):
            p.drawEllipse(QPointF(x, 12), 1.6, 1.6)
    elif name == "code":
        p.drawPolyline(_pts(8.5, 7, 3.5, 12, 8.5, 17))
        p.drawPolyline(_pts(15.5, 7, 20.5, 12, 15.5, 17))
        p.drawLine(QPointF(13.5, 5.5), QPointF(10.5, 18.5))
    elif name == "stop":
        p.setBrush(QBrush(QColor(color)))
        p.drawRoundedRect(R(6.5, 6.5, 11, 11), 2, 2)
    elif name == "arrow":
        p.drawPolyline(_pts(4.5, 12, 19, 12)); p.drawPolyline(_pts(13.5, 6.5, 19, 12, 13.5, 17.5))
    p.restore()


# ── base card ────────────────────────────────────────────────────────────────
class Card(QWidget):
    """Translucent navy panel with a glowing blue edge."""

    def __init__(self, parent=None, radius: int = 16, alpha: int = 178):
        super().__init__(parent)
        self._radius = radius
        self._alpha = alpha
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paint_frame(self, p: QPainter) -> QRectF:
        r = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0.0, col("#10254c", self._alpha))
        g.setColorAt(1.0, col("#081530", self._alpha))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawRoundedRect(r, self._radius, self._radius)
        edge = QLinearGradient(r.topLeft(), r.bottomRight())
        edge.setColorAt(0.0, col("#3f86ff", 150))
        edge.setColorAt(0.5, col("#2a5fbf", 90))
        edge.setColorAt(1.0, col("#3f86ff", 130))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QBrush(edge), 1.1))
        p.drawRoundedRect(r, self._radius, self._radius)
        return r

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.paint_frame(p)
        p.end()


def _elide(p: QPainter, text: str, width: float) -> str:
    return QFontMetrics(p.font()).elidedText(text, Qt.TextElideMode.ElideRight, int(max(10, width)))


def _title(p: QPainter, text: str, x: float, y: float, size: int = 12) -> None:
    p.setFont(qf(size, QFont.Weight.Bold))
    p.setPen(col(C.WHITE))
    p.drawText(QPointF(x, y), text)


# ── nav ──────────────────────────────────────────────────────────────────────
class NavButton(QAbstractButton):
    def __init__(self, icon: str, label: str, parent=None):
        super().__init__(parent)
        self._icon, self._label = icon, label
        self._collapsed = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = False
        self.setMouseTracking(True)

    def set_collapsed(self, on: bool) -> None:
        self._collapsed = on
        self.update()

    def enterEvent(self, e):                         # noqa: N802
        self._hover = True; self.update()

    def leaveEvent(self, e):                         # noqa: N802
        self._hover = False; self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if self.isChecked():
            g = QLinearGradient(r.topLeft(), r.topRight())
            g.setColorAt(0, col("#1f6bff")); g.setColorAt(1, col("#2f8bff", 200))
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(g)); p.drawRoundedRect(r, 12, 12)
        elif self._hover:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(col("#2f7bff", 40)); p.drawRoundedRect(r, 12, 12)
        color = C.WHITE if (self.isChecked() or self._hover) else C.TEXT_MED
        icon_r = QRectF(r.left() + (r.width() - 24) / 2 if self._collapsed else r.left() + 16, r.center().y() - 12, 24, 24)
        draw_icon(p, self._icon, icon_r, color, 1.7)
        if not self._collapsed:
            p.setFont(qf(11, QFont.Weight.DemiBold if self.isChecked() else QFont.Weight.Normal))
            p.setPen(col(color))
            p.drawText(QRectF(r.left() + 52, r.top(), r.width() - 56, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._label)
        p.end()


# ── round / icon buttons ─────────────────────────────────────────────────────
class IconButton(QAbstractButton):
    def __init__(self, icon: str, size: int = 40, ring: bool = True, parent=None):
        super().__init__(parent)
        self._icon, self._ring = icon, ring
        self.setFixedSize(size, size)
        self.setCheckable(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = False

    def enterEvent(self, e):                         # noqa: N802
        self._hover = True; self.update()

    def leaveEvent(self, e):                         # noqa: N802
        self._hover = False; self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if self._ring:
            p.setPen(QPen(col("#3f86ff", 150 if not self._hover else 230), 1.2))
            p.setBrush(col("#10254c", 170) if not self.isChecked() else col("#1f6bff", 200))
            p.drawEllipse(r)
        draw_icon(p, self._icon, r.adjusted(9, 9, -9, -9), C.WHITE if (self._hover or self.isChecked()) else C.TEXT_MED, 1.7)
        p.end()


class MicButton(QAbstractButton):
    """The big round microphone: glows while listening, turns rose when muted."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(66, 66)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.muted = False
        self.active = False          # speaking / thinking pulse
        self._t0 = time.monotonic()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QRectF(self.rect()).center()
        pulse = 0.5 + 0.5 * math.sin((time.monotonic() - self._t0) * 3.0)
        base = "#ff5d7e" if self.muted else "#2f7bff"
        halo = QRadialGradient(c, 33)
        halo.setColorAt(0.55, col(base, int(70 + 60 * pulse) if not self.muted else 40))
        halo.setColorAt(1.0, col(base, 0))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(halo)); p.drawEllipse(c, 33, 33)
        g = QRadialGradient(c - QPointF(6, 8), 40)
        g.setColorAt(0, col("#4d97ff" if not self.muted else "#ff8aa2")); g.setColorAt(1, col("#0d3fbf" if not self.muted else "#b8324f"))
        p.setPen(QPen(col("#7db4ff" if not self.muted else "#ffb0c0", 200), 1.4)); p.setBrush(QBrush(g))
        p.drawEllipse(c, 25, 25)
        draw_icon(p, "mic", QRectF(c.x() - 13, c.y() - 13, 26, 26), "#ffffff", 1.8)
        if self.muted:
            p.setPen(QPen(col("#ffffff", 230), 2.2)); p.drawLine(QPointF(c.x() - 12, c.y() + 12), QPointF(c.x() + 12, c.y() - 12))
        p.end()


class SendButton(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(46, 46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, col("#2f8bff")); g.setColorAt(1, col("#1f5fe0"))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(g)); p.drawEllipse(r)
        draw_icon(p, "send", r.adjusted(11, 11, -11, -11), "#ffffff", 1.4)
        p.end()


# ── greeting ─────────────────────────────────────────────────────────────────
class GreetingCard(Card):
    def __init__(self, parent=None):
        super().__init__(parent, 18, 190)
        self.user = ""
        self.name = ""
        self.level = 0.0
        self._t0 = time.monotonic()

    def set_names(self, user: str, assistant: str) -> None:
        self.user, self.name = user, assistant
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.paint_frame(p)
        # waveform badge
        c = QPointF(r.left() + 52, r.center().y())
        g = QRadialGradient(c, 34)
        g.setColorAt(0, col("#2f7bff", 90)); g.setColorAt(1, col("#2f7bff", 20))
        p.setPen(QPen(col("#3f86ff", 170), 1.2)); p.setBrush(QBrush(g)); p.drawEllipse(c, 31, 31)
        t = time.monotonic() - self._t0
        p.setPen(QPen(col("#5fb0ff"), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for i, k in enumerate((-2, -1, 0, 1, 2)):
            amp = 0.35 + 0.65 * abs(math.sin(t * 2.4 + i * 0.9)) * (0.3 + self.level)
            h = (8 + 22 * (1 - abs(k) * 0.28)) * (0.55 + 0.45 * amp)
            p.drawLine(QPointF(c.x() + k * 8, c.y() - h / 2), QPointF(c.x() + k * 8, c.y() + h / 2))
        x = r.left() + 100
        p.setFont(qf(11)); p.setPen(col(C.TEXT_MED))
        p.drawText(QPointF(x, r.top() + 36), "Assalam o Alaikum,")
        p.setFont(qf(20, QFont.Weight.Bold)); p.setPen(col(C.WHITE))
        p.drawText(QPointF(x, r.top() + 66), _elide(p, (self.user or "there") + "!", r.width() - 110))
        p.setFont(qf(10)); p.setPen(col(C.TEXT_MED))
        p.drawText(QRectF(x, r.top() + 74, r.width() - 112, r.height() - 80),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                   f"I'm {self.name or 'your assistant'}, your personal AI assistant. How can I help you today?")
        p.end()


# ── system status ────────────────────────────────────────────────────────────
class SystemCard(Card):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.vals = {"cpu": 0.0, "mem": 0.0, "disk": 0.0}

    def set_values(self, cpu: float, mem: float, disk: float) -> None:
        self.vals = {"cpu": cpu, "mem": mem, "disk": disk}
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.paint_frame(p)
        _title(p, "System Status", r.left() + 18, r.top() + 30)
        top = r.top() + 44
        rowh = (r.bottom() - top - 10) / 3.0
        p.setPen(QPen(col("#2a5fbf", 80), 1)); p.drawLine(QPointF(r.left() + 16, top - 4), QPointF(r.right() - 16, top - 4))
        rows = (("cpu", "CPU", "Normal" if self.vals["cpu"] < 75 else "High"),
                ("mem", "Memory", "Good" if self.vals["mem"] < 80 else "High"),
                ("disk", "Storage", "Available" if self.vals["disk"] < 90 else "Low"))
        for i, (key, label, status) in enumerate(rows):
            cy = top + rowh * i + rowh / 2
            d = min(rowh - 8, 46)
            ring = QRectF(r.left() + 18, cy - d / 2, d, d)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(col("#16305e"), 4.2)); p.drawEllipse(ring.adjusted(2, 2, -2, -2))
            v = max(0.0, min(100.0, self.vals[key]))
            grad = QLinearGradient(ring.topLeft(), ring.bottomRight())
            grad.setColorAt(0, col("#28e0b0")); grad.setColorAt(1, col("#2f8bff"))
            pen = QPen(QBrush(grad), 4.2); pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(ring.adjusted(2, 2, -2, -2), 90 * 16, int(-v / 100 * 360 * 16))
            p.setFont(qf(9, QFont.Weight.Bold)); p.setPen(col(C.WHITE))
            p.drawText(ring, Qt.AlignmentFlag.AlignCenter, f"{int(round(v))}%")
            x = ring.right() + 14
            p.setFont(qf(11, QFont.Weight.DemiBold)); p.setPen(col(C.WHITE))
            p.drawText(QPointF(x, cy - 3), label)
            p.setFont(qf(9)); p.setPen(col("#37d7b0" if status in ("Normal", "Good", "Available") else "#ffb020"))
            p.drawText(QPointF(x, cy + 14), status)
            if i < 2:
                p.setPen(QPen(col("#2a5fbf", 50), 1)); p.drawLine(QPointF(r.left() + 16, cy + rowh / 2), QPointF(r.right() - 16, cy + rowh / 2))
        p.end()


# ── list-style cards (quick actions / try saying) ─────────────────────────────
class _RowCard(Card):
    picked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[tuple[str, str, str]] = []      # key, label, icon
        self._hover = -1
        self._rects: list[QRectF] = []
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseMoveEvent(self, e):                       # noqa: N802
        h = next((i for i, r in enumerate(self._rects) if r.contains(e.position())), -1)
        if h != self._hover:
            self._hover = h; self.update()

    def leaveEvent(self, e):                           # noqa: N802
        self._hover = -1; self.update()

    def mouseReleaseEvent(self, e):                    # noqa: N802
        for i, r in enumerate(self._rects):
            if r.contains(e.position()) and i < len(self._items):
                self.picked.emit(self._items[i][0])
                return


class QuickActionsCard(_RowCard):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = [("browser", "Open Browser", "globe"), ("notepad", "Open Notepad", "notepad"),
                       ("explorer", "File Explorer", "folder"), ("calculator", "Calculator", "calc"),
                       ("more", "More Tools", "grid")]

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.paint_frame(p)
        _title(p, "Quick Actions", r.left() + 18, r.top() + 30)
        top = r.top() + 44
        n = len(self._items)
        rowh = (r.bottom() - top - 12) / n
        self._rects = []
        for i, (_k, label, icon) in enumerate(self._items):
            row = QRectF(r.left() + 12, top + rowh * i + 2, r.width() - 24, rowh - 6)
            self._rects.append(row)
            p.setPen(QPen(col("#2f6bd8", 130 if i != self._hover else 230), 1.1))
            p.setBrush(col("#0e2247", 200 if i != self._hover else 235))
            p.drawRoundedRect(row, 10, 10)
            draw_icon(p, icon, QRectF(row.left() + 10, row.center().y() - 11, 22, 22), C.WHITE, 1.6)
            p.setFont(qf(10)); p.setPen(col(C.WHITE))
            p.drawText(QRectF(row.left() + 44, row.top(), row.width() - 70, row.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            draw_icon(p, "chevron", QRectF(row.right() - 28, row.center().y() - 8, 16, 16), C.TEXT_MED, 1.6)
        p.end()


# ── conversation transcript ──────────────────────────────────────────────────
# Was a 5-row "Recent Activity" preview that truncated everything; replaced
# with a live, scrollable transcript so the actual text of the conversation
# is always visible, not just a glanceable summary.
class ActivityCard(Card):
    view_all = pyqtSignal()   # kept for API compatibility; no longer emitted

    def __init__(self, parent=None):
        super().__init__(parent)
        self.assistant = "Mira"
        self._log = QTextEdit(self)
        self._log.setReadOnly(True)
        self._log.setFrameStyle(0)
        self._log.setFont(qf(9))
        self._log.setStyleSheet(
            "QTextEdit { background: transparent; border: none; padding: 2px; }"
        )
        self._log.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._log.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._placeholder = True

    def set_items(self, items: list, assistant: str) -> None:
        """Back-compat bulk setter: replays a list of {you, ai} pairs."""
        self.assistant = assistant
        self._log.clear()
        self._placeholder = not items
        for it in items[::-1]:
            self.append_line("you", it.get("you", ""), assistant)
            self.append_line("ai", it.get("ai", ""), assistant)

    def append_line(self, speaker: str, text: str, assistant: str | None = None) -> None:
        if assistant:
            self.assistant = assistant
        if self._placeholder:
            self._log.clear()
            self._placeholder = False
        label = "You" if speaker == "you" else self.assistant
        color = "#ffffff" if speaker == "you" else "#4fa3ff"
        safe = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        self._log.append(
            f'<span style="color:{color};font-weight:700;">{label}:</span> '
            f'<span style="color:{C.TEXT_MED};">{safe}</span>'
        )
        sb = self._log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def resizeEvent(self, _ev):                        # noqa: N802
        r = QRectF(0, 0, self.width(), self.height())
        self._log.setGeometry(int(r.left() + 16), int(r.top() + 42),
                              int(r.width() - 32), int(r.height() - 52))

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.paint_frame(p)
        _title(p, "Conversation", r.left() + 18, r.top() + 32, 12)
        if self._placeholder:
            p.setFont(qf(10)); p.setPen(col(C.TEXT_DIM))
            p.drawText(QRectF(r.left() + 18, r.top() + 46, r.width() - 36, r.height() - 60),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       "Nothing yet \u2014 say hello, or type a command below.")
        p.end()


# ── quote cards with a procedural landscape ──────────────────────────────────
class QuoteCard(Card):
    def __init__(self, text: str, author: str, caption: str = "", variant: str = "sunrise", parent=None):
        super().__init__(parent, 16, 170)
        self.text, self.author, self.caption, self.variant = text, author, caption, variant

    def set_text(self, text: str) -> None:
        self.text = text
        self.update()

    def _landscape(self, p: QPainter, r: QRectF, sunrise: bool) -> None:
        p.save()
        clip = QPainterPath(); clip.addRoundedRect(r, 10, 10); p.setClipPath(clip)
        sky = QLinearGradient(r.topLeft(), r.bottomLeft())
        if sunrise:
            sky.setColorAt(0, col("#3a2f6b")); sky.setColorAt(0.55, col("#c4577a")); sky.setColorAt(0.85, col("#ffb454")); sky.setColorAt(1, col("#ffd27a"))
        else:
            sky.setColorAt(0, col("#0c2a6b")); sky.setColorAt(1, col("#123a8c"))
        p.fillRect(r, QBrush(sky))
        if sunrise:
            sun = QRadialGradient(QPointF(r.center().x(), r.bottom() - r.height() * 0.28), r.width() * 0.32)
            sun.setColorAt(0, col("#fff2c2", 255)); sun.setColorAt(0.25, col("#ffd27a", 200)); sun.setColorAt(1, col("#ffb454", 0))
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(sun)); p.drawRect(r)
        def ridge(base: float, amp: float, seed: float, color: str, alpha: int = 255):
            path = QPainterPath(); path.moveTo(r.left(), r.bottom())
            n = 26
            for i in range(n + 1):
                x = r.left() + r.width() * i / n
                y = r.bottom() - r.height() * base - amp * r.height() * (0.5 + 0.5 * math.sin(i * 0.55 + seed) * math.sin(i * 0.23 + seed * 1.7)) \
                    - amp * r.height() * 0.6 * abs(math.sin(i * 0.9 + seed))
                path.lineTo(x, y)
            path.lineTo(r.right(), r.bottom()); path.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(col(color, alpha)); p.drawPath(path)
        if sunrise:
            ridge(0.20, 0.26, 1.0, "#6a3f6e", 230); ridge(0.10, 0.20, 2.4, "#2a1f45")
        else:
            ridge(0.22, 0.34, 0.6, "#173f8f", 220); ridge(0.10, 0.22, 2.0, "#0b2350")
        p.restore()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.paint_frame(p)
        if self.variant == "sunrise":
            p.setFont(qf(9)); p.setPen(col(C.WHITE))
            p.drawText(QRectF(r.left() + 16, r.top() + 12, r.width() - 32, 48), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                       "\u201c" + self.text + "\u201d")
            p.setPen(col(C.TEXT_MED)); p.setFont(qf(8))
            p.drawText(QRectF(r.left() + 16, r.top() + 58, r.width() - 32, 16), Qt.AlignmentFlag.AlignRight, "\u2014 " + self.author)
            art = QRectF(r.left() + 12, r.top() + 78, r.width() - 24, max(20, r.height() - 78 - 40))
            self._landscape(p, art, True)
            p.setFont(qf(10, QFont.Weight.DemiBold)); p.setPen(col(C.WHITE))
            p.drawText(QPointF(r.left() + 16, r.bottom() - 16), self.caption)
            p.setPen(QPen(col("#ffb454"), 2)); p.drawLine(QPointF(r.left() + 16, r.bottom() - 8), QPointF(r.left() + 48, r.bottom() - 8))
        else:
            art = QRectF(r.left() + 10, r.top() + 10, r.width() * 0.42, r.height() - 20)
            self._landscape(p, art, False)
            p.setFont(qf(9)); p.setPen(col(C.WHITE))
            tx = art.right() + 14
            p.drawText(QRectF(tx, r.top() + 14, r.right() - tx - 14, r.height() - 44),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, "\u201c" + self.text + "\u201d")
            p.setFont(qf(8)); p.setPen(col(C.TEXT_MED))
            p.drawText(QRectF(tx, r.bottom() - 30, r.right() - tx - 14, 18), Qt.AlignmentFlag.AlignRight, "\u2014 " + self.author)
        p.end()


# ── input bar ────────────────────────────────────────────────────────────────
class InputBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 8, -1, -8)
        glow = QLinearGradient(r.topLeft(), r.topRight())
        glow.setColorAt(0, col("#2f7bff", 0)); glow.setColorAt(0.5, col("#2f7bff", 60)); glow.setColorAt(1, col("#2f7bff", 0))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(glow)); p.drawRoundedRect(r.adjusted(-6, -6, 6, 8), 34, 34)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, col("#0e2450", 235)); g.setColorAt(1, col("#071633", 235))
        p.setPen(QPen(col("#3f86ff", 190), 1.3)); p.setBrush(QBrush(g)); p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.end()


# ── header ───────────────────────────────────────────────────────────────────
class HeaderCard(Card):
    """Logo + title + tagline, decorative nav words, and a live clock / date."""

    def __init__(self, parent=None):
        super().__init__(parent, 18, 190)
        self.title = "Mira"
        self.tagline = "Your Personal AI Assistant"
        self.words = ("Think", "Assist", "Achieve")
        self.clock_text = "--:--"
        self.date_text = ""

    def set_title(self, title: str, tagline: str = "") -> None:
        self.title = title or "Mira"
        if tagline:
            self.tagline = tagline
        self.update()

    def set_clock(self, clock_text: str, date_text: str) -> None:
        self.clock_text, self.date_text = clock_text, date_text
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.paint_frame(p)
        logo = QRectF(r.left() + 16, r.center().y() - 18, 36, 36)
        LogoMark_paint(p, logo)
        tx = logo.right() + 12
        p.setFont(qf(15, QFont.Weight.Bold)); p.setPen(col(C.WHITE))
        p.drawText(QPointF(tx, r.center().y() - 2), self.title.upper())
        p.setFont(qf(8)); p.setPen(col(C.TEXT_DIM))
        p.drawText(QPointF(tx, r.center().y() + 14), self.tagline)

        p.setFont(qf(10, QFont.Weight.DemiBold))
        words_w = sum(QFontMetrics(p.font()).horizontalAdvance(w) for w in self.words) + 60
        cx = r.center().x() - words_w / 2
        for i, w in enumerate(self.words):
            p.setPen(col(C.TEXT_MED))
            p.drawText(QPointF(cx, r.center().y() + 4), w)
            cx += QFontMetrics(p.font()).horizontalAdvance(w) + 8
            if i < len(self.words) - 1:
                p.setPen(col("#5fb0ff")); p.drawText(QPointF(cx, r.center().y() + 4), "\u2022")
                cx += 24

        p.setFont(qf(13, QFont.Weight.Bold)); p.setPen(col(C.WHITE))
        clock_w = QFontMetrics(p.font()).horizontalAdvance(self.clock_text)
        rx = r.right() - 130
        p.drawText(QPointF(rx, r.center().y() - 2), self.clock_text)
        p.setFont(qf(8)); p.setPen(col(C.TEXT_DIM))
        p.drawText(QPointF(rx, r.center().y() + 14), self.date_text)
        p.end()


def LogoMark_paint(p: QPainter, r: QRectF) -> None:
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, col("#33a0ff")); g.setColorAt(1, col("#1450e0"))
    path = QPainterPath()
    w, h = r.width(), r.height()
    path.moveTo(r.left() + w * .18, r.top()); path.lineTo(r.right(), r.top()); path.lineTo(r.right() - w * .16, r.top() + h * .30)
    path.lineTo(r.left() + w * .44, r.top() + h * .30); path.lineTo(r.right() - w * .02, r.bottom() - h * .30)
    path.lineTo(r.left() + w * .02, r.bottom() - h * .30); path.lineTo(r.left() + w * .18, r.top())
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(g)); p.drawPath(path)
    path2 = QPainterPath()
    path2.moveTo(r.left(), r.bottom()); path2.lineTo(r.right() - w * .30, r.bottom() - h * .30); path2.lineTo(r.right(), r.bottom() - h * .30)
    path2.lineTo(r.right() - w * .16, r.bottom()); path2.closeSubpath()
    p.drawPath(path2)


# ── nav column ───────────────────────────────────────────────────────────────
class NavCard(Card):
    """Background for the sidebar nav; the NavButtons are its children."""
    pass


# ── small utilities ──────────────────────────────────────────────────────────
class StatusBadge(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = "Online"
        self.detail = "Always here for you"
        self.color = "#2ee6a6"

    def set_state(self, state: str, detail: str, color: str) -> None:
        if (state, detail, color) != (self.state, self.detail, self.color):
            self.state, self.detail, self.color = state, detail, color
            self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        c = QPointF(r.left() + 14, r.center().y() - 6)
        halo = QRadialGradient(c, 10); halo.setColorAt(0, col(self.color, 120)); halo.setColorAt(1, col(self.color, 0))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(halo)); p.drawEllipse(c, 10, 10)
        p.setBrush(col(self.color)); p.drawEllipse(c, 5, 5)
        p.setFont(qf(11, QFont.Weight.DemiBold)); p.setPen(col(C.WHITE))
        p.drawText(QPointF(r.left() + 32, r.center().y() - 2), self.state)
        p.setFont(qf(8)); p.setPen(col(C.TEXT_DIM))
        p.drawText(QPointF(r.left() + 32, r.center().y() + 14), self.detail)
        p.end()


class LogoMark(QWidget):
    """A stylised Z monogram."""

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        LogoMark_paint(p, QRectF(self.rect()).adjusted(2, 2, -2, -2))
        p.end()


class Toast(QLabel):
    """A brief floating message (errors, confirmations)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.hide()
        from PyQt6.QtCore import QTimer
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_text(self, text: str, kind: str = "info", ms: int = 6000) -> None:
        colr = {"error": "#ff6b7a", "ok": "#2ee6a6"}.get(kind, "#5fb0ff")
        self.setStyleSheet(f"QLabel {{ background: rgba(8,20,44,235); color: {C.WHITE}; border: 1px solid {colr}; "
                           f"border-radius: 14px; padding: 10px 18px; }}")
        self.setFont(qf(9))
        self.setText(text)
        w = min(560, max(240, QFontMetrics(self.font()).horizontalAdvance(text) + 60))
        self.setFixedWidth(w)
        self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(ms)
