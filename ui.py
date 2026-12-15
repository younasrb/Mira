from __future__ import annotations

import json
import math
import os
import platform
import random
import re
import shutil
import subprocess

from core import mira_ui
import sys
import threading
import time
from pathlib import Path

import psutil

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}

from PyQt6.QtCore import (
    QEasingCurve, QEvent, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QFontMetrics, QTextBlockFormat, QTextCharFormat, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QStackedWidget, QButtonGroup, QDialog, QPlainTextEdit, QListWidget, QListWidgetItem, QTextEdit, QVBoxLayout, QWidget, QProgressBar,
)

try:
    from core.avatar import HoloAvatar
except Exception:      # pragma: no cover — HUD must never die over cosmetics
    HoloAvatar = None

try:
    from core.photo_avatar import PhotoAvatar, is_available as _photo_available
except Exception:      # pragma: no cover -- the photo avatar is optional
    PhotoAvatar = None

    def _photo_available() -> bool:
        return False

try:
    from core.web_avatar import (WebAvatar, StageView, WEB_OK, WEB_INSTALL_HINT,
                                 stage_available as _stage_available, stage_ready as _stage_ready,
                                 glb_path as _glb_path,
                                 save_frame as _save_stage_frame, load_frame as _load_stage_frame)
except Exception:      # pragma: no cover -- 3D avatars are optional
    WebAvatar = StageView = None
    WEB_OK = False
    WEB_INSTALL_HINT = 'pip install "PyQt6-WebEngine>=6.6,<7"'

    def _stage_available() -> bool:
        return False

    def _stage_ready() -> bool:
        return False

    def _glb_path():
        return Path('assets/avatar3d/avatar.glb')

    def _save_stage_frame(_d) -> None:
        return None

    def _load_stage_frame() -> dict:
        return {'zoom': 1.0, 'offsetY': 0.0}


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent

BASE_DIR   = _base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"

try:
    from memory.config_manager import DEFAULT_ASSISTANT_NAME as _DEFAULT_NAME
    from memory.config_manager import DEFAULT_USER_NAME as _DEFAULT_USER
except Exception:      # pragma: no cover
    _DEFAULT_NAME = "Mira"
    _DEFAULT_USER = "Muhammad Younas"


def _read_full_config() -> dict:
    """Read api_keys.json config dict. Returns {} on any error."""
    try:
        return json.loads(API_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


# Single source of truth for the release name — the window title, the header
# badge and the readme must never disagree again.
APP_VERSION  = "MIRA"
APP_PROTOCOL = APP_VERSION.split()[-1]

_DEFAULT_W, _DEFAULT_H = 980, 700
_MIN_W,     _MIN_H     = 820, 580
_LEFT_W  = 148
_RIGHT_W = 340

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"


class C:
    BG        = "#00060a"
    PANEL     = "#010d14"
    PANEL2    = "#010f18"
    BORDER    = "#0d3347"
    BORDER_B  = "#1a5c7a"
    BORDER_A  = "#0f4060"
    PRI       = "#00d4ff"
    PRI_DIM   = "#007a99"
    PRI_GHO   = "#001f2e"
    ACC       = "#ff6b00"
    ACC2      = "#ffcc00"
    GREEN     = "#00ff88"
    GREEN_D   = "#00aa55"
    RED       = "#ff3355"
    MUTED_C   = "#ff3366"
    TEXT      = "#8ffcff"
    TEXT_DIM  = "#3a8a9a"
    TEXT_MED  = "#5ab8cc"
    WHITE     = "#d8f8ff"
    DARK      = "#000d14"
    BAR_BG    = "#011520"


# ── Visual theme ─────────────────────────────────────────────────────────────
# "pro"     (default) the refined dark interface: neutral slate, one accent colour,
#           a clean sans-serif, rounded cards and no HUD decoration.
# "classic" the original cyan sci-fi HUD, kept exactly as it was.
# Switch from ⚙ → THEME, set MARK_UI_THEME=classic, or put "ui_theme": "classic"
# in config/api_keys.json. Takes effect on the next launch.
def _read_theme() -> str:
    v = os.environ.get("MARK_UI_THEME", "").strip().lower()
    if not v:
        try:
            v = str(json.loads(API_FILE.read_text(encoding="utf-8"))
                    .get("ui_theme", "")).strip().lower()
        except Exception:
            v = ""
    return v if v in ("classic", "pro", "glass", "mira") else "mira"


THEME = _read_theme()
PRO   = THEME != "classic"          # glass and pro share the modern palette + fonts
GLASS = THEME in ("glass", "mira")  # both are full-screen-stage layouts
MIRA = THEME == "mira"             # the MIRA dashboard chrome over the Glass stage
_THEME_NAMES = {"mira": "Mira", "glass": "Glass", "pro": "Professional", "classic": "Classic"}


def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(a: str, b: str, t: float) -> str:
    """Blend colour a towards colour b by t (0..1)."""
    ra, rb = _hex_rgb(a), _hex_rgb(b)
    return "#{:02x}{:02x}{:02x}".format(
        *(int(round(x * (1 - t) + y * t)) for x, y in zip(ra, rb)))


def _sty(kind: str = "dim", center: bool = False, radius: int = 10) -> str:
    """One place for every settings-button look, so the whole panel is consistent.
    kinds: dim (normal row), off / on (a switch), pri (main action), choice (pick one
    of two things), nav (sidebar item; shows the accent while checked)."""
    al = "center" if center else "left"
    surf, surf_h = _mix(C.PANEL, C.TEXT, 0.045), _mix(C.PANEL, C.TEXT, 0.10)
    if kind == "nav":
        return f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED}; border: none;
                border-radius: {radius}px; text-align: left; padding: 0 14px; }}
            QPushButton:hover {{ background: {surf}; color: {C.TEXT}; }}
            QPushButton:checked {{ background: {_mix(C.PANEL, C.PRI, 0.18)}; color: {C.PRI}; }}"""
    look = {
        "dim":    (surf, C.TEXT_MED, C.BORDER, surf_h, C.TEXT, C.BORDER_B),
        "off":    (surf, C.TEXT_MED, C.BORDER, surf_h, C.TEXT, C.BORDER_B),
        "pri":    (_mix(C.PANEL, C.PRI, 0.16), C.PRI, _mix(C.BORDER, C.PRI, 0.55),
                   _mix(C.PANEL, C.PRI, 0.28), C.WHITE, C.PRI),
        "on":     (_mix(C.PANEL, C.GREEN, 0.13), C.GREEN, _mix(C.BORDER, C.GREEN, 0.55),
                   _mix(C.PANEL, C.GREEN, 0.22), C.GREEN, C.GREEN),
        "choice": (_mix(C.PANEL, C.PRI, 0.08), C.TEXT, C.BORDER_A,
                   _mix(C.PANEL, C.PRI, 0.16), C.WHITE, C.BORDER_B),
    }
    bg, fg, bd, hbg, hfg, hbd = look.get(kind, look["dim"])
    return f"""
        QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {bd};
            border-radius: {radius}px; text-align: {al}; padding: 0 14px; }}
        QPushButton:hover {{ background: {hbg}; color: {hfg}; border-color: {hbd}; }}
        QPushButton:disabled {{ color: {C.TEXT_DIM}; }}"""


_PRO_PALETTE = {
    "BG": "#0d1015",   "DARK": "#111419",  "PANEL": "#161a21", "PANEL2": "#1a1f28",
    "BAR_BG": "#262c38",
    "BORDER": "#262c37", "BORDER_A": "#2d3441", "BORDER_B": "#3b4455",
    "PRI": "#4f8cff",
    "TEXT": "#e8ebf1", "TEXT_MED": "#a4acbb", "TEXT_DIM": "#6c7587", "WHITE": "#f6f8fb",
    "ACC": "#f5a524", "ACC2": "#a78bfa",
    "GREEN": "#34d399", "GREEN_D": "#10b981", "RED": "#f87171", "MUTED_C": "#fb7185",
}


def _apply_pro_accent(accent_hex: str) -> bool:
    """Pro theme: only the accent family follows the picker; neutrals stay put."""
    C.PRI     = accent_hex
    C.PRI_DIM = _mix(accent_hex, C.TEXT, 0.25)
    C.PRI_GHO = _mix(accent_hex, C.PANEL, 0.86)
    return True


if PRO:
    for _k, _v in _PRO_PALETTE.items():
        setattr(C, _k, _v)
    _apply_pro_accent(C.PRI)
    _DEFAULT_W, _DEFAULT_H = 1180, 780
    _MIN_W,     _MIN_H     = 940, 620
    _LEFT_W,    _RIGHT_W   = 184, 372
    _SETUP_SIZE = (500, 440)
    _HEADER_H   = 60
else:
    _SETUP_SIZE = (460, 390)
    _HEADER_H   = 54

if GLASS:
    _DEFAULT_W, _DEFAULT_H = 1360, 840
    _MIN_W,     _MIN_H     = 1040, 680
    _LEFT_W,    _RIGHT_W   = 200, 352
    if MIRA:
        _DEFAULT_W, _DEFAULT_H = 1500, 900
        _MIN_W,     _MIN_H     = 1180, 720
    _HEADER_H   = 56


def _glass_css(name: str, radius: int = 18, alpha: float = 0.62) -> str:
    """A translucent floating card (the glass look)."""
    return (f"QWidget#{name} {{ background: rgba(14,18,25,{alpha}); "
            f"border: 1px solid rgba(255,255,255,0.10); border-radius: {radius}px; }}")


def _disp_name(name: str) -> str:
    """How the assistant's name is shown in the title."""
    name = (name or _DEFAULT_NAME).strip()
    if PRO:
        return name.title() if name.isupper() else name
    return name.upper()


# -- fonts -------------------------------------------------------------------
_FONT_CACHE: dict = {}


def _font_family() -> str:
    if not PRO:
        return "Courier New"
    f = _FONT_CACHE.get("family")
    if f:
        return f
    pref = {"Windows": ["Segoe UI Variable Text", "Segoe UI"],
            "Darwin":  ["Helvetica Neue"]}.get(_OS, [])
    pref += ["Inter", "Segoe UI", "Noto Sans", "Ubuntu", "Cantarell", "Roboto",
             "Helvetica Neue", "DejaVu Sans", "Arial"]
    try:
        have = set(QFontDatabase.families())
    except Exception:
        have = set()
    f = next((n for n in pref if n in have), "Sans Serif")
    _FONT_CACHE["family"] = f
    return f


def _qf(size, weight=None) -> QFont:
    """Every font in the app comes from here so the theme controls typography."""
    if not PRO:
        return (QFont("Courier New", size) if weight is None
                else QFont("Courier New", size, weight))
    # A proportional sans reads smaller than Courier at the same point size.
    sz = int(round(size + 1)) if size <= 10 else int(round(size))
    if weight == QFont.Weight.Bold:
        weight = QFont.Weight.DemiBold
    fam = _font_family()
    return QFont(fam, sz) if weight is None else QFont(fam, sz, weight)


# -- text: the classic labels are "◈  UPPERCASE WITH A GLYPH"; the pro theme
#    shows them as plain sentence case without changing any call site ---------
_GLYPH_LEAD = re.compile(r"^[^\w\s\[\(<\"']+\s+(?=\S)")
_KEEP_CAPS = {"AI", "API", "OS", "PDF", "PIN", "QR", "UI", "HUD", "TLS", "URL",
              "LLM", "CPU", "GPU", "RAM", "WIFI", "TTS", "STT", "USB"}


def _sentence_case(t: str) -> str:
    out, first = [], True
    for w in re.split(r"(\s+)", t):
        if not w or w.isspace():
            out.append(w)
            continue
        bare = w.strip("[](){}.,:;!?…")
        if not any(c.isalpha() for c in bare):
            out.append(w)
            continue
        if w.startswith("[") and w.endswith("]"):
            out.append(w if any(c.isdigit() for c in bare) else "[" + bare.capitalize() + "]")
        elif bare in _KEEP_CAPS or any(c.isdigit() for c in bare):
            out.append(w)
        elif first:
            out.append(w.capitalize())
        else:
            out.append(w.lower())
        first = False
    return re.sub(r"[ \t]+", " ", "".join(out))


def _pro_text(t, button: bool):
    if not PRO or not isinstance(t, str) or not t or t[0] == "<":
        return t
    s0 = t.strip()
    m = _GLYPH_LEAD.match(s0)
    led = bool(m)
    if m:
        s0 = s0[m.end():]
    core = re.sub(r"\[[^\]]*\]", "", s0)          # ignore [F11] / [ESC] hints
    letters = [c for c in core if c.isalpha()]
    if letters and all(c.isupper() for c in letters) and len(letters) >= 3 \
            and (led or button) and not any(c.isdigit() for c in core):
        return _sentence_case(s0)
    return s0 if led else t


# -- CSS: remap the classic hard-coded dark-cyan literals onto the pro palette --
def _pro_css(ss: str) -> str:
    if not ss:
        return ss
    lit = {
        "#000d12": C.PANEL2, "#000d14": C.PANEL2, "#00060a": C.BG, "#000308": C.BG,
        "#001a08": "#13261f", "#002010": "#193329", "#00140a": "#13261f",
        "#001f10": "#193329", "#00ff88": C.GREEN,
        "#140008": "#2a1519", "#200010": "#361b21", "#300018": "#43222a",
        "#140006": "#2a1519", "#ff6688": C.RED, "#ff6b6b": C.RED,
        "#00091a": "#171e30", "#001a22": "#0b1224", "#1a1400": "#231a05",
        "#001a0d": "#0a1f17",
    }
    for old, new in lit.items():
        if old in ss:
            ss = ss.replace(old, new)
    r, g, b = _hex_rgb(C.PANEL)
    ss = re.sub(
        r"rgba\(\s*0\s*,\s*(?:4|6|8)\s*,\s*(?:10|12|14)\s*,\s*([0-9.]+)\s*\)",
        lambda m: f"rgba({r},{g},{b},{m.group(1)})", ss)
    ss = re.sub(r"rgba\(\s*14\s*,\s*3\s*,\s*0\s*,\s*([0-9.]+)\s*\)",
                lambda m: f"rgba(34,26,14,{m.group(1)})", ss)
    radius = {2: 8, 3: 12, 4: 12, 6: 16} if GLASS else {2: 6, 3: 7, 4: 8, 6: 12}
    ss = re.sub(r"border-radius:\s*(\d+)px",
                lambda m: f"border-radius: {radius.get(int(m.group(1)), int(m.group(1)))}px", ss)
    return ss


if PRO:
    from PyQt6.QtWidgets import QLabel as _QtLabel, QPushButton as _QtPushButton

    class QLabel(_QtLabel):                       # noqa: N801 -- deliberate shadow
        def __init__(self, *a, **k):
            if a and isinstance(a[0], str):
                a = (_pro_text(a[0], False),) + a[1:]
            super().__init__(*a, **k)

        def setText(self, t):
            super().setText(_pro_text(t, False))

    class QPushButton(_QtPushButton):             # noqa: N801 -- deliberate shadow
        def __init__(self, *a, **k):
            if a and isinstance(a[0], str):
                a = (_pro_text(a[0], True),) + a[1:]
            super().__init__(*a, **k)

        def setText(self, t):
            super().setText(_pro_text(t, True))

    _orig_set_stylesheet = QWidget.setStyleSheet

    def _pro_set_stylesheet(self, ss):
        _orig_set_stylesheet(self, _pro_css(ss) if isinstance(ss, str) else ss)

    QWidget.setStyleSheet = _pro_set_stylesheet


# Keys tied to the accent colour — status colours (ACC, GREEN, RED…) stay fixed
_HUE_LINKED = (
    "BG", "PANEL", "PANEL2", "BORDER", "BORDER_B", "BORDER_A",
    "PRI", "PRI_DIM", "PRI_GHO", "TEXT", "TEXT_DIM", "TEXT_MED",
    "WHITE", "DARK", "BAR_BG",
)
_PALETTE_DEFAULTS: dict[str, str] = {k: getattr(C, k) for k in _HUE_LINKED}

DEFAULT_UI_COLOR = _PALETTE_DEFAULTS["PRI"]


def apply_ui_accent(accent_hex: str) -> bool:
    """
    Re-derives the whole teal-family palette from the chosen accent colour
    (hue shift — brightness/saturation ratios are preserved, design stays intact).
    Painted elements (HUD, waveform, metrics) pick up the new colour on the next
    frame; stylesheet-based panels pick it up when they are rebuilt.
    """
    import colorsys

    accent_hex = (accent_hex or "").strip().lower()
    if not (accent_hex.startswith("#") and len(accent_hex) == 7):
        return False
    try:
        int(accent_hex[1:], 16)
    except ValueError:
        return False

    if PRO:
        return _apply_pro_accent(accent_hex)

    def _hsv(h: str) -> tuple[float, float, float]:
        r = int(h[1:3], 16) / 255
        g = int(h[3:5], 16) / 255
        b = int(h[5:7], 16) / 255
        return colorsys.rgb_to_hsv(r, g, b)

    base_h            = _hsv(_PALETTE_DEFAULTS["PRI"])[0]
    acc_h, acc_s, _av = _hsv(accent_hex)
    dh   = acc_h - base_h
    grey = acc_s < 0.08   # near-grey accent → the whole theme is desaturated

    for key, hex0 in _PALETTE_DEFAULTS.items():
        h, s, v = _hsv(hex0)
        if grey:
            s *= 0.15
        r, g, b = colorsys.hsv_to_rgb((h + dh) % 1.0, s, v)
        setattr(C, key, "#{:02x}{:02x}{:02x}".format(
            int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5)))
    return True


def current_palette() -> dict[str, str]:
    """A snapshot of the accent-linked colours currently on class C."""
    return {k: getattr(C, k) for k in _HUE_LINKED}


def retheme_all_widgets(old: dict[str, str], new: dict[str, str]) -> None:
    """
    LIVE full theme change. Replaces the old palette colours with the new ones
    in EVERY widget's stylesheet across the app and repaints them. This way the
    colour change applies INSTANTLY across the whole interface — panels, buttons,
    borders included — not just the painted elements. No restart needed.
    """
    mapping = {old[k].lower(): new[k].lower()
               for k in old if old[k].lower() != new.get(k, old[k]).lower()}
    if not mapping:
        return
    app = QApplication.instance()
    if app is None:
        return
    for w in app.allWidgets():
        try:
            ss = w.styleSheet()
            if ss:
                s2 = ss
                for o, n in mapping.items():
                    if o in s2:
                        s2 = s2.replace(o, n)
                if s2 != ss:
                    w.setStyleSheet(s2)
            w.update()
        except Exception:
            pass


def qcol(h: str, a: int = 255) -> QColor:
    c = QColor(h); c.setAlpha(a); return c


# ── Windows GPU via NVML DLL (no subprocess, no console window) ──────────────
_nvml_lib: object = None   # cached ctypes DLL
_nvml_ok:  object = None   # None=untested, True=works, False=unavailable


def _nvml_gpu_windows() -> float:
    """Return NVIDIA GPU utilisation % using nvml.dll directly — zero subprocess."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return -1.0
    try:
        import ctypes

        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        if _nvml_lib is None:
            for dll_name in ("nvml", r"C:\Windows\System32\nvml.dll"):
                try:
                    lib = ctypes.WinDLL(dll_name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue

        if _nvml_lib is None:
            import pynvml  # type: ignore
            pynvml.nvmlInit()
            h = pynvml.nvmlDeviceGetHandleByIndex(0)
            _nvml_ok = True
            return float(pynvml.nvmlDeviceGetUtilizationRates(h).gpu)

        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        util = _Util()
        _nvml_lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(util))
        _nvml_ok = True
        return float(util.gpu)
    except Exception:
        _nvml_ok = False
        return -1.0


class _SysMetrics:
    def __init__(self):
        self.cpu  = 0.0
        self.mem  = 0.0
        self.net  = 0.0   
        self.gpu  = -1.0  
        self.tmp  = -1.0  
        self._lock = threading.Lock()
        self._last_net = psutil.net_io_counters()
        self._last_net_t = time.time()
        self._running = True
        # Probe caches — GPU (NVML) and temperature (WMI) are the expensive
        # queries; initialise their handles once and reuse them instead of
        # rebuilding a connection on every poll.
        self._slow_tick = 0            # gpu/temp refreshed every 3rd cycle
        self._pynvml    = None         # cached pynvml module + device handle
        self._pynvml_h  = None
        self._pynvml_ok = None         # None=untested, False=unavailable here
        self._nv_unix   = None         # cached (lib, dev) for Linux/macOS NVML
        self._wmi_conn  = None         # cached WMI connection (creating one is slow)
        self._wmi_ok    = None         # None=untested, False=unavailable here
        t = threading.Thread(target=self._loop, daemon=True)
        t.start()

    def _loop(self):
        while self._running:
            try:
                self._update()
            except Exception:
                pass
            time.sleep(2.0)

    def _update(self):
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent

        nc  = psutil.net_io_counters()
        now = time.time()
        dt  = now - self._last_net_t
        if dt > 0:
            sent = (nc.bytes_sent - self._last_net.bytes_sent) / dt
            recv = (nc.bytes_recv - self._last_net.bytes_recv) / dt
            net  = (sent + recv) / (1024 * 1024)
        else:
            net = 0.0
        self._last_net   = nc
        self._last_net_t = now

        # GPU and temperature change slowly and are the most expensive probes
        # (NVML / WMI) — refresh them every 3rd cycle (~6 s) instead of every
        # cycle, reusing the previous reading in between.
        self._slow_tick = (self._slow_tick + 1) % 3
        if self._slow_tick == 1:
            gpu = self._get_gpu()
            tmp = self._get_temp()
        else:
            gpu = self.gpu
            tmp = self.tmp

        with self._lock:
            self.cpu = cpu
            self.mem = mem
            self.net = net
            self.gpu = gpu
            self.tmp = tmp

    def _get_gpu(self) -> float:
        # pynvml — subprocess-free; initialise once and reuse the handle.
        # Re-initialising NVML on every poll is slow, so cache it and stop
        # retrying pynvml entirely once it proves unavailable here.
        if self._pynvml_ok is not False:
            try:
                if self._pynvml_h is None:
                    import pynvml  # type: ignore
                    pynvml.nvmlInit()
                    self._pynvml    = pynvml
                    self._pynvml_h  = pynvml.nvmlDeviceGetHandleByIndex(0)
                    self._pynvml_ok = True
                return float(self._pynvml.nvmlDeviceGetUtilizationRates(self._pynvml_h).gpu)
            except Exception:
                self._pynvml_ok = False

        # Windows: nvml.dll via ctypes (already cached in _nvml_gpu_windows)
        if _OS == "Windows":
            return _nvml_gpu_windows()

        # Linux / macOS: libnvidia-ml shared lib via ctypes — init once, reuse
        try:
            import ctypes

            class _Util(ctypes.Structure):
                _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

            if self._nv_unix is None:
                _lib = "libnvidia-ml.so.1" if _OS == "Linux" else "libnvidia-ml.dylib"
                nv = ctypes.CDLL(_lib)
                nv.nvmlInit_v2()
                dev = ctypes.c_void_p()
                nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
                self._nv_unix = (nv, dev)

            nv, dev = self._nv_unix
            u = _Util()
            nv.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
            return float(u.gpu)
        except Exception:
            pass

        return -1.0   # N/A — zero subprocess on all platforms

    def _get_temp(self) -> float:
        # psutil — works on Linux; occasionally Windows with driver support
        try:
            temps = psutil.sensors_temperatures()
            for name in ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                         "cpu-thermal", "zenpower", "it8688"]:
                if name in temps and temps[name]:
                    return temps[name][0].current
            for entries in temps.values():
                if entries:
                    return entries[0].current
        except Exception:
            pass

        # Windows: wmi module (pure Python COM, zero subprocess). Reuse a single
        # connection — building a fresh wmi.WMI() on every poll spins up a COM
        # connection each time and is very slow. Give up after one failure.
        if _OS == "Windows" and self._wmi_ok is not False:
            try:
                if self._wmi_conn is None:
                    import wmi  # type: ignore
                    self._wmi_conn = wmi.WMI(namespace="root/wmi")
                tz = self._wmi_conn.MSAcpi_ThermalZoneTemperature()
                if tz:
                    return (tz[0].CurrentTemperature / 10.0) - 273.15
            except Exception:
                self._wmi_ok   = False
                self._wmi_conn = None

        return -1.0   # N/A — zero subprocess on all platforms

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "cpu": self.cpu,
                "mem": self.mem,
                "net": self.net,
                "gpu": self.gpu,
                "tmp": self.tmp,
            }


_metrics = _SysMetrics()

def _avatar_kind_of(a) -> str:
    if WebAvatar is not None and isinstance(a, WebAvatar):
        return "3d"
    if PhotoAvatar is not None and isinstance(a, PhotoAvatar):
        return "photo"
    return "hologram"


def _stage_can_run() -> bool:
    """True when the 3D stage can be shown at all: a custom GLB, or -- in the MIRA theme --
    the built-in male/female character, which needs no file."""
    if not (GLASS and WebAvatar is not None):
        return False
    return _stage_available() or (MIRA and _stage_ready())


def _character_gender() -> str:
    try:
        from memory.config_manager import get_voice, voice_gender
        return voice_gender(get_voice())
    except Exception:
        return "male"


def _make_avatar(kind: str = ""):
    """3D character (custom GLB, or the built-in one in the MIRA theme) > photo > hologram.
    An explicit choice is honoured when it can be built; anything that can't falls through."""
    kind = (kind or "").strip().lower()
    if kind in ("", "3d") and _stage_can_run():
        try:
            return WebAvatar()
        except Exception:
            pass
    if kind != "hologram" and PhotoAvatar is not None and _photo_available():
        try:
            return PhotoAvatar()
        except Exception:
            pass
    if HoloAvatar is not None:
        try:
            return HoloAvatar()
        except Exception:
            return None
    return None


def _mira_pick_icon(text: str) -> str:
    low = (text or "").lower()
    if "weather" in low or "mausam" in low or "temperature" in low:
        return "cloudsun"
    if "remind" in low or "yaad" in low or "alarm" in low:
        return "calendar"
    if "youtube" in low:
        return "play"
    if "file" in low or "document" in low:
        return "folder"
    return "chat"


class HudCanvas(QWidget):
    def __init__(self, face_path: str, assistant_name: str = "J.A.R.V.I.S", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted    = False
        self.speaking = False
        self.state    = "INITIALISING"
        self._assistant_name = assistant_name

        # The holographic head that fills the HUD. If it could not be imported
        # we fall back to the old glowing core so the panel is never empty.
        self._avatar = _make_avatar(_read_full_config().get("avatar", ""))
        self._stage = None            # the 3D web stage sitting under this canvas (Glass theme)
        self.top_reserved = 0         # px covered by floating panels (Glass theme)
        self.bottom_reserved = 0

        # Which centrepiece to draw. Read once here and changed live by the
        # settings toggle; the avatar object is kept either way so switching
        # back is instant and costs no reload.
        try:
            from memory.config_manager import get_hud_style
            self.hud_style = get_hud_style()
        except Exception:
            self.hud_style = "face"
        self._core_phase = 0.0

        self._tick       = 0
        self._scale      = 1.0
        self._tgt_scale  = 1.0
        self._halo       = 55.0
        self._tgt_halo   = 55.0
        self._last_t     = time.time()
        self._step_t     = time.time()
        self._blink      = True
        self._blink_tick = 0

        # Rescaled-face cache: the smooth rescale is expensive, so we keep the
        # last result and only rebuild it when the (quantised) size changes.

        # Static grid-dot layer, pre-rendered once per size/theme into a pixmap
        # so paintEvent blits it in one call instead of thousands of drawPoint()s.
        self._grid_cache: QPixmap | None = None
        self._grid_key = None
        # Repaint throttle counter (idle frames drop to ~20 Hz — see _step()).
        self._paint_tick = 0

        # Live audio reactivity: _live_amp is written from the audio threads
        # (0.0–1.0), _amp_disp is the smoothed value the paint code reads.
        self._live_amp  = 0.0
        self._amp_disp  = 0.0
        # (frames, start_time, hop) posted by the playback thread — see
        # push_visemes(). None means "no schedule; use the plain level".
        self._visemes = None
        self._vis_i = None        # first schedule frame not yet handed to the mouth
        self._base_scale = 1.0    # slow "breathing" target; amp is added per-frame
        self._base_halo  = 55.0

        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(16)

    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        """Ask the avatar to look somewhere for a moment (see HoloAvatar.glance)."""
        try:
            if self._avatar is not None:
                self._avatar.glance(dx, dy, hold)
        except Exception:
            pass

    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: hand over a schedule of (level, openness, width) frames.

        The playback thread writes up to 200 ms of audio in one go, so a single
        averaged level would only move the mouth five times a second — enough to
        flap, nowhere near enough to articulate. It instead posts the whole
        slice's worth of 20 ms frames here and `_step()` plays them out against
        the wall clock, in step with the audio going to the speakers.

        `at` is the wall-clock time this batch will *begin to sound*, which the
        caller tracks as a playback cursor. It is not the time of the call, and
        the difference is the whole point: `stream.write` returns once the buffer
        accepts the samples, so consecutive batches are handed over far faster
        than they play. Anchoring each one to "now" made every batch start while
        its predecessor was still sounding, so each schedule replaced the last
        after a couple of frames and the mouth only ever played the opening
        instant of every 200 ms — the reason it did not match the words.

        Successive batches are therefore *appended* into one continuous
        timeline, not swapped in. A paragraph is one schedule; the mouth stops
        falling into a gap at every chunk boundary and having to climb back out.
        """
        try:
            if not frames:
                return
            hop = max(1e-3, float(hop))
            at = float(at)
            new = list(frames)
            cur = self._visemes
            if cur is not None:
                old, t0, ohop = cur
                if abs(ohop - hop) < 1e-6:
                    # Where in the existing timeline does this batch land?
                    i = int(round((at - t0) / hop))
                    if 0 <= i <= len(old) + 1:
                        # Continues (or slightly overlaps) what is already
                        # queued: extend rather than restart. Drop whatever has
                        # already been played so the list cannot grow without
                        # bound over a long reply.
                        merged = old[:i] + new
                        played = int((time.time() - t0) / hop) - 2
                        if played > 60:
                            merged = merged[played:]
                            t0 += played * hop
                            if self._vis_i is not None:
                                self._vis_i = max(0, self._vis_i - played)
                        self._visemes = (merged, t0, hop)
                        return
            self._visemes = (new, at, hop)
            self._vis_i = None
        except Exception:
            pass

    def set_audio_level(self, level: float) -> None:
        """Thread-safe entry point for the audio threads. Stores the louder of
        the incoming level and the current value so brief gaps between chunks
        don't make the waveform stutter; _step() decays it back down."""
        try:
            lv = float(level)
        except (TypeError, ValueError):
            return
        if lv < 0.0:
            lv = 0.0
        elif lv > 1.0:
            lv = 1.0
        if lv > self._live_amp:
            self._live_amp = lv

    def set_avatar_kind(self, kind: str) -> None:
        """Swap between the 3D character, the photo and the hologram, live."""
        self._avatar = _make_avatar(kind)
        self._sync_transparency()

    def set_stage(self, view) -> None:
        self._stage = view
        self._sync_transparency()

    def _stage_active(self) -> bool:
        return (self._stage is not None and getattr(self._avatar, "IS_3D", False)
                and self.hud_style == "face")

    def _sync_transparency(self) -> None:
        """With a 3D stage underneath this canvas only draws the status pill and
        waveform, lets the mouse through to the stage, and is see-through."""
        on = self._stage_active()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, not on)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, on)
        self.update()

    def _state_accent(self) -> str:
        if self.muted:
            return C.MUTED_C
        if self.speaking:
            return C.PRI
        if self.state in ("THINKING", "PROCESSING"):
            return C.ACC2
        if self.state == "LISTENING":
            return C.GREEN
        return C.PRI

    def _status_y(self) -> float:
        W, H = self.width(), self.height()
        return min(H / 2 + min(W, H) * 0.40, H - 84 - self.bottom_reserved)

    def _request_paint(self) -> None:
        if self._stage_active():                       # only the pill + waveform change
            W = self.width()
            self.update(QRect(int(W / 2 - 170), int(self._status_y() - 6), 340, 84))
        else:
            self.update()

    def _make_grid(self, W: int, H: int) -> QPixmap:
        """Pre-render the static grid-dot background into a transparent pixmap so
        paintEvent can blit it once per frame instead of running a nested
        drawPoint() loop across the whole widget every 16 ms."""
        pm = QPixmap(max(1, W), max(1, H))
        pm.fill(Qt.GlobalColor.transparent)
        gp = QPainter(pm)
        gp.setPen(QPen(qcol(C.PRI_GHO), 1))
        for x in range(0, W, 48):
            for y in range(0, H, 48):
                gp.drawPoint(x, y)
        gp.end()
        return pm

    def _step(self):
        self._tick += 1
        now = time.time()

        # ── Live audio reactivity ────────────────────────────────────────────
        # A viseme schedule, if one is playing, gives both the level and the
        # mouth shape for this exact instant; otherwise fall back to the peak
        # level the audio threads pushed in.
        v_open = v_wide = v_level = None
        v_seq = None
        sched = self._visemes
        if sched is not None:
            frames, t0, hop = sched
            i = int((now - t0) / hop)
            if 0 <= i < len(frames):
                # Hand over *every* frame since the last tick, not just the one
                # under the cursor. This timer runs at 60 Hz but the paint is
                # throttled and the machine may be busy, so a tick can span two
                # or three 20 ms frames — and a consonant closure is only two
                # frames long. Sampling one and discarding the rest is how the
                # closures between words went missing.
                j = self._vis_i if self._vis_i is not None else i
                v_seq = frames[max(0, j):i + 1]
                self._vis_i = max(j, i + 1)
                v_level, v_open, v_wide = frames[i]
                if v_seq:
                    peak = max(f[0] for f in v_seq)
                    if peak > self._live_amp:
                        self._live_amp = peak
            elif i >= len(frames):
                self._visemes = None        # schedule spent
                self._vis_i = None

        # Audio threads push peaks into _live_amp; decay it toward silence so
        # gaps between chunks fade out instead of freezing, then smooth it.
        self._live_amp *= 0.86
        self._amp_disp += (self._live_amp - self._amp_disp) * 0.45
        amp = self._amp_disp

        # The avatar animates off the very same smoothed level the waveform
        # uses — one audio source, so the mouth can never drift out of sync.
        dt = now - self._step_t
        self._step_t = now
        # Integrated, not derived from absolute time: multiplying wall-clock by
        # a rate that changes with state jumps the rings the instant MIRA
        # starts talking. Same lesson the head's sway taught.
        self._core_phase += min(0.10, max(0.0, dt))

        if self._avatar is not None and self.hud_style == "face":
            self._avatar.step(dt, amp, speaking=self.speaking,
                              muted=self.muted, state=self.state,
                              v_open=v_open, v_wide=v_wide or 0.0,
                              v_level=v_level, v_seq=v_seq,
                              v_hop=(sched[2] if sched is not None else 0.02))
            if self._stage is not None and getattr(self._avatar, "IS_3D", False):
                _pose = dict(self._avatar.pose)
                _pose["ac"] = self._state_accent()
                self._stage.push_pose(_pose)
        else:
            # Fallback core: slow "breathing" base target, lifted by the level.
            if now - self._last_t > (0.12 if self.speaking else 0.5):
                if self.speaking:
                    self._base_scale = 1.03
                    self._base_halo  = 122.0
                elif self.muted:
                    self._base_scale = random.uniform(0.998, 1.002)
                    self._base_halo  = random.uniform(15, 28)
                else:
                    self._base_scale = random.uniform(1.001, 1.008)
                    self._base_halo  = random.uniform(48, 68)
                self._last_t = now

            if self.muted:
                self._tgt_scale, self._tgt_halo = self._base_scale, self._base_halo
            elif self.speaking:
                self._tgt_scale = self._base_scale + amp * 0.13
                self._tgt_halo  = self._base_halo  + amp * 95.0
            else:
                self._tgt_scale = self._base_scale + amp * 0.06
                self._tgt_halo  = self._base_halo  + amp * 75.0

            sp = 0.38 if self.speaking else (0.30 if amp > 0.02 else 0.15)
            self._scale += (self._tgt_scale - self._scale) * sp
            self._halo  += (self._tgt_halo  - self._halo)  * sp

        self._blink_tick += 1
        if self._blink_tick >= 38:
            self._blink = not self._blink
            self._blink_tick = 0
            _blinked = True
        else:
            _blinked = False

        # Repaint throttling — advancing the animation state above is cheap at
        # 60 Hz, but the paint is heavy. Active (speaking, audio, thinking) runs
        # at ~30 Hz, which is the frame rate animation has used for talking
        # characters forever and is indistinguishable here; idle drops to ~20 Hz
        # so a sleeping HUD stops pinning a CPU core. The visuals stay smooth
        # either way because the animation state keeps stepping at 60 Hz.
        self._paint_tick = (self._paint_tick + 1) % 6
        active = (self.speaking or amp > 0.02
                  or self.state in ("THINKING", "PROCESSING"))
        if _blinked or (self._paint_tick % 2 == 0 if active
                        else self._paint_tick % 3 == 0):
            # Nothing is on screen when the window is hidden or minimised, so
            # rendering the avatar into it is pure waste — and this app is meant
            # to sit running all day. The animation state above keeps stepping,
            # so it picks up mid-motion instead of snapping when you come back.
            if self._on_screen():
                self._request_paint()

    def _on_screen(self) -> bool:
        """True only when this canvas can actually be seen by the user."""
        try:
            if not self.isVisible():
                return False
            win = self.window()
            return not (win.isMinimized() or win.isHidden())
        except Exception:
            return True      # never let a visibility check stop the HUD drawing

    # ── reactor core ─────────────────────────────────────────────────────────
    # The centrepiece for anyone who did not want a face looking back at them.
    # Built from the same budget as the head — software QPainter, no GPU — and
    # from the same principle: everything on it means something. The rings turn
    # at a rate the state sets, the spectrum ring is the real audio level, and
    # the core brightens with the voice. Nothing here is decoration that moves
    # for its own sake, which is what made the old glowing orb feel dead.

    def _core_colours(self):
        if self.muted:
            return qcol(C.MUTED_C), qcol(C.MUTED_C)
        if self.speaking:
            return qcol(C.PRI), qcol(C.ACC)
        if self.state in ("THINKING", "PROCESSING"):
            return qcol(C.PRI), qcol(C.ACC2)
        if self.state == "LISTENING":
            return qcol(C.PRI), qcol(C.GREEN)
        return qcol(C.PRI), qcol(C.PRI_DIM)

    def _paint_core(self, p: QPainter, cx: float, cy: float, r: float,
                    W: float = 0.0, H: float = 0.0):
        """Draw the reactor at (cx, cy) with outer radius r, using the whole
        canvas (W x H) for the marks that frame it."""
        main, acc = self._core_colours()
        bg = qcol(C.BG)
        amp = self._amp_disp
        t = self._core_phase
        live = (self.speaking or amp > 0.04) and not self.muted

        def blend(col: QColor, a: float) -> QColor:
            """Pre-mix onto the background instead of asking Qt to composite.
            The raster engine's opaque path is several times faster than its
            translucent one, and everything here is a line or an arc."""
            k = max(0.0, min(1.0, a))
            return QColor(int(bg.red()   + (col.red()   - bg.red())   * k),
                          int(bg.green() + (col.green() - bg.green()) * k),
                          int(bg.blue()  + (col.blue()  - bg.blue())  * k))

        p.setBrush(Qt.BrushStyle.NoBrush)

        # 1. The atmosphere. One radial gradient doing what a stack of discs did
        #    badly: a wide, soft body of light that gives the thing presence
        #    before any detail is read. This single element decides whether the
        #    HUD looks vast or looks small, so it is drawn first and drawn big.
        # Concentrated rather than spread: a gradient reaching the outer rim
        # washes the whole disc a flat dim blue and reads as fog. Ending it at
        # two thirds leaves it a body of light with somewhere to fall off to,
        # which is what makes it look lit rather than tinted.
        lift = 1.0 + 0.55 * amp + (0.18 if self.speaking else 0.0)
        p.setPen(Qt.PenStyle.NoPen)
        for gr, a0, a1 in ((r * 0.70, 0.30, 0.0), (r * 0.34, 0.34, 0.0)):
            g = QRadialGradient(cx, cy, gr)
            g.setColorAt(0.00, blend(main, min(0.95, a0 * lift)))
            g.setColorAt(0.45, blend(main, min(0.95, a0 * lift * 0.52)))
            g.setColorAt(0.78, blend(main, min(0.95, a0 * lift * 0.18)))
            g.setColorAt(1.00, blend(main, a1))
            p.setBrush(QBrush(g))
            p.drawEllipse(QRectF(cx - gr, cy - gr, gr * 2, gr * 2))
        p.setBrush(Qt.BrushStyle.NoBrush)

        # 2. Frame marks at the corners of the whole canvas, not of the circle.
        #    They are what set the scale: the eye reads the reactor as filling
        #    the room rather than sitting in the middle of it.
        if W > 40 and H > 40:
            m, arm = min(W, H) * 0.035, min(W, H) * 0.055
            p.setPen(QPen(blend(main, 0.45), 1.4))
            for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                x = cx + sx * (W / 2 - m)
                y = cy + sy * (H / 2 - m)
                p.drawLine(QLineF(x, y, x - sx * arm, y))
                p.drawLine(QLineF(x, y, x, y - sy * arm))

        # 3. Crosshair across the full canvas, broken around the core so it
        #    frames the reactor rather than crossing it.
        p.setPen(QPen(blend(main, 0.16), 1))
        gap = r * 0.62
        if W > 40:
            p.drawLine(QLineF(cx - W / 2, cy, cx - gap, cy))
            p.drawLine(QLineF(cx + gap, cy, cx + W / 2, cy))
        if H > 40:
            p.drawLine(QLineF(cx, cy - H / 2, cx, cy - gap))
            p.drawLine(QLineF(cx, cy + gap, cx, cy + H / 2))

        # 4. Two thin outer circles. Sparse on purpose — a dense ring reads as a
        #    grey band at this size, and restraint is what made the original
        #    look expensive.
        for rr, a in ((1.00, 0.34), (0.93, 0.16)):
            rad = r * rr
            p.setPen(QPen(blend(main, a), 1))
            p.drawEllipse(QRectF(cx - rad, cy - rad, rad * 2, rad * 2))

        # 5. Long, sparse graduations: 24 majors reaching well in from the rim,
        #    with shorter minors between them.
        major, minor = [], []
        for i in range(72):
            a = math.radians(i * 5.0)
            ca, sa = math.cos(a), math.sin(a)
            if i % 3 == 0:
                major.append(QLineF(cx + ca * r * 0.885, cy + sa * r * 0.885,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
            else:
                minor.append(QLineF(cx + ca * r * 0.945, cy + sa * r * 0.945,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
        p.setPen(QPen(blend(main, 0.42), 1.3))
        p.drawLines(major)
        p.setPen(QPen(blend(main, 0.18), 1))
        p.drawLines(minor)

        # 6. Sweeping arcs. Long spans, not dashes — the original's grandeur
        #    came from a few big strokes. Speed is the state: idle drifts,
        #    thinking hurries, speaking runs.
        rate = 1.0 + (1.9 if self.state in ("THINKING", "PROCESSING") else 0.0) \
                   + (1.2 if self.speaking else 0.0)
        for k, (rr, span, count, dirn, col, a, wid) in enumerate((
                (0.955, 118, 2, +1, acc,  0.75, 2.0),
                (0.845, 82,  3, -1, main, 0.38, 1.3),
                (0.760, 150, 1, +1, acc,  0.45, 1.6),
                (0.660, 64,  4, -1, main, 0.26, 1.1),
                (0.545, 128, 2, +1, main, 0.30, 1.2))):
            rad = r * rr
            p.setPen(QPen(blend(col, a), wid))
            box = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
            base = (t * rate * (9 + k * 6) * dirn) % 360.0
            for sgm in range(count):
                p.drawArc(box, int((base + sgm * (360.0 / count)) * 16),
                          int(span * 16))

        # 7. The voice, as a ring of graduations that grow with it. Kept out at
        #    a wide radius so it never crowds the middle.
        n = 60
        ring = r * 0.415
        spikes = []
        for i in range(n):
            a = math.radians(i * (360.0 / n))
            ca, sa = math.cos(a), math.sin(a)
            wob = 0.5 + 0.5 * math.sin(t * 2.3 + i * 0.42)
            idle = 0.018 + 0.012 * math.sin(t * 1.2 + i * 0.7)
            h = r * (idle + (amp * 0.20 * wob if live else 0.0))
            spikes.append(QLineF(cx + ca * ring, cy + sa * ring,
                                 cx + ca * (ring + h), cy + sa * (ring + h)))
        p.setPen(QPen(blend(acc if live else main, 0.25 + 0.5 * amp), 1.6))
        p.drawLines(spikes)

        # 8. The inner ring the name sits in.
        inner = r * 0.355
        p.setPen(QPen(blend(acc, 0.30 + 0.45 * amp), 1.5))
        p.drawEllipse(QRectF(cx - inner, cy - inner, inner * 2, inner * 2))

        # 9. The name, sized from the string rather than from the radius alone:
        #    "J.A.R.V.I.S" and a name someone renamed to "MAX" are very
        #    different widths, and a fixed fraction of r spills one of them past
        #    the ring it is supposed to sit inside.
        name = self._assistant_name or ""
        if name:
            space = max(1.0, r * 0.018)
            fsz = max(8, int(min(r * 0.105,
                                 (inner * 1.75) / max(1, len(name)) * 1.6 - space)))
            f = _qf(fsz, QFont.Weight.Bold)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, space)
            p.setFont(f)
            p.setPen(QPen(blend(qcol(C.WHITE), 0.6 + 0.4 * min(1.0, amp * 2)), 1))
            p.drawText(QRectF(cx - r, cy - fsz, r * 2, fsz * 2),
                       Qt.AlignmentFlag.AlignCenter, name)

    def _paint_status_pro(self, p: QPainter, W: int, sy: float) -> None:
        """Status pill + audio waveform for the pro theme."""
        st = str(self.state or "")
        if self.muted:
            label, col, live = "Muted", qcol(C.MUTED_C), False
        elif self.speaking:
            label, col, live = "Speaking", qcol(C.PRI), True
        elif st == "THINKING":
            label, col, live = "Thinking", qcol(C.ACC2), True
        elif st == "PROCESSING":
            label, col, live = "Working", qcol(C.ACC2), True
        elif st == "LISTENING":
            label, col, live = "Listening", qcol(C.GREEN), True
        else:
            label, col, live = st.capitalize() or "Idle", qcol(C.TEXT_MED), False

        font = _qf(10, QFont.Weight.Bold)
        p.setFont(font)
        tw = QFontMetrics(font).horizontalAdvance(label)
        ph = 32.0
        pw = tw + 54.0
        rect = QRectF((W - pw) / 2.0, sy, pw, ph)

        if GLASS:          # stay legible over a bright 3D face as well
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(9, 12, 17, 178)))
            p.drawRoundedRect(rect, ph / 2, ph / 2)
        fill = QColor(col); fill.setAlpha(26)
        edge = QColor(col); edge.setAlpha(96)
        p.setBrush(QBrush(fill)); p.setPen(QPen(edge, 1))
        p.drawRoundedRect(rect, ph / 2, ph / 2)

        dot = QColor(col)
        dot.setAlpha(255 if (not live or self._blink) else 110)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(dot))
        p.drawEllipse(QPointF(rect.left() + 19, rect.center().y()), 4.0, 4.0)

        p.setPen(QPen(qcol(C.TEXT), 1))
        p.drawText(QRectF(rect.left() + 32, rect.top(), tw + 16, ph),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)

        # waveform: thin rounded bars, symmetric about a centre line
        N, bw, gap = 41, 4.0, 3.0
        span = N * bw + (N - 1) * gap
        wx0 = (W - span) / 2.0
        mid_y = sy + ph + 22.0
        amp = self._amp_disp
        mid = (N - 1) / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(N):
            if self.muted:
                hgt, cl = 3.0, qcol(C.BORDER_B)
            else:
                env     = (1.0 - abs(i - mid) / mid) ** 0.7
                shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.18 + i * 0.7)
                idle    = 3.0 + 1.6 * math.sin(self._tick * 0.09 + i * 0.6)
                hgt     = max(3.0, min(26.0, idle + amp * 24.0 * env * shimmer))
                cl = qcol(C.PRI) if amp > 0.05 else qcol(C.BORDER_B)
                if amp > 0.05 and hgt <= 12:
                    cl = qcol(C.PRI_DIM)
            p.setBrush(QBrush(cl))
            p.drawRoundedRect(QRectF(wx0 + i * (bw + gap), mid_y - hgt / 2.0, bw, hgt), 2.0, 2.0)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():      # device not ready (e.g. 0-size during layout) — skip cleanly
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._stage_active():          # 3D stage underneath: just the status pill + waveform
            self._paint_status_pro(p, self.width(), self._status_y())
            p.end()
            return
        p.fillRect(self.rect(), qcol(C.BG))

        W, H = self.width(), self.height()
        cx, cy = W / 2, H / 2
        fw = min(W, H)

        if PRO:
            # a quiet spotlight behind the head instead of a dot grid
            _g = QRadialGradient(QPointF(cx, cy * 0.80), max(W, H) * 0.62)
            _g.setColorAt(0.0, qcol(C.PRI, 34))
            _g.setColorAt(0.55, qcol(C.PRI, 9))
            _g.setColorAt(1.0, qcol(C.PRI, 0))
            p.fillRect(self.rect(), QBrush(_g))
        else:
            # grid dots — blitted from a cached layer; rebuilt only when the size
            # or the theme's ghost colour changes (so live re-theming still works).
            _gkey = (W, H, C.PRI_GHO)
            if self._grid_cache is None or self._grid_key != _gkey:
                self._grid_cache = self._make_grid(W, H)
                self._grid_key   = _gkey
            p.drawPixmap(0, 0, self._grid_cache)

        # ── holographic head ────────────────────────────────────────────────
        # Sized to the band between the top of the canvas and the status line,
        # capped by width, so it fills the HUD at any window size — including
        # fullscreen — without ever colliding with the status text below.
        _sy_status = (min(cy + fw * 0.40, H - 84 - self.bottom_reserved) if PRO
                      else cy + fw * 0.40)
        if self._avatar is not None and self.hud_style == "face":
            _band_t = 12.0 + self.top_reserved
            _band_h = max(60.0, _sy_status - (26.0 if PRO else 12.0) - _band_t)
            _r_head = min(fw * 0.355, _band_h / (self._avatar.SPAN + 0.08))
            _head_cy = _band_t + (_band_h - self._avatar.SPAN * _r_head) / 2.0 + _r_head

            if self.muted:
                _main = _acc = qcol(C.MUTED_C)
            else:
                _main = qcol(C.PRI)
                if self.speaking:
                    _acc = qcol(C.ACC)
                elif self.state in ("THINKING", "PROCESSING"):
                    _acc = qcol(C.ACC2)
                elif self.state == "LISTENING":
                    _acc = qcol(C.GREEN)
                else:
                    _acc = qcol(C.PRI)
            self._avatar.paint(p, cx, _head_cy, _r_head, _main, _acc, qcol(C.BG))

        # reactor core — the other centrepiece, and the fallback if the head
        # could not be built. There is no third path: the old face.png branch
        # was unreachable (no such file ships) and the bare orb it fell through
        # to is what this replaces.
        else:
            _band_t = 12.0 + self.top_reserved
            _band_h = max(60.0, _sy_status - (26.0 if PRO else 12.0) - _band_t)
            _r = min(W * 0.46, _band_h / 2.0)
            self._paint_core(p, cx, _band_t + _band_h / 2.0, _r, W, _band_h)

        if PRO:
            self._paint_status_pro(p, W, _sy_status)
        else:
            # status text
            sy = _sy_status
            if self.muted:
                txt, col = "⊘  MUTED",     qcol(C.MUTED_C)
            elif self.speaking:
                txt, col = "●  SPEAKING",  qcol(C.ACC)
            elif self.state == "THINKING":
                sym = "◈" if self._blink else "◇"
                txt, col = f"{sym}  THINKING",   qcol(C.ACC2)
            elif self.state == "PROCESSING":
                sym = "▷" if self._blink else "▶"
                txt, col = f"{sym}  PROCESSING", qcol(C.ACC2)
            elif self.state == "LISTENING":
                sym = "●" if self._blink else "○"
                txt, col = f"{sym}  LISTENING",  qcol(C.GREEN)
            else:
                sym = "●" if self._blink else "○"
                txt, col = f"{sym}  {self.state}", qcol(C.PRI)

            p.setPen(QPen(col, 1))
            p.setFont(_qf(11, QFont.Weight.Bold))
            p.drawText(QRectF(0, sy, W, 26), Qt.AlignmentFlag.AlignCenter, txt)

            # waveform — reacts to the real audio level (mic while listening,
            # MIRA's own voice while speaking). Falls back to a gentle idle
            # ripple when there's no sound. _amp_disp is the smoothed 0–1 level.
            wy = sy + 30
            N, bw = 36, 8
            wx0 = (W - N * bw) / 2
            amp = self._amp_disp
            mid = (N - 1) / 2.0
            for i in range(N):
                if self.muted:
                    hgt, cl = 2, qcol(C.MUTED_C)
                else:
                    env     = (1.0 - abs(i - mid) / mid) ** 0.7      # center-weighted hump
                    shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.18 + i * 0.7)
                    idle    = 3.0 + 2.0 * math.sin(self._tick * 0.09 + i * 0.6)
                    hgt     = int(max(2, min(24, idle + amp * 22.0 * env * shimmer)))
                    if amp > 0.05:
                        cl = qcol(C.PRI) if hgt > 12 else qcol(C.PRI_DIM)
                    else:
                        cl = qcol(C.BORDER_B)
                p.fillRect(QRectF(wx0 + i * bw, wy + 20 - hgt, bw - 1, hgt), cl)


        p.end()   # end deterministically so the backing store never flushes an active painter

class MetricBar(QWidget):

    def __init__(self, label: str, color: str = C.PRI, parent=None):
        super().__init__(parent)
        self._label = label
        self._color = color
        self._value = 0.0       # 0–100
        self._text  = "--"
        self.setFixedHeight(48 if PRO else 38)
        self.setMinimumWidth(80)

    def set_value(self, pct: float, text: str):
        v = max(0.0, min(100.0, pct))
        if v == self._value and text == self._text:
            return          # unchanged — skip the repaint
        self._value = v
        self._text  = text
        self.update()

    def _paint_pro(self, p: QPainter, W: int, H: int) -> None:
        p.setBrush(QBrush(qcol("#ffffff", 12) if GLASS else qcol(C.PANEL)))
        p.setPen(QPen(qcol("#ffffff", 26) if GLASS else qcol(C.BORDER), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 9, 9)

        if self._value > 85:
            col = qcol(C.RED)
        elif self._value > 65:
            col = qcol(C.ACC)
        else:
            col = qcol(C.PRI)

        p.setFont(_qf(8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(12, 7, W - 24, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)

        p.setFont(_qf(9, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT) if self._text != "--" else qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(12, 6, W - 24, 18),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._text)

        bx, bw_, by = 12.0, W - 24.0, H - 13.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(qcol("#ffffff", 24) if GLASS else qcol(C.BAR_BG)))
        p.drawRoundedRect(QRectF(bx, by, bw_, 4), 2, 2)
        fw_ = bw_ * self._value / 100.0
        if fw_ > 0:
            p.setBrush(QBrush(col))
            p.drawRoundedRect(QRectF(bx, by, max(4.0, fw_), 4), 2, 2)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()

        if PRO:
            self._paint_pro(p, W, H)
            p.end()
            return

        p.setBrush(QBrush(qcol(C.PANEL2)))
        p.setPen(QPen(qcol(C.BORDER_A), 1))
        p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), 4, 4)

        bar_h   = 4
        bar_y   = H - bar_h - 5
        bar_w   = W - 12
        bar_x   = 6
        fill_w  = int(bar_w * self._value / 100)

        p.setBrush(QBrush(qcol(C.BAR_BG)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 2, 2)

        if self._value > 85:
            bar_col = qcol(C.RED)
        elif self._value > 65:
            bar_col = qcol(C.ACC)
        else:
            bar_col = qcol(self._color)

        if fill_w > 0:
            p.setBrush(QBrush(bar_col))
            p.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), 2, 2)

        p.setFont(_qf(7, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(8, 5, 50, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)

        p.setFont(_qf(9, QFont.Weight.Bold))
        p.setPen(QPen(bar_col if self._text != "--" else qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(0, 4, W - 6, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._text)

        p.end()

class LogWidget(QTextEdit):
    _sig = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        # Cap scrollback so an hours-long session can't grow the document
        # without bound — keeps memory flat and every insert cheap. Oldest
        # lines drop off the top automatically.
        self.document().setMaximumBlockCount(600)
        self.setFont(_qf(9))
        self.setStyleSheet(f"""
            QTextEdit {{
                background: {C.PANEL};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 4px;
                padding: 6px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: {C.BG};
                width: 8px;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B};
                border-radius: 4px;
                min-height: 20px;
            }}
        """)
        self._queue: list[str] = []
        self._typing  = False
        self._text    = ""
        self._pos     = 0
        self._tag     = "sys"
        self._ai_name_lc = _DEFAULT_NAME.lower()   # updated when assistant name changes
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)

    def append_log(self, text: str):
        self._sig.emit(text)

    def _enqueue(self, text: str):
        self._queue.append(text)
        if not self._typing:
            self._next()

    def _emit_pro(self, text: str) -> None:
        """Pro theme: whole line at once, speaker in bold, message in body colour."""
        tl = text.lower()
        head, sep, rest = text.partition(":")
        if tl.startswith("you:"):
            tag, hc, bc = "you", C.TEXT_MED, C.WHITE
        elif tl.startswith(f"{self._ai_name_lc}:") or tl.startswith("mira:") or tl.startswith("jarvis:"):
            tag, hc, bc = "ai", C.PRI, C.TEXT
        elif tl.startswith("file:"):
            tag, hc, bc = "file", C.GREEN, C.TEXT_MED
        elif "err" in tl:
            tag, hc, bc = "err", C.RED, C.RED
        else:
            tag, hc, bc = "sys", C.TEXT_DIM, C.TEXT_MED
        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        bf = QTextBlockFormat()
        bf.setBottomMargin(7)
        if self.document().isEmpty():
            cur.setBlockFormat(bf)
        else:
            cur.insertBlock(bf)
        hf = QTextCharFormat(); hf.setForeground(QBrush(qcol(hc)))
        hf.setFontWeight(QFont.Weight.DemiBold)
        bfmt = QTextCharFormat(); bfmt.setForeground(QBrush(qcol(bc)))
        if sep and len(head) <= 24:
            cur.insertText(head + ":", hf)
            cur.insertText(rest, bfmt)
        else:
            cur.insertText(text, bfmt)
        self.setTextCursor(cur)
        self.ensureCursorVisible()

    def _next(self):
        if PRO:
            while self._queue:
                self._emit_pro(self._queue.pop(0))
            self._typing = False
            return
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        self._text   = self._queue.pop(0)
        self._pos    = 0
        tl = self._text.lower()
        _ai_pfx = f"{self._ai_name_lc}:"
        if   tl.startswith("you:"):                              self._tag = "you"
        elif tl.startswith(_ai_pfx) or tl.startswith("mira:") or tl.startswith("jarvis:"): self._tag = "ai"
        elif tl.startswith("file:"):                             self._tag = "file"
        elif "err" in tl:                                        self._tag = "err"
        else:                                                    self._tag = "sys"
        self._tmr.start(6)

    def _step(self):
        if self._pos < len(self._text):
            ch  = self._text[self._pos]
            cur = self.textCursor()
            fmt = cur.charFormat()
            col = {
                "you":  qcol(C.WHITE),
                "ai":   qcol(C.PRI),
                "err":  qcol(C.RED),
                "file": qcol(C.GREEN),
                # SYS lines are the bulk of the log. Amber fought the cyan HUD
                # and, being a fixed status colour rather than a hue-linked one,
                # stayed amber even after the accent picker retinted everything
                # else. TEXT_MED follows the theme and drops the contrast to a
                # level you can read past.
                "sys":  qcol(C.TEXT_MED),
            }.get(self._tag, qcol(C.TEXT))
            fmt.setForeground(QBrush(col))
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(ch, fmt)
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            self._pos += 1
        else:
            self._tmr.stop()
            cur = self.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText("\n")
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            QTimer.singleShot(20, self._next)

_FILE_ICONS = {
    "image":   ("🖼", "#00d4ff"), "video":   ("🎬", "#ff6b00"),
    "audio":   ("🎵", "#cc44ff"), "pdf":     ("📄", "#ff4444"),
    "word":    ("📝", "#4488ff"), "excel":   ("📊", "#44bb44"),
    "code":    ("💻", "#ffcc00"), "archive": ("📦", "#ff8844"),
    "pptx":    ("📊", "#ff6622"), "text":    ("📃", "#aaaaaa"),
    "data":    ("🔧", "#88ddff"), "unknown": ("📎", "#888888"),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg","jpeg","png","gif","webp","bmp","tiff","svg","ico"], "image"),
    **dict.fromkeys(["mp4","avi","mov","mkv","wmv","flv","webm","m4v"],         "video"),
    **dict.fromkeys(["mp3","wav","ogg","m4a","aac","flac","wma","opus"],        "audio"),
    **dict.fromkeys(["pdf"],                                                     "pdf"),
    **dict.fromkeys(["doc","docx"],                                              "word"),
    **dict.fromkeys(["xls","xlsx","ods"],                                        "excel"),
    **dict.fromkeys(["ppt","pptx"],                                              "pptx"),
    **dict.fromkeys(["py","js","ts","jsx","tsx","html","css","java","c","cpp",
                     "cs","go","rs","rb","php","swift","kt","sh","sql","lua"],   "code"),
    **dict.fromkeys(["zip","rar","tar","gz","7z","bz2","xz"],                   "archive"),
    **dict.fromkeys(["txt","md","rst","log"],                                    "text"),
    **dict.fromkeys(["csv","tsv","json","xml"],                                  "data"),
}

def _file_category(path: Path) -> str:
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")

def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size/1024:.1f} KB"
    elif size < 1024**3: return f"{size/1024**2:.1f} MB"
    else:                return f"{size/1024**3:.1f} GB"


class FileDropZone(QWidget):
    file_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(100)
        self._current_file: str | None = None
        self._hovering  = False
        self._drag_over = False
        self._dash_offset = 0.0
        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._animate)
        self._anim_tmr.start(40)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._canvas = _DropCanvas(self)
        layout.addWidget(self._canvas)

    def _animate(self):
        # The marching-ants dashed border is only meaningful while the user is
        # hovering or dragging a file over the zone. When idle, skip the repaint
        # entirely instead of redrawing the whole zone 25×/s forever — that idle
        # repaint held the GIL and stole time from the audio/response threads.
        if not (self._hovering or self._drag_over):
            return
        self._dash_offset = (self._dash_offset + 0.8) % 20
        self._canvas.update()

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True; self._canvas.update()

    def dragLeaveEvent(self, e):
        self._drag_over = False; self._canvas.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if Path(path).is_file():
                self._set_file(path)
        self._canvas.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._browse()

    def enterEvent(self, e):
        self._hovering = True; self._canvas.update()

    def leaveEvent(self, e):
        self._hovering = False; self._canvas.update()

    def current_file(self) -> str | None:
        return self._current_file

    def clear_file(self):
        self._current_file = None; self._canvas.update()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a file for MIRA", str(Path.home()),
            "All Files (*.*);;"
            "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg);;"
            "Documents (*.pdf *.docx *.txt *.md *.pptx);;"
            "Data (*.csv *.xlsx *.json *.xml);;"
            "Code (*.py *.js *.ts *.html *.css *.java *.cpp *.go);;"
            "Audio (*.mp3 *.wav *.ogg *.m4a *.aac *.flac);;"
            "Video (*.mp4 *.avi *.mov *.mkv *.wmv *.webm);;"
            "Archives (*.zip *.rar *.tar *.gz *.7z)",
        )
        if path:
            self._set_file(path)

    def _set_file(self, path: str):
        self._current_file = path
        self._canvas.update()
        self.file_selected.emit(path)


class _DropCanvas(QWidget):
    def __init__(self, zone: FileDropZone):
        super().__init__(zone)
        self._z = zone

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        z    = self._z
        W, H = self.width(), self.height()
        pad  = 6
        rect = QRectF(pad, pad, W - pad * 2, H - pad * 2)

        bg_col = qcol("#ffffff", 34 if z._drag_over else (22 if z._hovering else 10)) if GLASS else qcol((C.PRI_GHO if z._drag_over else (C.PANEL2 if z._hovering else C.PANEL)) if PRO else
                      ("#001a24" if z._drag_over else ("#001218" if z._hovering else C.PANEL)))
        p.setBrush(QBrush(bg_col)); p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, 10 if PRO else 6, 10 if PRO else 6)

        if z._current_file:   border_col = qcol(C.GREEN, 200)
        elif z._drag_over:    border_col = qcol(C.PRI, 230)
        elif z._hovering:     border_col = qcol(C.BORDER_B, 200)
        else:                 border_col = qcol(C.BORDER, 160)

        pen = QPen(border_col, 1.0 if PRO else 1.5, Qt.PenStyle.DashLine)
        pen.setDashOffset(z._dash_offset)
        p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 10 if PRO else 6, 10 if PRO else 6)

        if z._current_file:   self._paint_file(p, W, H)
        elif z._drag_over:    self._paint_drag_over(p, W, H)
        else:                 self._paint_idle(p, W, H, z._hovering)

        p.end()

    def _paint_idle(self, p, W, H, hover):
        cx, cy = W / 2, H / 2
        col = qcol(C.PRI_DIM if not hover else C.PRI)
        p.setPen(QPen(col, 2)); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(cx, cy - 14), QPointF(cx, cy + 4))
        p.drawLine(QPointF(cx - 8, cy - 6), QPointF(cx, cy - 14))
        p.drawLine(QPointF(cx + 8, cy - 6), QPointF(cx, cy - 14))
        p.drawLine(QPointF(cx - 14, cy + 4), QPointF(cx + 14, cy + 4))
        p.setFont(_qf(8))
        p.setPen(QPen(qcol(C.PRI_DIM if not hover else C.TEXT), 1))
        p.drawText(QRectF(0, cy + 8, W, 16), Qt.AlignmentFlag.AlignCenter,
                   "Drop a file here, or click to browse" if PRO else "Drop file here  or  Click to Browse")
        p.setFont(_qf(7))
        p.setPen(QPen(qcol(C.TEXT_DIM if PRO else "#1a4a5a"), 1))
        p.drawText(QRectF(0, cy + 24, W, 14), Qt.AlignmentFlag.AlignCenter,
                   "Images · Video · Audio · PDF · Docs · Code · Data")

    def _paint_drag_over(self, p, W, H):
        cx, cy = W / 2, H / 2
        p.setFont(_qf(20))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(QRectF(0, cy - 24, W, 32), Qt.AlignmentFlag.AlignCenter, "⬇")
        p.setFont(_qf(8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(QRectF(0, cy + 12, W, 16), Qt.AlignmentFlag.AlignCenter, "Release to load")

    def _paint_file(self, p, W, H):
        path = Path(self._z._current_file)
        cat  = _file_category(path)
        icon, icon_col = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        size_str = _fmt_size(path.stat().st_size)
        ext_str  = path.suffix.upper().lstrip(".") or "FILE"

        block_x, block_w = 10, 60
        p.setFont(QFont("Segoe UI Emoji", 22) if _OS == "Windows" else QFont("Arial", 22))
        p.setPen(QPen(qcol(icon_col), 1))
        p.drawText(QRectF(block_x, 0, block_w, H), Qt.AlignmentFlag.AlignCenter, icon)

        tx = block_x + block_w + 6
        tw = W - tx - 38

        p.setFont(_qf(8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.WHITE), 1))
        name = path.name if len(path.name) <= 34 else path.name[:31] + "..."
        p.drawText(QRectF(tx, H * 0.18, tw, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)

        p.setFont(_qf(7))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(tx, H * 0.18 + 18, tw, 14),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{ext_str}  ·  {size_str}")

        p.setFont(_qf(6))
        p.setPen(QPen(qcol(C.TEXT_DIM if PRO else "#1e5c6a"), 1))
        par = str(path.parent)
        if len(par) > 42: par = "…" + par[-41:]
        p.drawText(QRectF(tx, H * 0.18 + 34, tw, 12),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, par)

        p.setFont(_qf(9, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.RED, 180), 1))
        p.drawText(QRectF(W - 34, 0, 28, H), Qt.AlignmentFlag.AlignCenter, "✕")

    def mousePressEvent(self, e):
        z = self._z
        if z._current_file and e.pos().x() > self.width() - 34:
            z.clear_file()
        else:
            z.mousePressEvent(e)


class _CameraPreview(QWidget):
    """Floating overlay that briefly shows what the camera captured."""

    _W, _H = 244, 188

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            _CameraPreview {{
                background: rgba(0, 6, 10, 242);
                border: 1px solid {C.PRI};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._W)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 6)
        lay.setSpacing(4)

        hdr = QHBoxLayout()
        title = QLabel("◈  VISUAL INPUT")
        title.setFont(_qf(7, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(title)
        hdr.addStretch()
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(16, 16)
        close_btn.setFont(_qf(8))
        close_btn.setStyleSheet(
            f"color: {C.TEXT_DIM}; background: transparent; border: none;"
        )
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.hide)
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        self._img_lbl = QLabel()
        self._img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_lbl.setStyleSheet("background: transparent;")
        lay.addWidget(self._img_lbl)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

        self.hide()

    def show_frame(self, img_bytes: bytes) -> None:
        px = QPixmap()
        px.loadFromData(img_bytes)
        if not px.isNull():
            max_w = self._W - 12
            scaled = px.scaled(
                max_w, 160,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._img_lbl.setPixmap(scaled)
            self._img_lbl.setFixedSize(scaled.width(), scaled.height())
            self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(6_000)   # auto-dismiss after 6 s


class SetupOverlay(QWidget):
    done = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            SetupOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)

        detected = {"darwin": "mac", "windows": "windows"}.get(
            _OS.lower(), "linux"
        )
        self._sel_os = detected

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 22, 30, 22)
        layout.setSpacing(8)

        def _lbl(txt, font_size=9, bold=False, color=C.PRI,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(_qf(font_size,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            return w

        layout.addWidget(_lbl("◈  INITIALISATION REQUIRED", 13, True))
        layout.addWidget(_lbl(f"Configure {_DEFAULT_NAME} before first boot.", 9, color=C.PRI_DIM))
        layout.addSpacing(6)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER};"); layout.addWidget(sep)
        layout.addSpacing(4)

        layout.addWidget(_lbl("GEMINI API KEY", 8, color=C.TEXT_DIM,
                               align=Qt.AlignmentFlag.AlignLeft))
        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._key_input.setPlaceholderText("AIza…")
        self._key_input.setFont(_qf(10))
        self._key_input.setFixedHeight(32)
        self._key_input.setStyleSheet(f"""
            QLineEdit {{
                background: #000d12; color: {C.TEXT};
                border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px;
            }}
            QLineEdit:focus {{ border: 1px solid {C.PRI}; }}
        """)
        layout.addWidget(self._key_input)
        layout.addSpacing(12)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER};"); layout.addWidget(sep2)
        layout.addSpacing(4)

        layout.addWidget(_lbl("OPERATING SYSTEM", 8, color=C.TEXT_DIM,
                               align=Qt.AlignmentFlag.AlignLeft))
        det_name = {"windows": "Windows", "mac": "macOS", "linux": "Linux"}[detected]
        layout.addWidget(_lbl(f"Auto-detected: {det_name}", 8, color=C.ACC2,
                               align=Qt.AlignmentFlag.AlignLeft))

        os_row = QHBoxLayout(); os_row.setSpacing(6)
        self._os_btns: dict[str, QPushButton] = {}
        for key, label in [("windows","⊞  Windows"),("mac","  macOS"),("linux","🐧  Linux")]:
            btn = QPushButton(label)
            btn.setFont(_qf(9, QFont.Weight.Bold))
            btn.setFixedHeight(32)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _, k=key: self._sel(k))
            os_row.addWidget(btn)
            self._os_btns[key] = btn
        layout.addLayout(os_row)
        self._sel(detected)
        layout.addSpacing(12)

        init_btn = QPushButton("▸  INITIALISE SYSTEMS")
        init_btn.setFont(_qf(10, QFont.Weight.Bold))
        init_btn.setFixedHeight(36)
        init_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        init_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{
                background: {C.PRI_GHO}; border: 1px solid {C.PRI};
            }}
        """)
        init_btn.clicked.connect(self._submit)
        layout.addWidget(init_btn)

    def _sel(self, key: str):
        self._sel_os = key
        pal = {"windows":(C.PRI,"#001a22"),"mac":(C.ACC2,"#1a1400"),"linux":(C.GREEN,"#001a0d")}
        for k, btn in self._os_btns.items():
            if k == key:
                fg, bg = pal[k]
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {fg}; color: {bg};
                        border: none; border-radius: 3px; font-weight: bold;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: #000d12; color: {C.TEXT_DIM};
                        border: 1px solid {C.BORDER}; border-radius: 3px;
                    }}
                    QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
                """)

    def _submit(self):
        key = self._key_input.text().strip()
        if not key:
            self._key_input.setStyleSheet(
                self._key_input.styleSheet() +
                f" QLineEdit {{ border: 1px solid {C.RED}; }}"
            )
            return
        self.done.emit(key, self._sel_os)


class HueWheel(QWidget):
    """
    Circular colour picker. The user drags the handle (small white circle)
    around the wheel to choose from ALL hues. The filled circle in the centre
    is a live preview of the selected colour.
    """

    hue_picked    = pyqtSignal(str)   # while dragging (live)
    hue_committed = pyqtSignal(str)   # when the handle is released

    _RING = 16   # ring thickness (px)

    def __init__(self, initial_hex: str = DEFAULT_UI_COLOR, parent=None):
        super().__init__(parent)
        self.setFixedSize(148, 148)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hue  = 0.53
        self._drag = False
        self.set_color(initial_hex)

    # ── API ──────────────────────────────────────────────────────────────────
    def color(self) -> str:
        return QColor.fromHsvF(self._hue, 1.0, 1.0).name()

    def set_color(self, hex_str: str):
        c = QColor((hex_str or "").strip())
        if c.isValid() and c.hsvHueF() >= 0:
            self._hue = c.hsvHueF()
            self.update()

    # ── geometry helpers ─────────────────────────────────────────────────────
    def _ring_rect(self) -> QRectF:
        m = self._RING / 2 + 3
        return QRectF(self.rect()).adjusted(m, m, -m, -m)

    def _hue_from_pos(self, pos: QPointF) -> float:
        c  = QRectF(self.rect()).center()
        dx = pos.x() - c.x()
        dy = c.y() - pos.y()          # screen y goes down — flip to math axis
        ang = math.atan2(dy, dx)      # [-π, π], counter-clockwise
        return (ang / (2 * math.pi)) % 1.0

    # ── drawing ──────────────────────────────────────────────────────────────
    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect   = self._ring_rect()
        center = rect.center()

        grad = QConicalGradient(center, 0)
        for i in range(0, 361, 20):
            grad.setColorAt(i / 360.0, QColor.fromHsvF((i % 360) / 360.0, 1.0, 1.0))
        p.setPen(QPen(QBrush(grad), self._RING))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)

        # centre preview circle
        preview = QColor.fromHsvF(self._hue, 1.0, 1.0)
        inner   = rect.adjusted(30, 30, -30, -30)
        p.setPen(QPen(qcol(C.BORDER_B), 1))
        p.setBrush(QBrush(preview))
        p.drawEllipse(inner)

        # draggable handle
        r   = rect.width() / 2
        ang = self._hue * 2 * math.pi
        hx  = center.x() + r * math.cos(ang)
        hy  = center.y() - r * math.sin(ang)
        p.setPen(QPen(QColor("#00060a"), 2))
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawEllipse(QPointF(hx, hy), 7.5, 7.5)
        p.end()

    # ── fare ─────────────────────────────────────────────────────────────────
    def mousePressEvent(self, e):
        self._drag = True
        self._hue  = self._hue_from_pos(e.position())
        self.update()
        self.hue_picked.emit(self.color())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._hue = self._hue_from_pos(e.position())
            self.update()
            self.hue_picked.emit(self.color())

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False
            self.hue_committed.emit(self.color())


class CustomizeOverlay(QWidget):
    """Floating overlay — change assistant name, user name, UI colour and voice."""

    saved = pyqtSignal(str, str, str, str)   # assistant_name, user_name, ui_color, voice
    _OW, _OH = 400, 588

    def __init__(self, assistant_name=_DEFAULT_NAME, user_name=_DEFAULT_USER,
                 ui_color=DEFAULT_UI_COLOR, voice="", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            CustomizeOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(8)

        def _lbl(txt, fs=9, bold=False, color=C.PRI, align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt); w.setAlignment(align)
            w.setFont(_qf(fs,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            return w

        _fs = (f"QLineEdit {{ background: #000d12; color: {C.TEXT}; "
               f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px; }}"
               f"QLineEdit:focus {{ border: 1px solid {C.PRI}; }}")

        lay.addWidget(_lbl("⚙  CUSTOMISE ASSISTANT", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)

        lay.addWidget(_lbl("ASSISTANT NAME", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        self._name_input = QLineEdit(assistant_name)
        self._name_input.setFont(_qf(10))
        self._name_input.setFixedHeight(32)
        self._name_input.setStyleSheet(_fs)
        lay.addWidget(self._name_input)

        lay.addSpacing(4)
        lay.addWidget(_lbl("YOUR NAME  (leave blank for default sir / efendim)", 8,
                            color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))
        self._user_input = QLineEdit(user_name)
        self._user_input.setPlaceholderText("e.g.  Tony   (leave blank for auto)")
        self._user_input.setFont(_qf(10))
        self._user_input.setFixedHeight(32)
        self._user_input.setStyleSheet(_fs)
        lay.addWidget(self._user_input)

        # ── Assistant voice — Gemini prebuilt voices ─────────────────────────
        # Names are language-neutral proper nouns, so the row reads the same in
        # every locale. Selecting one and applying rebuilds the Live session.
        from memory.config_manager import AVAILABLE_VOICES, DEFAULT_VOICE
        lay.addSpacing(4)
        lay.addWidget(_lbl("ASSISTANT VOICE", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        self._sel_voice   = (voice or DEFAULT_VOICE)
        if self._sel_voice not in AVAILABLE_VOICES:
            self._sel_voice = DEFAULT_VOICE
        self._voice_btns: dict[str, QPushButton] = {}
        voice_row = QHBoxLayout(); voice_row.setSpacing(4)
        for _v in AVAILABLE_VOICES:
            b = QPushButton(_v)
            b.setCheckable(True)
            b.setFixedHeight(28)
            b.setFont(_qf(8, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, name=_v: self._on_voice_pick(name))
            self._voice_btns[_v] = b
            voice_row.addWidget(b)
        lay.addLayout(voice_row)
        self._refresh_voice_btns()

        # ── UI colour — colour wheel ─────────────────────────────────────────
        lay.addSpacing(4)
        clr_hdr = QHBoxLayout()
        clr_hdr.addWidget(_lbl("UI COLOUR  —  drag the handle", 8,
                               color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))
        clr_hdr.addStretch()
        df_btn = QPushButton("DEFAULT")
        df_btn.setFixedSize(64, 20)
        df_btn.setFont(_qf(7, QFont.Weight.Bold))
        df_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        df_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        df_btn.clicked.connect(lambda: self._set_color(DEFAULT_UI_COLOR))
        clr_hdr.addWidget(df_btn)
        lay.addLayout(clr_hdr)

        self._initial_color = (ui_color or DEFAULT_UI_COLOR).strip().lower()
        self._sel_color     = self._initial_color
        self.on_preview     = None   # callable(hex) — live preview; MainWindow wires it

        self._wheel = HueWheel(self._sel_color)
        wheel_row = QHBoxLayout()
        wheel_row.addStretch(); wheel_row.addWidget(self._wheel); wheel_row.addStretch()
        lay.addLayout(wheel_row)
        self._wheel.hue_picked.connect(self._on_wheel_pick)
        self._wheel.hue_committed.connect(self._on_wheel_commit)

        self._hex_input = QLineEdit(self._sel_color)
        self._hex_input.setPlaceholderText(f"{DEFAULT_UI_COLOR}   (custom hex colour)")
        self._hex_input.setFont(_qf(10))
        self._hex_input.setFixedHeight(28)
        self._hex_input.setStyleSheet(_fs)
        self._hex_input.textEdited.connect(self._on_hex_edited)
        lay.addWidget(self._hex_input)

        lay.addSpacing(6)
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)

        save_btn = QPushButton("▸  APPLY CHANGES")
        save_btn.setFixedHeight(34)
        save_btn.setFont(_qf(9, QFont.Weight.Bold))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
        """)
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(save_btn)

        cancel_btn = QPushButton("CANCEL")
        cancel_btn.setFixedHeight(34)
        cancel_btn.setFont(_qf(9))
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        cancel_btn.clicked.connect(self._cancel)
        btn_row.addWidget(cancel_btn)
        lay.addLayout(btn_row)

    # ── voice selection ──────────────────────────────────────────────────────
    def _on_voice_pick(self, name: str):
        self._sel_voice = name
        self._refresh_voice_btns()

    def _refresh_voice_btns(self):
        """Highlight the selected voice pill; dim the rest."""
        for name, b in self._voice_btns.items():
            on = (name == self._sel_voice)
            b.setChecked(on)
            if on:
                b.setStyleSheet(f"""
                    QPushButton {{ background: {C.PRI_GHO}; color: {C.PRI};
                        border: 1px solid {C.PRI}; border-radius: 3px; }}
                """)
            else:
                b.setStyleSheet(f"""
                    QPushButton {{ background: transparent; color: {C.TEXT_MED};
                        border: 1px solid {C.BORDER}; border-radius: 3px; }}
                    QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
                """)

    # ── colour flow ──────────────────────────────────────────────────────────
    def _set_color(self, hx: str, update_wheel: bool = True, preview: bool = True):
        """Updates the selected colour; hex box + wheel stay in sync, theme is live-previewed."""
        self._sel_color = hx.strip().lower()
        self._hex_input.blockSignals(True)
        self._hex_input.setText(self._sel_color)
        self._hex_input.blockSignals(False)
        if update_wheel:
            self._wheel.set_color(self._sel_color)
        if preview and self.on_preview:
            self.on_preview(self._sel_color)

    def _on_wheel_pick(self, hx: str):
        # While dragging: update the hex box, don't apply the theme yet
        self._sel_color = hx
        self._hex_input.blockSignals(True)
        self._hex_input.setText(hx)
        self._hex_input.blockSignals(False)

    def _on_wheel_commit(self, hx: str):
        # Handle released → live-preview the whole interface
        self._set_color(hx, update_wheel=False)

    def _on_hex_edited(self, text: str):
        t = text.strip().lower()
        if t.startswith("#") and len(t) == 7:
            try:
                int(t[1:], 16)
            except ValueError:
                return
            self._set_color(t, update_wheel=True, preview=True)

    def _cancel(self):
        # If a preview was applied, revert to the colour from launch
        if self.on_preview and self._sel_color != self._initial_color:
            self.on_preview(self._initial_color)
        self.hide()

    def _save(self):
        name = self._name_input.text().strip() or _DEFAULT_NAME
        user = self._user_input.text().strip()
        self.saved.emit(name, user, self._sel_color or DEFAULT_UI_COLOR, self._sel_voice)
        self.hide()


class PluginManagerOverlay(QWidget):
    """Floating overlay — lists discovered plugins with per-plugin ON/OFF toggles."""

    _OW = 420

    def __init__(self, plugins: list[dict], parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            PluginManagerOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(6)

        hdr = QLabel("🧩  PLUGIN MANAGER")
        hdr.setFont(_qf(12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(hdr)
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)

        if not plugins:
            empty = QLabel("No plugins found in /plugins.")
            empty.setFont(_qf(8))
            empty.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            lay.addWidget(empty)

        for p in plugins:
            lay.addLayout(self._build_row(p))

        lay.addSpacing(4)
        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(30)
        close_btn.setFont(_qf(9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self.hide)
        lay.addWidget(close_btn)
        self.adjustSize()

    def _build_row(self, p: dict) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(6)

        label_text = p["name"] if p["valid"] else f"{p['name']}  (⚠ {p['file']})"
        lbl = QLabel(label_text)
        lbl.setFont(_qf(8))
        lbl.setStyleSheet(f"color: {C.TEXT if p['valid'] else C.TEXT_DIM}; background: transparent;")
        lbl.setToolTip(p["description"] if p["valid"] else p["error"])
        lbl.setWordWrap(False)
        row.addWidget(lbl, stretch=1)

        btn = QPushButton()
        btn.setFixedSize(72, 24)
        btn.setFont(_qf(7, QFont.Weight.Bold))
        if not p["valid"]:
            btn.setText("BROKEN")
            btn.setEnabled(False)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                }}
            """)
        else:
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._style_toggle(btn, p["enabled"])
            btn.clicked.connect(lambda _, name=p["name"], b=btn: self._toggle(name, b))
        row.addWidget(btn)
        return row

    def _style_toggle(self, btn: QPushButton, enabled: bool):
        if enabled:
            btn.setText("ON")
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: #001a08; color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 3px;
                }}
                QPushButton:hover {{ background: #002010; }}
            """)
        else:
            btn.setText("OFF")
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                }}
                QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
            """)

    def _toggle(self, name: str, btn: QPushButton):
        from memory.config_manager import get_plugin_enabled, save_plugin_enabled
        new_val = not get_plugin_enabled(name)
        save_plugin_enabled(name, new_val)
        self._style_toggle(btn, new_val)


class _HudOverlay(QWidget):
    """Base for the floating panels placed by hand over the HUD.

    They are children of the central widget but sit in no layout, so Qt never
    invalidates the region they occupy when they hide or shrink: the HUD keeps
    painting around them and their last frame stays on screen as a ghost. Any
    overlay positioned with _centre_overlay needs this."""

    def hideEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            # Repaint exactly what we were covering, before we stop covering it.
            p.update(self.geometry())
        super().hideEvent(e)

    def closeEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            p.update(self.geometry())
        super().closeEvent(e)


class ConfirmBanner(_HudOverlay):
    """The gate in front of an action that cannot be taken back.

    The old confirmation was a tool parameter the model filled in itself, which
    means it confirmed its own shutdown requests. This is the interface asking,
    and the answer travels from a human finger to core/confirm.py without the
    model in the loop. Nothing blocks while it is up: the assistant keeps
    talking, so this costs no latency — unlike the old gate, which spent two
    tool round trips on every power command."""

    answered = pyqtSignal(bool)
    _OW = 430

    def __init__(self, title: str, detail: str, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            ConfirmBanner {{
                background: rgba(14, 3, 0, 250);
                border: 1px solid {C.ACC};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)

        hdr = QLabel("⚠  CONFIRM")
        hdr.setFont(_qf(11, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.ACC}; background: transparent;")
        lay.addWidget(hdr)

        ttl = QLabel(title)
        ttl.setWordWrap(True)
        ttl.setFont(_qf(10, QFont.Weight.Bold))
        ttl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        lay.addWidget(ttl)

        if detail:
            dtl = QLabel(detail)
            dtl.setWordWrap(True)
            dtl.setFont(_qf(8))
            dtl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            lay.addWidget(dtl)

        row = QHBoxLayout(); row.setSpacing(8)

        yes = QPushButton("▸  CONFIRM")
        yes.setFixedHeight(32)
        yes.setFont(_qf(9, QFont.Weight.Bold))
        yes.setCursor(Qt.CursorShape.PointingHandCursor)
        yes.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.ACC};
                border: 1px solid {C.ACC}; border-radius: 3px; }}
            QPushButton:hover {{ background: rgba(255,107,0,40); }}
        """)
        yes.clicked.connect(lambda: self.answered.emit(True))
        row.addWidget(yes)

        no = QPushButton("CANCEL")
        no.setFixedHeight(32)
        no.setFont(_qf(9))
        no.setCursor(Qt.CursorShape.PointingHandCursor)
        no.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        no.clicked.connect(lambda: self.answered.emit(False))
        row.addWidget(no)
        lay.addLayout(row)

        # Default focus on CANCEL: if someone hits Enter without reading, the
        # safe answer wins.
        no.setDefault(True)
        no.setFocus()


class AudioDeviceOverlay(_HudOverlay):
    """Choose which microphone MIRA listens to and which speakers it uses.

    Both audio streams used to open with no `device=` at all, so they always
    took the OS default — which on Windows moves by itself the moment a headset
    is plugged in. 'MIRA can't hear me' is usually 'MIRA is listening to the
    webcam'."""

    picked = pyqtSignal()      # emitted after Apply, when something changed
    _OW = 460

    def __init__(self, parent=None):
        super().__init__(parent)
        from core.audio_devices import list_devices, DEFAULT_LABEL
        from memory.config_manager import get_input_device, get_output_device

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            AudioDeviceOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(6)

        hdr = QLabel("🎧  AUDIO DEVICES")
        hdr.setFont(_qf(12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)

        _combo_css = (
            f"QComboBox {{ background: #000d12; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px; }}"
            f"QComboBox:hover {{ border-color: {C.BORDER_B}; }}"
            f"QComboBox QAbstractItemView {{ background: #000d12; color: {C.TEXT}; "
            f"selection-background-color: {C.PRI_GHO}; border: 1px solid {C.BORDER}; }}"
        )

        def _row(label: str, kind: str, current: str) -> QComboBox:
            cap = QLabel(label)
            cap.setFont(_qf(8))
            cap.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            lay.addWidget(cap)

            box = QComboBox()
            box.setFont(_qf(9))
            box.setFixedHeight(30)
            box.setStyleSheet(_combo_css)
            # The list is served from a cache warmed on a background thread at
            # startup, so opening this panel never blocks the Qt thread on the
            # host audio API.
            box.addItem(DEFAULT_LABEL, "")
            for name in list_devices(kind):
                box.addItem(name, name)
            idx = box.findData(current) if current else 0
            box.setCurrentIndex(idx if idx >= 0 else 0)
            if current and idx < 0:
                # Saved device is not plugged in right now. Show it rather than
                # silently resetting the user's choice to default.
                box.addItem(f"{current}  (not connected)", current)
                box.setCurrentIndex(box.count() - 1)
            lay.addWidget(box)
            return box

        self._in_box  = _row("MICROPHONE — what MIRA hears you with",
                             "input", get_input_device())
        lay.addSpacing(4)
        self._out_box = _row("SPEAKERS — what MIRA talks through",
                             "output", get_output_device())

        note = QLabel("Applying reconnects the session. Your conversation is kept.")
        note.setWordWrap(True)
        note.setFont(_qf(7))
        note.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        lay.addSpacing(6)
        lay.addWidget(note)

        row = QHBoxLayout(); row.setSpacing(8)
        ok = QPushButton("▸  APPLY")
        ok.setFixedHeight(32)
        ok.setFont(_qf(9, QFont.Weight.Bold))
        ok.setCursor(Qt.CursorShape.PointingHandCursor)
        ok.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
        """)
        ok.clicked.connect(self._apply)
        row.addWidget(ok)

        cancel = QPushButton("CLOSE")
        cancel.setFixedHeight(32)
        cancel.setFont(_qf(9))
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        cancel.clicked.connect(self.hide)
        row.addWidget(cancel)
        lay.addLayout(row)

    def _apply(self):
        from memory.config_manager import (
            get_input_device, get_output_device,
            save_input_device, save_output_device,
        )
        new_in  = self._in_box.currentData()  or ""
        new_out = self._out_box.currentData() or ""
        changed = (new_in != get_input_device()) or (new_out != get_output_device())
        save_input_device(new_in)
        save_output_device(new_out)
        self.hide()
        # Only rebuild the session if something actually moved — a no-op Apply
        # should not cost a reconnect.
        if changed:
            self.picked.emit()


class MemoryOverlay(_HudOverlay):
    """Everything MIRA has stored about you, and when it learned it.

    Memory used to be a 2200-character store that deleted its oldest entries
    when full and mentioned it only on stdout. The cap is gone; this panel is
    the other half of that change — a memory you cannot inspect is a memory you
    cannot trust, and 'delete' has to be something the person can do."""

    _OW = 520

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            MemoryOverlay {{
                background: rgba(0, 6, 10, 246);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(20, 16, 20, 16)
        self._lay.setSpacing(5)
        self._rebuild()

    def _clear_layout(self):
        """Take every item out of the layout and detach it from the widget tree
        in this call.

        deleteLater() on its own is not enough: it queues destruction for the
        next event-loop pass, and until then the old rows are still children of
        this widget and still paint — which is what drew half of the previous
        panel over the new one. setParent(None) removes them from the tree now;
        deleteLater() then frees them safely."""
        while self._lay.count():
            item = self._lay.takeAt(0)
            w = item.widget()
            if w is not None:
                # hide() stops it painting in this frame; deleteLater() frees it
                # safely afterwards. setParent(None) would also stop the paint,
                # but it turns the widget into a top-level window for the moment
                # between the two calls, which is not something to leave lying
                # around inside a click handler.
                w.hide()
                w.hide()
                w.setParent(None)
                w.deleteLater()
                continue
            sub = item.layout()
            if sub is not None:
                while sub.count():
                    si = sub.takeAt(0)
                    sw = si.widget()
                    if sw is not None:
                        sw.hide()
                        sw.deleteLater()
                sub.deleteLater()

    def _settle(self, before):
        """Size the panel to its content, re-centre it, and repaint what the old
        size covered.

        The re-size has to happen here rather than at the end of _rebuild
        because Qt has not polished the freshly-created children at that point,
        so the size hint it would read is the empty-layout one. Measured: a
        first adjustSize() returned 32 px for a panel whose content needed 155,
        and a second call — after the same widgets had been through the event
        loop — returned 155. So this runs twice: once now, once on the next
        turn, from _rebuild.

        The re-centre and the repaint are needed because the overlay is placed
        by hand and is in no layout: shrinking it leaves it off-centre and
        leaves its former pixels on screen, since nothing tells the parent that
        region changed. The repaint has to cover the union of the old and new
        rectangles."""
        self._lay.invalidate()
        self._lay.activate()
        self.updateGeometry()
        self.adjustSize()

        p = self.parentWidget()
        if p is None:
            self.update()
            return
        self.move(max(0, (p.width()  - self.width())  // 2),
                  max(0, (p.height() - self.height()) // 2))
        p.update(before.united(self.geometry()))
        self.update()

    def _rebuild(self):
        before = self.geometry()
        self._clear_layout()

        from memory.memory_manager import all_entries_for_ui

        hdr = QLabel("🧠  WHAT MIRA REMEMBERS")
        hdr.setFont(_qf(12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._lay.addWidget(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        self._lay.addWidget(sep)

        rows = all_entries_for_ui()

        cap = QLabel(f"{len(rows)} stored facts — newest first. "
                     f"Nothing here is sent anywhere; it lives in "
                     f"memory/long_term.json on this machine.")
        cap.setWordWrap(True)
        cap.setFont(_qf(7))
        cap.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._lay.addWidget(cap)

        if not rows:
            empty = QLabel("Nothing stored yet.")
            empty.setFont(_qf(9))
            empty.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            self._lay.addWidget(empty)
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFixedHeight(min(420, 34 * len(rows) + 10))
            scroll.setStyleSheet(
                f"QScrollArea {{ border: 1px solid {C.BORDER}; border-radius: 3px; "
                f"background: transparent; }}"
            )
            inner = QWidget()
            ilay  = QVBoxLayout(inner)
            ilay.setContentsMargins(6, 6, 6, 6)
            ilay.setSpacing(3)

            for r in rows:
                line = QHBoxLayout(); line.setSpacing(6)
                txt = QLabel(f"<b>{r['key'].replace('_', ' ')}</b> "
                             f"<span style='color:{C.TEXT_MED}'>— {r['value']}</span>")
                txt.setWordWrap(True)
                txt.setFont(_qf(8))
                txt.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
                line.addWidget(txt, 1)

                meta = QLabel(f"{r['category'][:4]} · {r['updated'] or '—'}")
                meta.setFont(_qf(7))
                meta.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
                line.addWidget(meta)

                rm = QPushButton("✕")
                rm.setFixedSize(20, 20)
                rm.setFont(_qf(8, QFont.Weight.Bold))
                rm.setCursor(Qt.CursorShape.PointingHandCursor)
                rm.setToolTip("Forget this")
                rm.setStyleSheet(f"""
                    QPushButton {{ background: transparent; color: {C.TEXT_DIM};
                        border: 1px solid {C.BORDER}; border-radius: 3px; }}
                    QPushButton:hover {{ color: {C.RED}; border-color: {C.RED}; }}
                """)
                rm.clicked.connect(
                    lambda _=False, c=r["category"], k=r["key"]: self._forget(c, k))
                line.addWidget(rm)

                holder = QWidget()
                holder.setLayout(line)
                ilay.addWidget(holder)

            ilay.addStretch()
            scroll.setWidget(inner)
            self._lay.addWidget(scroll)

        close = QPushButton("CLOSE")
        close.setFixedHeight(30)
        close.setFont(_qf(9))
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close.clicked.connect(self.hide)
        self._lay.addWidget(close)

        self._settle(before)
        # …and again once Qt has polished the new children, because the size
        # hint is not final until then. Harmless when the first pass already
        # got it right: _settle is idempotent.
        QTimer.singleShot(0, lambda g=before: self._settle(g))

    def _forget(self, category: str, key: str):
        from memory.memory_manager import forget
        forget(key, category)
        # Rebuild on the NEXT event-loop turn, not inside this click handler.
        # The rebuild destroys the very ✕ button that emitted this signal, and
        # Qt is entitled to touch the sender after a slot returns; tearing it
        # down mid-emission is how a widget ends up half-alive on screen.
        QTimer.singleShot(0, self._rebuild)


class ClipboardPanel(QWidget):
    """Floating panel shown when text is copied — offers quick Mira actions."""

    action_requested = pyqtSignal(str)
    _W, _H = 326, 112

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            ClipboardPanel {{
                background: rgba(0, 8, 14, 248);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._W)
        self._clip_text = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 7)
        lay.setSpacing(4)

        hdr = QHBoxLayout(); hdr.setSpacing(4)
        icon_lbl = QLabel("◈  CLIPBOARD DETECTED")
        icon_lbl.setFont(_qf(7, QFont.Weight.Bold))
        icon_lbl.setStyleSheet(f"color: {C.ACC2}; background: transparent;")
        hdr.addWidget(icon_lbl); hdr.addStretch()
        x_btn = QPushButton("✕")
        x_btn.setFixedSize(16, 16)
        x_btn.setFont(_qf(8))
        x_btn.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")
        x_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        x_btn.clicked.connect(self.hide)
        hdr.addWidget(x_btn)
        lay.addLayout(hdr)

        self._preview = QLabel()
        self._preview.setFont(_qf(8))
        self._preview.setStyleSheet(f"""
            color: {C.TEXT}; background: {C.PANEL2};
            border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 6px;
        """)
        self._preview.setWordWrap(False)
        self._preview.setFixedHeight(28)
        lay.addWidget(self._preview)

        btn_row = QHBoxLayout(); btn_row.setSpacing(4)
        _bs = (f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; "
               f"border: 1px solid {C.BORDER}; border-radius: 2px; }}"
               f"QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}")
        for label, cmd_fmt in [
            ("TRANSLATE", "Translate this text to English: {text}"),
            ("SUMMARISE", "Summarise this: {text}"),
            ("EXPLAIN",   "Explain this: {text}"),
            ("FIX",       "Fix grammar and spelling: {text}"),
        ]:
            b = QPushButton(label)
            b.setFixedHeight(22)
            b.setFont(_qf(7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_bs)
            b.clicked.connect(lambda _, c=cmd_fmt: self._trigger(c))
            btn_row.addWidget(b)
        lay.addLayout(btn_row)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self.hide)
        self.hide()

    def _trigger(self, cmd_fmt: str):
        if self._clip_text:
            self.action_requested.emit(cmd_fmt.format(text=self._clip_text[:800]))
        self.hide()

    def show_clipboard(self, text: str):
        self._clip_text = text
        preview = text[:58].replace('\n', ' ')
        if len(text) > 58:
            preview += "…"
        self._preview.setText(f'"{preview}"')
        self.show(); self.raise_()
        self._dismiss_timer.start(8000)


class PluginSettingsOverlay(QWidget):
    """Floating overlay — renders per-plugin settings forms.

    Fully generic: it iterates the settings schemas a plugin declared via its
    PLUGIN_SETTINGS constant (delivered by PluginRegistry.settings_schemas) and
    builds a form for each. It knows NOTHING about any specific plugin, so the
    core stays clean and plugins remain pure drop-in — install a plugin that
    declares fields (e.g. the 3D-printer suite) and its section appears here;
    install none and this panel simply says there's nothing to configure.
    """

    _test_done = pyqtSignal(str, bool, str)   # namespace, ok, message
    _OW = 540

    def __init__(self, sections: list[dict], parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            PluginSettingsOverlay {{
                background: {C.DARK};
                border: 1px solid {C.BORDER_B};
                border-radius: 18px;
            }}
        """)
        self._sections = sections or []
        self._widgets: dict[tuple, object] = {}    # (namespace, key) -> input widget
        self._types:   dict[tuple, str]    = {}     # (namespace, key) -> field type
        self._status_labels: dict[str, QLabel] = {} # namespace -> status QLabel
        self._test_done.connect(self._on_test_done)

        self._fs = (f"QLineEdit {{ background: {_mix(C.PANEL, C.TEXT, 0.05)}; color: {C.TEXT}; "
                    f"border: 1px solid {C.BORDER}; border-radius: 9px; padding: 4px 10px; }}"
                    f"QLineEdit:focus {{ border: 1px solid {C.PRI}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(8)

        _title = (self._sections[0].get("title") if len(self._sections) == 1 else "Plugin settings")
        root.addWidget(self._lbl(_title or "Settings", 14, True, C.WHITE))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        root.addWidget(sep)

        if not self._sections:
            root.addWidget(self._lbl(
                "No configurable plugins are installed.\nDrop a plugin that needs "
                "settings (like the 3D-printer suite) into the plugins folder and "
                "it will show up here.", 9, color=C.TEXT_DIM))
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setStyleSheet("QScrollArea { background: transparent; border: none; } "
                                 "QScrollBar:vertical { width: 8px; background: transparent; } "
                                 f"QScrollBar::handle:vertical {{ background: {C.BORDER_B}; border-radius: 4px; }}"
                                 "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }")
            inner = QWidget()
            inner.setStyleSheet("background: transparent;")
            form = QVBoxLayout(inner)
            form.setContentsMargins(0, 0, 6, 0)
            form.setSpacing(6)
            for sec in self._sections:
                self._build_section(form, sec)
            form.addStretch(1)
            scroll.setWidget(inner)
            root.addWidget(scroll, 1)

        # ── bottom buttons ───────────────────────────────────────────────────
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        if self._sections:
            save_btn = QPushButton("Save")
            save_btn.setFixedHeight(40)
            save_btn.setFont(_qf(9, QFont.Weight.Bold))
            save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            save_btn.setStyleSheet(_sty("pri", center=True))
            save_btn.clicked.connect(self._save_all)
            btn_row.addWidget(save_btn)

        close_btn = QPushButton("Close")
        close_btn.setFixedHeight(40)
        close_btn.setFont(_qf(9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(_sty("dim", center=True))
        close_btn.clicked.connect(self.hide)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

    # ── helpers ───────────────────────────────────────────────────────────────
    def _lbl(self, txt, fs=9, bold=False, color=C.PRI,
             align=Qt.AlignmentFlag.AlignLeft):
        w = QLabel(txt); w.setAlignment(align); w.setWordWrap(True)
        w.setFont(_qf(fs,
                        QFont.Weight.Bold if bold else QFont.Weight.Normal))
        w.setStyleSheet(f"color: {color}; background: transparent;")
        return w

    def _build_section(self, form: QVBoxLayout, sec: dict):
        ns     = sec.get("namespace") or sec.get("plugin") or "plugin"
        title  = sec.get("title") or ns
        fields = sec.get("fields") or []
        values = sec.get("values") or {}

        form.addSpacing(4)
        if len(self._sections) > 1:                # one section: the dialog title already says it
            form.addWidget(self._lbl(title, 10, True, C.PRI))

        for field in fields:
            _ft = (field.get("type") or "").lower() if isinstance(field, dict) else ""
            if _ft in ("heading", "subheading", "note"):   # layout only: groups a long form into blocks
                if _ft == "heading":
                    form.addSpacing(10)
                    form.addWidget(self._lbl(str(field.get("label", "")), 10, True, C.WHITE))
                    _ln = QFrame()
                    _ln.setFixedHeight(1)
                    _ln.setStyleSheet(f"background: {C.BORDER};")
                    form.addWidget(_ln)
                elif _ft == "subheading":
                    form.addSpacing(6)
                    form.addWidget(self._lbl(str(field.get("label", "")), 9, True, C.PRI))
                else:
                    form.addWidget(self._lbl(str(field.get("label", "")), 8, color=C.TEXT_DIM))
                continue
            if not isinstance(field, dict) or not field.get("key"):
                continue
            key   = field["key"]
            ftype = (field.get("type") or "text").lower()
            label = field.get("label") or key
            default = field.get("default")
            stored  = values.get(key, default)

            form.addWidget(self._lbl(label, 9, color=C.TEXT_DIM))

            if ftype == "choice":
                w = QComboBox()
                w.addItems([str(o) for o in field.get("options", [])])
                w.setFont(_qf(9))
                w.setFixedHeight(36)
                w.setStyleSheet(
                    f"QComboBox {{ background: #000d12; color: {C.TEXT}; "
                    f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 2px 8px; }}"
                    f"QComboBox QAbstractItemView {{ background: #000d12; color: {C.TEXT}; "
                    f"selection-background-color: {C.PRI_GHO}; }}")
                if stored is not None:
                    w.setCurrentText(str(stored))
            elif ftype == "toggle":
                w = QPushButton()
                w.setCheckable(True)
                w.setChecked(bool(stored))
                w.setFixedHeight(36)
                w.setFont(_qf(8, QFont.Weight.Bold))
                w.setCursor(Qt.CursorShape.PointingHandCursor)
                self._style_toggle(w)
                w.toggled.connect(lambda _=False, b=w: self._style_toggle(b))
            else:  # text / password
                w = QLineEdit("" if stored is None else str(stored))
                w.setFont(_qf(10))
                w.setFixedHeight(36)
                w.setStyleSheet(self._fs)
                if field.get("placeholder"):
                    w.setPlaceholderText(str(field["placeholder"]))
                if ftype == "password":
                    w.setEchoMode(QLineEdit.EchoMode.Password)

            self._widgets[(ns, key)] = w
            self._types[(ns, key)]   = ftype
            form.addWidget(w)

        # optional test/connect action button + status line
        action = sec.get("action")
        if isinstance(action, dict) and callable(action.get("run")):
            form.addSpacing(2)
            ab = QPushButton(str(action.get("label") or "TEST"))
            ab.setFixedHeight(38)
            ab.setFont(_qf(8, QFont.Weight.Bold))
            ab.setCursor(Qt.CursorShape.PointingHandCursor)
            ab.setStyleSheet(_sty("pri", center=True))
            ab.clicked.connect(lambda _=False, n=ns: self._run_action(n))
            form.addWidget(ab)

        status = self._lbl("", 8, color=C.TEXT_DIM)
        self._status_labels[ns] = status
        form.addWidget(status)

        line = QFrame(); line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color: {C.BORDER}; margin: 4px 0;")
        form.addWidget(line)

    def _style_toggle(self, btn: QPushButton):
        on = btn.isChecked()
        btn.setText("ON" if on else "OFF")
        btn.setStyleSheet(_sty("on" if on else "off", center=True))

    # ── data ──────────────────────────────────────────────────────────────────
    def _gather(self, ns: str) -> dict:
        out = {}
        for (n, key), w in self._widgets.items():
            if n != ns:
                continue
            t = self._types.get((n, key), "text")
            if t == "choice":
                out[key] = w.currentText()
            elif t == "toggle":
                out[key] = w.isChecked()
            else:
                out[key] = w.text().strip()
        return out

    def _save_ns(self, ns: str):
        from memory.config_manager import save_plugin_config
        save_plugin_config(ns, self._gather(ns))

    def _save_all(self):
        for sec in self._sections:
            ns = sec.get("namespace") or sec.get("plugin")
            if ns:
                self._save_ns(ns)
                lbl = self._status_labels.get(ns)
                if lbl:
                    lbl.setText("Saved ✓")
                    lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")

    def _run_action(self, ns: str):
        sec = next((s for s in self._sections
                    if (s.get("namespace") or s.get("plugin")) == ns), None)
        if not sec:
            return
        run_fn = (sec.get("action") or {}).get("run")
        if not callable(run_fn):
            return
        self._save_ns(ns)                 # persist what the user typed before testing
        values = self._gather(ns)
        lbl = self._status_labels.get(ns)
        if lbl:
            lbl.setText("Testing…")
            lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")

        def worker():
            try:
                res = run_fn(values)
                if isinstance(res, tuple) and len(res) == 2:
                    ok, msg = bool(res[0]), str(res[1])
                else:
                    ok, msg = bool(res), str(res)
            except Exception as e:
                ok, msg = False, str(e)
            self._test_done.emit(ns, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_test_done(self, ns: str, ok: bool, msg: str):
        lbl = self._status_labels.get(ns)
        if not lbl:
            return
        lbl.setText(msg)
        color = C.PRI if ok else "#ff6b6b"
        lbl.setStyleSheet(f"color: {color}; background: transparent;")


class RemoteKeyOverlay(QWidget):
    """Floating overlay — QR code for instant phone pairing + manual key fallback."""

    closed = pyqtSignal()

    _OW, _OH = 400, 465

    def __init__(self, url: str, key: str, auto_login_url: str = "",
                 manual_url: str = "", expiry_secs: int = 600, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            RemoteKeyOverlay {{
                background: rgba(0, 4, 12, 0.95);
                border: 1px solid {C.BORDER_B};
                border-radius: 14px;
            }}
        """)
        self._expiry          = time.time() + expiry_secs
        self._on_new_key      = None
        self._auto_login_url  = auto_login_url
        self._manual_url      = manual_url or url

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(5)

        def _lbl(txt, fs=9, bold=False, color=C.PRI,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(_qf(fs,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            w.setWordWrap(True)
            return w

        lay.addWidget(_lbl("◈  REMOTE ACCESS", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep)

        # ── QR code ───────────────────────────────────────────────────────────
        self._qr_label = QLabel()
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setFixedSize(176, 176)
        self._qr_label.setStyleSheet(
            "background: white; border-radius: 10px; padding: 4px;"
        )
        qr_row = QHBoxLayout()
        qr_row.addStretch()
        qr_row.addWidget(self._qr_label)
        qr_row.addStretch()
        lay.addLayout(qr_row)

        self._update_qr(auto_login_url)

        lay.addWidget(_lbl("Scan with phone camera to connect instantly", 8, color=C.TEXT_DIM))

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep2)

        lay.addWidget(_lbl("Or enter manually:", 7, color=C.TEXT_DIM,
                           align=Qt.AlignmentFlag.AlignLeft))

        self._url_lbl = QLabel(self._manual_url)
        self._url_lbl.setFont(_qf(8))
        self._url_lbl.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        self._url_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._url_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self._url_lbl)

        self._key_lbl = QLabel(key)
        self._key_lbl.setFont(_qf(28, QFont.Weight.Bold))
        self._key_lbl.setStyleSheet(f"""
            color: {C.ACC};
            background: {C.PANEL2};
            border: 1px solid {C.BORDER_B};
            border-radius: 8px;
            padding: 6px 4px;
            letter-spacing: 10px;
        """)
        self._key_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._key_lbl)

        self._timer_lbl = QLabel()
        self._timer_lbl.setFont(_qf(8))
        self._timer_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._timer_lbl)

        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        new_btn = QPushButton("NEW KEY")
        new_btn.setFixedHeight(32)
        new_btn.setFont(_qf(8, QFont.Weight.Bold))
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL}; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 5px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
        """)
        new_btn.clicked.connect(self._refresh_key)
        btn_row.addWidget(new_btn)

        close_btn = QPushButton("DISMISS")
        close_btn.setFixedHeight(32)
        close_btn.setFont(_qf(8, QFont.Weight.Bold))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self._do_close)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        self._ctimer = QTimer(self)
        self._ctimer.timeout.connect(self._tick)
        self._ctimer.start(1000)
        self._tick()

    def set_new_key_callback(self, fn) -> None:
        self._on_new_key = fn

    def _update_qr(self, url: str) -> None:
        if not url:
            self._qr_label.setText("—")
            return
        try:
            import qrcode as _qrmod
            from io import BytesIO
            qr = _qrmod.QRCode(
                box_size=5, border=2,
                error_correction=_qrmod.constants.ERROR_CORRECT_M,
            )
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            buf = BytesIO()
            img.save(buf, format="PNG")
            px = QPixmap()
            px.loadFromData(buf.getvalue())
            self._qr_label.setPixmap(
                px.scaled(170, 170,
                          Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
            )
        except ImportError:
            self._qr_label.setText("pip install\nqrcode[pil]")
            self._qr_label.setFont(_qf(8))
            self._qr_label.setStyleSheet(
                "color: #888; background: white; border-radius: 10px; padding: 4px;"
            )
        except Exception:
            self._qr_label.setText(url[:28])
            self._qr_label.setFont(_qf(7))
            self._qr_label.setStyleSheet(
                f"color: {C.PRI}; background: white; border-radius: 10px; padding: 4px;"
            )

    def _tick(self):
        remaining = max(0, int(self._expiry - time.time()))
        m, s = divmod(remaining, 60)
        self._timer_lbl.setText(f"Key expires in  {m:02d}:{s:02d}")
        if remaining == 0:
            self._do_close()

    def mark_connected(self) -> None:
        """Call from any thread when a phone successfully connects."""
        self._ctimer.stop()
        self._key_lbl.setText("CONNECTED")
        self._key_lbl.setStyleSheet(f"""
            color: {C.GREEN};
            background: rgba(34,197,94,0.08);
            border: 2px solid rgba(34,197,94,0.4);
            border-radius: 8px;
            padding: 6px 4px;
            letter-spacing: 4px;
        """)
        self._qr_label.setText("✓")
        self._qr_label.setFont(_qf(54, QFont.Weight.Bold))
        self._qr_label.setStyleSheet(
            "color: #00ff88; background: #001a0d; border-radius: 10px;"
        )
        self._timer_lbl.setText("Phone connected — MIRA ready")
        self._timer_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")

    def _refresh_key(self):
        if self._on_new_key:
            result = self._on_new_key()
            if result:
                url    = result[0]
                key    = result[1]
                auto   = result[2] if len(result) >= 3 else ""
                manual = result[3] if len(result) >= 4 else url
                self._manual_url     = manual or url
                self._url_lbl.setText(self._manual_url)
                self._key_lbl.setText(key)
                self._auto_login_url = auto
                self._update_qr(auto or url)
                self._expiry = time.time() + 600
                self._key_lbl.setStyleSheet(f"""
                    color: {C.ACC};
                    background: {C.PANEL2};
                    border: 1px solid {C.BORDER_B};
                    border-radius: 8px;
                    padding: 6px 4px;
                    letter-spacing: 10px;
                """)
                self._timer_lbl.setStyleSheet(
                    f"color: {C.TEXT_MED}; background: transparent;"
                )
                self._ctimer.start(1000)
                self._tick()

    def _do_close(self):
        self._ctimer.stop()
        self.hide()
        self.closed.emit()


class _NullSplit:
    """Stands in for the centre splitter in the Glass layout, where the result
    cards float instead of resizing the HUD."""

    def __init__(self, host):
        self._host = host

    def height(self) -> int:
        return self._host.height()

    def setSizes(self, *_a, **_k) -> None:
        return None


class _ShowHideWatcher(QObject):
    """Re-lays out the stage whenever a floating card is shown or hidden."""

    def __init__(self, cb, parent=None):
        super().__init__(parent)
        self._cb = cb

    def eventFilter(self, _obj, ev):                       # noqa: N802
        if ev.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            QTimer.singleShot(0, self._cb)
        return False


def _safe_emit(owner, name: str, *args) -> None:
    """Emit signal `name` of `owner` from a worker thread. If the window was closed while the work was
    still running, the owner is already gone (even looking up the signal fails): that is fine, so say
    nothing instead of printing a traceback."""
    try:
        getattr(owner, name).emit(*args)
    except RuntimeError:
        pass


class _AskSignals(QObject):
    done = pyqtSignal(object)


class _PresetDialog(QDialog):
    """Set up a preset: fill in a few answers, see EXACTLY what will change, then Apply."""

    def __init__(self, parent, preset: dict):
        super().__init__(parent)
        from core import presets
        self._presets = presets
        self._preset = preset
        self.result_info = None
        self.setWindowTitle(preset["title"])
        self.resize(560, 480)
        self.setStyleSheet(f"QDialog {{ background: {C.DARK}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(8)

        def lab(text, size=9, color=None, bold=False):
            lb = QLabel(text)
            lb.setWordWrap(True)
            lb.setFont(_qf(size, QFont.Weight.Bold if bold else QFont.Weight.Normal))
            lb.setStyleSheet(f"color: {color or C.TEXT_DIM}; background: transparent;")
            return lb
        lay.addWidget(lab(f"{preset['icon']}  {preset['title']}", 14, C.WHITE, True))
        lay.addWidget(lab(preset["description"], 9, C.TEXT_MED))
        self._edits = {}
        style = (f"QLineEdit {{ background: {_mix(C.PANEL, C.TEXT, 0.05)}; color: {C.TEXT}; "
                 f"border: 1px solid {C.BORDER}; border-radius: 9px; padding: 4px 10px; }}")
        for f in preset["inputs"]:
            lay.addWidget(lab(f["label"] + (" *" if f["required"] else ""), 8))
            e = QLineEdit()
            e.setPlaceholderText(f["placeholder"])
            e.setText(f["default"])
            e.setFixedHeight(36)
            e.setFont(_qf(9))
            e.setStyleSheet(style)
            e.textChanged.connect(lambda _t="": self._update())
            lay.addWidget(e)
            self._edits[f["key"]] = e
        lay.addWidget(lab("WHAT WILL CHANGE", 8, C.TEXT_DIM, True))
        self._plan = lab("", 9, C.TEXT)
        lay.addWidget(self._plan)
        self._warn = lab("", 8, "#e0a93b")
        lay.addWidget(self._warn)
        lay.addStretch(1)
        row = QHBoxLayout()
        self._apply = QPushButton("Apply")
        self._apply.setFixedHeight(40)
        self._apply.setFont(_qf(9, QFont.Weight.Bold))
        self._apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply.setStyleSheet(_sty("pri", center=True))
        self._apply.clicked.connect(self._do_apply)
        cancel = QPushButton("Cancel")
        cancel.setFixedHeight(40)
        cancel.setFont(_qf(9))
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setStyleSheet(_sty("dim", center=True))
        cancel.clicked.connect(self.reject)
        row.addWidget(self._apply, 2)
        row.addWidget(cancel, 1)
        lay.addLayout(row)
        self._update()

    def values(self) -> dict:
        return {k: e.text() for k, e in self._edits.items()}

    def _update(self):
        pv = self._presets.preview(self._preset["id"], self.values())
        if pv["ok"]:
            self._plan.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
            self._plan.setText("\n".join("•  " + l for l in pv["lines"]))
            self._warn.setText("\n".join(pv["warnings"]))
        else:
            self._plan.setStyleSheet("color: #e0a93b; background: transparent;")
            self._plan.setText(pv["error"])
            self._warn.setText("")
        self._apply.setEnabled(pv["ok"])

    def _do_apply(self):
        self.result_info = self._presets.apply(self._preset["id"], self.values())
        self.accept()


class _AgentSignals(QObject):
    """Carries an agent's progress lines and its final result from the worker thread to the UI."""
    progress = pyqtSignal(str)
    done = pyqtSignal(object)


class _HealthSignals(QObject):
    done = pyqtSignal(object)


def _fuzzy(query: str, text: str):
    """Score for how well `query` matches `text` (None = no match). Every query letter must
    appear in order; word starts and consecutive letters score higher. Case-insensitive."""
    q, s = query.lower().replace(" ", ""), text.lower()
    if not q:
        return 0
    score, pos, last, runs = 0, 0, -2, 0
    for ch in q:
        i = s.find(ch, pos)
        if i < 0:
            return None
        if i == last + 1:
            score += 3                                            # consecutive letters
        else:
            runs += 1                                             # a jump: the match restarts here
            score += 1
        if i == 0 or s[i - 1] in " -:/(":
            score += 4                                            # start of a word
        last, pos = i, i + 1
    if len(q) >= 3 and runs > 3:
        return None                                               # letters scattered over the sentence: not a match
    if s.startswith(q):
        score += 12
    elif q in s:
        score += 8
    return score


class CommandPalette(QDialog):
    """Ctrl+K: type a few letters, press Enter. Every setting and action in one box."""
    recent: list = []                                              # titles, newest first

    def __init__(self, parent, actions):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self._actions = actions                                    # [(title, hint, callable)]
        self.chosen = None
        self.setModal(True)
        self.setObjectName("Palette")
        self.setStyleSheet(f"QDialog#Palette {{ background: {C.DARK}; border: 1px solid {C.BORDER_B}; "
                           f"border-radius: 16px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(8)
        self._edit = QLineEdit()
        self._edit.setPlaceholderText("Type a setting or action...   (Esc to close)")
        self._edit.setFont(_qf(11))
        self._edit.setFixedHeight(44)
        self._edit.setStyleSheet(f"QLineEdit {{ background: {_mix(C.PANEL, C.TEXT, 0.05)}; color: {C.TEXT}; "
                                 f"border: 1px solid {C.BORDER_B}; border-radius: 12px; padding: 0 14px; }}")
        lay.addWidget(self._edit)
        self._list = QListWidget()
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setStyleSheet(
            f"QListWidget {{ background: transparent; outline: none; }} "
            f"QListWidget::item {{ border-radius: 10px; padding: 7px 10px; color: {C.TEXT_MED}; }} "
            f"QListWidget::item:selected {{ background: {_mix(C.PANEL, C.PRI, 0.2)}; color: {C.WHITE}; }}")
        lay.addWidget(self._list, 1)
        self._foot = QLabel("↑ ↓ to move   ·   Enter to run   ·   Esc to close")
        self._foot.setFont(_qf(8))
        self._foot.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        lay.addWidget(self._foot)
        self._edit.textChanged.connect(self._filter)
        self._edit.returnPressed.connect(self._run)
        self._list.itemActivated.connect(lambda _i: self._run())
        self._filter("")
        w = 580
        h = 420
        if parent is not None:
            pw = parent.window()
            self.setGeometry(pw.x() + (pw.width() - w) // 2, pw.y() + max(40, pw.height() // 6), w, h)

    def _filter(self, text: str):
        self._list.clear()
        scored = []
        for title, hint, fn in self._actions:
            sc = _fuzzy(text, title + " " + hint)
            if sc is None:
                continue
            if title in CommandPalette.recent and not text:
                sc += 50 - CommandPalette.recent.index(title)       # recently used first when the box is empty
            scored.append((sc, title, hint, fn))
        scored.sort(key=lambda x: -x[0])
        for _sc, title, hint, fn in scored[:9]:
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, fn)
            it.setData(Qt.ItemDataRole.UserRole + 1, title)
            lb = QLabel(f"<span style='color:{C.WHITE}; font-weight:600'>{title}</span>"
                        f"<br><span style='color:{C.TEXT_DIM}; font-size:11px'>{hint}</span>")
            lb.setStyleSheet("background: transparent;")
            it.setSizeHint(QSize(100, 52))
            self._list.addItem(it)
            self._list.setItemWidget(it, lb)
        if self._list.count():
            self._list.setCurrentRow(0)
        self._foot.setText("↑ ↓ to move   ·   Enter to run   ·   Esc to close" if self._list.count()
                           else "Nothing matches. Try other words.")

    def _run(self):
        it = self._list.currentItem()
        if it is None:
            return
        title = it.data(Qt.ItemDataRole.UserRole + 1)
        CommandPalette.recent = [title] + [x for x in CommandPalette.recent if x != title][:12]
        self.chosen = it.data(Qt.ItemDataRole.UserRole)
        self.accept()

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self._list.count():
            row = self._list.currentRow() + (1 if k == Qt.Key.Key_Down else -1)
            self._list.setCurrentRow(max(0, min(self._list.count() - 1, row)))
            return
        super().keyPressEvent(e)


class _AiCheckSignals(QObject):
    """Lets the health-check thread hand its result back to the UI thread safely."""
    done = pyqtSignal(object)


class MainWindow(QMainWindow):
    _log_sig        = pyqtSignal(str)
    _state_sig      = pyqtSignal(str)
    _content_sig    = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _reconfig_sig   = pyqtSignal()           # trigger setup overlay from any thread
    _camera_sig     = pyqtSignal(bytes)      # show camera frame preview (small overlay)
    _cam_stream_sig = pyqtSignal(bool)       # True=start live stream, False=stop
    _cam_frame_sig  = pyqtSignal(bytes)      # live camera frame → HUD area
    _clipboard_sig  = pyqtSignal(str)        # clipboard text changed (thread-safe)
    _confirm_sig    = pyqtSignal(str, str)   # (title, detail) — irreversible-action gate
    _confirm_hide_sig = pyqtSignal()
    _wake_dl_sig    = pyqtSignal(bool, str)  # wake-word install finished (ok, message)
    _quiz_sig       = pyqtSignal(str, object, object)  # (topic, questions, grader)
    _quiz_hide_sig  = pyqtSignal()
    _review_sig     = pyqtSignal(str, str, object, object)  # document review payload

    def __init__(self, face_path: str):
        super().__init__()
        self._face_path = face_path

        # Load customization from config
        _cfg = _read_full_config()
        self._assistant_name: str = (_cfg.get("assistant_name") or _DEFAULT_NAME).strip()
        _display = _disp_name(self._assistant_name)

        # Apply the saved UI colour BEFORE panels/stylesheets are built
        _ui_color = (_cfg.get("ui_color") or "").strip()
        if _ui_color and _ui_color.lower() != DEFAULT_UI_COLOR \
                and not (PRO and _ui_color.lower() == "#00d4ff"):   # legacy classic default
            apply_ui_accent(_ui_color)

        self.setWindowTitle(f"{_display} — {APP_VERSION}")
        self.setMinimumSize(_MIN_W, _MIN_H)
        self.resize(_DEFAULT_W, _DEFAULT_H)

        screen = QApplication.primaryScreen().availableGeometry()
        self.move(
            (screen.width()  - _DEFAULT_W) // 2,
            (screen.height() - _DEFAULT_H) // 2,
        )

        self.on_text_command   = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_interrupt      = None   # callable: () -> None — stop MIRA mid-speech
        self.on_voice_change   = None   # callable: () -> None — rebuild session with new voice
        self.on_audio_device_change = None  # callable: () -> None — reopen audio streams
        self._confirm_overlay  = None   # live ConfirmBanner, if one is on screen
        self.get_plugins       = None   # callable: () -> list[dict], set by JarvisLive
        self.get_plugin_settings = None # callable: () -> list[dict] settings schemas, set by JarvisLive
        self.on_wake_toggle    = None   # callable: (enable: bool) -> str, set by JarvisLive
        self.on_wake_manual    = None   # callable: () -> None — manual sleep/wake
        self.on_push_to_talk   = None   # callable: (enable: bool) -> str scope
        self.ptt_hold          = None   # callable: (held: bool) -> None — windowed chord
        self.wake_get_state    = None   # callable: () -> dict {enabled, awake, ready}
        self._muted            = False
        self._current_file: str | None = None
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._customize_overlay: CustomizeOverlay | None = None

        self._stage = None
        self._stage_info = {}
        central = QWidget()
        if GLASS:
            central.setObjectName("Stage")
            central.setStyleSheet(f"QWidget#Stage {{ background: {C.BG}; }}")
        else:
            central.setStyleSheet(f"background: {C.BG};")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self._left_panel = self._build_left_panel()
        body.addWidget(self._left_panel, stretch=0)

        # Center column: HUD + resizable content panel via QSplitter
        self.hud = HudCanvas(face_path, _display)
        self.hud.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._content_panel = self._build_content_panel()
        self._quiz_panel = self._build_quiz_panel()

        # Live camera container — replaces HUD when camera stream is active
        _cam_cont = QWidget()
        _cam_cont.setStyleSheet("background: #000308;")
        _cam_v = QVBoxLayout(_cam_cont)
        _cam_v.setContentsMargins(0, 0, 0, 0)
        _cam_v.setSpacing(0)
        _cam_hdr = QHBoxLayout()
        _cam_hdr.setContentsMargins(8, 5, 8, 5)
        _cam_title = QLabel("◈  CAMERA FEED")
        _cam_title.setFont(_qf(8, QFont.Weight.Bold))
        _cam_title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        _cam_hdr.addWidget(_cam_title)
        _cam_hdr.addStretch()
        _cam_x = QPushButton("✕  CLOSE")
        _cam_x.setFont(_qf(8, QFont.Weight.Bold))
        _cam_x.setCursor(Qt.CursorShape.PointingHandCursor)
        _cam_x.setStyleSheet(f"""
            QPushButton {{
                color: {C.TEXT_DIM}; background: transparent;
                border: none; padding: 2px 6px;
            }}
            QPushButton:hover {{ color: {C.PRI}; }}
        """)
        _cam_x.clicked.connect(self.stop_camera_stream)
        _cam_hdr.addWidget(_cam_x)
        _cam_v.addLayout(_cam_hdr)
        self._cam_live_lbl = QLabel()
        self._cam_live_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_live_lbl.setStyleSheet("background: transparent;")
        self._cam_live_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        _cam_v.addWidget(self._cam_live_lbl, stretch=1)

        # Stack: 0 = animated HUD, 1 = live camera
        self._hud_cam_stack = QStackedWidget()
        self._hud_cam_stack.addWidget(self.hud)
        self._hud_cam_stack.addWidget(_cam_cont)

        self._center_split = QSplitter(Qt.Orientation.Vertical)
        self._center_split.setStyleSheet(f"""
            QSplitter::handle {{
                background: {C.BG if PRO else C.BORDER};
                height: {6 if PRO else 4}px;
            }}
            QSplitter::handle:hover {{
                background: {C.PRI_DIM};
            }}
        """)
        self._center_split.addWidget(self._hud_cam_stack)
        self._center_split.addWidget(self._content_panel)
        self._center_split.addWidget(self._quiz_panel)
        self._center_split.setStretchFactor(0, 3)
        self._center_split.setStretchFactor(1, 1)
        self._center_split.setCollapsible(0, False)
        body.addWidget(self._center_split, stretch=5)

        self._right_panel = self._build_right_panel()
        body.addWidget(self._right_panel, stretch=0)

        root.addLayout(body, stretch=1)
        root.addWidget(self._build_footer())
        if GLASS:
            self._convert_to_glass(central, root)
            if MIRA:
                self._apply_mira_chrome()

        # Quick-access drawer (floating overlay, built after central widget layout is done)
        self._quick_drawer = self._build_quick_drawer()
        self._update_autostart_btn(self._check_autostart())
        from memory.config_manager import get_brief_enabled as _gbe
        self._update_brief_btn(_gbe())

        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(1000)
        self._tick_clock()

        # Metric update timer
        self._metric_tmr = QTimer(self)
        self._metric_tmr.timeout.connect(self._update_metrics)
        self._metric_tmr.start(2000)
        self._update_metrics()

        self._log_sig.connect(self._log.append_log)
        self._log._ai_name_lc = self._assistant_name.lower()
        self._state_sig.connect(self._apply_state)
        self._content_sig.connect(self._show_content)
        self._reconfig_sig.connect(self._show_setup)
        self._camera_sig.connect(self._show_camera_frame)
        self._confirm_sig.connect(self._show_confirm_banner)
        self._confirm_hide_sig.connect(self._hide_confirm_banner)
        self._cam_stream_sig.connect(self._on_cam_stream)
        self._cam_frame_sig.connect(self._on_cam_frame)
        self._clipboard_sig.connect(self._show_clipboard_panel)
        self._wake_dl_sig.connect(self._on_wake_install_done)
        self._quiz_sig.connect(self._show_quiz)
        self._quiz_hide_sig.connect(self._hide_quiz)
        self._review_sig.connect(self._show_review)
        self._cam_stop = threading.Event()

        # Camera preview overlay (child of central widget, positioned in resizeEvent)
        self._cam_preview = _CameraPreview(self.centralWidget())

        # Clipboard panel (child of central widget, bottom-center)
        self._clipboard_panel = ClipboardPanel(self.centralWidget())
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)

        self._overlay: SetupOverlay | None = None
        if GLASS:
            QTimer.singleShot(0, self._sync_stage)
        self._ready = self._check_config()
        if not self._ready:
            self._show_setup()

        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_intr = QShortcut(QKeySequence("Escape"), self)
        sc_intr.activated.connect(self._do_interrupt)

    def _show_camera_frame(self, img_bytes: bytes):
        """Slot — display camera preview overlay (main thread)."""
        self._cam_preview.show_frame(img_bytes)
        cw = self.centralWidget()
        pw = _CameraPreview._W
        ph = self._cam_preview.height()
        self._cam_preview.setGeometry(
            cw.width() - _RIGHT_W - pw - 12,
            cw.height() - ph - 28,
            pw, ph,
        )

    # --- Live camera stream in HUD area ------------------------------------
    def _on_cam_stream(self, start: bool) -> None:
        if start:
            self._hud_cam_stack.setCurrentIndex(1)
        else:
            self._hud_cam_stack.setCurrentIndex(0)
            self._cam_live_lbl.clear()

    def _on_cam_frame(self, data: bytes) -> None:
        px = QPixmap()
        px.loadFromData(data)
        if not px.isNull():
            w, h = self._cam_live_lbl.width(), self._cam_live_lbl.height()
            if w > 1 and h > 1:
                self._cam_live_lbl.setPixmap(
                    px.scaled(w, h,
                              Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
                )

    def start_camera_stream(self) -> None:
        self._cam_stop.clear()
        self._cam_stream_sig.emit(True)
        t = threading.Thread(target=self._cam_loop, daemon=True, name="cam-stream")
        t.start()

    def _cam_loop(self) -> None:
        try:
            import cv2
            # Reuse camera index detected by screen_processor (cached in api_keys.json)
            cam_idx = 0
            try:
                import json as _j
                cfg = _j.loads((CONFIG_DIR / "api_keys.json").read_text())
                cam_idx = int(cfg.get("camera_index", 0))
            except Exception:
                pass
            try:
                backend = cv2.CAP_DSHOW if _OS == "Windows" else cv2.CAP_ANY
            except AttributeError:
                backend = 0
            cap = cv2.VideoCapture(cam_idx, backend)
            if not cap.isOpened():
                cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                return
            # warm-up frames
            for _ in range(5):
                cap.read()
            while not self._cam_stop.wait(0.033) and cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None:
                    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
                    self._cam_frame_sig.emit(buf.tobytes())
            cap.release()
        except Exception as e:
            print(f"[Camera] Stream error: {e}")
        finally:
            self._cam_stream_sig.emit(False)

    def stop_camera_stream(self) -> None:
        self._cam_stop.set()

    # ------------------------------------------------------------------
    # Icon generation — arc-reactor style, rendered with Pillow
    # ------------------------------------------------------------------
    @staticmethod
    def _build_jarvis_icon(out_path: Path) -> bool:
        """
        Render a MIRA arc-reactor icon at 4× resolution and downsample
        for crisp results at all sizes. Saves a multi-res .ico to out_path.
        Returns True on success.
        """
        try:
            import math
            import PIL.Image
            import PIL.ImageDraw
            import PIL.ImageFilter
        except ImportError:
            return False

        CYAN   = (0, 212, 255)
        DIM    = (0, 100, 140)
        DARK   = (0, 6, 10)
        GLOW   = (0, 160, 200)
        WHITE  = (220, 240, 255)

        def _render(sz: int) -> PIL.Image.Image:
            S  = sz * 4                     # draw at 4× then downscale
            img = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            d   = PIL.ImageDraw.Draw(img)
            cx = cy = S // 2

            # ── filled background circle ──────────────────────────────────
            R = S // 2 - 2
            d.ellipse([cx-R, cy-R, cx+R, cy+R], fill=(*DARK, 255))

            # ── outer border ring ─────────────────────────────────────────
            lw = max(2, S // 40)
            d.ellipse([cx-R, cy-R, cx+R, cy+R],
                      outline=(*CYAN, 220), width=lw)

            # ── mid decorative ring ───────────────────────────────────────
            R2 = int(R * 0.72)
            d.ellipse([cx-R2, cy-R2, cx+R2, cy+R2],
                      outline=(*DIM, 180), width=max(1, lw // 2))

            # ── 6 radial spokes (hex bolt) ────────────────────────────────
            R_inner = int(R * 0.30)
            R_outer = int(R * 0.62)
            spoke_w = max(1, S // 80)
            for i in range(6):
                angle = math.radians(i * 60 - 30)
                x1 = cx + int(R_inner * math.cos(angle))
                y1 = cy + int(R_inner * math.sin(angle))
                x2 = cx + int(R_outer * math.cos(angle))
                y2 = cy + int(R_outer * math.sin(angle))
                d.line([x1, y1, x2, y2], fill=(*GLOW, 200), width=spoke_w)

            # ── 6 tick marks on outer ring ────────────────────────────────
            for i in range(6):
                angle = math.radians(i * 60)
                for dr in range(lw * 2):
                    rx = (R - lw - dr)
                    d.point(
                        [cx + int(rx * math.cos(angle)),
                         cy + int(rx * math.sin(angle))],
                        fill=(*WHITE, 220),
                    )

            # ── inner glowing ring ────────────────────────────────────────
            Ri = int(R * 0.26)
            d.ellipse([cx-Ri, cy-Ri, cx+Ri, cy+Ri],
                      outline=(*CYAN, 255), width=max(2, lw))

            # ── bright glow soft blur applied before core ─────────────────
            # (draw a slightly larger cyan circle on a separate layer)
            glow_layer = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            gd = PIL.ImageDraw.Draw(glow_layer)
            Rc = int(R * 0.13)
            gd.ellipse([cx-Rc*2, cy-Rc*2, cx+Rc*2, cy+Rc*2],
                       fill=(*CYAN, 110))
            glow_layer = glow_layer.filter(PIL.ImageFilter.GaussianBlur(S // 14))
            img = PIL.Image.alpha_composite(img, glow_layer)
            d   = PIL.ImageDraw.Draw(img)

            # ── core dot ──────────────────────────────────────────────────
            d.ellipse([cx-Rc, cy-Rc, cx+Rc, cy+Rc], fill=(*WHITE, 255))

            # ── downscale to target size ──────────────────────────────────
            return img.resize((sz, sz), PIL.Image.LANCZOS)

        try:
            sizes  = [256, 128, 64, 48, 32, 16]
            frames = [_render(s) for s in sizes]
            frames[0].save(
                out_path,
                format="ICO",
                append_images=frames[1:],
                sizes=[(s, s) for s in sizes],
            )
            return True
        except Exception as e:
            print(f"[Shortcut] ⚠️  Icon generation failed: {e}")
            return False

    @staticmethod
    def _create_lnk_windows(lnk: str, target: str, args: str,
                             work_dir: str, icon_loc: str) -> None:
        """
        Create a Windows .lnk shortcut WITHOUT launching PowerShell or cmd.
        Tries win32com (pywin32) first; falls back to wscript.exe + VBScript.
        wscript.exe is a GUI-mode host — it never opens a console window.
        """
        # ── Option 1: pywin32 (pure Python COM, zero subprocess) ──────────
        try:
            from win32com.client import Dispatch   # type: ignore
            sh = Dispatch("WScript.Shell")
            sc = sh.CreateShortCut(lnk)
            sc.TargetPath       = target
            sc.Arguments        = f'"{args}"'
            sc.WorkingDirectory = work_dir
            sc.Description      = "J.A.R.V.I.S AI Assistant"
            sc.IconLocation     = icon_loc
            sc.save()
            return
        except ImportError:
            pass

        # ── Option 2: wscript.exe + VBScript (always available on Windows,
        #    GUI-mode executable — never opens a console window) ────────────
        vbs = "\n".join([
            'Set ws = CreateObject("WScript.Shell")',
            f'Set sc = ws.CreateShortcut("{lnk}")',
            f'sc.TargetPath = "{target}"',
            f'sc.Arguments = Chr(34) & "{args}" & Chr(34)',
            f'sc.WorkingDirectory = "{work_dir}"',
            'sc.Description = "J.A.R.V.I.S AI Assistant"',
            f'sc.IconLocation = "{icon_loc}"',
            'sc.Save',
        ])
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".vbs")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(vbs)
            proc = subprocess.Popen(
                ["wscript.exe", "/nologo", tmp],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW,
            )
            proc.wait(timeout=10)
        finally:
            try:
                os.unlink(tmp)
            except Exception:
                pass

    @staticmethod
    def _get_desktop_dir() -> Path:
        """
        Resolve the user's REAL desktop directory instead of assuming
        ~/Desktop, which breaks when:
          • OneDrive "Known Folder Move" relocates the desktop
            (C:/Users/x/OneDrive/Desktop) — very common on Win 10/11;
          • the XDG desktop is localized on Linux (~/Masaüstü,
            ~/Schreibtisch, ~/Bureau, …).
        Falls back to ~/Desktop only as a last resort.
        """
        home = Path.home()
        _os = platform.system()

        if _os == "Windows":
            # ── 1) SHGetKnownFolderPath(FOLDERID_Desktop) — the canonical
            #       answer; follows OneDrive redirection. No dependencies. ──
            try:
                import ctypes
                from ctypes import wintypes

                class _GUID(ctypes.Structure):
                    _fields_ = [("Data1", wintypes.DWORD),
                                ("Data2", wintypes.WORD),
                                ("Data3", wintypes.WORD),
                                ("Data4", ctypes.c_ubyte * 8)]

                # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
                fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9,
                                                 0x9A, 0x87, 0xC6, 0x41))
                buf = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(
                        ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0:
                    p = Path(buf.value)
                    ctypes.windll.ole32.CoTaskMemFree(buf)
                    if p.is_dir():
                        return p
            except Exception:
                pass

            # ── 2) Registry: User Shell Folders (may contain %VARS%) ──────
            try:
                import winreg
                with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion"
                        r"\Explorer\User Shell Folders") as key:
                    val, _t = winreg.QueryValueEx(key, "Desktop")
                p = Path(os.path.expandvars(val))
                if p.is_dir():
                    return p
            except Exception:
                pass

        elif _os == "Linux":
            # ── xdg-user-dir honours localized names (~/Masaüstü, …) ──────
            try:
                out = subprocess.run(["xdg-user-dir", "DESKTOP"],
                                     capture_output=True, text=True, timeout=5)
                p = Path(out.stdout.strip())
                if out.stdout.strip() and p != home and p.is_dir():
                    return p
            except Exception:
                pass
            try:
                cfg = home / ".config" / "user-dirs.dirs"
                for line in cfg.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR"):
                        val = line.split("=", 1)[1].strip().strip('"')
                        p = Path(val.replace("$HOME", str(home)))
                        if p != home and p.is_dir():
                            return p
            except Exception:
                pass

        # macOS: ~/Desktop is always the real path (localization is
        # display-only). Everything else lands here as a last resort.
        return home / "Desktop"

    def _create_desktop_shortcut(self):
        """
        Create a desktop shortcut on Windows / macOS / Linux.
        Never opens a terminal, console, or PowerShell window on any platform.
        """
        import stat as _stat
        script  = Path(__file__).resolve().parent / "main.py"
        python  = Path(sys.executable)
        desktop = self._get_desktop_dir()

        # Arc-reactor icon (.ico — also exported as .png for Linux/macOS)
        ico_path = Path(__file__).resolve().parent / "config" / "jarvis.ico"
        if not ico_path.exists():
            self._build_jarvis_icon(ico_path)

        try:
            _os = platform.system()

            # ── Windows ───────────────────────────────────────────────────────
            if _os == "Windows":
                pythonw  = python.parent / "pythonw.exe"
                target   = str(pythonw if pythonw.exists() else python)
                lnk      = str(desktop / "J.A.R.V.I.S.lnk")
                icon_loc = str(ico_path) if ico_path.exists() else f"{target},0"
                self._create_lnk_windows(lnk, target, str(script),
                                         str(script.parent), icon_loc)

            # ── macOS — proper .app bundle (no Terminal window) ───────────────
            elif _os == "Darwin":
                app     = desktop / "J.A.R.V.I.S.app"
                mac_dir = app / "Contents" / "MacOS"
                res_dir = app / "Contents" / "Resources"
                mac_dir.mkdir(parents=True, exist_ok=True)
                res_dir.mkdir(exist_ok=True)

                # Launcher executable (bash — runs as background process,
                # macOS does NOT open Terminal for executables inside .app bundles)
                launcher = mac_dir / "MIRA"
                launcher.write_text(
                    "#!/usr/bin/env bash\n"
                    f'cd "{script.parent}"\n'
                    f'exec "{python}" "{script}"\n'
                )
                launcher.chmod(launcher.stat().st_mode
                               | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)

                # Minimal Info.plist (required for .app recognition)
                (app / "Contents" / "Info.plist").write_text(
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>\n'
                    '  <key>CFBundleExecutable</key><string>MIRA</string>\n'
                    '  <key>CFBundleIdentifier</key>'
                    '<string>com.jarvis.assistant</string>\n'
                    '  <key>CFBundleName</key><string>J.A.R.V.I.S</string>\n'
                    '  <key>CFBundlePackageType</key><string>APPL</string>\n'
                    '  <key>CFBundleVersion</key><string>1.0</string>\n'
                    '</dict></plist>\n'
                )

                # Optional: copy icon as .icns (skip silently if Pillow is missing)
                try:
                    import PIL.Image
                    icns = res_dir / "AppIcon.icns"
                    PIL.Image.open(ico_path).save(icns, format="ICNS")
                    # Inject icon reference into plist
                    plist = app / "Contents" / "Info.plist"
                    txt = plist.read_text()
                    plist.write_text(
                        txt.replace(
                            '</dict></plist>',
                            '  <key>CFBundleIconFile</key>'
                            '<string>AppIcon</string>\n</dict></plist>\n',
                        )
                    )
                except Exception:
                    pass  # icon is optional

            # ── Linux — .desktop file (Terminal=false, no console) ────────────
            else:
                # Export .ico → .png for better desktop integration
                png_path = ico_path.with_suffix(".png")
                if not png_path.exists() and ico_path.exists():
                    try:
                        import PIL.Image
                        PIL.Image.open(ico_path).resize(
                            (256, 256), PIL.Image.LANCZOS
                        ).save(png_path, format="PNG")
                    except Exception:
                        png_path = ico_path  # fallback to .ico

                icon_line = f"Icon={png_path}\n" if png_path.exists() else ""
                desk = desktop / "J.A.R.V.I.S.desktop"
                desk.write_text(
                    "[Desktop Entry]\n"
                    "Name=J.A.R.V.I.S\n"
                    f"Exec={python} {script}\n"
                    f"Path={script.parent}\n"
                    "Type=Application\n"
                    "Terminal=false\n"
                    "Categories=Utility;\n"
                    + icon_line
                )
                desk.chmod(desk.stat().st_mode | 0o755)

            self._log.append_log("SYS: Desktop shortcut created.")
        except Exception as e:
            self._log.append_log(f"ERR: Shortcut failed — {e}")

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cw = self.centralWidget()
        if self._overlay and self._overlay.isVisible():
            ow, oh = _SETUP_SIZE
            self._overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._remote_overlay and self._remote_overlay.isVisible():
            ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
            self._remote_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._customize_overlay and self._customize_overlay.isVisible():
            ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
            self._customize_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        # Camera preview — bottom-right corner of the center/HUD area
        pw = _CameraPreview._W
        ph = self._cam_preview.height() or _CameraPreview._H
        self._cam_preview.setGeometry(
            cw.width() - _RIGHT_W - pw - 12,
            cw.height() - ph - 28,
            pw, ph,
        )
        # Clipboard panel — bottom-center
        if hasattr(self, '_clipboard_panel') and self._clipboard_panel.isVisible():
            self._position_clipboard_panel()
        # Quick drawer — reposition if open
        if hasattr(self, '_quick_drawer') and self._quick_drawer.isVisible():
            self._position_quick_drawer()
        if GLASS and hasattr(self, '_dock'):
            self._layout_stage()

    def _update_metrics(self):
        snap = _metrics.snapshot()

        # CPU
        cpu = snap["cpu"]
        self._bar_cpu.set_value(cpu, f"{cpu:.0f}%")

        # MEM
        mem = snap["mem"]
        self._bar_mem.set_value(mem, f"{mem:.0f}%")

        # NET
        net = snap["net"]
        if net < 1.0:
            net_str = f"{net*1024:.0f}KB/s"
        else:
            net_str = f"{net:.1f}MB/s"
        net_pct = min(100, net * 10)  # 10 MB/s = %100
        self._bar_net.set_value(net_pct, net_str)

        # GPU
        gpu = snap["gpu"]
        if gpu >= 0:
            self._bar_gpu.set_value(gpu, f"{gpu:.0f}%")
        else:
            self._bar_gpu.set_value(0, "N/A")

        # TMP
        tmp = snap["tmp"]
        if tmp >= 0:
            tmp_pct = min(100, (tmp / 100) * 100)
            self._bar_tmp.set_value(tmp_pct, f"{tmp:.0f}°C")
        else:
            self._bar_tmp.set_value(0, "N/A")

        try:
            boot_t  = psutil.boot_time()
            elapsed = time.time() - boot_t
            h = int(elapsed // 3600)
            m = int((elapsed % 3600) // 60)
            self._uptime_lbl.setText(f"Uptime  {h}h {m:02d}m" if PRO else f"UP  {h:02d}:{m:02d}")
        except Exception:
            self._uptime_lbl.setText("Uptime  --" if PRO else "UP  --:--")

        try:
            proc_count = len(psutil.pids())
            self._proc_lbl.setText(f"Processes  {proc_count}" if PRO else f"PROC  {proc_count}")
        except Exception:
            self._proc_lbl.setText("Processes  --" if PRO else "PROC  --")


    def _build_header_pro(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(_HEADER_H)
        w.setObjectName("ProHeader")
        w.setStyleSheet(_glass_css("ProHeader", 18) if GLASS else
                        f"QWidget#ProHeader {{ background: {C.DARK}; border-bottom: 1px solid {C.BORDER}; }}")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(16, 0, 22, 0)
        lay.setSpacing(14)

        self._drawer_btn = QPushButton("⚙")
        self._drawer_btn.setFixedSize(36, 36)
        self._drawer_btn.setFont(_qf(12))
        self._drawer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drawer_btn.setToolTip("Settings & Controls")
        self._drawer_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL}; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 10px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; background: {C.PANEL2}; }}
            QPushButton:checked {{ color: {C.PRI}; border-color: {C.PRI}; background: {C.PRI_GHO}; }}
        """)
        self._drawer_btn.setCheckable(True)
        self._drawer_btn.clicked.connect(self._toggle_drawer)
        lay.addWidget(self._drawer_btn)

        titles = QVBoxLayout(); titles.setSpacing(0)
        self._title_lbl = QLabel(_disp_name(self._assistant_name))
        self._title_lbl.setFont(_qf(15, QFont.Weight.Bold))
        self._title_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        titles.addWidget(self._title_lbl)
        _sub = ("A friendly assistant"
                if self._assistant_name.upper() in ("MIRA", "J.A.R.V.I.S")
                else "Personal AI assistant")
        self._sub_lbl = QLabel(_sub)
        self._sub_lbl.setFont(_qf(8))
        self._sub_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        titles.addWidget(self._sub_lbl)
        lay.addLayout(titles)
        lay.addStretch()

        chip = QLabel(APP_VERSION)
        chip.setFont(_qf(8, QFont.Weight.Bold))
        chip.setStyleSheet(
            f"color: {C.PRI_DIM}; background: {C.PRI_GHO}; border: 1px solid {C.BORDER};"
            f"border-radius: 11px; padding: 0 12px;")
        chip.setFixedHeight(22)
        lay.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)

        clock = QVBoxLayout(); clock.setSpacing(0)
        self._clock_lbl = QLabel("00:00:00")
        self._clock_lbl.setFont(_qf(13, QFont.Weight.Bold))
        self._clock_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock.addWidget(self._clock_lbl)
        self._date_lbl = QLabel("")
        self._date_lbl.setFont(_qf(8))
        self._date_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock.addWidget(self._date_lbl)
        lay.addLayout(clock)
        return w

    def _build_header(self) -> QWidget:
        if PRO:
            return self._build_header_pro()
        w = QWidget()
        w.setFixedHeight(54)
        w.setStyleSheet(f"background: {C.DARK}; border-bottom: 1px solid {C.BORDER_B};")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(16, 0, 16, 0)

        def _badge(txt, color=C.TEXT_MED):
            l = QLabel(txt)
            l.setFont(_qf(8))
            l.setStyleSheet(f"color: {color}; background: transparent;")
            return l

        lay.addWidget(_badge(APP_VERSION, C.PRI_DIM))
        lay.addSpacing(8)
        self._drawer_btn = QPushButton("⚙")
        self._drawer_btn.setFixedSize(26, 26)
        self._drawer_btn.setFont(_qf(11))
        self._drawer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drawer_btn.setToolTip("Settings & Controls")
        self._drawer_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 4px;
            }}
            QPushButton:hover {{ color: {C.PRI}; border-color: {C.PRI_DIM}; }}
            QPushButton:checked {{ color: {C.PRI}; border-color: {C.PRI}; background: {C.PRI_GHO}; }}
        """)
        self._drawer_btn.setCheckable(True)
        self._drawer_btn.clicked.connect(self._toggle_drawer)
        lay.addWidget(self._drawer_btn)
        lay.addStretch()

        mid = QVBoxLayout(); mid.setSpacing(1)
        _disp = self._assistant_name.upper()
        self._title_lbl = QLabel(_disp)
        self._title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title_lbl.setFont(_qf(17, QFont.Weight.Bold))
        self._title_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        mid.addWidget(self._title_lbl)
        _sub_text = ("A Friendly Assistant"
                     if _disp in ("MIRA", "J.A.R.V.I.S")
                     else "Personal AI Assistant")
        self._sub_lbl = QLabel(_sub_text)
        self._sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sub_lbl.setFont(_qf(7))
        self._sub_lbl.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        mid.addWidget(self._sub_lbl)
        lay.addLayout(mid)
        lay.addStretch()

        right_col = QVBoxLayout(); right_col.setSpacing(2)
        self._clock_lbl = QLabel("00:00:00")
        self._clock_lbl.setFont(_qf(14, QFont.Weight.Bold))
        self._clock_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        right_col.addWidget(self._clock_lbl)
        self._date_lbl = QLabel("")
        self._date_lbl.setFont(_qf(7))
        self._date_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        right_col.addWidget(self._date_lbl)
        lay.addLayout(right_col)
        return w

    def _tick_clock(self):
        self._clock_lbl.setText(time.strftime("%H:%M:%S"))
        self._date_lbl.setText(time.strftime("%a %d %b %Y"))

    def _build_left_panel_pro(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_LEFT_W)
        w.setObjectName("ProLeft")
        w.setStyleSheet(_glass_css("ProLeft", 18) if GLASS else
                        f"QWidget#ProLeft {{ background: {C.DARK}; border-right: 1px solid {C.BORDER}; }}")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 16, 12, 14)
        lay.setSpacing(8)

        hdr = QLabel("SYSTEM")
        hdr.setFont(_qf(8, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; letter-spacing: 1px;")
        lay.addWidget(hdr)
        lay.addSpacing(2)

        self._bar_cpu = MetricBar("CPU", C.PRI)
        self._bar_mem = MetricBar("Memory", C.PRI)
        self._bar_net = MetricBar("Network", C.PRI)
        self._bar_gpu = MetricBar("GPU", C.PRI)
        self._bar_tmp = MetricBar("Temperature", C.PRI)
        for bar in (self._bar_cpu, self._bar_mem, self._bar_net, self._bar_gpu, self._bar_tmp):
            lay.addWidget(bar)
        lay.addSpacing(4)

        info = QWidget()
        info.setObjectName("ProInfo")
        info.setStyleSheet(
            "QWidget#ProInfo { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.09); "
            "border-radius: 12px; }" if GLASS else
            f"QWidget#ProInfo {{ background: {C.PANEL}; border: 1px solid {C.BORDER}; border-radius: 10px; }}")
        il = QVBoxLayout(info)
        il.setContentsMargins(12, 10, 12, 10)
        il.setSpacing(5)

        def _row(txt: str, col: str) -> QLabel:
            l = QLabel(txt)
            l.setFont(_qf(8))
            l.setStyleSheet(f"color: {col}; background: transparent; border: none;")
            return l

        self._uptime_lbl = _row("Uptime  --", C.TEXT_MED)
        self._proc_lbl   = _row("Processes  --", C.TEXT_MED)
        os_name = {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}.get(_OS, _OS)
        il.addWidget(self._uptime_lbl)
        il.addWidget(self._proc_lbl)
        il.addWidget(_row(f"System  {os_name}", C.TEXT_MED))
        lay.addWidget(info)
        lay.addStretch()
        return w

    def _build_left_panel(self) -> QWidget:
        if PRO:
            return self._build_left_panel_pro()
        w = QWidget()
        w.setFixedWidth(_LEFT_W)
        w.setStyleSheet(f"background: {C.DARK}; border-right: 1px solid {C.BORDER};")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(6)

        hdr = QLabel("◈ SYS MONITOR")
        hdr.setFont(_qf(7, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent; "
                          f"border-bottom: 1px solid {C.BORDER}; padding-bottom: 4px;")
        lay.addWidget(hdr)
        lay.addSpacing(2)

        self._bar_cpu = MetricBar("CPU", C.PRI)
        self._bar_mem = MetricBar("MEM", C.ACC2)
        self._bar_net = MetricBar("NET", C.GREEN)
        self._bar_gpu = MetricBar("GPU", C.ACC)
        self._bar_tmp = MetricBar("TMP", "#ff6688")

        for bar in [self._bar_cpu, self._bar_mem, self._bar_net,
                    self._bar_gpu, self._bar_tmp]:
            lay.addWidget(bar)

        lay.addSpacing(4)

        info_panel = QWidget()
        info_panel.setStyleSheet(
            f"background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 4px;"
        )
        ip_lay = QVBoxLayout(info_panel)
        ip_lay.setContentsMargins(6, 5, 6, 5)
        ip_lay.setSpacing(3)

        self._uptime_lbl = QLabel("UP  --:--")
        self._uptime_lbl.setFont(_qf(8, QFont.Weight.Bold))
        self._uptime_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent; border: none;")
        ip_lay.addWidget(self._uptime_lbl)

        self._proc_lbl = QLabel("PROC  --")
        self._proc_lbl.setFont(_qf(8))
        self._proc_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        ip_lay.addWidget(self._proc_lbl)

        os_name = {"Windows": "WIN", "Darwin": "macOS", "Linux": "LINUX"}.get(_OS, _OS.upper())
        os_lbl = QLabel(f"OS  {os_name}")
        os_lbl.setFont(_qf(8))
        os_lbl.setStyleSheet(f"color: {C.ACC2}; background: transparent; border: none;")
        ip_lay.addWidget(os_lbl)

        lay.addWidget(info_panel)
        lay.addSpacing(4)

        lay.addStretch()

        for txt, col in [
            ("AI CORE\nACTIVE",  C.GREEN),
            ("SEC\nCLEARED",     C.PRI),
            ("PROTOCOL\n" + APP_PROTOCOL,   C.TEXT_DIM),
        ]:
            lbl = QLabel(txt)
            lbl.setFont(_qf(7, QFont.Weight.Bold))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(
                f"color: {col}; background: {C.PANEL2};"
                f"border: 1px solid {C.BORDER_A}; border-radius: 3px; padding: 4px;"
            )
            lay.addWidget(lbl)

        return w
    def _build_right_panel(self) -> QWidget:
        if GLASS:
            return self._build_right_panel_glass()
        w = QWidget()
        w.setFixedWidth(_RIGHT_W)
        if PRO:
            w.setObjectName("ProRight")
            w.setStyleSheet(f"QWidget#ProRight {{ background: {C.DARK}; border-left: 1px solid {C.BORDER}; }}")
        else:
            w.setStyleSheet(f"background: {C.DARK}; border-left: 1px solid {C.BORDER};")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(*((16, 16, 16, 16) if PRO else (8, 8, 8, 8)))
        lay.setSpacing(9 if PRO else 6)

        def _sec(txt):
            l = QLabel(f"▸ {txt}")
            l.setFont(_qf(7, QFont.Weight.Bold))
            l.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            return l

        lay.addWidget(_sec("ACTIVITY LOG"))
        self._log = LogWidget()
        lay.addWidget(self._log, stretch=1)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)

        lay.addWidget(_sec("FILE UPLOAD"))
        self._drop_zone = FileDropZone()
        self._drop_zone.file_selected.connect(self._on_file_selected)
        lay.addWidget(self._drop_zone)

        self._file_hint = QLabel("No file loaded — drop or click above to upload")
        self._file_hint.setFont(_qf(7))
        self._file_hint.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._file_hint.setWordWrap(True)
        lay.addWidget(self._file_hint)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep2)

        lay.addWidget(_sec("COMMAND INPUT"))
        lay.addLayout(self._build_input_row())

        self._interrupt_btn = QPushButton("✋  INTERRUPT  [ESC]")
        self._interrupt_btn.setFixedHeight(40 if PRO else 34)
        self._interrupt_btn.setFont(_qf(8, QFont.Weight.Bold))
        self._interrupt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._interrupt_btn.setStyleSheet(f"""
            QPushButton {{
                background: #140008; color: {C.MUTED_C};
                border: 1px solid {C.MUTED_C}; border-radius: 3px;
            }}
            QPushButton:hover {{
                background: #200010; border: 1px solid #ff6688;
            }}
            QPushButton:pressed {{
                background: #300018;
            }}
        """)
        self._interrupt_btn.clicked.connect(self._do_interrupt)
        lay.addWidget(self._interrupt_btn)

        self._mute_btn = QPushButton("🎙  MICROPHONE ACTIVE")
        self._mute_btn.setFixedHeight(40 if PRO else 30)
        self._mute_btn.setFont(_qf(8, QFont.Weight.Bold))
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.clicked.connect(self._toggle_mute)
        self._style_mute_btn()
        lay.addWidget(self._mute_btn)

        return w

    # ── Glass layout ────────────────────────────────────────────────────────
    def _build_right_panel_glass(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_RIGHT_W)
        w.setObjectName("GlassRight")
        w.setStyleSheet(_glass_css("GlassRight", 18))
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        def _cap(txt: str) -> QLabel:
            l = QLabel(txt)
            l.setFont(_qf(8, QFont.Weight.Bold))
            l.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; letter-spacing: 1px;")
            return l

        lay.addWidget(_cap("ACTIVITY"))
        self._log = LogWidget()
        self._log.setStyleSheet(
            f"QTextEdit {{ background: transparent; color: {C.TEXT}; border: none; padding: 2px 2px; "
            f"selection-background-color: {C.PRI_GHO}; }} "
            "QScrollBar:vertical { background: transparent; width: 6px; border: none; margin: 2px 0; } "
            "QScrollBar::handle:vertical { background: rgba(255,255,255,0.20); border-radius: 3px; min-height: 24px; } "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; } "
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }")
        lay.addWidget(self._log, stretch=1)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background: rgba(255,255,255,0.09); border: none;")
        lay.addWidget(sep)

        lay.addWidget(_cap("FILE"))
        self._drop_zone = FileDropZone()
        self._drop_zone.file_selected.connect(self._on_file_selected)
        lay.addWidget(self._drop_zone)
        self._file_hint = QLabel("No file loaded -- drop or click above to upload")
        self._file_hint.setFont(_qf(7))
        self._file_hint.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._file_hint.setWordWrap(True)
        lay.addWidget(self._file_hint)
        return w

    def _build_dock(self) -> QWidget:
        """The floating command bar: input, send, interrupt, microphone."""
        w = QWidget()
        w.setObjectName("GlassDock")
        w.setStyleSheet(_glass_css("GlassDock", 28, 0.68))
        lay = QHBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        lay.addLayout(self._build_input_row(), stretch=1)

        self._interrupt_btn = QPushButton("\u270b  INTERRUPT  [ESC]")
        self._interrupt_btn.setFixedSize(136, 44)
        self._interrupt_btn.setFont(_qf(8, QFont.Weight.Bold))
        self._interrupt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._interrupt_btn.setStyleSheet(f"""
            QPushButton {{
                background: #140008; color: {C.MUTED_C};
                border: 1px solid {C.MUTED_C}; border-radius: 3px;
            }}
            QPushButton:hover {{ background: #200010; border: 1px solid #ff6688; }}
            QPushButton:pressed {{ background: #300018; }}
        """)
        self._interrupt_btn.clicked.connect(self._do_interrupt)
        lay.addWidget(self._interrupt_btn)

        self._mute_btn = QPushButton("\U0001f399  MICROPHONE ACTIVE")
        self._mute_btn.setFixedSize(176, 44)
        self._mute_btn.setFont(_qf(8, QFont.Weight.Bold))
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.clicked.connect(self._toggle_mute)
        self._style_mute_btn()
        lay.addWidget(self._mute_btn)
        return w

    def _convert_to_glass(self, central: QWidget, root) -> None:
        """Turn the classic header / sidebars / centre column into a full-screen
        stage with floating glass cards."""
        hdr = root.itemAt(0).widget()
        ftr = root.itemAt(2).widget()
        body = root.itemAt(1).layout()
        for w in (self._left_panel, self._center_split, self._right_panel):
            body.removeWidget(w)
        root.removeWidget(hdr)
        root.removeWidget(ftr)
        for w in (self._hud_cam_stack, self._content_panel, self._quiz_panel):
            w.setParent(central)
        old = self._center_split
        self._center_split = _NullSplit(central)
        old.setParent(None)
        old.deleteLater()

        self._stage_hdr, self._footer_w = hdr, ftr
        self._hud_cam_stack.setStyleSheet("background: transparent;")
        self._content_panel.setStyleSheet(_glass_css("ContentPanel", 20, 0.82))
        self._quiz_panel.setStyleSheet(_glass_css("QuizPanel", 20, 0.82))
        self._dock = self._build_dock()
        self._dock.setParent(central)

        self._stage_watch = _ShowHideWatcher(self._layout_stage, self)
        for w in (self._content_panel, self._quiz_panel):
            w.installEventFilter(self._stage_watch)

        # stacking order, bottom -> top
        self._hud_cam_stack.lower()
        for w in (self._left_panel, self._right_panel, self._content_panel, self._quiz_panel,
                  self._dock, hdr, ftr):
            w.raise_()
        for w in (self._hud_cam_stack, self._left_panel, self._right_panel, self._dock, hdr, ftr):
            w.show()
        self._layout_stage()

    def _layout_stage(self) -> None:
        if MIRA and hasattr(self, "_zh_header"):
            self._layout_mira()
            return
        if not GLASS or not hasattr(self, "_dock"):
            return
        cw = self.centralWidget()
        W, H = cw.width(), cw.height()
        if W < 100 or H < 100:
            return
        M, GAP, HH, FOOT, DOCK = 18, 14, 56, 24, 60
        self._stage_hdr.setGeometry(M, M, W - 2 * M, HH)
        top = M + HH + GAP
        dock_w = min(760, W - 2 * M)
        dock_y = H - FOOT - DOCK - 2
        self._dock.setGeometry((W - dock_w) // 2, dock_y, dock_w, DOCK)
        bottom = dock_y - GAP
        lh = max(120, min(self._left_panel.sizeHint().height(), bottom - top))
        self._left_panel.setGeometry(M, top, _LEFT_W, lh)
        self._right_panel.setGeometry(W - M - _RIGHT_W, top, _RIGHT_W, max(160, bottom - top))
        self._footer_w.setGeometry(M, H - FOOT, W - 2 * M, FOOT)
        if self._stage is not None:
            self._stage.setGeometry(0, 0, W, H)
        self._hud_cam_stack.setGeometry(0, 0, W, H)

        side = M + max(_LEFT_W, _RIGHT_W) + GAP
        card_w = max(420, min(780, W - 2 * side))
        extra = 0
        for card, want in ((self._content_panel, 250), (self._quiz_panel, 280)):
            if card.isVisible():
                h = min(want, int(H * 0.46))
                card.setGeometry((W - card_w) // 2, bottom - h, card_w, h)
                extra = max(extra, h + GAP)

        if hasattr(self, "_cam_preview"):
            pw = _CameraPreview._W
            ph = self._cam_preview.height() or _CameraPreview._H
            self._cam_preview.setGeometry(W - M - _RIGHT_W - GAP - pw, bottom - ph, pw, ph)

        self.hud.top_reserved = top
        self.hud.bottom_reserved = H - dock_y + 6 + extra
        if self._stage is not None:                 # frame the 3D character above the status pill
            self._stage.set_insets(top, self.hud.bottom_reserved + 92)

    # ── 3D stage ────────────────────────────────────────────────────────────
    def _ensure_stage(self):
        if self._stage is not None:
            return self._stage
        if not WEB_OK or StageView is None:
            return None
        cw = self.centralWidget()
        st = StageView(cw)
        st.setGeometry(0, 0, cw.width(), cw.height())
        st.loaded.connect(self._on_stage_loaded)
        st.failed.connect(self._on_stage_failed)
        st.frame_changed.connect(_save_stage_frame)
        st.show()
        self._hud_cam_stack.lower()             # re-assert: hud_cam_stack stays the floor...
        st.stackUnder(self._hud_cam_stack)       # ...and the new stage goes directly under it
        self._stage = st
        if not getattr(self, "_stage_quit_hooked", False):
            self._stage_quit_hooked = True
            QApplication.instance().aboutToQuit.connect(self._shutdown_stage)
        gender = None if _glb_path().is_file() else _character_gender()
        st.start(gender=gender, name=self._assistant_name)
        self._layout_stage()                    # gives the new stage its insets
        return st

    def _shutdown_stage(self) -> None:
        """Delete the web view before Qt tears the WebEngine profile down (avoids a crash on exit)."""
        st, self._stage = self._stage, None
        if st is not None:
            try:
                self.hud.set_stage(None)
                st.shutdown()
            except Exception:
                pass

    def _drop_stage(self) -> None:
        st, self._stage = self._stage, None
        self._stage_info = {}
        if st is not None:
            st.hide()
            st.setParent(None)
            st.deleteLater()

    def _sync_stage(self) -> None:
        """Show the web stage exactly when the 3D avatar is selected."""
        if not GLASS:
            return
        if getattr(self.hud._avatar, "IS_3D", False):
            st = self._ensure_stage()
            self.hud.set_stage(st)
            if st is None:
                self._log.append_log(f"ERR: {WEB_INSTALL_HINT}")
                self.hud.set_avatar_kind("photo")
        else:
            self.hud.set_stage(None)
            self._drop_stage()
        self._refresh_avatar_btn()

    def _on_stage_loaded(self, info: dict) -> None:
        names = {"arkit": "ARKit blendshapes", "viseme": "Oculus visemes",
                 "vrm0": "VRoid / VRM mouth shapes", "vrm1": "VRM 1.0 expressions",
                 "generic": "a single mouth-open shape", "bone": "the jaw bone",
                 "humanoid": "the built-in character's face rig", "none": ""}
        mode = info.get("mode", "none")
        if mode == "none":
            self._log.append_log("SYS: 3D avatar loaded, but it has no facial blendshapes, so the head moves "
                                 "but the lips cannot. Use a model with ARKit, Oculus or VRM face shapes.")
        else:
            extra = "" if info.get("blink", True) else " (no blink shapes found)"
            self._log.append_log(f"SYS: 3D avatar ready -- lip-sync via {names.get(mode, mode)}{extra}.")
        self._stage_info = dict(info)
        if info.get("fullBody") and not info.get("builtIn"):
            how = (f"its own '{info.get('idle')}' animation" if info.get("body") == "clip"
                   else "a procedural idle (breathing, weight shift, speech gestures)"
                   if info.get("body") == "procedural" else "a static pose")
            self._log.append_log(f"SYS: Full-body character -- {how}. Use 3D view in the menu for Full body / Bust / Head.")
        fr = _load_stage_frame()
        if self._stage is not None:
            self._stage.set_frame(fr["zoom"], fr["offsetY"], fr["mode"])
            self._stage.set_theme(accent=C.PRI)
        self._refresh_avatar_btn()
        self._layout_stage()          # re-push insets now that the model/frames actually exist

    def _on_stage_failed(self, msg: str) -> None:
        self._log.append_log(f"ERR: 3D avatar could not start -- {msg}. Using the photo avatar instead "
                             "(set MARK_WEBGL_SOFTWARE=1 if this PC has no usable GPU).")
        self.hud.set_avatar_kind("photo")
        self._sync_stage()

    def _load_glb(self) -> None:
        if not WEB_OK:
            self._log.append_log(f"ERR: {WEB_INSTALL_HINT}")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a 3D avatar", str(Path.home()), "3D avatar (*.glb *.vrm);;All files (*)")
        if not path:
            return
        try:
            dst = _glb_path()
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dst)
            _save_stage_frame({"zoom": 1.0, "offsetY": 0.0})
            data = _read_full_config()
            data["avatar"] = "3d"
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            API_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
        except Exception as e:
            self._log.append_log(f"ERR: Could not install the 3D avatar -- {e}")
            return
        self._log.append_log("SYS: Loading the 3D avatar...")
        self._drop_stage()                       # fresh stage -> loads the new file
        self.hud.set_avatar_kind("3d")
        self._sync_stage()

    def _build_quick_drawer(self) -> QWidget:
        """The Settings centre: a centred panel with the categories on the left and one
        page per category on the right. Every control keeps the attribute name it always
        had (self._wake_btn, self._ptt_btn, ...), so the code that refreshes them keeps
        working. They are only arranged by topic now, instead of one long list."""
        ROW_H = 40 if PRO else 32

        def mk(text, kind="dim", cb=None, bold=False, tip=""):
            b = QPushButton(text)
            b.setFixedHeight(ROW_H)
            b.setFont(_qf(9 if PRO else 8, QFont.Weight.Bold if bold else QFont.Weight.Normal))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_sty(kind))
            if cb is not None:
                b.clicked.connect(lambda _=False, f=cb: f())
            if tip:
                b.setToolTip(tip)
            return b

        def label(text, size=9, color=None, bold=False, wrap=True):
            lb = QLabel(text)
            lb.setWordWrap(wrap)
            lb.setFont(_qf(size, QFont.Weight.Bold if bold else QFont.Weight.Normal))
            lb.setStyleSheet(f"color: {color or C.TEXT_DIM}; background: transparent;")
            return lb

        w = QWidget(self.centralWidget())
        w.setObjectName("QuickDrawer")
        w.setStyleSheet(f"QWidget#QuickDrawer {{ background: {C.DARK}; "
                        f"border: 1px solid {C.BORDER_B}; border-radius: 18px; }}")
        w.hide()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── header ──────────────────────────────────────────────────────────
        head = QWidget()
        head.setStyleSheet("background: transparent;")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(22, 14, 14, 10)
        tb = QVBoxLayout()
        tb.setSpacing(0)
        tb.addWidget(label("Settings", 15, C.WHITE, True, wrap=False))
        tb.addWidget(label("Everything in one place, grouped by topic.", 8, wrap=False))
        hl.addLayout(tb)
        hl.addStretch(1)
        search_btn = mk("🔍  Search   Ctrl+K", "dim", self._open_palette, tip="Find any setting or action")
        search_btn.setFixedHeight(36)
        search_btn.setStyleSheet(_sty("dim", center=True))
        hl.addWidget(search_btn)
        close_btn = mk("✕", "dim", self._close_settings, tip="Close  (Esc)")
        close_btn.setFixedSize(36, 36)
        close_btn.setStyleSheet(_sty("dim", center=True))
        hl.addWidget(close_btn)
        outer.addWidget(head)
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {C.BORDER};")
        outer.addWidget(rule)

        # ── sidebar + pages ─────────────────────────────────────────────────
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        side = QWidget()
        side.setFixedWidth(196)
        side.setStyleSheet("background: transparent;")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(12, 14, 8, 12)
        sl.setSpacing(2)
        stack = QStackedWidget()
        stack.setStyleSheet("background: transparent;")
        group = QButtonGroup(self)
        group.setExclusive(True)
        self._settings_pages = {}
        _scroll_css = ("QScrollArea { background: transparent; border: none; } "
                       "QScrollBar:vertical { width: 8px; background: transparent; } "
                       f"QScrollBar::handle:vertical {{ background: {C.BORDER_B}; border-radius: 4px; }}"
                       "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }")

        def new_page(key, icon, name, subtitle):
            nav = QPushButton(f"{icon}   {name}".replace("&", "&&"))   # "&" would eat the next letter
            nav.setCheckable(True)
            nav.setFixedHeight(38)
            nav.setFont(_qf(9, QFont.Weight.Bold))
            nav.setCursor(Qt.CursorShape.PointingHandCursor)
            nav.setStyleSheet(_sty("nav"))
            group.addButton(nav)
            sl.addWidget(nav)
            sa = QScrollArea()
            sa.setWidgetResizable(True)
            sa.setFrameShape(QFrame.Shape.NoFrame)
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sa.setStyleSheet(_scroll_css)
            inner = QWidget()
            inner.setStyleSheet("background: transparent;")
            pl = QVBoxLayout(inner)
            pl.setContentsMargins(22, 18, 22, 18)
            pl.setSpacing(12)
            pl.addWidget(label(name, 14, C.WHITE, True))
            pl.addWidget(label(subtitle, 9))
            sa.setWidget(inner)
            idx = stack.addWidget(sa)
            nav.clicked.connect(lambda _=False, i=idx: stack.setCurrentIndex(i))
            self._settings_pages[key] = (idx, nav, pl)
            return pl

        def card(pl, heading):
            fr = QFrame()
            fr.setObjectName("SCard")
            fr.setStyleSheet(f"QFrame#SCard {{ background: {_mix(C.PANEL, C.TEXT, 0.03)}; "
                             f"border: 1px solid {C.BORDER}; border-radius: 14px; }}")
            cl = QVBoxLayout(fr)
            cl.setContentsMargins(14, 12, 14, 14)
            cl.setSpacing(8)
            cl.addWidget(label(heading.upper(), 8, C.TEXT_DIM, True))
            pl.addWidget(fr)
            return cl

        def hint(cl, text):
            cl.addWidget(label(text, 8))

        # ── page: Dashboard ─────────────────────────────────────────────────
        pl = new_page("dashboard", "📊", "Dashboard", "How Mira is doing right now.")
        cl = card(pl, "New here?")
        self._dash_banner = cl.parentWidget()
        cl.addWidget(label("Pick what you want Mira for (a morning briefing, a code assistant, private mode...) "
                           "and she sets herself up.", 9, C.TEXT_MED))
        cl.addWidget(mk("Open Get started", "pri", lambda: self._settings_goto("getstarted"), bold=True))
        cl = card(pl, "AIs")
        self._dash_ai_line = label("", 9, C.TEXT_MED)
        cl.addWidget(self._dash_ai_line)
        self._dash_ai_rows = QVBoxLayout()
        self._dash_ai_rows.setSpacing(4)
        cl.addLayout(self._dash_ai_rows)
        cl.addWidget(mk("See all and test them", "dim", self._show_ai_status))
        cl = card(pl, "Needs attention")
        self._dash_attn_rows = QVBoxLayout()
        self._dash_attn_rows.setSpacing(6)
        cl.addLayout(self._dash_attn_rows)
        self._dash_attn_line = label("Checking...", 9, C.TEXT_DIM)
        cl.addWidget(self._dash_attn_line)
        cl = card(pl, "Coming up")
        self._dash_up_rows = QVBoxLayout()
        self._dash_up_rows.setSpacing(4)
        cl.addLayout(self._dash_up_rows)
        self._dash_up_line = label("", 9, C.TEXT_DIM)
        cl.addWidget(self._dash_up_line)
        cl.addWidget(mk("Open Schedule", "dim", lambda: self._settings_goto("schedule")))
        cl = card(pl, "Ask the AI")
        _ask_style = (f"QLineEdit {{ background: {_mix(C.PANEL, C.TEXT, 0.05)}; color: {C.TEXT}; "
                      f"border: 1px solid {C.BORDER}; border-radius: 9px; padding: 4px 10px; }}")
        self._dash_ask = QLineEdit()
        self._dash_ask.setPlaceholderText("Type a question; any working AI answers, and you see which one")
        self._dash_ask.setFixedHeight(ROW_H)
        self._dash_ask.setFont(_qf(9))
        self._dash_ask.setStyleSheet(_ask_style)
        self._dash_ask.returnPressed.connect(self._dash_ask_run)
        cl.addWidget(self._dash_ask)
        self._dash_ask_btn = mk("Ask", "pri", self._dash_ask_run, bold=True)
        cl.addWidget(self._dash_ask_btn)
        self._dash_answer = label("", 9, C.TEXT)
        cl.addWidget(self._dash_answer)
        self._dash_xray = label("", 8, C.TEXT_DIM)
        cl.addWidget(self._dash_xray)
        pl.addStretch(1)
        self._dash_sig = _HealthSignals(self)
        self._dash_sig.done.connect(self._dash_attn_render)
        self._ask_sig = _AskSignals(self)
        self._ask_sig.done.connect(self._dash_ask_finished)
        self._dash_timer = QTimer(self)
        self._dash_timer.timeout.connect(self._dash_tick)
        self._dash_timer.start(8000)
        self._settings_pages["dashboard"][1].clicked.connect(lambda _=False: self._dash_refresh(True))

        # ── page: Get started ───────────────────────────────────────────────
        pl = new_page("getstarted", "🚀", "Get started", "Set Mira up for what you want, in one click.")
        cl = card(pl, "Pick what you want Mira for")
        self._gs_cards = QVBoxLayout()
        self._gs_cards.setSpacing(8)
        cl.addLayout(self._gs_cards)
        self._gs_msg = label("", 9, C.TEXT_MED)
        cl.addWidget(self._gs_msg)
        hint(cl, "You always see what will change before anything happens, and each preset can be reverted.")
        cl = card(pl, "Checklist")
        self._gs_check = QVBoxLayout()
        self._gs_check.setSpacing(6)
        cl.addLayout(self._gs_check)
        self._gs_check_line = label("Checking...", 9, C.TEXT_DIM)
        cl.addWidget(self._gs_check_line)
        pl.addStretch(1)
        self._gs_sig = _HealthSignals(self)
        self._gs_sig.done.connect(self._gs_check_render)
        self._settings_pages["getstarted"][1].clicked.connect(lambda _=False: self._gs_refresh())

        # ── page: General ───────────────────────────────────────────────────
        pl = new_page("general", "🏠", "General", "The everyday switches.")
        cl = card(pl, "Quick actions")
        cl.addWidget(mk("◉  Remote control", "pri", self._open_remote, bold=True))
        cl.addWidget(mk("⛶  Fullscreen   [F11]", "dim", self._toggle_fullscreen))
        cl.addWidget(mk("⊞  Create desktop shortcut", "dim", self._create_desktop_shortcut))
        cl = card(pl, "Startup & routine")
        self._autostart_btn = mk("◉  Auto-start: off", "off", self._toggle_autostart)
        cl.addWidget(self._autostart_btn)
        hint(cl, "Start Mira when you sign in to this computer.")
        self._brief_btn = mk("☀  Morning brief", "off", self._toggle_brief)
        cl.addWidget(self._brief_btn)
        cl = card(pl, "Assistant")
        cl.addWidget(mk("⚙  Customise assistant", "dim", self._open_customize))
        pl.addStretch(1)

        # ── page: Schedule ──────────────────────────────────────────────────
        pl = new_page("schedule", "⏰", "Schedule", "Tasks that run by themselves, while Mira is open.")
        cl = card(pl, "Your tasks")
        self._sched_rows = QVBoxLayout()
        self._sched_rows.setSpacing(6)
        cl.addLayout(self._sched_rows)
        self._sched_empty = label("", 9, C.TEXT_DIM)
        cl.addWidget(self._sched_empty)
        cl = card(pl, "Add a task")
        kinds = QHBoxLayout()
        kinds.setSpacing(6)
        self._sched_kind = "remind"
        self._sched_kind_btns = {}
        for key, text in (("remind", "Remind me"), ("ask", "Ask the AI"), ("tests", "Run my tests"),
                          ("agent", "Run an agent")):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setFixedHeight(ROW_H)
            b.setFont(_qf(9, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_sty("nav", center=True))
            b.clicked.connect(lambda _=False, k=key: self._sched_set_kind(k))
            kinds.addWidget(b)
            self._sched_kind_btns[key] = b
        cl.addLayout(kinds)
        _le = (f"QLineEdit {{ background: {_mix(C.PANEL, C.TEXT, 0.05)}; color: {C.TEXT}; "
               f"border: 1px solid {C.BORDER}; border-radius: 9px; padding: 4px 10px; }}")

        def line(placeholder):
            e = QLineEdit()
            e.setPlaceholderText(placeholder)
            e.setFixedHeight(ROW_H)
            e.setFont(_qf(9))
            e.setStyleSheet(_le)
            return e
        self._sched_agent = QComboBox()
        self._sched_agent.setFixedHeight(ROW_H)
        self._sched_agent.setFont(_qf(9))
        from core import agents as _agents
        for _k, _v in _agents.AGENTS.items():
            self._sched_agent.addItem(_v["title"], _k)
        self._sched_agent.setStyleSheet(
            f"QComboBox {{ background: {_mix(C.PANEL, C.TEXT, 0.05)}; color: {C.TEXT}; border: 1px solid {C.BORDER}; "
            f"border-radius: 9px; padding: 2px 10px; }} QComboBox QAbstractItemView {{ background: {C.PANEL}; color: {C.TEXT}; }}")
        self._sched_agent.currentIndexChanged.connect(lambda _i=0: self._sched_set_kind("agent"))
        cl.addWidget(self._sched_agent)
        self._sched_text = line("What should I say?")
        cl.addWidget(self._sched_text)
        self._sched_project = line("Project folder (blank = the last project)")
        cl.addWidget(self._sched_project)
        self._sched_web = mk("Use a web search (for news, prices, weather)", "off", self._sched_toggle_web)
        self._sched_web.setCheckable(True)
        cl.addWidget(self._sched_web)
        self._sched_when = line("When?   every day at 8am   ·   every Monday 9:30   ·   every 2 hours   ·   in 10 minutes")
        cl.addWidget(self._sched_when)
        self._sched_preview = label("", 8, C.TEXT_DIM)
        cl.addWidget(self._sched_preview)
        self._sched_name = line("Name (optional)")
        cl.addWidget(self._sched_name)
        self._sched_msg = label("", 9, C.TEXT_MED)
        cl.addWidget(mk("Add task", "pri", self._sched_add, bold=True))
        cl.addWidget(self._sched_msg)
        hint(cl, "You can also just say it: \"every day at 8, remind me to stretch\".")
        self._sched_when.textChanged.connect(lambda _t="": self._sched_update_preview())
        pl.addStretch(1)
        self._sched_timer = QTimer(self)
        self._sched_timer.timeout.connect(self._sched_tick)
        self._sched_timer.start(10_000)
        self._settings_pages["schedule"][1].clicked.connect(lambda _=False: self._sched_refresh())
        self._sched_set_kind("remind")

        # ── page: Agents ────────────────────────────────────────────────────
        from core import agents as _ag
        pl = new_page("agents", "🧠", "Agents", "Helpers that do a whole job for you.")
        cl = card(pl, "Run one now")
        arow = QHBoxLayout()
        arow.setSpacing(6)
        self._ag_current = "digest"
        self._ag_btns = {}
        for key, spec in _ag.AGENTS.items():
            b = QPushButton(spec["title"])
            b.setCheckable(True)
            b.setFixedHeight(ROW_H)
            b.setFont(_qf(9, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_sty("nav", center=True))
            b.clicked.connect(lambda _=False, k=key: self._ag_set(k))
            arow.addWidget(b)
            self._ag_btns[key] = b
        cl.addLayout(arow)
        self._ag_desc = label("", 9, C.TEXT_MED)
        cl.addWidget(self._ag_desc)
        self._ag_modes = label("", 8, C.TEXT_DIM)
        cl.addWidget(self._ag_modes)
        self._ag_input = line("")
        cl.addWidget(self._ag_input)
        brow = QHBoxLayout()
        brow.setSpacing(6)
        self._ag_run_btn = mk("Run now", "pri", self._ag_run, bold=True)
        self._ag_sched_btn = mk("Schedule it...", "dim", self._ag_schedule)
        brow.addWidget(self._ag_run_btn, 2)
        brow.addWidget(self._ag_sched_btn, 1)
        cl.addLayout(brow)
        self._ag_progress = label("", 8, C.TEXT_DIM)
        cl.addWidget(self._ag_progress)
        self._ag_result = label("", 9, C.TEXT)
        cl.addWidget(self._ag_result)
        self._ag_open_btn = mk("Open the saved report", "dim", self._ag_open_report)
        self._ag_open_btn.hide()
        cl.addWidget(self._ag_open_btn)
        self._ag_file = ""
        self._ag_sig = _AgentSignals(self)
        self._ag_sig.progress.connect(lambda m: self._ag_progress.setText(m))
        self._ag_sig.done.connect(self._ag_finished)
        cl = card(pl, "How they work")
        hint(cl, "On demand: run it here or just ask Mira by voice.  Schedule: any agent can run every day, "
                 "every weekday, every 30 minutes... (see the Schedule page).  Always on: a Watcher checks a page, "
                 "folder or news topic every few minutes, remembers what it saw, and only speaks when something "
                 "changed. Agents only read: they never change files, install or run commands by themselves.")
        pl.addStretch(1)
        self._ag_set("digest")

        # ── page: Voice & audio ─────────────────────────────────────────────
        pl = new_page("voice", "🎙", "Voice & audio", "How you talk to her, and what she hears.")
        cl = card(pl, "Wake word")
        self._wake_btn = mk("🎙  Wake word", "off", self._toggle_wake_word)
        cl.addWidget(self._wake_btn)
        self._wake_sleep_btn = mk("", "off", self._tap_wake_manual)
        cl.addWidget(self._wake_sleep_btn)
        self._wake_sleep_btn.hide()           # the real state is resolved lazily when this opens
        hint(cl, "Hands-free: she waits for the wake phrase before listening.")
        cl = card(pl, "Push to talk")
        self._ptt_btn = mk("", "off", self._toggle_ptt)
        cl.addWidget(self._ptt_btn)
        cl = card(pl, "Devices")
        cl.addWidget(mk("🎧  Audio devices", "dim", self._open_audio_devices))
        pl.addStretch(1)
        self._refresh_talk_btns()

        # ── page: Look & avatar ─────────────────────────────────────────────
        pl = new_page("look", "🎨", "Look & avatar", "How Mira looks on screen.")
        cl = card(pl, "Theme")
        self._theme_btn = mk(f"◐  Theme: {_THEME_NAMES[THEME]}" if PRO else "◐  THEME: CLASSIC",
                             "dim", self._toggle_theme,
                             tip="Switch between the looks. Applies on next launch.")
        cl.addWidget(self._theme_btn)
        hint(cl, "Takes effect the next time you start Mira.")
        cl = card(pl, "Face")
        self._hud_btn = mk("", "choice", self._toggle_hud_style)
        cl.addWidget(self._hud_btn)
        self._refresh_hud_btn()
        if (PhotoAvatar is not None and _photo_available()) or (GLASS and WebAvatar is not None):
            self._avatar_btn = mk("", "dim", self._toggle_avatar)
            cl.addWidget(self._avatar_btn)
            self._refresh_avatar_btn()
        if GLASS and WebAvatar is not None:
            self._load3d_btn = mk("\u25c8  Load 3D avatar (.glb / .vrm)", "dim", self._load_glb)
            cl.addWidget(self._load3d_btn)
            self._view_btn = mk("\u25c9  3D view: Full body", "dim", self._cycle_view)
            self._view_btn.hide()
            cl.addWidget(self._view_btn)
        pl.addStretch(1)

        # ── page: AI & coding ───────────────────────────────────────────────
        pl = new_page("ai", "🤖", "AI & coding", "Which AIs Mira can use, and how she codes.")
        cl = card(pl, "AI providers")
        cl.addWidget(mk("🔀  Add or edit AI providers", "pri",
                        lambda: self._open_plugin_settings("ai_providers"), bold=True))
        hint(cl, "Paste an API key. When Gemini is busy or down, Mira switches to your "
                 "other AIs by herself.")
        self._ai_btn = mk("AI now: -", "dim", self._show_ai_status,
                          tip="Which AI answered last (summaries, coding, drafts). "
                              "Your live voice chat always uses Gemini Live.")
        self._ai_styles = (_sty("dim"), _sty("pri"))   # idle/Gemini look, backup-in-use look
        cl.addWidget(self._ai_btn)
        hint(cl, "Click it to see which AIs are working or dead, and why. You can test them all from there.")
        self._ai_timer = QTimer(self)
        self._ai_timer.timeout.connect(self._refresh_ai_btn)
        self._ai_timer.start(4000)
        cl = card(pl, "Coding")
        cl.addWidget(mk("💻  Coder settings", "pri",
                        lambda: self._open_plugin_settings("coder"), bold=True))
        hint(cl, "Starting project folder and safety options. Say a project once and she "
                 "remembers it.")
        pl.addStretch(1)

        # ── page: Health & usage ────────────────────────────────────────────
        pl = new_page("health", "🩺", "Health & usage",
                      "Is everything set up, and which AIs are really working.")
        cl = card(pl, "Setup check")
        self._health_summary = label("Checking...", 9, C.TEXT_MED)
        cl.addWidget(self._health_summary)
        self._health_rows = QVBoxLayout()
        self._health_rows.setSpacing(6)
        cl.addLayout(self._health_rows)
        hb = QHBoxLayout()
        b_quick = mk("Run checks", "pri", lambda: self._health_refresh(False), bold=True)
        b_live = mk("Also test internet and every AI", "dim", lambda: self._health_refresh(True))
        hb.addWidget(b_quick)
        hb.addWidget(b_live)
        cl.addLayout(hb)
        self._health_btns = (b_quick, b_live)
        self._health_sig = _HealthSignals(self)
        self._health_sig.done.connect(self._health_render)
        cl = card(pl, "AI usage, last 7 days")
        self._usage_rows = QVBoxLayout()
        self._usage_rows.setSpacing(6)
        cl.addLayout(self._usage_rows)
        self._usage_note = label("", 8)
        cl.addWidget(self._usage_note)
        cl.addWidget(mk("Clear usage history", "dim", self._usage_clear))
        hint(cl, "Only which AI, how long and whether it worked is stored, never what you asked.")
        pl.addStretch(1)
        self._settings_pages["health"][1].clicked.connect(lambda _=False: self._health_refresh(False))

        # ── page: Logs ──────────────────────────────────────────────────────
        pl = new_page("logs", "📜", "Logs", "What Mira has been doing, and what went wrong.")
        cl = card(pl, "Log")
        krow = QHBoxLayout()
        krow.setSpacing(6)
        self._logs_kind = "activity"
        self._logs_btns = {}
        for key, text in (("activity", "Activity"), ("errors", "AI errors"), ("coder", "Coder"), ("schedule", "Schedule")):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setFixedHeight(ROW_H)
            b.setFont(_qf(9, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_sty("nav", center=True))
            b.clicked.connect(lambda _=False, k=key: self._logs_set(k))
            krow.addWidget(b)
            self._logs_btns[key] = b
        cl.addLayout(krow)
        self._logs_filter = QLineEdit()
        self._logs_filter.setPlaceholderText("Filter (type a word)")
        self._logs_filter.setFixedHeight(ROW_H)
        self._logs_filter.setFont(_qf(9))
        self._logs_filter.setStyleSheet(_ask_style)
        self._logs_filter.textChanged.connect(lambda _t="": self._logs_refresh())
        cl.addWidget(self._logs_filter)
        self._logs_view = QPlainTextEdit()
        self._logs_view.setReadOnly(True)
        self._logs_view.setMinimumHeight(300)
        self._logs_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._logs_view.setFont(QFont("Consolas", 9))
        self._logs_view.setStyleSheet(f"QPlainTextEdit {{ background: {_mix(C.PANEL, C.TEXT, 0.02)}; color: {C.TEXT_MED}; "
                                      f"border: 1px solid {C.BORDER}; border-radius: 10px; padding: 8px; }}")
        cl.addWidget(self._logs_view)
        lrow = QHBoxLayout()
        lrow.addWidget(mk("Refresh", "dim", self._logs_refresh))
        lrow.addWidget(mk("Copy this log", "dim", self._logs_copy))
        cl.addLayout(lrow)
        hint(cl, "Prompts and replies are never shown here, only short summaries. 'Copy this log' puts it on the clipboard.")
        pl.addStretch(1)
        self._logs_timer = QTimer(self)
        self._logs_timer.timeout.connect(self._logs_tick)
        self._logs_timer.start(3000)
        self._settings_pages["logs"][1].clicked.connect(lambda _=False: self._logs_refresh())
        self._logs_set("activity")

        # ── page: Memory & plugins ──────────────────────────────────────────
        pl = new_page("more", "🧩", "Memory & plugins", "What she remembers and what she can do.")
        cl = card(pl, "Memory")
        cl.addWidget(mk("🧠  Memory", "dim", self._open_memory_panel))
        cl = card(pl, "Plugins")
        cl.addWidget(mk("🧩  Manage plugins", "dim", self._open_plugin_manager))
        cl.addWidget(mk("⚙  All plugin settings", "dim", self._open_plugin_settings))
        pl.addStretch(1)

        sl.addStretch(1)
        body.addWidget(side)
        vline = QFrame()
        vline.setFixedWidth(1)
        vline.setStyleSheet(f"background: {C.BORDER};")
        body.addWidget(vline)
        body.addWidget(stack, 1)
        outer.addLayout(body, 1)

        self._settings_stack = stack
        self._settings_pages["dashboard"][1].setChecked(True)
        stack.setCurrentIndex(0)
        self._dash_refresh(True)
        try:
            QShortcut(QKeySequence("Esc"), w, activated=self._close_settings)
            QShortcut(QKeySequence("Ctrl+K"), self, activated=self._open_palette)     # anywhere in the app
        except Exception:
            pass
        self._quick_drawer_inner = w
        return w

    # ── Dashboard ────────────────────────────────────────────────────────────
    def _clear_layout(self, lay):
        while lay.count():
            w = lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _dot_row(self, color: str, title: str, detail: str, button=None):
        fr = QFrame()
        fr.setObjectName("DRow")
        fr.setStyleSheet("QFrame#DRow { background: transparent; }")
        h = QHBoxLayout(fr)
        h.setContentsMargins(0, 2, 0, 2)
        h.setSpacing(8)
        dot = QLabel("●")
        dot.setFixedWidth(14)
        dot.setStyleSheet(f"color: {color}; background: transparent;")
        h.addWidget(dot)
        col = QVBoxLayout()
        col.setSpacing(0)
        t1 = QLabel(title)
        t1.setFont(_qf(9, QFont.Weight.Bold))
        t1.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        t2 = QLabel(detail)
        t2.setWordWrap(True)
        t2.setFont(_qf(8))
        t2.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        col.addWidget(t1)
        col.addWidget(t2)
        h.addLayout(col, 1)
        if button is not None:
            h.addWidget(button)
        return fr

    def _dash_tick(self):
        if getattr(self, "_quick_drawer", None) is not None and self._quick_drawer.isVisible() \
                and self._settings_stack.currentIndex() == self._settings_pages["dashboard"][0]:
            self._dash_refresh(False)

    def _dash_refresh(self, with_checks: bool = True):
        from core import overview, presets
        self._dash_banner.setVisible(not presets.applied())
        s = overview.ai_summary()
        self._dash_ai_line.setText(
            f"{s['working']} of {s['total']} working   ·   {s['calls_today']} call(s) in the last day"
            + (f"   ·   last answer: {s['last']} ({s['age']}s ago)" if s["last"] else ""))
        self._clear_layout(self._dash_ai_rows)
        colour = {"alive": C.GREEN, "limited": "#e0a93b", "dead": getattr(C, "RED", "#e5534b"), "unknown": C.TEXT_DIM}
        for r in s["rows"][:4]:
            self._dash_ai_rows.addWidget(self._dot_row(colour[r["state"]], r["label"], f"{r['headline']}: {r['detail']}"))
        self._clear_layout(self._dash_up_rows)
        up = overview.coming_up(4)
        self._dash_up_line.setText("" if up else "Nothing is scheduled. Add a task on the Schedule page, or just tell Mira.")
        for r in up:
            self._dash_up_rows.addWidget(self._dot_row(C.PRI, r["name"], f"{r['when']}   ·   next: {r['next']}"))
        if with_checks:
            self._dash_attn_line.setText("Checking...")

            def work():
                try:
                    from core import doctor
                    res = doctor.run_checks(live=False)
                except Exception:
                    res = []
                _safe_emit(self._dash_sig, "done", res)
            import threading as _th
            _th.Thread(target=work, daemon=True).start()

    def _dash_attn_render(self, results):
        from core import overview
        self._clear_layout(self._dash_attn_rows)
        items = overview.attention(results)
        self._dash_attn_line.setText("" if items else "Everything looks fine.")
        colour = {"fail": getattr(C, "RED", "#e5534b"), "warn": "#e0a93b"}
        for r in items:
            btn = None
            if r.get("fix"):
                btn = QPushButton(r["fix"]["label"])
                btn.setFixedHeight(28)
                btn.setFont(_qf(8, QFont.Weight.Bold))
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet(_sty("pri", center=True))
                btn.clicked.connect(lambda _=False, f=r["fix"]: self._health_fix(f))
            self._dash_attn_rows.addWidget(self._dot_row(colour[r["status"]], r["title"], r["message"], btn))

    def _dash_ask_run(self):
        q = self._dash_ask.text().strip()
        if not q:
            return
        if len(q) > 4000:
            self._dash_answer.setText("That is too long (4000 characters at most).")
            return
        self._dash_ask_btn.setEnabled(False)
        self._dash_ask_btn.setText("Asking...")
        self._dash_answer.setText("")
        self._dash_xray.setText("")
        sig = self._ask_sig

        def work():
            import time as _t
            try:
                from core import gemini
                snap, t0 = gemini.snapshot(), _t.time()
                text = gemini.text(q, tier=gemini.SMART, timeout_ms=90_000)
                res = {"ok": bool(text), "text": text or "No AI answered. Open the Dashboard's AIs list to see which are down.",
                       "ai": gemini.used_since(snap), "ms": int((_t.time() - t0) * 1000)}
            except Exception as e:
                res = {"ok": False, "text": f"{type(e).__name__}: {e}", "ai": "", "ms": 0}
            _safe_emit(sig, "done", res)
        import threading as _th
        _th.Thread(target=work, daemon=True).start()

    def _dash_ask_finished(self, res):
        self._dash_ask_btn.setEnabled(True)
        self._dash_ask_btn.setText("Ask")
        self._dash_answer.setStyleSheet(f"color: {C.TEXT if res['ok'] else '#e0a93b'}; background: transparent;")
        self._dash_answer.setText(res["text"])
        self._dash_xray.setText(f"answered by {res['ai']}  ·  {res['ms'] / 1000:.1f} s" if res["ok"] and res["ai"] else "")
        self._dash_refresh(False)

    # ── Get started ──────────────────────────────────────────────────────────
    def _gs_refresh(self):
        from core import presets
        self._clear_layout(self._gs_cards)
        ap = presets.applied()
        for p in presets.PRESETS:
            fr = QFrame()
            fr.setObjectName("GRow")
            on = p["id"] in ap
            fr.setStyleSheet(f"QFrame#GRow {{ background: {_mix(C.PANEL, C.GREEN if on else C.TEXT, 0.08 if on else 0.04)}; "
                             f"border: 1px solid {_mix(C.BORDER, C.GREEN, 0.5) if on else C.BORDER}; border-radius: 12px; }}")
            h = QHBoxLayout(fr)
            h.setContentsMargins(12, 10, 10, 10)
            h.setSpacing(10)
            ic = QLabel(p["icon"])
            ic.setFont(_qf(16))
            ic.setFixedWidth(34)
            ic.setStyleSheet("background: transparent;")
            h.addWidget(ic)
            col = QVBoxLayout()
            col.setSpacing(1)
            t1 = QLabel(p["title"] + ("   ✓ applied" if on else ""))
            t1.setFont(_qf(9, QFont.Weight.Bold))
            t1.setStyleSheet(f"color: {C.GREEN if on else C.WHITE}; background: transparent;")
            t2 = QLabel(p["description"])
            t2.setWordWrap(True)
            t2.setFont(_qf(8))
            t2.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            col.addWidget(t1)
            col.addWidget(t2)
            h.addLayout(col, 1)
            b = QPushButton("Change..." if on else "Set up...")
            b.setFixedHeight(32)
            b.setFont(_qf(8, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_sty("pri" if not on else "dim", center=True))
            b.clicked.connect(lambda _=False, i=p["id"]: self._gs_open(i))
            h.addWidget(b)
            if on:
                rb = QPushButton("Revert")
                rb.setFixedHeight(32)
                rb.setFont(_qf(8, QFont.Weight.Bold))
                rb.setCursor(Qt.CursorShape.PointingHandCursor)
                rb.setStyleSheet(_sty("dim", center=True))
                rb.clicked.connect(lambda _=False, i=p["id"]: self._gs_revert(i))
                h.addWidget(rb)
            self._gs_cards.addWidget(fr)
        self._gs_check_line.setText("Checking...")

        def work():
            try:
                from core import doctor
                res = [r for r in doctor.run_checks(live=False) if r["id"] in ("gemini_key", "backup_ais", "coder", "wake_word", "audio")]
            except Exception:
                res = []
            _safe_emit(self._gs_sig, "done", res)
        import threading as _th
        _th.Thread(target=work, daemon=True).start()

    def _gs_check_render(self, results):
        self._clear_layout(self._gs_check)
        self._gs_check_line.setText("")
        colour = {"ok": C.GREEN, "warn": "#e0a93b", "fail": getattr(C, "RED", "#e5534b")}
        for r in results:
            btn = None
            if r.get("fix") and r["status"] != "ok":
                btn = QPushButton(r["fix"]["label"])
                btn.setFixedHeight(28)
                btn.setFont(_qf(8, QFont.Weight.Bold))
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet(_sty("pri", center=True))
                btn.clicked.connect(lambda _=False, f=r["fix"]: self._health_fix(f))
            self._gs_check.addWidget(self._dot_row(colour[r["status"]], r["title"], r["message"], btn))

    def _gs_open(self, preset_id: str):
        from core import presets
        p = presets.get(preset_id)
        if not p:
            return
        dlg = _PresetDialog(self, p)
        dlg.exec()
        self._gs_finished(dlg.result_info)

    def _gs_finished(self, info):
        if not info:
            return
        if info["ok"]:
            self._gs_msg.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
            self._gs_msg.setText("Done:\n" + "\n".join("•  " + l for l in info["lines"]))
        else:
            self._gs_msg.setStyleSheet("color: #e0a93b; background: transparent;")
            self._gs_msg.setText("Not everything worked:\n" + "\n".join("•  " + e for e in info["errors"]))
        self._gs_refresh()
        self._dash_refresh(False)

    def _gs_revert(self, preset_id: str):
        from core import presets
        info = presets.revert(preset_id)
        self._gs_msg.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._gs_msg.setText("Reverted:\n" + "\n".join("•  " + l for l in info["lines"]) if info["ok"] else "; ".join(info["errors"]))
        self._gs_refresh()
        self._dash_refresh(False)

    # ── Logs ─────────────────────────────────────────────────────────────────
    def _logs_set(self, kind: str):
        self._logs_kind = kind
        for k, b in self._logs_btns.items():
            b.setChecked(k == kind)
        self._logs_refresh()

    def _logs_refresh(self):
        from core import overview
        lines = overview.log_lines(self._logs_kind, 300, self._logs_filter.text())
        bar = self._logs_view.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        self._logs_view.setPlainText("\n".join(lines) if lines else "(nothing matches)")
        if at_end:                                                   # follow new lines, but do not yank you while reading
            bar.setValue(bar.maximum())

    def _logs_tick(self):
        if getattr(self, "_quick_drawer", None) is not None and self._quick_drawer.isVisible() \
                and self._settings_stack.currentIndex() == self._settings_pages["logs"][0]:
            self._logs_refresh()

    def _logs_copy(self):
        QApplication.clipboard().setText(self._logs_view.toPlainText())

    # ── Agents ───────────────────────────────────────────────────────────────
    def _ag_set(self, key: str):
        from core import agents
        self._ag_current = key
        for k, b in self._ag_btns.items():
            b.setChecked(k == key)
        spec = agents.AGENTS[key]
        self._ag_desc.setText(spec["description"])
        self._ag_modes.setText("Modes:  " + "  ·  ".join(spec["modes"]))
        self._ag_input.setPlaceholderText(spec["hint"])

    def _ag_run(self):
        from core import agents
        name = self._ag_current
        goal, params = agents.split_input(name, self._ag_input.text())
        if agents.AGENTS[name]["needs_goal"] and not goal:
            self._ag_result.setStyleSheet("color: #e0a93b; background: transparent;")
            self._ag_result.setText("Type what it should work on first.")
            return
        self._ag_run_btn.setEnabled(False)
        self._ag_run_btn.setText("Working...")
        self._ag_result.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        self._ag_result.setText("")
        self._ag_progress.setText("starting...")
        self._ag_open_btn.hide()
        sig = self._ag_sig

        def work():
            try:
                res = agents.run_agent(name, dict(params, goal=goal, target=goal),
                                       {"progress": lambda m: _safe_emit(sig, "progress", str(m))})
            except Exception as e:                           # never leave the button stuck
                res = agents.Result(False, f"{type(e).__name__}: {e}")
            _safe_emit(sig, "done", res)
        import threading as _th
        _th.Thread(target=work, daemon=True).start()

    def _ag_finished(self, res):
        self._ag_run_btn.setEnabled(True)
        self._ag_run_btn.setText("Run now")
        self._ag_progress.setText("")
        self._ag_result.setStyleSheet(f"color: {C.TEXT if res.ok else '#e0a93b'}; background: transparent;")
        self._ag_result.setText(res.text)
        self._ag_file = res.files[0] if getattr(res, "files", None) else ""
        self._ag_open_btn.setVisible(bool(self._ag_file))

    def _ag_open_report(self):
        if self._ag_file:
            from PyQt6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._ag_file))

    def _ag_schedule(self):
        """Hand over to the Schedule page with this agent and what was typed already filled in."""
        self._toggle_drawer(True, page="schedule")
        idx = self._sched_agent.findData(self._ag_current)
        if idx >= 0:
            self._sched_agent.setCurrentIndex(idx)
        self._sched_set_kind("agent")
        self._sched_text.setText(self._ag_input.text())
        self._sched_when.setFocus()

    # ── Schedule ─────────────────────────────────────────────────────────────
    def _sched_set_kind(self, kind: str):
        self._sched_kind = kind
        for k, b in self._sched_kind_btns.items():
            b.setChecked(k == kind)
        self._sched_text.setVisible(kind != "tests")
        self._sched_agent.setVisible(kind == "agent")
        if kind == "agent":
            from core import agents
            spec = agents.AGENTS[self._sched_agent.currentData() or "digest"]
            self._sched_text.setPlaceholderText(spec["hint"])
        else:
            self._sched_text.setPlaceholderText("What should I say?" if kind == "remind"
                                                else "What should I ask?   e.g. three AI news headlines")
        self._sched_project.setVisible(kind == "tests")
        self._sched_web.setVisible(kind == "ask")

    def _sched_toggle_web(self):
        on = self._sched_web.isChecked()
        self._sched_web.setStyleSheet(_sty("on" if on else "off"))

    def _sched_update_preview(self):
        from core import scheduler
        txt = self._sched_when.text().strip()
        if not txt:
            self._sched_preview.setText("")
            return
        sched = scheduler.parse_schedule(txt)
        if sched is None:
            self._sched_preview.setStyleSheet("color: #e0a93b; background: transparent;")
            self._sched_preview.setText("I do not understand that time yet. Try: every day at 8am")
            return
        nr = scheduler.next_run(sched, __import__("datetime").datetime.now() - __import__("datetime").timedelta(seconds=1)
                                if sched["type"] == "once" else __import__("datetime").datetime.now())
        self._sched_preview.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        self._sched_preview.setText(f"Understood: {scheduler.describe(sched)}"
                                    + (f"   ·   first run: {scheduler._when_text(nr, __import__('datetime').datetime.now())}" if nr else ""))

    def _sched_add(self):
        from core import scheduler
        kind = self._sched_kind
        text, agent, params = self._sched_text.text(), "", None
        if kind == "agent":
            from core import agents
            agent = self._sched_agent.currentData() or "digest"
            text, params = agents.split_input(agent, text)
        job, err = scheduler.add_job(kind, text, self._sched_when.text(),
                                     name=self._sched_name.text(), project=self._sched_project.text(),
                                     web=self._sched_web.isChecked(), agent=agent, params=params)
        if not job:
            self._sched_msg.setStyleSheet("color: #e0a93b; background: transparent;")
            self._sched_msg.setText(err)
            return
        for e in (self._sched_text, self._sched_when, self._sched_name, self._sched_project):
            e.clear()
        self._sched_msg.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        self._sched_msg.setText(f"Added: {job['name']}")
        self._sched_refresh()

    def _sched_action(self, key: str, action: str):
        from core import scheduler
        if action == "delete":
            scheduler.remove_job(key)
        elif action in ("pause", "resume"):
            scheduler.set_enabled(key, action == "resume")
        elif action == "run":
            import threading as _th
            _th.Thread(target=lambda: scheduler.run_now(
                key, scheduler.make_deliverer(log=lambda m: None, speak=lambda m: None)), daemon=True).start()
            QTimer.singleShot(2500, self._sched_refresh)           # show its result when it has finished
        self._sched_refresh()

    def _sched_tick(self):
        if getattr(self, "_quick_drawer", None) is not None and self._quick_drawer.isVisible() \
                and self._settings_stack.currentIndex() == self._settings_pages["schedule"][0]:
            self._sched_refresh()

    def _sched_refresh(self):
        from core import scheduler
        while self._sched_rows.count():
            w = self._sched_rows.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        rows = scheduler.table()
        self._sched_empty.setText("" if rows else "No tasks yet. Add one below, or just tell Mira what to do and when.")
        AMBER = "#e0a93b"
        icons = {"remind": "💬", "ask": "🤖", "tests": "🧪", "agent": "🧠"}
        for r in rows:
            fr = QFrame()
            fr.setObjectName("SRow")
            fr.setStyleSheet(f"QFrame#SRow {{ background: {_mix(C.PANEL, C.TEXT, 0.04)}; "
                             f"border: 1px solid {C.BORDER}; border-radius: 12px; }}")
            h = QHBoxLayout(fr)
            h.setContentsMargins(12, 8, 10, 8)
            h.setSpacing(8)
            col = QVBoxLayout()
            col.setSpacing(1)
            t1 = QLabel(f"{icons.get(r['kind'], '')}  {r['name']}")
            t1.setFont(_qf(9, QFont.Weight.Bold))
            t1.setStyleSheet(f"color: {C.WHITE if r['enabled'] else C.TEXT_DIM}; background: transparent;")
            t2 = QLabel(f"{r['when']}   ·   next: {r['next_text']}")
            t2.setFont(_qf(8))
            t2.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            col.addWidget(t1)
            col.addWidget(t2)
            if r.get("last_result"):
                t3 = QLabel(("last: " if r["last_status"] != "missed" else "") + r["last_result"][:110])
                t3.setWordWrap(True)
                t3.setFont(_qf(8))
                t3.setStyleSheet(f"color: {C.GREEN if r['last_status'] == 'ok' else AMBER if r['last_status'] == 'problem' else C.TEXT_DIM}; "
                                 "background: transparent;")
                col.addWidget(t3)
            h.addLayout(col, 1)
            done = r["next_text"] == "done"
            for text, act, tip in (("Run now", "run", "Run it right now"),
                                   (("Resume" if not r["enabled"] else "Pause"), ("resume" if not r["enabled"] else "pause"), ""),
                                   ("✕", "delete", "Delete this task")):
                if done and act in ("pause", "resume"):
                    continue
                b = QPushButton(text)
                b.setFixedHeight(30)
                b.setFont(_qf(8, QFont.Weight.Bold))
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setStyleSheet(_sty("dim", center=True))
                if tip:
                    b.setToolTip(tip)
                b.clicked.connect(lambda _=False, k=r["id"], a=act: self._sched_action(k, a))
                h.addWidget(b)
            self._sched_rows.addWidget(fr)

    # ── Health & usage ───────────────────────────────────────────────────────
    def _health_refresh(self, live: bool = False):
        for b in self._health_btns:
            b.setEnabled(False)
        self._health_summary.setText("Testing the internet and every AI..." if live else "Checking...")
        self._usage_render()

        def work():
            try:
                from core import doctor
                res = doctor.run_checks(live=live)
            except Exception as e:
                res = [{"id": "doctor", "title": "Doctor", "status": "fail",
                        "message": f"{type(e).__name__}: {str(e)[:100]}", "fix": None}]
            _safe_emit(self._health_sig, "done", res)
        import threading as _th
        _th.Thread(target=work, daemon=True).start()

    def _health_render(self, results):
        from core import doctor
        while self._health_rows.count():
            w = self._health_rows.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        AMBER, RED = "#e0a93b", getattr(C, "RED", "#e5534b")
        colour = {"ok": C.GREEN, "warn": AMBER, "fail": RED}
        order = {"fail": 0, "warn": 1, "ok": 2}
        for r in sorted(results, key=lambda r: order.get(r["status"], 3)):
            fr = QFrame()
            fr.setObjectName("HRow")
            fr.setStyleSheet(f"QFrame#HRow {{ background: {_mix(C.PANEL, C.TEXT, 0.04)}; "
                             f"border: 1px solid {C.BORDER}; border-radius: 12px; }}")
            h = QHBoxLayout(fr)
            h.setContentsMargins(12, 8, 12, 8)
            h.setSpacing(10)
            dot = QLabel("●")
            dot.setFixedWidth(16)
            dot.setStyleSheet(f"color: {colour.get(r['status'], C.TEXT_DIM)}; background: transparent;")
            h.addWidget(dot)
            col = QVBoxLayout()
            col.setSpacing(0)
            t1 = QLabel(r["title"])
            t1.setFont(_qf(9, QFont.Weight.Bold))
            t1.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
            t2 = QLabel(r["message"])
            t2.setWordWrap(True)
            t2.setFont(_qf(8))
            t2.setStyleSheet(f"color: {C.TEXT_DIM if r['status'] == 'ok' else colour[r['status']]}; background: transparent;")
            col.addWidget(t1)
            col.addWidget(t2)
            h.addLayout(col, 1)
            fix = r.get("fix")
            if fix:
                b = QPushButton(fix["label"])
                b.setFixedHeight(30)
                b.setFont(_qf(8, QFont.Weight.Bold))
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setStyleSheet(_sty("pri", center=True))
                b.clicked.connect(lambda _=False, f=fix: self._health_fix(f))
                h.addWidget(b)
            self._health_rows.addWidget(fr)
        ok, warn, fail = doctor.summary(results)
        self._health_summary.setText(
            f"{ok} fine" + (f"   ·   {warn} to look at" if warn else "") + (f"   ·   {fail} to fix" if fail else "")
            + ("   ·   all good" if not warn and not fail else ""))
        for b in self._health_btns:
            b.setEnabled(True)

    def _health_fix(self, fix: dict):
        if fix.get("page"):
            self._settings_goto(fix["page"])
        elif fix.get("form"):
            self._open_plugin_settings(fix["form"])
        elif fix.get("action") in ("check_ais", "ai_status"):
            dlg = self._build_ai_status_dialog()
            if fix["action"] == "check_ais":
                QTimer.singleShot(200, dlg._check_btn.click)
            dlg.exec()
        elif fix.get("action") == "setup":
            self._show_setup()

    def _usage_render(self):
        from core import telemetry
        while self._usage_rows.count():
            w = self._usage_rows.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        rows = telemetry.summary(7)
        top = max((r["calls"] for r in rows), default=1)
        for r in rows[:8]:
            fr = QFrame()
            fr.setObjectName("URow")
            fr.setStyleSheet("QFrame#URow { background: transparent; }")
            h = QHBoxLayout(fr)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(10)
            name = QLabel(r["label"])
            name.setFixedWidth(150)
            name.setFont(_qf(9, QFont.Weight.Bold))
            name.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
            h.addWidget(name)
            bar = QFrame()
            bar.setFixedHeight(10)
            share = max(0.04, r["calls"] / top)
            good = r["success"] >= 0.8
            bar_c = C.GREEN if good else ("#e0a93b" if r["success"] >= 0.5 else getattr(C, "RED", "#e5534b"))
            bar.setStyleSheet(f"background: {bar_c}; border-radius: 5px;")
            track = QFrame()
            track.setFixedHeight(10)
            track.setStyleSheet(f"background: {_mix(C.PANEL, C.TEXT, 0.08)}; border-radius: 5px;")
            tl = QHBoxLayout(track)
            tl.setContentsMargins(0, 0, 0, 0)
            tl.setSpacing(0)
            tl.addWidget(bar, int(share * 100))
            tl.addStretch(max(1, 100 - int(share * 100)))
            h.addWidget(track, 1)
            stat = QLabel(f"{r['calls']} calls   ·   {int(r['success'] * 100)}% ok   ·   "
                          + (f"{r['avg_ms']} ms" if r["avg_ms"] else "-"))
            stat.setFont(_qf(8))
            stat.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            h.addWidget(stat)
            self._usage_rows.addWidget(fr)
        red = telemetry.redaction_summary(7)
        self._usage_note.setText(
            ("Nothing has been asked yet." if not rows else "")
            + (f"  Hidden before sending to a cloud AI: {sum(red.values())} item(s) "
               f"({', '.join(f'{v} {k}' for k, v in sorted(red.items()))})." if red else ""))

    def _usage_clear(self):
        from core import telemetry
        telemetry.clear()
        self._usage_render()

    # ── command palette ──────────────────────────────────────────────────────
    def _palette_actions(self):
        def goto(page):
            return lambda: self._toggle_drawer(True, page=page)

        def undo_code():
            from PyQt6.QtWidgets import QMessageBox
            try:
                from plugins import coder_undo
                msg = coder_undo.run({})
            except Exception as e:
                msg = f"Could not undo: {e}"
            QMessageBox.information(self, "Undo coding task", msg)

        def check_ais():
            dlg = self._build_ai_status_dialog()
            QTimer.singleShot(200, dlg._check_btn.click)
            dlg.exec()
        A = [
            ("Open settings", "all settings, grouped by topic", goto("general")),
            ("Settings: General", "remote control, auto-start, morning brief, assistant", goto("general")),
            ("Schedule: my tasks", "tasks that run by themselves (every day at 8...)", goto("schedule")),
            ("Schedule: add a task", "remind me, ask the AI, run my tests, on a schedule", lambda: (
                self._toggle_drawer(True, page="schedule"), self._sched_when.setFocus())),
            ("Dashboard", "which AIs work, what needs attention, what is coming up", goto("dashboard")),
            ("Get started: presets", "set Mira up for a morning briefing, coding, private mode...", goto("getstarted")),
            ("Ask the AI a question", "any working AI answers, and you see which one", lambda: (
                self._toggle_drawer(True, page="dashboard"), self._dash_ask.setFocus())),
            ("Logs: activity and errors", "what Mira did and what went wrong", goto("logs")),
            ("Agents: run one", "daily digest, deep research, watcher, task helper", goto("agents")),
            ("Agents: research something", "searches the web and writes a cited report", lambda: (
                self._toggle_drawer(True, page="agents"), self._ag_set("research"), self._ag_input.setFocus())),
            ("Agents: watch something", "a page, a folder or a news topic; speaks up on a change", lambda: (
                self._toggle_drawer(True, page="agents"), self._ag_set("watch"), self._ag_input.setFocus())),
            ("Settings: Voice & audio", "wake word, push-to-talk, microphone and speakers", goto("voice")),
            ("Settings: Look & avatar", "theme, face, 3D avatar", goto("look")),
            ("Settings: AI & coding", "AI providers, which AI is working, coder", goto("ai")),
            ("Settings: Health & usage", "setup check, usage per AI, privacy", goto("health")),
            ("Settings: Memory & plugins", "memory and plugins", goto("more")),
            ("AI providers: add or edit", "add an API key (Groq, NVIDIA, OpenRouter, Ollama...)",
             lambda: self._open_plugin_settings("ai_providers")),
            ("Privacy: hide secrets, private mode", "what leaves this PC",
             lambda: self._open_plugin_settings("ai_providers")),
            ("Coder settings", "project folder, preferred AI for coding, style",
             lambda: self._open_plugin_settings("coder")),
            ("Which AI is working?", "alive, limited or dead, and why", self._show_ai_status),
            ("Check all AIs now", "send one tiny request to each AI", check_ais),
            ("Run the setup check (Doctor)", "find what is missing or broken", lambda: (
                self._toggle_drawer(True, page="health"), self._health_refresh(False))),
            ("Undo the last coding task", "put back every file she changed", undo_code),
            ("Toggle fullscreen", "F11", self._toggle_fullscreen),
            ("Customise assistant", "name, voice, personality", self._open_customize),
            ("Audio devices", "choose microphone and speakers", self._open_audio_devices),
            ("Memory", "what she remembers", self._open_memory_panel),
            ("Plugins", "manage plugins", self._open_plugin_manager),
            ("Switch theme", "applies on next launch", self._toggle_theme),
            ("Remote control", "control Mira from another device", self._open_remote),
            ("Create desktop shortcut", "", self._create_desktop_shortcut),
        ]
        return A

    def _open_palette(self):
        dlg = CommandPalette(self, self._palette_actions())
        dlg.exec()
        fn = dlg.chosen
        if fn is not None:
            QTimer.singleShot(0, fn)

    def _close_settings(self):
        self._toggle_drawer(False)
        for name in ("_drawer_btn",):
            b = getattr(self, name, None)
            if b is not None:
                try:
                    b.setChecked(False)
                except Exception:
                    pass

    def _settings_goto(self, key: str):
        page = getattr(self, "_settings_pages", {}).get(key)
        if page:
            page[1].click()

    def _toggle_drawer(self, checked: bool = False, page=None):
        if checked:
            self._refresh_wake_btns()   # resolve wake state on open (lazy)
            self._position_quick_drawer()
            if isinstance(page, str):
                self._settings_goto(page)
            self._quick_drawer.show()
            self._quick_drawer.raise_()
        else:
            self._quick_drawer.hide()

    def _position_quick_drawer(self):
        if not hasattr(self, '_quick_drawer'):
            return
        cw = self.centralWidget()
        W = max(420, min(900, cw.width() - 32))
        H = max(320, min(620, cw.height() - 32))
        self._quick_drawer.setGeometry((cw.width() - W) // 2, (cw.height() - H) // 2, W, H)

    def _build_input_row(self) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(5)
        self._input = QLineEdit()
        self._input.setPlaceholderText("Type a command or question…")
        self._input.setFont(_qf(9))
        self._input.setFixedHeight(40 if PRO else 30)
        self._input.setStyleSheet(f"""
            QLineEdit {{
                background: #000d14; color: {C.WHITE};
                border: 1px solid {C.BORDER}; border-radius: 3px; padding: 3px 7px;
            }}
            QLineEdit:focus {{ border: 1px solid {C.PRI}; }}
        """)
        self._input.returnPressed.connect(self._send)
        if GLASS:
            self._input.setFixedHeight(44)
            self._input.setStyleSheet(
                f"QLineEdit {{ background: rgba(255,255,255,0.06); color: {C.WHITE}; "
                f"border: 1px solid rgba(255,255,255,0.14); border-radius: 22px; padding: 0 18px; "
                f"selection-background-color: {C.PRI_GHO}; }} "
                f"QLineEdit:focus {{ border: 1px solid {C.PRI}; background: rgba(255,255,255,0.09); }}")
        row.addWidget(self._input)

        send = QPushButton("▸")
        send.setFixedSize(*((40, 40) if PRO else (30, 30)))
        send.setFont(_qf(11, QFont.Weight.Bold))
        send.setCursor(Qt.CursorShape.PointingHandCursor)
        send.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL}; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
        """)
        send.clicked.connect(self._send)
        if GLASS:
            send.setFixedSize(44, 44)
            send.setStyleSheet(
                f"QPushButton {{ background: {C.PRI}; color: #ffffff; border: none; border-radius: 22px; }} "
                f"QPushButton:hover {{ background: {C.PRI_DIM}; }}")
        row.addWidget(send)
        return row

    def _build_content_panel(self) -> QWidget:
        """
        Collapsible panel below the HUD — shows search results, news, briefings.
        Hidden by default; appears when show_content() is called.
        """
        w = QWidget()
        w.setObjectName("ContentPanel")
        w.setStyleSheet(f"""
            QWidget#ContentPanel {{
                background: {C.PANEL};
                border-top: 1px solid {C.BORDER_B};
            }}
        """)
        w.hide()

        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 7, 12, 8)
        lay.setSpacing(5)

        # ── header row ───────────────────────────────────────────────────────
        hdr = QHBoxLayout(); hdr.setSpacing(6)

        dot = QLabel("◈")
        dot.setFont(_qf(9, QFont.Weight.Bold))
        dot.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(dot)

        self._content_title_lbl = QLabel("BRIEFING")
        self._content_title_lbl.setFont(_qf(8, QFont.Weight.Bold))
        self._content_title_lbl.setStyleSheet(
            f"color: {C.PRI}; background: transparent; letter-spacing: 1px;"
        )
        hdr.addWidget(self._content_title_lbl)
        hdr.addStretch()

        self._content_ts_lbl = QLabel("")
        self._content_ts_lbl.setFont(_qf(7))
        self._content_ts_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        hdr.addWidget(self._content_ts_lbl)

        dismiss = QPushButton("DISMISS  ✕")
        dismiss.setFont(_qf(7))
        dismiss.setFixedHeight(18)
        dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 2px; padding: 0 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        dismiss.clicked.connect(w.hide)
        hdr.addWidget(dismiss)
        lay.addLayout(hdr)

        # ── separator ─────────────────────────────────────────────────────────
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER};"); lay.addWidget(sep)

        # ── text display ──────────────────────────────────────────────────────
        self._content_display = QTextEdit()
        self._content_display.setReadOnly(True)
        self._content_display.setFont(_qf(8))
        self._content_display.setMinimumHeight(60)
        self._content_display.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._content_display.setStyleSheet(f"""
            QTextEdit {{
                background: {C.DARK};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 3px;
                padding: 6px 8px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: {C.BG}; width: 6px; border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B}; border-radius: 3px; min-height: 16px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0; border: none;
            }}
        """)
        lay.addWidget(self._content_display)

        return w

    def _show_content(self, title: str, text: str):
        """Slot — runs on Qt main thread. Updates and shows the content panel."""
        import time as _time
        # The panel opens below the head, so the head looks down at it. It is a
        # tiny thing that answers "did that land?" before you read a word.
        self.hud.glance(0.0, -0.85, hold=1.3)
        self._content_title_lbl.setText((title if PRO else title.upper())[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setPlainText(text)
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start
        )
        first_show = not self._content_panel.isVisible()
        self._content_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 220, 120), 220])

    # ── document review ──────────────────────────────────────────────────────
    # Rendered as rich text into the content panel that already exists, rather
    # than into a panel of its own. A review is read, not clicked, so QTextEdit
    # gives scrolling, selection and copy for nothing, and the HUD gains no
    # widget it has to lay out. Severity decides colour and order here because
    # that is presentation; the plugin supplies no styling and knows no palette,
    # which is also what lets a re-theme repaint a review correctly.

    # Severity is marked by a symbol and a colour, not by a word. The findings
    # themselves are in the user's language, and "[SERIOUS]" sitting inside a
    # Turkish sentence is the kind of seam this project tries not to have —
    # while translating the tag would mean a table per language, which is worse.
    # A shape carries it in every language, and shape plus colour still reads
    # for someone who cannot separate red from amber. What the marks mean
    # arrives the way everything else does: MIRA says it out loud.
    _REVIEW_MARKS = {"serious": ("RED", "▲"), "caution": ("ACC2", "●"), "note": ("PRI_DIM", "·")}

    @staticmethod
    def _esc(s) -> str:
        return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace("\n", "<br>"))

    def _show_review(self, title: str, summary: str, findings, unclear):
        """Slot — Qt main thread. Lays a document review into the content panel."""
        e = self._esc
        parts = [f'<div style="color:{C.TEXT}; font-family:{_font_family()};">']

        if summary:
            parts.append(
                f'<div style="color:{C.WHITE}; border-left:2px solid {C.PRI};'
                f' padding-left:8px; margin-bottom:10px;">{e(summary)}</div>')

        for f in (findings or []):
            key, mark = self._REVIEW_MARKS.get(f.get("severity"), ("PRI_DIM", "·"))
            colour = getattr(C, key)
            parts.append(f'<div style="margin-bottom:11px;">')
            parts.append(
                f'<span style="color:{colour}; font-weight:bold;">{mark}</span> '
                f'<span style="color:{C.WHITE}; font-weight:bold;">'
                f'{e(f.get("heading"))}</span>')
            if f.get("detail"):
                parts.append(f'<div style="margin-left:12px;">{e(f["detail"])}</div>')
            if f.get("quote"):
                # The document's own wording, visually separated from the
                # explanation so the two are never mistaken for each other.
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_DIM};'
                    f' border-left:1px solid {C.BORDER}; padding-left:7px;">'
                    f'&ldquo;{e(f["quote"])}&rdquo;</div>')
            if f.get("suggestion"):
                parts.append(
                    f'<div style="margin-left:12px; color:{C.PRI};">'
                    f'&rarr; {e(f["suggestion"])}</div>')
            parts.append('</div>')

        if unclear:
            parts.append(
                f'<div style="margin-top:6px; border-top:1px solid {C.BORDER};'
                f' padding-top:7px; color:{C.TEXT_MED};">'
                'The document does not settle:</div>')
            for u in unclear:
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_MED};">'
                    f'&middot; {e(u)}</div>')
        parts.append('</div>')

        import time as _time
        self.hud.glance(0.0, -0.85, hold=1.3)
        # Left as written, not upper-cased. The other content-panel titles are
        # the app's own English labels, but this one is the document's name in
        # the user's language, and str.upper() applies English casing rules to
        # it: Turkish "Sözleşmesi" comes back "SÖZLEŞMESI", having lost the
        # dotted capital İ. Python has no locale-aware upper to reach for, and
        # imposing one language's rules on all of them is the bug, not the fix.
        self._content_title_lbl.setText((title or "Document")[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setHtml("".join(parts))
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start)
        first_show = not self._content_panel.isVisible()
        self._content_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 260, 120), 260, 0])

    # ── quiz panel ───────────────────────────────────────────────────────────
    # An interactive twin of the content panel. The plugin only ever hands over
    # questions; everything about asking, marking and reporting happens here,
    # and the finished result is pushed back into the conversation the same way
    # a dropped file is — as a message MIRA reads and responds to. That keeps
    # the tool call short (it returns the moment the board is up) and leaves the
    # talking to the assistant, in the user's own language.

    def _quiz_btn(self, text: str, primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setFont(_qf(8))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setMinimumHeight(24)
        edge = C.BORDER_B if primary else C.BORDER
        col = C.PRI if primary else C.TEXT_MED
        b.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {col};
                border: 1px solid {edge}; border-radius: 2px;
                padding: 3px 9px; text-align: left;
            }}
            QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI_DIM}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}
        """)
        return b

    def _build_quiz_panel(self) -> QWidget:
        w = QWidget()
        w.setObjectName("QuizPanel")
        w.setStyleSheet(f"""
            QWidget#QuizPanel {{
                background: {C.PANEL};
                border-top: 1px solid {C.BORDER_B};
            }}
        """)
        w.hide()

        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 7, 12, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout(); hdr.setSpacing(6)
        dot = QLabel("◈")
        dot.setFont(_qf(9, QFont.Weight.Bold))
        dot.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(dot)

        self._quiz_title_lbl = QLabel("QUIZ")
        self._quiz_title_lbl.setFont(_qf(8, QFont.Weight.Bold))
        self._quiz_title_lbl.setStyleSheet(
            f"color: {C.PRI}; background: transparent; letter-spacing: 1px;")
        hdr.addWidget(self._quiz_title_lbl)
        hdr.addStretch()

        self._quiz_count_lbl = QLabel("")
        self._quiz_count_lbl.setFont(_qf(7))
        self._quiz_count_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        hdr.addWidget(self._quiz_count_lbl)

        quit_btn = QPushButton("DISMISS  ✕")
        quit_btn.setFont(_qf(7))
        quit_btn.setFixedHeight(18)
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 2px; padding: 0 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        quit_btn.clicked.connect(self._hide_quiz)
        hdr.addWidget(quit_btn)
        lay.addLayout(hdr)

        rule = QFrame(); rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {C.BORDER};")
        lay.addWidget(rule)

        self._quiz_q_lbl = QLabel("")
        self._quiz_q_lbl.setWordWrap(True)
        self._quiz_q_lbl.setFont(_qf(9))
        self._quiz_q_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        lay.addWidget(self._quiz_q_lbl)

        self._quiz_answers = QWidget()
        self._quiz_answers.setStyleSheet("background: transparent;")
        self._quiz_answers_lay = QVBoxLayout(self._quiz_answers)
        self._quiz_answers_lay.setContentsMargins(0, 2, 0, 0)
        self._quiz_answers_lay.setSpacing(4)
        lay.addWidget(self._quiz_answers)

        self._quiz_note_lbl = QLabel("")
        self._quiz_note_lbl.setWordWrap(True)
        self._quiz_note_lbl.setFont(_qf(8))
        self._quiz_note_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._quiz_note_lbl.hide()
        lay.addWidget(self._quiz_note_lbl)

        foot = QHBoxLayout()
        foot.addStretch()
        self._quiz_next_btn = self._quiz_btn("NEXT  →", primary=True)
        self._quiz_next_btn.setFixedWidth(110)
        self._quiz_next_btn.clicked.connect(self._quiz_next)
        self._quiz_next_btn.hide()
        foot.addWidget(self._quiz_next_btn)
        lay.addLayout(foot)

        self._quiz = None
        return w

    def _show_quiz(self, topic: str, questions, grader=None):
        """Slot — Qt main thread. Puts a fresh quiz on the board."""
        if not questions:
            return
        self._quiz = {
            "topic": topic or "",
            "questions": list(questions),
            "grader": grader,
            "i": 0,
            "results": [],
            "answered": False,
        }
        self._quiz_title_lbl.setText((topic or "Quiz")[:48] if PRO else (topic or "quiz").upper()[:48])
        self.hud.glance(0.0, -0.85, hold=1.3)
        first_show = not self._quiz_panel.isVisible()
        self._quiz_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 250, 120), 0, 250])
        self._quiz_render()

    def _hide_quiz(self):
        self._quiz = None
        self._quiz_panel.hide()

    def _quiz_clear_answers(self):
        while self._quiz_answers_lay.count():
            item = self._quiz_answers_lay.takeAt(0)
            child = item.widget()
            if child is not None:
                child.setParent(None)
                child.deleteLater()

    def _quiz_render(self):
        q = self._quiz["questions"][self._quiz["i"]]
        n, total = self._quiz["i"] + 1, len(self._quiz["questions"])
        self._quiz_count_lbl.setText(f"{n} / {total}")
        self._quiz_q_lbl.setText(q.get("question", ""))
        self._quiz_note_lbl.hide()
        self._quiz_next_btn.hide()
        self._quiz["answered"] = False
        self._quiz_clear_answers()

        opts = q.get("options") or []
        if opts:
            for text in opts:
                b = self._quiz_btn("   " + text)
                b.clicked.connect(lambda _=False, t=text: self._quiz_submit(t))
                self._quiz_answers_lay.addWidget(b)
        else:
            row = QWidget(); row.setStyleSheet("background: transparent;")
            h = QHBoxLayout(row); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(6)
            field = QLineEdit()
            field.setFont(_qf(9))
            field.setPlaceholderText("your answer")
            field.setStyleSheet(f"""
                QLineEdit {{
                    background: {C.PANEL2}; color: {C.WHITE};
                    border: 1px solid {C.BORDER}; border-radius: 2px; padding: 4px 7px;
                }}
                QLineEdit:focus {{ border-color: {C.PRI_DIM}; }}
            """)
            send = self._quiz_btn("ANSWER", primary=True)
            send.setFixedWidth(90)
            field.returnPressed.connect(lambda: self._quiz_submit(field.text()))
            send.clicked.connect(lambda: self._quiz_submit(field.text()))
            h.addWidget(field, stretch=1)
            h.addWidget(send)
            self._quiz_answers_lay.addWidget(row)
            field.setFocus()

    def _quiz_submit(self, given: str):
        if self._quiz is None or self._quiz["answered"]:
            return
        self._quiz["answered"] = True
        q = self._quiz["questions"][self._quiz["i"]]
        grader = self._quiz.get("grader")
        verdict = None
        if callable(grader):
            try:
                verdict = grader(q, given)
            except Exception:
                verdict = None
        self._quiz["results"].append({
            "question": q.get("question", ""),
            "type": q.get("type", ""),
            "given": str(given or "").strip(),
            "answer": q.get("answer", ""),
            "correct": verdict,
        })

        for i in range(self._quiz_answers_lay.count()):
            wdg = self._quiz_answers_lay.itemAt(i).widget()
            if wdg is not None:
                wdg.setEnabled(False)

        if verdict is True:
            mark, colour = "✓  correct", C.GREEN
        elif verdict is False:
            mark, colour = "✕  " + str(q.get("answer", "")), C.RED
        else:
            # Open answers and near-miss gap-fills are MIRA's to judge. Saying
            # so is honest; marking it wrong here would be a guess.
            mark, colour = "…  noted — I'll go over this one with you", C.ACC2
        note = q.get("note") or ""
        self._quiz_note_lbl.setText(mark + (("\n" + note) if note else ""))
        self._quiz_note_lbl.setStyleSheet(f"color: {colour}; background: transparent;")
        self._quiz_note_lbl.show()

        last = self._quiz["i"] >= len(self._quiz["questions"]) - 1
        self._quiz_next_btn.setText("FINISH  →" if last else "NEXT  →")
        self._quiz_next_btn.show()
        self._quiz_next_btn.setFocus()

    def _quiz_next(self):
        if self._quiz is None:
            return
        if self._quiz["i"] >= len(self._quiz["questions"]) - 1:
            self._quiz_finish()
        else:
            self._quiz["i"] += 1
            self._quiz_render()

    def _quiz_finish(self):
        if self._quiz is None:
            return
        topic = self._quiz["topic"]
        results = self._quiz["results"]
        right = sum(1 for r in results if r["correct"] is True)
        unsure = sum(1 for r in results if r["correct"] is None)
        total = len(results)
        self._quiz_panel.hide()
        self._quiz = None

        self._log.append_log(f"QUIZ: {topic or 'quiz'} — {right}/{total} correct")

        # Hand it back to MIRA as a message, not as a tool return: the tool
        # call ended minutes ago. This is the same channel a dropped file uses.
        lines = [f"[QUIZ_DONE] topic={topic or 'general'} | "
                 f"auto-marked {right}/{total} correct"
                 + (f", {unsure} still need your marking" if unsure else "")]
        for i, r in enumerate(results, 1):
            state = ("correct" if r["correct"] is True
                     else "wrong" if r["correct"] is False else "NEEDS MARKING")
            lines.append(
                f"{i}. [{r['type']}] {r['question']} | they answered: "
                f"{r['given'] or '(blank)'} | expected: {r['answer']} | {state}")
        lines.append(
            "Mark every question flagged NEEDS MARKING yourself — accept an answer "
            "that means the same thing. Then tell them how they did in their own "
            "language: the score, what they got wrong and why, in a couple of "
            "sentences. Offer another round only if it fits. "
            "Remember something only if it would still matter next week — that they "
            "are working through a subject, or keep missing the same thing. A score "
            "from one session is not worth a memory, and a memory per quiz would "
            "bury the things that are.")
        msg = "\n".join(lines)
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def _build_footer(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(24 if GLASS else 30 if PRO else 22)
        if PRO:
            w.setObjectName("ProFooter")
            w.setStyleSheet("QWidget#ProFooter { background: transparent; border: none; }" if GLASS else
                            f"QWidget#ProFooter {{ background: {C.DARK}; border-top: 1px solid {C.BORDER}; }}")
        else:
            w.setStyleSheet(f"background: {C.DARK}; border-top: 1px solid {C.BORDER};")
        lay = QHBoxLayout(w); lay.setContentsMargins(14, 0, 14, 0)

        def _fl(txt, color=C.TEXT_MED):
            l = QLabel(txt); l.setFont(_qf(7))
            l.setStyleSheet(f"color: {color}; background: transparent;")
            return l

        lay.addWidget(_fl("[F4] Mute  ·  [F11] Fullscreen"))
        lay.addStretch()
        _credit = _fl("By Muhammad Younas", C.PRI_DIM)
        lay.addWidget(_credit)
        return w

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        cat  = _file_category(p)
        icon, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        size = _fmt_size(p.stat().st_size)
        self._file_hint.setText(f"{icon}  {p.name}  ·  {size}  ·  Tell {self._assistant_name} what to do with it")
        self._log.append_log(f"FILE: {p.name} ({size}) loaded")
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def notify_phone_connected(self) -> None:
        if self._remote_overlay and self._remote_overlay.isVisible():
            self._remote_overlay.mark_connected()

    def _open_remote(self):
        if not self.on_remote_clicked:
            self._log.append_log("SYS: Dashboard not running — remote unavailable.")
            return
        result = self.on_remote_clicked()
        if not result:
            self._log.append_log("SYS: Could not generate remote key.")
            return
        url    = result[0]
        key    = result[1]
        auto   = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        if self._remote_overlay:
            self._remote_overlay._do_close()
        cw  = self.centralWidget()
        ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
        ov  = RemoteKeyOverlay(url, key, auto_login_url=auto, manual_url=manual,
                               expiry_secs=600, parent=cw)
        ov.set_new_key_callback(self.on_remote_clicked)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, '_remote_overlay', None))
        ov.show()
        self._remote_overlay = ov
        self._log.append_log(f"SYS: Remote key generated — manual: {manual or url}")

    # ── Auto-start ──────────────────────────────────────────────────────────────

    def _check_autostart(self) -> bool:
        """Returns True if auto-start is currently registered on this OS."""
        try:
            if _OS == "Windows":
                import winreg
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
                try:
                    winreg.QueryValueEx(key, "JARVIS_AI")
                    return True
                except FileNotFoundError:
                    return False
                finally:
                    winreg.CloseKey(key)
            elif _OS == "Darwin":
                return (Path.home() / "Library" / "LaunchAgents"
                        / "com.jarvis.assistant.plist").exists()
            else:
                return (Path.home() / ".config" / "autostart" / "jarvis.desktop").exists()
        except Exception:
            return False

    def _toggle_autostart(self):
        currently_on = self._check_autostart()
        try:
            script = str(Path(__file__).resolve().parent / "main.py")
            if _OS == "Windows":
                import winreg
                reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
                if currently_on:
                    winreg.DeleteValue(reg, "JARVIS_AI")
                else:
                    pythonw = Path(sys.executable).parent / "pythonw.exe"
                    exe = str(pythonw if pythonw.exists() else sys.executable)
                    winreg.SetValueEx(reg, "JARVIS_AI", 0, winreg.REG_SZ,
                                      f'"{exe}" "{script}"')
                winreg.CloseKey(reg)
            elif _OS == "Darwin":
                plist_dir = Path.home() / "Library" / "LaunchAgents"
                plist_dir.mkdir(parents=True, exist_ok=True)
                plist = plist_dir / "com.jarvis.assistant.plist"
                if currently_on:
                    plist.unlink(missing_ok=True)
                else:
                    plist.write_text(
                        '<?xml version="1.0" encoding="UTF-8"?>\n'
                        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                        '<plist version="1.0"><dict>\n'
                        '  <key>Label</key><string>com.jarvis.assistant</string>\n'
                        '  <key>ProgramArguments</key><array>\n'
                        f'    <string>{sys.executable}</string>\n'
                        f'    <string>{script}</string>\n'
                        '  </array>\n'
                        '  <key>RunAtLoad</key><true/>\n'
                        '</dict></plist>\n'
                    )
            else:
                desk_dir = Path.home() / ".config" / "autostart"
                desk_dir.mkdir(parents=True, exist_ok=True)
                desk = desk_dir / "jarvis.desktop"
                if currently_on:
                    desk.unlink(missing_ok=True)
                else:
                    desk.write_text(
                        "[Desktop Entry]\n"
                        f"Name={self._assistant_name}\n"
                        f"Exec={sys.executable} {script}\n"
                        "Type=Application\nTerminal=false\n"
                        "X-GNOME-Autostart-enabled=true\n"
                    )
            enabled = not currently_on
            self._update_autostart_btn(enabled)
            self._log.append_log(
                f"SYS: Auto-start {'enabled' if enabled else 'disabled'}.")
        except Exception as e:
            self._log.append_log(f"ERR: Auto-start failed — {e}")

    def _update_autostart_btn(self, enabled: bool):
        if not hasattr(self, '_autostart_btn'):
            return
        if enabled:
            self._autostart_btn.setText("◉  AUTO-START: ON")
            self._autostart_btn.setStyleSheet(_sty("on"))
        else:
            self._autostart_btn.setText("◉  AUTO-START: OFF")
            self._autostart_btn.setStyleSheet(_sty("off"))

    def _toggle_brief(self):
        from memory.config_manager import get_brief_enabled, save_brief_enabled
        new_val = not get_brief_enabled()
        save_brief_enabled(new_val)
        self._update_brief_btn(new_val)

    # ── Wake word settings ───────────────────────────────────────────────────

    def _wake_state(self) -> dict:
        """Combined state for the two wake-word buttons. Readiness is a cheap,
        deterministic on-disk check now (see core.wake_word.is_ready), so there
        is nothing to cache — the button never flickers to a stale value."""
        if self.wake_get_state:
            try:
                s = self.wake_get_state()
                return {"ready": bool(s.get("ready")),
                        "enabled": bool(s.get("enabled")),
                        "awake": bool(s.get("awake"))}
            except Exception:
                pass
        # Before JarvisLive has wired its callback (drawer built at startup).
        ready, enabled = False, False
        try:
            from core.wake_word import is_ready
            from memory.config_manager import get_wake_word_enabled
            ready, enabled = is_ready(), get_wake_word_enabled()
        except Exception:
            pass
        return {"ready": ready, "enabled": enabled, "awake": True}

    def _refresh_wake_btns(self):
        if not hasattr(self, '_wake_btn'):
            return
        st = self._wake_state()
        _on, _off = _sty("on"), _sty("off")
        self._wake_btn.setEnabled(True)
        if not st["ready"]:
            self._wake_btn.setText("⬇  WAKE WORD: DOWNLOAD")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()
        elif st["enabled"]:
            self._wake_btn.setText("🎙  WAKE WORD: ON")
            self._wake_btn.setStyleSheet(_on)
            self._wake_sleep_btn.show()
            self._wake_sleep_btn.setText("😴  SLEEP NOW" if st["awake"] else "👂  WAKE NOW")
            self._wake_sleep_btn.setStyleSheet(_off)
        else:
            self._wake_btn.setText("🎙  WAKE WORD: OFF")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()

    def _refresh_talk_btns(self):
        """Repaint the push-to-talk row from the saved setting."""
        if not hasattr(self, "_ptt_btn"):
            return
        from core.hotkey import chord_label
        from memory.config_manager import get_push_to_talk_enabled
        _on, _off = _sty("on"), _sty("off")

        ptt = get_push_to_talk_enabled()
        self._ptt_btn.setText(f"🎚  PUSH-TO-TALK: {chord_label()}" if ptt
                              else "🎚  PUSH-TO-TALK: OFF")
        self._ptt_btn.setStyleSheet(_on if ptt else _off)
        self._ptt_btn.setToolTip(
            "Microphone stays closed until you hold the key — nothing is sent "
            "while you are not holding it." if ptt
            else "Hold a key to talk instead of streaming the mic continuously.")


    def _refresh_hud_btn(self):
        from memory.config_manager import get_hud_style
        face = get_hud_style() == "face"
        # Neither state is "off", so both read as active — this is a choice
        # between two things, not a switch with a disabled side.
        style = _sty("choice")
        self._hud_btn.setText("🧑  HUD: ANIMATED FACE" if face
                              else "◉  HUD: REACTOR CORE")
        self._hud_btn.setStyleSheet(style)
        self._hud_btn.setToolTip(
            "An animated head that speaks your words and shows what MIRA is "
            "doing. Tap to switch to the reactor core."
            if face else
            "A reactor core that turns with the state and moves with your voice. "
            "Tap to switch to the animated head.")


    # ── MIRA dashboard ──────────────────────────────────────────────────────
    def _apply_mira_chrome(self) -> None:
        """Swap the Glass chrome for the MIRA dashboard: nav sidebar, greeting,
        system status, quick actions, "try saying", activity feed, apps and quotes."""
        cw = self.centralWidget()
        for w in (self._stage_hdr, self._left_panel, self._right_panel, self._dock):
            w.hide()
        mira_ui.init(C, _qf)

        self._zh_header = mira_ui.HeaderCard(cw)
        self._zh_gear = mira_ui.IconButton("gear", 40, parent=cw)
        self._zh_gear.setToolTip("Settings & Controls")
        self._zh_gear.clicked.connect(lambda: self._toggle_drawer(not self._quick_drawer.isVisible()))
        self._zh_user = mira_ui.IconButton("user", 40, parent=cw)
        self._zh_user.setToolTip("Customise assistant")
        self._zh_user.clicked.connect(self._open_customize)

        self._zh_nav_card = mira_ui.NavCard(cw)
        self._zh_nav_btns = {}
        for key, icon, label in (("chat", "chat", "Chat"), ("voice", "mic", "Voice"),
                                 ("tools", "grid", "Tools"), ("files", "folder", "Files"),
                                 ("knowledge", "book", "Knowledge"), ("settings", "gear", "Settings")):
            b = mira_ui.NavButton(icon, label, self._zh_nav_card)
            b.clicked.connect(lambda _c=False, k=key: self._on_mira_nav(k))
            self._zh_nav_btns[key] = b
        self._zh_nav_btns["chat"].setChecked(True)

        self._zh_quote1 = mira_ui.QuoteCard("Behtar kal ke liye\naaj se behtar faislay.",
                                             self._assistant_name, "Balochistan Zindabad", "sunrise", cw)
        self._zh_status = mira_ui.StatusBadge(cw)

        self._zh_system = mira_ui.SystemCard(cw)
        self._zh_quick = mira_ui.QuickActionsCard(cw)
        self._zh_quick.picked.connect(self._on_mira_quick)

        self._zh_greeting = mira_ui.GreetingCard(cw)

        self._zh_input_bar = mira_ui.InputBar(cw)
        self._zh_mic = mira_ui.MicButton(self._zh_input_bar)
        self._zh_mic.setToolTip("Mute / unmute the microphone")
        self._zh_mic.clicked.connect(self._toggle_mute)
        self._zh_field = QLineEdit(self._zh_input_bar)
        self._zh_field.setFont(_qf(10))
        self._zh_field.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {C.WHITE}; border: none; padding: 0 8px; }}")
        self._zh_field.returnPressed.connect(self._mira_send)
        self._zh_attach = mira_ui.IconButton("attach", 40, ring=False, parent=self._zh_input_bar)
        self._zh_attach.setToolTip("Attach a file")
        self._zh_attach.clicked.connect(lambda: self._drop_zone._browse())
        self._zh_send = mira_ui.SendButton(self._zh_input_bar)
        self._zh_send.clicked.connect(self._mira_send)

        self._zh_activity = mira_ui.ActivityCard(cw)
        self._zh_quote2 = mira_ui.QuoteCard("Ilm, Hunar aur Technology\nse behtar kal mumkin hai.",
                                             self._assistant_name, "", "night", cw)

        self._log_sig.connect(self._on_activity_line)

        for w in (self._zh_header, self._zh_gear, self._zh_user, self._zh_nav_card,
                  self._zh_quote1, self._zh_status, self._zh_system, self._zh_quick,
                  self._zh_greeting, self._zh_input_bar, self._zh_mic,
                  self._zh_field, self._zh_attach, self._zh_send,
                  self._zh_activity, self._zh_quote2):
            w.show()
            w.raise_()

        self._refresh_mira_texts()
        self._zh_clock_timer = QTimer(self)
        self._zh_clock_timer.timeout.connect(self._update_mira_status)
        self._zh_clock_timer.start(1000)
        self._update_mira_status()

    def _update_mira_status(self) -> None:
        if not hasattr(self, "_zh_header"):
            return
        self._zh_header.set_clock(time.strftime("%I:%M %p"), time.strftime("%a, %d %b %Y"))
        try:
            du = shutil.disk_usage("/")
            disk = du.used / du.total * 100.0
        except Exception:
            disk = 0.0
        snap = _metrics.snapshot()
        self._zh_system.set_values(snap.get("cpu", 0.0), snap.get("mem", 0.0), disk)
        if self.hud.muted:
            state, detail, color = "Muted", "Tap the mic to resume", "#ff6b7a"
        elif self.hud.speaking:
            state, detail, color = "Speaking", "Answering you now", "#2f7bff"
        elif self.hud.state in ("THINKING", "PROCESSING"):
            state, detail, color = "Thinking", "Working on it...", "#a78bfa"
        elif self.hud.state == "LISTENING":
            state, detail, color = "Online", "Always here for you", "#2ee6a6"
        else:
            state, detail, color = self.hud.state.capitalize() or "Ready", "", "#5fb0ff"
        self._zh_status.set_state(state, detail, color)
        self._zh_greeting.level = 1.0 if self.hud.speaking else 0.15

    def _on_mira_nav(self, key: str) -> None:
        for k, b in self._zh_nav_btns.items():
            b.setChecked(k == key)
        if key == "chat":
            self._zh_field.setFocus()
        elif key == "voice":
            self._toggle_mute()
        elif key == "tools":
            self._open_plugin_manager()
        elif key == "files":
            self._drop_zone._browse()
        elif key == "knowledge":
            self._open_memory_panel()
        elif key == "settings":
            self._toggle_drawer(not self._quick_drawer.isVisible())

    def _on_mira_quick(self, key: str) -> None:
        if key == "more":
            self._toggle_drawer(not self._quick_drawer.isVisible())
            return
        phrases = {"browser": "Open the web browser.", "notepad": "Open Notepad.",
                  "explorer": "Open the file explorer.", "calculator": "Open the calculator."}
        self._send_text(phrases.get(key, key))

    def _mira_send(self) -> None:
        txt = self._zh_field.text().strip()
        if not txt:
            return
        self._zh_field.clear()
        self._send_text(txt)

    def _on_activity_line(self, text: str) -> None:
        """Streams every line straight into the live transcript as it happens,
        instead of waiting to batch complete you/assistant pairs."""
        if not hasattr(self, "_zh_activity"):
            return
        low = text.lower()
        if low.startswith("you:"):
            self._zh_activity.append_line("you", text.split(":", 1)[1].strip())
        elif low.startswith(self._assistant_name.lower() + ":"):
            self._zh_activity.append_line("ai", text.split(":", 1)[1].strip(), self._assistant_name)

    def _layout_mira(self) -> None:
        cw = self.centralWidget()
        W, H = cw.width(), cw.height()
        if W < 100 or H < 100:
            return
        M, GAP, HH, FOOT = 18, 14, 64, 22
        NAV_W, SIDE_W, RIGHT_W = 176, 220, 320

        self._zh_header.setGeometry(M, M, W - 2 * M, HH)
        self._zh_gear.setGeometry(W - M - 118, M + (HH - 40) // 2, 40, 40)
        self._zh_user.setGeometry(W - M - 60, M + (HH - 40) // 2, 40, 40)

        top = M + HH + GAP
        bottom = H - FOOT - GAP
        self._footer_w.setGeometry(M, H - FOOT, W - 2 * M, FOOT)

        quote_h, status_h = 190, 46
        nav_h = max(220, bottom - top - quote_h - status_h - GAP * 2)
        self._zh_nav_card.setGeometry(M, top, NAV_W, nav_h)
        for i, key in enumerate(("chat", "voice", "tools", "files", "knowledge", "settings")):
            self._zh_nav_btns[key].setGeometry(14, 14 + i * 46, NAV_W - 28, 40)
        qy = top + nav_h + GAP
        self._zh_quote1.setGeometry(M, qy, NAV_W, quote_h)
        self._zh_status.setGeometry(M + 4, qy + quote_h + 6, NAV_W - 8, status_h)

        side_x = M + NAV_W + GAP
        sys_h = 250
        self._zh_system.setGeometry(side_x, top, SIDE_W, sys_h)
        quick_h = max(160, min(300, bottom - top - sys_h - GAP))
        self._zh_quick.setGeometry(side_x, top + sys_h + GAP, SIDE_W, quick_h)

        right_x = W - M - RIGHT_W

        # "Try Saying..." card removed — the centre column (greeting, chat
        # transcript space, input bar) now runs the full width up to the
        # right-hand column instead of stopping short for it.
        centre_x = side_x + SIDE_W + GAP
        centre_w = max(220, right_x - GAP - centre_x)
        greet_h = 108
        self._zh_greeting.setGeometry(centre_x, top, centre_w, greet_h)
        input_h = 64
        input_y = bottom - input_h
        self._zh_input_bar.setGeometry(centre_x, input_y, centre_w, input_h)
        self._layout_mira_input(centre_w, input_h)

        free_top = top + greet_h + GAP
        free_bottom = input_y - GAP
        extra = 0
        for card, want in ((self._content_panel, 220), (self._quiz_panel, 260)):
            if card.isVisible():
                ch = min(want, int(H * 0.4))
                card.setGeometry(centre_x, free_bottom - ch, centre_w, ch)
                extra = max(extra, ch + GAP)
        if hasattr(self, "_cam_preview"):
            pw = _CameraPreview._W
            ph = self._cam_preview.height() or _CameraPreview._H
            self._cam_preview.setGeometry(right_x - GAP - pw, free_bottom - ph, pw, ph)

        # "Popular Apps & Tools" card removed — its space now goes to the
        # conversation transcript, which is the thing actually worth looking at.
        act_h = int((bottom - top - GAP) * 0.72)
        quote2_h = max(120, bottom - top - act_h - GAP)
        self._zh_activity.setGeometry(right_x, top, RIGHT_W, act_h)
        self._zh_quote2.setGeometry(right_x, top + act_h + GAP, RIGHT_W, quote2_h)

        self.hud.top_reserved = free_top
        self.hud.bottom_reserved = H - free_bottom + extra
        if self._stage is not None:
            self._stage.setGeometry(0, 0, W, H)
            self._stage.set_insets(int(free_top), int(H - free_bottom + extra),
                                   int(centre_x), int(right_x - GAP))
        self._hud_cam_stack.setGeometry(0, 0, W, H)

    def _layout_mira_input(self, w: int, h: int) -> None:
        mic_d = 54
        self._zh_mic.setGeometry(6, (h - mic_d) // 2, mic_d, mic_d)
        send_d, attach_d = 40, 36
        send_x = w - send_d - 10
        attach_x = send_x - attach_d - 6
        self._zh_send.setGeometry(send_x, (h - send_d) // 2, send_d, send_d)
        self._zh_attach.setGeometry(attach_x, (h - attach_d) // 2, attach_d, attach_d)
        field_x = mic_d + 16
        self._zh_field.setGeometry(field_x, 0, max(40, attach_x - 10 - field_x), h)

    def _avatar_kinds(self) -> list:
        kinds = []
        if _stage_can_run():
            kinds.append("3d")
        if PhotoAvatar is not None and _photo_available():
            kinds.append("photo")
        kinds.append("hologram")
        return kinds

    def _refresh_view_btn(self):
        if not hasattr(self, "_view_btn"):
            return
        show = self._stage is not None and bool(self._stage_info.get("fullBody"))
        self._view_btn.setVisible(show)
        if show:
            mode = _load_stage_frame()["mode"]
            label = {"auto": "Full body", "full": "Full body", "bust": "Bust", "head": "Head"}[mode]
            self._view_btn.setText(f"\u25c9  3D view: {label}" if PRO else f"\u25c9  3D VIEW: {label.upper()}")

    def _cycle_view(self):
        order = ["full", "bust", "head"]
        cur = _load_stage_frame()["mode"]
        new = order[(order.index(cur) + 1) % len(order)] if cur in order else "bust"
        _save_stage_frame({"mode": new})
        fr = _load_stage_frame()
        if self._stage is not None:
            self._stage.set_frame(fr["zoom"], fr["offsetY"], new)
        self._refresh_view_btn()

    def _refresh_avatar_btn(self):
        self._refresh_view_btn()
        if not hasattr(self, "_avatar_btn"):
            return
        kind = _avatar_kind_of(self.hud._avatar)
        label = {"3d": "3D", "photo": "Photo", "hologram": "Hologram"}[kind]
        self._avatar_btn.setText(f"\u25c9  Avatar: {label}" if PRO else f"\u25c9  AVATAR: {label.upper()}")
        self._avatar_btn.setVisible(len(self._avatar_kinds()) > 1)

    def _toggle_avatar(self):
        kinds = self._avatar_kinds()
        cur = _avatar_kind_of(self.hud._avatar)
        new = kinds[(kinds.index(cur) + 1) % len(kinds)] if cur in kinds else kinds[0]
        try:
            data = _read_full_config()
            data["avatar"] = new
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            API_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
        except Exception as e:
            self._log.append_log(f"ERR: Could not save avatar choice -- {e}")
        self.hud.set_avatar_kind(new)
        self._sync_stage()
        self._refresh_avatar_btn()

    def _toggle_theme(self):
        new = {"mira": "glass", "glass": "pro", "pro": "classic", "classic": "mira"}[THEME]
        try:
            data = _read_full_config()
            data["ui_theme"] = new
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            API_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
            label = _THEME_NAMES[new]
            self._log.append_log(f"SYS: Theme set to {label} -- restart to apply.")
            if os.environ.get("MARK_UI_THEME"):
                self._log.append_log("SYS: MARK_UI_THEME is set in the environment and overrides this.")
        except Exception as e:
            self._log.append_log(f"ERR: Could not save theme -- {e}")

    def _toggle_hud_style(self):
        """Swap the centrepiece. Both objects stay in memory, so the change is
        instant and switching back costs nothing."""
        from memory.config_manager import get_hud_style, save_hud_style
        want = "core" if get_hud_style() == "face" else "face"
        save_hud_style(want)
        try:
            self.hud.hud_style = want
            self.hud.update()
        except Exception:
            pass
        self._refresh_hud_btn()
        self._log.append_log(
            "SYS: HUD switched to the animated face." if want == "face"
            else "SYS: HUD switched to the reactor core.")

    def _toggle_ptt(self):
        from memory.config_manager import (get_push_to_talk_enabled,
                                           save_push_to_talk_enabled)
        want = not get_push_to_talk_enabled()
        save_push_to_talk_enabled(want)
        scope = None
        if self.on_push_to_talk:
            try:
                scope = self.on_push_to_talk(want)
            except Exception as e:
                self._log.append_log(f"ERR: Push-to-talk failed — {e}")
                save_push_to_talk_enabled(False)
                want = False
        self._apply_ptt_shortcut(want and scope != "global")
        self._refresh_talk_btns()

    def _apply_ptt_shortcut(self, needed: bool):
        """Bind the chord inside the window when no global hook is available.

        On macOS and Linux there is no dependency-free way to read global key
        state, so the chord is at least live whenever this window has focus.
        Qt gives no key-release for a QShortcut, so a press latches the mic open
        and a short timer closes it; held down, auto-repeat keeps pushing that
        timer out, which behaves like holding a key.
        """
        from PyQt6.QtGui import QKeySequence, QShortcut
        from core.hotkey import qt_sequence

        if not needed:
            sc = getattr(self, "_ptt_sc", None)
            if sc is not None:
                sc.setEnabled(False)
                self._ptt_sc = None
            self._ptt_hold(False)
            return
        if getattr(self, "_ptt_sc", None) is not None:
            return

        self._ptt_release = QTimer(self)
        self._ptt_release.setSingleShot(True)
        self._ptt_release.setInterval(420)
        self._ptt_release.timeout.connect(lambda: self._ptt_hold(False))

        def _press():
            self._ptt_hold(True)
            self._ptt_release.start()

        self._ptt_sc = QShortcut(QKeySequence(qt_sequence()), self)
        self._ptt_sc.setAutoRepeat(True)
        self._ptt_sc.activated.connect(_press)

    def _ptt_hold(self, held: bool):
        """Report a windowed press/release to whoever owns the microphone."""
        cb = getattr(self, "ptt_hold", None)
        if cb:
            try:
                cb(bool(held))
            except Exception:
                pass

    def _toggle_wake_word(self):
        st = self._wake_state()
        if not st["ready"]:
            # First time: download openwakeword + model in a worker thread.
            self._wake_btn.setText("⬇  DOWNLOADING… (one-time)")
            self._wake_btn.setEnabled(False)
            def _work():
                try:
                    from core.wake_word import install_and_download
                    ok, msg = install_and_download(
                        logger=lambda m: self._log_sig.emit(f"SYS: {m}"))
                except Exception as e:
                    ok, msg = False, str(e)
                if ok and self.on_wake_toggle:
                    try:
                        self.on_wake_toggle(True)   # auto-enable after a successful download
                    except Exception:
                        pass
                self._wake_dl_sig.emit(ok, msg)
            threading.Thread(target=_work, daemon=True).start()
            return
        # Already downloaded → just flip enabled/disabled through JarvisLive.
        if self.on_wake_toggle:
            try:
                self.on_wake_toggle(not st["enabled"])
            except Exception:
                pass
        self._refresh_wake_btns()

    def _on_wake_install_done(self, ok: bool, msg: str):
        self._log_sig.emit(f"SYS: {'Wake word ready.' if ok else 'Wake word setup failed: ' + msg}")
        self._refresh_wake_btns()

    def _tap_wake_manual(self):
        if self.on_wake_manual:
            try:
                self.on_wake_manual()
            except Exception:
                pass
        self._refresh_wake_btns()

    def _update_brief_btn(self, enabled: bool):
        if not hasattr(self, '_brief_btn'):
            return
        if enabled:
            self._brief_btn.setText("☀  MORNING BRIEF: ON")
            self._brief_btn.setStyleSheet(_sty("on"))
        else:
            self._brief_btn.setText("☀  MORNING BRIEF: OFF")
            self._brief_btn.setStyleSheet(_sty("off"))

    # ── Customization ────────────────────────────────────────────────────────────

    def _open_customize(self):
        cfg = _read_full_config()
        if self._customize_overlay:
            self._customize_overlay.hide()
        cw = self.centralWidget()
        ov = CustomizeOverlay(
            cfg.get("assistant_name", _DEFAULT_NAME) or _DEFAULT_NAME,
            cfg.get("user_name", _DEFAULT_USER) or _DEFAULT_USER,
            cfg.get("ui_color", "") or DEFAULT_UI_COLOR,
            cfg.get("voice_name", ""),
            parent=cw,
        )
        ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
        oh = min(oh, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.on_preview = self._preview_ui_color
        ov.saved.connect(self._apply_name_update)
        ov.show()
        self._customize_overlay = ov

    def _preview_ui_color(self, hex_color: str):
        """Live preview — paints the whole interface the new colour (does NOT write to config)."""
        old = current_palette()
        if apply_ui_accent(hex_color):
            retheme_all_widgets(old, current_palette())

    def _apply_name_update(self, name: str, user_name: str, ui_color: str = "",
                           voice: str = ""):
        """Update all name/theme-dependent UI elements and persist to config."""
        self._assistant_name = name.strip() or _DEFAULT_NAME
        display = self._assistant_name.upper()
        self.setWindowTitle(f"{display} — {APP_VERSION}")
        self._title_lbl.setText(_disp_name(self._assistant_name))
        if display in ("MIRA", "J.A.R.V.I.S"):
            self._sub_lbl.setText("Just A Rather Very Intelligent System")
        else:
            self._sub_lbl.setText("Personal AI Assistant")
        self._log._ai_name_lc = self._assistant_name.lower()
        self.hud._assistant_name = display

        color_changed = False
        if ui_color:
            old = current_palette()
            if apply_ui_accent(ui_color):
                # Live-paint the whole interface (panels, buttons, borders, HUD)
                retheme_all_widgets(old, current_palette())
                color_changed = old["PRI"] != C.PRI

        # Voice change → persist and, if it actually changed, rebuild the Live
        # session so the new voice takes effect (it's fixed at connect time).
        voice_changed = False
        if voice:
            from memory.config_manager import get_voice, save_voice
            if voice != get_voice():
                save_voice(voice)
                voice_changed = True

        try:
            data = _read_full_config()
            data["assistant_name"] = self._assistant_name
            data["user_name"] = user_name.strip() or _DEFAULT_USER
            if ui_color:
                data["ui_color"] = ui_color.strip().lower()
            API_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
            self._log.append_log(f"SYS: Identity updated — {display}")
            if color_changed:
                self._log.append_log(f"SYS: UI colour applied — {ui_color}")
            if voice_changed:
                self._log.append_log(f"SYS: Voice set — {voice}")
        except Exception as e:
            self._log.append_log(f"ERR: Config save failed — {e}")

        # a voice change swaps the built-in character's gender live (a custom GLB is unaffected).
        # Checked against the file directly, not self._stage_info, so it works even before the
        # stage's first "loaded" event has arrived.
        if voice_changed and self._stage is not None and not _glb_path().is_file():
            self._stage.set_gender(_character_gender())
        self._refresh_mira_texts(user_name)

        if voice_changed and self.on_voice_change:
            self.on_voice_change()

    def _refresh_mira_texts(self, user_name: str = "") -> None:
        if not (MIRA and hasattr(self, "_zh_header")):
            return
        self._zh_header.set_title(self._assistant_name, "Your Personal AI Assistant")
        self._zh_greeting.set_names(user_name or _read_full_config().get("user_name", _DEFAULT_USER)
                                    or _DEFAULT_USER, self._assistant_name)

    def _centre_overlay(self, ov) -> None:
        """Place a floating overlay in the middle of the HUD and show it."""
        cw = self.centralWidget()
        ov.adjustSize()
        ov.setGeometry(
            max(0, (cw.width()  - ov.width())  // 2),
            max(0, (cw.height() - ov.height()) // 2),
            ov.width(), ov.height(),
        )
        ov.show()
        ov.raise_()

    # ── Audio devices ────────────────────────────────────────────────────────

    def _open_audio_devices(self):
        ov = AudioDeviceOverlay(parent=self.centralWidget())
        ov.picked.connect(self._on_audio_devices_applied)
        self._centre_overlay(ov)
        self._audio_overlay = ov            # keep a reference so it isn't GC'd

    def _on_audio_devices_applied(self):
        self._log.append_log("SYS: Audio devices updated.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    # ── Memory panel ─────────────────────────────────────────────────────────

    def _open_memory_panel(self):
        ov = MemoryOverlay(parent=self.centralWidget())
        self._centre_overlay(ov)
        self._memory_overlay = ov

    # ── Irreversible-action confirmation ─────────────────────────────────────

    def _show_confirm_banner(self, title: str, detail: str):
        self._hide_confirm_banner()
        ov = ConfirmBanner(title, detail, parent=self.centralWidget())
        ov.answered.connect(self._on_confirm_answered)
        self._centre_overlay(ov)
        self._confirm_overlay = ov

    def _hide_confirm_banner(self):
        ov = getattr(self, "_confirm_overlay", None)
        if ov is not None:
            ov.hide()
            ov.deleteLater()
            self._confirm_overlay = None

    def _on_confirm_answered(self, accepted: bool):
        # Tear the banner down first: core.confirm.resolve() may be about to
        # shut the machine down, and a live widget mid-callback is not where you
        # want to be when that happens.
        self._hide_confirm_banner()
        try:
            from core.confirm import resolve
            resolve(bool(accepted))
        except Exception as e:
            self._log.append_log(f"ERR: Confirmation failed — {e}")

    def _open_plugin_manager(self):
        plugins = self.get_plugins() if self.get_plugins else []
        cw = self.centralWidget()
        ov = PluginManagerOverlay(plugins, parent=cw)
        ov.adjustSize()
        ov.setGeometry(
            (cw.width()  - ov.width())  // 2,
            (cw.height() - ov.height()) // 2,
            ov.width(), ov.height(),
        )
        ov.show()
        ov.raise_()
        self._plugin_manager_overlay = ov   # keep a reference so it isn't GC'd

    def _refresh_ai_btn(self):
        try:
            from core import gemini
            st = gemini.status()
        except Exception:
            return
        if not st["last"]:
            self._ai_btn.setText("AI now: none yet")
            self._ai_btn.setStyleSheet(self._ai_styles[0])
            return
        tag = {"google": "Gemini", "cloud": "cloud", "local": "this PC"}[st["last_kind"]]
        name = st["last_label"] if st["last_kind"] != "google" else st["last_label"].replace("gemini-", "")
        self._ai_btn.setText(f"AI now: {name} ({tag})")
        self._ai_btn.setStyleSheet(self._ai_styles[0] if st["last_kind"] == "google" else self._ai_styles[1])

    def _ai_row_view(self, row: dict):
        """(state, colour, headline, detail) for one AI. The wording lives in core/overview.py."""
        from core import overview
        state, head, detail = overview.row_view(row)
        col = {"alive": C.GREEN, "limited": "#e0a93b", "dead": getattr(C, "RED", "#e5534b"), "unknown": C.TEXT_DIM}[state]
        return state, col, head, detail

    def _build_ai_status_dialog(self):
        """A live list of every AI Mira can use: alive, limited or dead, and why."""
        from core import gemini
        dlg = QDialog(self)
        dlg.setWindowTitle("Which AI is working")
        dlg.resize(700, 560)
        dlg.setStyleSheet(f"QDialog {{ background: {C.DARK}; }}")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)

        def lab(text, size=9, color=None, bold=False, wrap=True):
            lb = QLabel(text)
            lb.setWordWrap(wrap)
            lb.setFont(_qf(size, QFont.Weight.Bold if bold else QFont.Weight.Normal))
            lb.setStyleSheet(f"color: {color or C.TEXT_DIM}; background: transparent;")
            return lb
        lay.addWidget(lab("Which AI is working", 14, C.WHITE, True, False))
        summary = lab("", 9, C.TEXT_MED)
        lay.addWidget(summary)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        host = QWidget()
        host.setStyleSheet("background: transparent;")
        rows_lay = QVBoxLayout(host)
        rows_lay.setContentsMargins(0, 0, 4, 0)
        rows_lay.setSpacing(6)
        sa.setWidget(host)
        lay.addWidget(sa, 1)
        lay.addWidget(lab("Your live voice chat always uses Gemini Live. This list is for summaries, coding and drafts. "
                          "\"Check all now\" sends one tiny request to each AI.", 8))
        btns = QHBoxLayout()
        check = QPushButton("Check all now")
        check.setFixedHeight(40)
        check.setFont(_qf(9, QFont.Weight.Bold))
        check.setCursor(Qt.CursorShape.PointingHandCursor)
        check.setStyleSheet(_sty("pri", center=True))
        close = QPushButton("Close")
        close.setFixedHeight(40)
        close.setFont(_qf(9))
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setStyleSheet(_sty("dim", center=True))
        close.clicked.connect(dlg.accept)
        btns.addWidget(check, 2)
        btns.addWidget(close, 1)
        lay.addLayout(btns)
        names = {"google": "Gemini", "cloud": "cloud", "local": "this PC"}

        def render(*_):
            while rows_lay.count():
                w = rows_lay.takeAt(0).widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            st = gemini.status()
            alive = 0
            for r in st["rows"]:
                state, color, head, detail = self._ai_row_view(r)
                alive += state == "alive"
                fr = QFrame()
                fr.setObjectName("AiRow")
                fr.setStyleSheet(f"QFrame#AiRow {{ background: {_mix(C.PANEL, C.TEXT, 0.04)}; "
                                 f"border: 1px solid {C.BORDER}; border-radius: 12px; }}")
                h = QHBoxLayout(fr)
                h.setContentsMargins(14, 10, 14, 10)
                h.setSpacing(10)
                dot = lab("●" if state != "unknown" else "○", 13, color, False, False)
                dot.setFixedWidth(20)
                h.addWidget(dot)
                col = QVBoxLayout()
                col.setSpacing(0)
                col.addWidget(lab(f"{r['label']}   ·   {names[r['kind']]}", 9, C.WHITE, True, False))
                col.addWidget(lab(f"{head}: {detail}", 8, color if state != "unknown" else C.TEXT_DIM))
                h.addLayout(col, 1)
                tally = f"answered {r['ok']}×" + (f"  ·  failed {r['fail']}×" if r["fail"] else "")
                h.addWidget(lab(tally, 8, C.TEXT_DIM, False, False))
                rows_lay.addWidget(fr)
            rows_lay.addStretch(1)
            last = st["last_label"]
            summary.setText(f"{alive} of {len(st['rows'])} working"
                            + (f"   ·   last answer: {last} ({st['age']}s ago)" if last else "   ·   nothing has been asked yet"))
            self._refresh_ai_btn()

        sig = _AiCheckSignals(dlg)

        def finished(_results):
            check.setEnabled(True)
            check.setText("Check all now")
            render()
        sig.done.connect(finished)

        def start_check():
            check.setEnabled(False)
            check.setText("Checking...")

            def work():
                try:
                    res = gemini.check_all()
                except Exception as e:           # never leave the button stuck
                    res = [{"error": str(e)}]
                _safe_emit(sig, "done", res)
            import threading as _th
            _th.Thread(target=work, daemon=True).start()
        check.clicked.connect(lambda _=False: start_check())
        timer = QTimer(dlg)
        timer.timeout.connect(render)
        timer.start(3000)
        render()
        dlg._render, dlg._check_btn, dlg._summary = render, check, summary
        return dlg

    def _show_ai_status(self):
        self._build_ai_status_dialog().exec()

    def _open_plugin_settings(self, only=None):
        sections = self.get_plugin_settings() if self.get_plugin_settings else []
        if isinstance(only, str):
            sections = [s for s in sections if s.get("namespace") == only] or sections
        cw = self.centralWidget()
        ov = PluginSettingsOverlay(sections, parent=cw)
        ow = min(PluginSettingsOverlay._OW, cw.width() - 24)
        oh = min(660, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.show()
        ov.raise_()
        self._plugin_settings_overlay = ov   # keep a reference so it isn't GC'd

    # ── Clipboard intelligence ───────────────────────────────────────────────────

    def _on_clipboard_changed(self):
        try:
            text = QApplication.clipboard().text().strip()
            if len(text) >= 10:
                self._clipboard_sig.emit(text)
        except Exception:
            pass

    def _show_clipboard_panel(self, text: str):
        self._clipboard_panel.show_clipboard(text)
        self._position_clipboard_panel()

    def _position_clipboard_panel(self):
        cw = self.centralWidget()
        pw = ClipboardPanel._W
        ph = self._clipboard_panel.sizeHint().height() or ClipboardPanel._H
        x = (cw.width() - pw) // 2
        y = cw.height() - ph - 6
        self._clipboard_panel.setGeometry(x, y, pw, ph)
        self._clipboard_panel.raise_()

    def _on_clipboard_action(self, cmd: str):
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(cmd,), daemon=True).start()

    # ────────────────────────────────────────────────────────────────────────────

    def _do_interrupt(self):
        if self.on_interrupt:
            self.on_interrupt()

    def _toggle_mute(self):
        self._muted = not self._muted
        self.hud.muted = self._muted
        self._style_mute_btn()
        if self._muted:
            self._apply_state("MUTED")
            self._log.append_log("SYS: Microphone muted.")
        else:
            self._apply_state("LISTENING")
            self._log.append_log("SYS: Microphone active.")

    def _style_mute_btn(self):
        if self._muted:
            self._mute_btn.setText("🔇  MICROPHONE MUTED")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: #140006; color: {C.MUTED_C};
                    border: 1px solid {C.MUTED_C}; border-radius: 3px;
                }}
            """)
        else:
            self._mute_btn.setText("🎙  MICROPHONE ACTIVE")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: #00140a; color: {C.GREEN};
                    border: 1px solid {C.GREEN}; border-radius: 3px;
                }}
                QPushButton:hover {{ background: #001f10; }}
            """)

    def _send(self):
        txt = self._input.text().strip()
        if not txt: return
        self._input.clear()
        self._send_text(txt)

    def _send_text(self, txt: str) -> None:
        txt = (txt or "").strip()
        if not txt: return
        self._log.append_log(f"You: {txt}")
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(txt,), daemon=True).start()

    def _apply_state(self, state: str):
        self.hud.state    = state
        self.hud.speaking = (state == "SPEAKING")

    def _check_config(self) -> bool:
        if not API_FILE.exists(): return False
        try:
            d = json.loads(API_FILE.read_text(encoding="utf-8"))
            return bool(d.get("gemini_api_key")) and bool(d.get("os_system"))
        except Exception:
            return False

    def _show_setup(self):
        ov = SetupOverlay(self.centralWidget())
        cw = self.centralWidget()
        ow, oh = _SETUP_SIZE
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.done.connect(self._on_setup_done)
        ov.show()
        self._overlay = ov

    def _on_setup_done(self, key: str, os_name: str):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        API_FILE.write_text(
            json.dumps({"gemini_api_key": key, "os_system": os_name}, indent=4),
            encoding="utf-8",
        )
        self._ready = True
        if self._overlay:
            self._overlay.hide()
            self._overlay = None
        self._apply_state("LISTENING")
        self._assistant_name = _read_full_config().get("assistant_name", _DEFAULT_NAME) or _DEFAULT_NAME
        self._log.append_log(f"SYS: Initialised. OS={os_name.upper()}. {self._assistant_name} online.")


class _RootShim:
    def __init__(self, app: QApplication):
        self._app = app
    def mainloop(self):
        self._app.exec()
    def protocol(self, *_):
        pass


class JarvisUI:
    def __init__(self, face_path: str, size=None):
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._app.setStyle("Fusion")
        if PRO:
            self._app.setStyleSheet(
                f"QToolTip {{ background: {C.PANEL2}; color: {C.TEXT}; "
                f"border: 1px solid {C.BORDER_B}; padding: 5px 8px; border-radius: 6px; }}")
        self._win = MainWindow(face_path)
        self.root = _RootShim(self._app)
        self._win.show()

    @property
    def muted(self) -> bool:
        return self._win._muted

    @muted.setter
    def muted(self, v: bool):
        if v != self._win._muted:
            self._win._toggle_mute()

    @property
    def current_file(self) -> str | None:
        return self._win._drop_zone.current_file()

    @property
    def on_text_command(self):
        return self._win.on_text_command

    @on_text_command.setter
    def on_text_command(self, cb):
        self._win.on_text_command = cb

    @property
    def on_remote_clicked(self):
        return self._win.on_remote_clicked

    @on_remote_clicked.setter
    def on_remote_clicked(self, cb):
        self._win.on_remote_clicked = cb

    @property
    def on_interrupt(self):
        return self._win.on_interrupt

    @on_interrupt.setter
    def on_interrupt(self, cb):
        self._win.on_interrupt = cb

    @property
    def on_voice_change(self):
        return self._win.on_voice_change

    @on_voice_change.setter
    def on_voice_change(self, cb):
        self._win.on_voice_change = cb

    @property
    def on_audio_device_change(self):
        return self._win.on_audio_device_change

    @on_audio_device_change.setter
    def on_audio_device_change(self, cb):
        self._win.on_audio_device_change = cb

    def show_confirm(self, title: str, detail: str) -> None:
        """Thread-safe: raise the irreversible-action gate. Called from action
        handlers running in executor threads, so it goes through a signal."""
        self._win._confirm_sig.emit(str(title)[:120], str(detail)[:300])

    def hide_confirm(self) -> None:
        """Thread-safe: take the gate down."""
        self._win._confirm_hide_sig.emit()

    @property
    def get_plugins(self):
        return self._win.get_plugins

    @get_plugins.setter
    def get_plugins(self, cb):
        self._win.get_plugins = cb

    @property
    def get_plugin_settings(self):
        return self._win.get_plugin_settings

    @get_plugin_settings.setter
    def get_plugin_settings(self, cb):
        self._win.get_plugin_settings = cb

    @property
    def on_wake_toggle(self):
        return self._win.on_wake_toggle

    @on_wake_toggle.setter
    def on_wake_toggle(self, cb):
        self._win.on_wake_toggle = cb

    @property
    def on_wake_manual(self):
        return self._win.on_wake_manual

    @on_wake_manual.setter
    def on_wake_manual(self, cb):
        self._win.on_wake_manual = cb

    @property
    def wake_get_state(self):
        return self._win.wake_get_state

    @wake_get_state.setter
    def wake_get_state(self, cb):
        self._win.wake_get_state = cb

    def set_audio_level(self, level: float) -> None:
        """Thread-safe: feed a 0.0–1.0 live audio level to the HUD waveform.
        Called from the audio threads; a plain float store is atomic under the
        GIL, so no signal/lock is needed for this cosmetic value."""
        try:
            self._win.hud.set_audio_level(level)
        except Exception:
            pass

    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        """Ask the avatar to look somewhere for a moment (see HoloAvatar.glance)."""
        try:
            if self._avatar is not None:
                self._avatar.glance(dx, dy, hold)
        except Exception:
            pass

    @property
    def ptt_hold(self):
        return self._win.ptt_hold

    @ptt_hold.setter
    def ptt_hold(self, cb):
        self._win.ptt_hold = cb

    @property
    def on_push_to_talk(self):
        return self._win.on_push_to_talk

    @on_push_to_talk.setter
    def on_push_to_talk(self, cb):
        self._win.on_push_to_talk = cb

    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: post a schedule of (level, openness, width) mouth frames
        for MIRA's own speech. `at` is the wall-clock time the batch begins to
        sound, not the time of the call. See HudCanvas.push_visemes()."""
        try:
            self._win.hud.push_visemes(frames, hop, at)
        except Exception:
            pass

    def notify_phone_connected(self) -> None:
        self._win.notify_phone_connected()

    def set_state(self, state: str):
        self._win._state_sig.emit(state)

    def write_log(self, text: str):
        try:
            from core import activity
            activity.record(text)            # the Logs page (Settings) shows a longer copy
        except Exception:
            pass
        self._win._log_sig.emit(text)

    def wait_for_api_key(self):
        while not self._win._ready:
            time.sleep(0.1)

    def show_content(self, title: str, text: str):
        """Thread-safe: display content in the panel below the HUD."""
        self._win._content_sig.emit(title[:48], text[:4000])

    def show_quiz(self, topic: str, questions, grade=None) -> None:
        """Thread-safe: put an interactive quiz on the board.

        `grade(question, given)` decides each answer — the plugin supplies it so
        the marking rules live with the questions rather than being duplicated
        here. Returning None from it means "MIRA should judge this one", which
        is how open answers and near-miss gap-fills are handled.

        Returns immediately: the user answers at their own pace and the finished
        result is delivered back through on_text_command.
        """
        self._win._quiz_sig.emit(str(topic or ""), list(questions or []), grade)

    def hide_quiz(self) -> None:
        """Thread-safe: clear any quiz currently on the board."""
        self._win._quiz_hide_sig.emit()

    def show_review(self, title: str, summary: str, findings, unclear=None) -> None:
        """Thread-safe: lay a document review into the panel below the HUD.

        `findings` is a list of {heading, detail, severity, quote, suggestion};
        severity is one of 'serious' / 'caution' / 'note' and decides colour and
        order here, so the caller supplies no styling of its own.
        """
        self._win._review_sig.emit(str(title or ""), str(summary or ""),
                                   list(findings or []), list(unclear or []))

    def prompt_reconfig(self):
        """Thread-safe: show the API key setup overlay (e.g. after an auth error)."""
        self._win._ready = False
        self._win._reconfig_sig.emit()

    def show_camera_frame(self, img_bytes: bytes):
        """Thread-safe: show a webcam frame in the small overlay (screen captures)."""
        self._win._camera_sig.emit(img_bytes)

    def start_camera_stream(self) -> None:
        """Thread-safe: start live camera feed in the full HUD area."""
        self._win.start_camera_stream()

    def stop_camera_stream(self) -> None:
        """Thread-safe: stop the live camera feed."""
        self._win.stop_camera_stream()

    @property
    def assistant_name(self) -> str:
        return self._win._assistant_name

    def start_speaking(self):
        self.set_state("SPEAKING")

    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")