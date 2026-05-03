from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import subprocess
import sys
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from PIL import ImageGrab
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer, QMimeData, QUrl, QPoint
from PyQt6.QtGui import QColor, QDrag, QFont, QIcon, QPixmap, QPainter, QCursor, QPen
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QSystemTrayIcon, QMenu, QFrame, QScrollArea,
)

# ── 상수 ─────────────────────────────────────────────────────
APP_NAME    = "ColorScrap"
VERSION     = "1.0.2.0"
MUTEX_NAME  = "Utobit.ColorScrap.v1"

DATA_DIR      = Path.home() / "AppData" / "Local" / "Utobit" / "ColorScrap"
DATA_FILE     = DATA_DIR / "palette.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
MAX_ITEMS     = 10

MOD_ALT      = 0x0001
MOD_CTRL     = 0x0002
MOD_SHIFT    = 0x0004
MOD_NOREPEAT = 0x4000

HK_COLOR, HK_LINK, HK_COPY, HK_OPEN = 1, 2, 3, 4

# ── 설정 / 단축키 ─────────────────────────────────────────────
@dataclass
class HkConfig:
    mod:   int
    vk:    int
    label: str

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "HkConfig":
        return cls(mod=d["mod"], vk=d["vk"], label=d["label"])


DEFAULT_HK: dict[str, HkConfig] = {
    "color": HkConfig(MOD_ALT,            0x43, "Alt+C"),
    "link":  HkConfig(MOD_ALT,            0x4C, "Alt+L"),
    "copy":  HkConfig(MOD_ALT | MOD_SHIFT, 0x43, "Alt+Shift+C"),
    "open":  HkConfig(MOD_ALT,            0x5A, "Alt+Z"),
}

HK_ID = {"color": HK_COLOR, "link": HK_LINK, "copy": HK_COPY, "open": HK_OPEN}


class AppSettings:
    def __init__(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.hotkeys: dict[str, HkConfig] = {
            k: HkConfig(v.mod, v.vk, v.label) for k, v in DEFAULT_HK.items()
        }
        self.autostart: bool = False
        self._load()

    def _load(self):
        if SETTINGS_FILE.exists():
            try:
                d = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                for k, v in d.get("hotkeys", {}).items():
                    if k in self.hotkeys:
                        self.hotkeys[k] = HkConfig.from_dict(v)
                self.autostart = bool(d.get("autostart", False))
            except Exception:
                pass

    def save(self):
        SETTINGS_FILE.write_text(
            json.dumps(
                {
                    "hotkeys": {k: v.to_dict() for k, v in self.hotkeys.items()},
                    "autostart": self.autostart,
                },
                ensure_ascii=False, indent=2,
            ),
            encoding="utf-8",
        )

    def apply_autostart(self, enabled: bool):
        self.autostart = enabled
        import winreg
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0, winreg.KEY_SET_VALUE,
            )
            if enabled:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{sys.executable}"')
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
        except Exception:
            pass


# ── 데이터 모델 ───────────────────────────────────────────────
@dataclass
class Entry:
    kind:     str = "color"
    hex:      str = ""
    r:        int = 0
    g:        int = 0
    b:        int = 0
    url:      str = ""
    title:    str = ""
    saved_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Entry":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


class Palette:
    def __init__(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.entries: list[Entry] = []
        self._load()

    def _load(self):
        if DATA_FILE.exists():
            try:
                raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
                self.entries = [Entry.from_dict(e) for e in raw if isinstance(e, dict)]
            except Exception:
                pass

    def save(self):
        DATA_FILE.write_text(
            json.dumps([e.to_dict() for e in self.entries], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add(self, entry: Entry):
        self.entries.insert(0, entry)
        self.entries = self.entries[:MAX_ITEMS]
        self.save()

    def remove(self, idx: int):
        if 0 <= idx < len(self.entries):
            self.entries.pop(idx)
            self.save()

    @property
    def last_color(self) -> Optional[Entry]:
        return next((e for e in self.entries if e.kind == "color"), None)


# ── 캡처 함수 ─────────────────────────────────────────────────
def do_color_capture() -> Optional[Entry]:
    pt = ctypes.wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    try:
        img = ImageGrab.grab(bbox=(pt.x, pt.y, pt.x + 1, pt.y + 1), all_screens=True)
        r, g, b = img.getpixel((0, 0))[:3]
        return Entry(
            kind="color", hex=f"#{r:02X}{g:02X}{b:02X}",
            r=r, g=g, b=b,
            saved_at=datetime.now().strftime("%H:%M"),
        )
    except Exception:
        return None


# ── 앱 아이콘 (전역) ──────────────────────────────────────────
def make_app_icon() -> QIcon:
    px = QPixmap(32, 32)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for color, (x, y) in [
        ("#E74C3C", (2, 2)), ("#3498DB", (17, 2)),
        ("#2ECC71", (2, 17)), ("#F39C12", (17, 17)),
    ]:
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(x, y, 13, 13, 3, 3)
    p.end()
    return QIcon(px)


_BROWSER_PROCS    = {"chrome", "msedge", "firefox", "whale", "opera", "brave"}
_BROWSER_SUFFIXES = [
    " - Google Chrome", " - Microsoft Edge", " – Mozilla Firefox",
    " - Whale", " - Opera", " - Brave",
]


def _foreground_info() -> tuple[int, str, str]:
    hwnd = ctypes.windll.user32.GetForegroundWindow()
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h_proc = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
    proc = ""
    if h_proc:
        buf = ctypes.create_unicode_buffer(260)
        size = ctypes.c_ulong(260)
        ctypes.windll.kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size))
        ctypes.windll.kernel32.CloseHandle(h_proc)
        proc = Path(buf.value).stem.lower()
    n = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
    tbuf = ctypes.create_unicode_buffer(n + 1)
    ctypes.windll.user32.GetWindowTextW(hwnd, tbuf, n + 1)
    return int(hwnd), proc, tbuf.value


def do_link_capture() -> Optional[Entry]:
    hwnd, proc, win_title = _foreground_info()
    url = ""
    if proc in _BROWSER_PROCS:
        ps = f"""
try {{
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $el = [System.Windows.Automation.AutomationElement]::FromHandle([System.IntPtr]::new({hwnd}))
    $cond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::Edit)
    $bar = $el.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
    if ($bar) {{
        $vp = $bar.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
        $vp.Current.Value
    }}
}} catch {{}}
"""
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                capture_output=True, text=True, timeout=6,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            url = r.stdout.strip()
        except Exception:
            pass
    page_title = win_title
    for suffix in _BROWSER_SUFFIXES:
        if page_title.endswith(suffix):
            page_title = page_title[: -len(suffix)]
            break
    if url or page_title:
        return Entry(kind="link", url=url, title=page_title,
                     saved_at=datetime.now().strftime("%H:%M"))
    return None


# ── 전역 단축키 스레드 ─────────────────────────────────────────
class HotkeyThread(QThread):
    triggered = pyqtSignal(int)

    def __init__(self, settings: AppSettings):
        super().__init__()
        self._settings = settings

    def run(self):
        u = ctypes.windll.user32
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        for action, hk_id in HK_ID.items():
            cfg = self._settings.hotkeys[action]
            u.RegisterHotKey(None, hk_id, cfg.mod | MOD_NOREPEAT, cfg.vk)
        msg = ctypes.wintypes.MSG()
        while True:
            ret = u.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            if msg.message == 0x0312:
                self.triggered.emit(msg.wParam)
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        for hk_id in HK_ID.values():
            u.UnregisterHotKey(None, hk_id)

    def stop(self):
        if hasattr(self, "_tid"):
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)


# ── 토스트 알림 ───────────────────────────────────────────────
class Toast(QWidget):
    _active: list = []

    def __init__(self, text: str, color_hex: str = ""):
        super().__init__(
            None,
            Qt.WindowType.ToolTip |
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 16, 8)
        lay.setSpacing(10)
        if color_hex:
            sw = QLabel()
            sw.setFixedSize(18, 18)
            sw.setStyleSheet(f"background:{color_hex};border-radius:3px;")
            lay.addWidget(sw)
        lbl = QLabel(text)
        lbl.setStyleSheet("color:#fff;font-size:13px;font-family:'Malgun Gothic';")
        lay.addWidget(lbl)
        self.setStyleSheet("QWidget{background:rgba(28,28,28,220);border-radius:8px;}")
        self.adjustSize()
        screen = QApplication.primaryScreen().geometry()
        self.move(screen.right() - self.width() - 20, screen.bottom() - self.height() - 60)
        self.show()
        Toast._active.append(self)
        QTimer.singleShot(1800, self._dismiss)

    def _dismiss(self):
        self.close()
        if self in Toast._active:
            Toast._active.remove(self)


# ── 단축키 설정 창 ─────────────────────────────────────────────
class KeyCaptureBtn(QPushButton):
    captured = pyqtSignal(int, int, str)

    def __init__(self, label: str):
        super().__init__(label)
        self._original = label
        self._capturing = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedWidth(150)
        self._apply_style(False)

    def _apply_style(self, capturing: bool):
        if capturing:
            self.setStyleSheet("""QPushButton{
                border:2px solid #3498DB;border-radius:4px;padding:4px 8px;
                background:#eaf4fb;color:#1a6ea8;font-family:'Malgun Gothic';font-size:12px;}""")
        else:
            self.setStyleSheet("""QPushButton{
                border:1px solid #ddd;border-radius:4px;padding:4px 8px;
                background:#f5f5f5;color:#333;font-family:'Malgun Gothic';font-size:12px;}
                QPushButton:hover{background:#ebebeb;}""")

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self._capturing = True
        self.setText("키를 누르세요…")
        self._apply_style(True)
        self.setFocus()

    def keyPressEvent(self, e):
        if not self._capturing:
            return super().keyPressEvent(e)
        key = e.key()
        if key in (Qt.Key.Key_Alt, Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Meta):
            return
        if key == Qt.Key.Key_Escape:
            self._capturing = False
            self.setText(self._original)
            self._apply_style(False)
            return
        mods = e.modifiers()
        win_mod, parts = 0, []
        if mods & Qt.KeyboardModifier.ControlModifier:
            win_mod |= MOD_CTRL;  parts.append("Ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            win_mod |= MOD_ALT;   parts.append("Alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            win_mod |= MOD_SHIFT; parts.append("Shift")
        if not win_mod:
            self.setText("Alt/Ctrl/Shift 필요")
            return
        if not ((65 <= key <= 90) or (48 <= key <= 57)):
            self.setText("A-Z 또는 0-9만 가능")
            return
        parts.append(chr(key))
        label = "+".join(parts)
        self._original = label
        self._capturing = False
        self.setText(label)
        self._apply_style(False)
        self.captured.emit(win_mod, key, label)

    def focusOutEvent(self, e):
        if self._capturing:
            self._capturing = False
            self.setText(self._original)
            self._apply_style(False)
        super().focusOutEvent(e)


class SettingsWindow(QDialog):
    hotkeys_changed = pyqtSignal()

    def __init__(self, settings: AppSettings, parent=None):
        super().__init__(parent, Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("단축키 설정")
        self.setFixedWidth(340)
        self.setStyleSheet("QWidget{background:#fff;font-family:'Malgun Gothic';}")
        self._settings = settings
        self._pending: dict[str, tuple[int, int, str]] = {}
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        info = QLabel("버튼 클릭 후 원하는 키 조합을 누르세요.\n(Alt/Ctrl/Shift + A–Z 또는 0–9  ·  Esc로 취소)")
        info.setStyleSheet("color:#888;font-size:11px;line-height:150%;")
        root.addWidget(info)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color:#eee;"); root.addWidget(sep)

        rows = [("color","색상 캡처"),("link","링크 캡처"),
                ("copy","마지막 색상 복사"),("open","팔레트 열기/닫기")]
        self._btns: dict[str, KeyCaptureBtn] = {}

        for action, label in rows:
            row = QWidget()
            hl = QHBoxLayout(row); hl.setContentsMargins(0, 0, 0, 0)
            lbl = QLabel(label)
            lbl.setStyleSheet("font-size:13px;color:#333;")
            lbl.setFixedWidth(130)
            hl.addWidget(lbl)
            btn = KeyCaptureBtn(self._settings.hotkeys[action].label)
            btn.captured.connect(
                lambda mod, vk, lab, a=action: self._pending.update({a: (mod, vk, lab)})
            )
            self._btns[action] = btn
            hl.addWidget(btn)
            root.addWidget(row)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet("color:#eee;"); root.addWidget(sep2)

        self._autostart_cb = QCheckBox("Windows 시작 시 자동 실행")
        self._autostart_cb.setChecked(self._settings.autostart)
        self._autostart_cb.setStyleSheet("font-size:13px;color:#333;padding:2px 0;")
        root.addWidget(self._autostart_cb)

        sep3 = QFrame(); sep3.setFrameShape(QFrame.Shape.HLine)
        sep3.setStyleSheet("color:#eee;"); root.addWidget(sep3)

        btn_row = QHBoxLayout(); btn_row.addStretch()
        cancel = QPushButton("취소"); cancel.setFixedSize(70, 30)
        cancel.setStyleSheet("QPushButton{border:1px solid #ddd;border-radius:4px;background:#fff;}")
        cancel.clicked.connect(self.reject)
        btn_row.addWidget(cancel)

        save = QPushButton("저장"); save.setFixedSize(70, 30)
        save.setStyleSheet("""QPushButton{background:#1a1a2e;color:#fff;border-radius:4px;border:none;}
                              QPushButton:hover{background:#2d2d4e;}""")
        save.clicked.connect(self._save)
        btn_row.addWidget(save)
        root.addLayout(btn_row)

    def _save(self):
        for action, (mod, vk, label) in self._pending.items():
            self._settings.hotkeys[action] = HkConfig(mod, vk, label)
        new_autostart = self._autostart_cb.isChecked()
        autostart_changed = new_autostart != self._settings.autostart
        if autostart_changed:
            self._settings.apply_autostart(new_autostart)
        if self._pending or autostart_changed:
            self._settings.save()
            self.hotkeys_changed.emit()
        self.accept()


# ── 팔레트 창 ─────────────────────────────────────────────────
_STYLE = """
QWidget { background:#fff; font-family:'Malgun Gothic'; }
QScrollBar:vertical { width:4px; background:#f0f0f0; }
QScrollBar::handle:vertical { background:#ccc; border-radius:2px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
"""


def _lbl(text: str, bold=False, size=12, color="#222") -> QLabel:
    w = QLabel(text)
    s = f"font-size:{size}px;color:{color};"
    if bold:
        s += "font-weight:bold;"
    w.setStyleSheet(s)
    return w


class EntryRow(QWidget):
    delete_requested = pyqtSignal(int)

    def __init__(self, entry: Entry, idx: int, parent=None):
        super().__init__(parent)
        self._entry = entry
        self._drag_start: Optional[QPoint] = None
        self.setFixedHeight(58)
        self._set_bg("#f7f7f7")

        hl = QHBoxLayout(self)
        hl.setContentsMargins(10, 0, 10, 0)
        hl.setSpacing(10)

        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

        if entry.kind == "color":
            swatch = QLabel()
            swatch.setFixedSize(38, 38)
            swatch.setStyleSheet(
                f"background:{entry.hex};border-radius:6px;border:1px solid rgba(0,0,0,.1);"
            )
            hl.addWidget(swatch)
            vl = QVBoxLayout(); vl.setSpacing(1)
            vl.addWidget(_lbl(entry.hex, bold=True, size=13))
            vl.addWidget(_lbl(f"RGB({entry.r}, {entry.g}, {entry.b})", color="#999", size=10))
            hl.addLayout(vl)
        else:
            icon = QLabel("🔗")
            icon.setFixedSize(38, 38)
            icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            icon.setStyleSheet("font-size:20px;background:transparent;")
            hl.addWidget(icon)
            vl = QVBoxLayout(); vl.setSpacing(1)
            raw = entry.title or entry.url
            t = (raw[:28] + "…") if len(raw) > 28 else raw
            vl.addWidget(_lbl(t, bold=True, size=12))
            if entry.url:
                u = (entry.url[:35] + "…") if len(entry.url) > 35 else entry.url
                vl.addWidget(_lbl(u, color="#aaa", size=10))
            hl.addLayout(vl)

        hl.addStretch()
        hl.addWidget(_lbl(entry.saved_at, color="#ccc", size=10))

        del_btn = QPushButton("✕")
        del_btn.setFixedSize(18, 18)
        del_btn.setStyleSheet("color:#ddd;font-size:10px;border:none;background:transparent;")
        del_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        del_btn.clicked.connect(lambda _c=False, i=idx: self.delete_requested.emit(i))
        hl.addWidget(del_btn)

    def _set_bg(self, color: str):
        self.setStyleSheet(f"QWidget{{background:{color};border-radius:8px;}}")

    def enterEvent(self, _):
        self._set_bg("#efefef")

    def leaveEvent(self, _):
        self._set_bg("#f7f7f7")

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_start = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if not (e.buttons() & Qt.MouseButton.LeftButton) or self._drag_start is None:
            return
        if (e.position().toPoint() - self._drag_start).manhattanLength() < 12:
            return
        self._start_drag()

    def mouseReleaseEvent(self, e):
        if (e.button() == Qt.MouseButton.LeftButton and self._drag_start is not None
                and (e.position().toPoint() - self._drag_start).manhattanLength() < 12):
            self._do_copy()
        self._drag_start = None

    def _do_copy(self):
        if self._entry.kind == "color":
            QApplication.clipboard().setText(self._entry.hex)
            Toast(f"복사됨: {self._entry.hex}", self._entry.hex)
        elif self._entry.url:
            QApplication.clipboard().setText(self._entry.url)
            Toast(f"복사됨: {self._entry.url[:50]}")

    def _start_drag(self):
        drag = QDrag(self)
        mime = QMimeData()
        if self._entry.kind == "link" and self._entry.url:
            mime.setText(self._entry.url)
            mime.setUrls([QUrl(self._entry.url)])
        elif self._entry.kind == "color":
            mime.setText(self._entry.hex)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)


def _copy_and_toast(hex_val: str):
    QApplication.clipboard().setText(hex_val)
    Toast(f"복사됨: {hex_val}", hex_val)


class PaletteWindow(QWidget):
    open_settings = pyqtSignal()

    def __init__(self, palette: Palette, settings: AppSettings):
        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint)
        self.palette = palette
        self.settings = settings
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_app_icon())
        self.setFixedWidth(340)
        self.setStyleSheet(_STYLE)
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 헤더
        hdr = QWidget(); hdr.setFixedHeight(44)
        hdr.setStyleSheet("background:#1a1a2e;")
        hl = QHBoxLayout(hdr); hl.setContentsMargins(16, 0, 8, 0)
        hl.addWidget(_lbl(APP_NAME, bold=True, size=14, color="#fff"))
        hl.addStretch()

        gear = QPushButton("⚙")
        gear.setFixedSize(28, 28)
        gear.setStyleSheet("""QPushButton{color:#888;font-size:16px;border:none;background:transparent;}
                              QPushButton:hover{color:#fff;}""")
        gear.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        gear.clicked.connect(self.open_settings.emit)
        hl.addWidget(gear)
        hl.addWidget(_lbl(f"v{VERSION}", size=11, color="#444"))
        root.addWidget(hdr)

        # 리스트
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list_w = QWidget()
        self._list_l = QVBoxLayout(self._list_w)
        self._list_l.setContentsMargins(10, 8, 10, 8)
        self._list_l.setSpacing(5)
        self._list_l.addStretch()
        scroll.setWidget(self._list_w)
        root.addWidget(scroll)

        copy_hint = QLabel("클릭 → 복사  ·  드래그 → 붙여넣기")
        copy_hint.setStyleSheet("color:#bbb;font-size:10px;padding:4px 0 0 0;")
        copy_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(copy_hint)

        self._hint = QLabel()
        self._hint.setStyleSheet("color:#bbb;font-size:10px;padding:2px 0 6px 0;")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self._hint)

        self.refresh()

    def _update_hint(self):
        hk = self.settings.hotkeys
        self._hint.setText(
            f"{hk['color'].label} 색상  ·  {hk['link'].label} 링크  ·  "
            f"{hk['copy'].label} 복사  ·  {hk['open'].label} 열기/닫기"
        )

    def refresh(self):
        while self._list_l.count() > 1:
            item = self._list_l.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self._update_hint()

        if not self.palette.entries:
            hk = self.settings.hotkeys
            empty = QLabel(f"{hk['color'].label}로 색상을,  {hk['link'].label}로 링크를 캡처해보세요.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color:#ccc;font-size:12px;padding:30px 0;")
            self._list_l.insertWidget(0, empty)
            self.setFixedHeight(160)
            return

        for i, entry in enumerate(self.palette.entries):
            row = EntryRow(entry, i)
            row.delete_requested.connect(self._on_delete)
            self._list_l.insertWidget(i, row)

        h = min(44 + len(self.palette.entries) * 63 + 40, 500)
        self.setFixedHeight(h)

    def _on_delete(self, idx: int):
        self.palette.remove(idx)
        self.refresh()


# ── 메인 앱 ──────────────────────────────────────────────────
class ColorScrapApp:
    def __init__(self):
        self.palette  = Palette()
        self.settings = AppSettings()
        self._win: Optional[PaletteWindow] = None
        self._setup_tray()
        self._start_hotkeys()
        QApplication.instance().aboutToQuit.connect(self._hk.stop)

    def _start_hotkeys(self):
        self._hk = HotkeyThread(self.settings)
        self._hk.triggered.connect(self._on_hotkey)
        self._hk.start()

    def _restart_hotkeys(self):
        self._hk.stop()
        self._hk.wait(2000)
        self._start_hotkeys()
        self._update_tray_tooltip()

    def _setup_tray(self):
        self._tray = QSystemTrayIcon(make_app_icon())
        self._update_tray_tooltip()
        m = QMenu()
        m.addAction("팔레트 열기/닫기", self._toggle)
        m.addAction("단축키 설정", self._open_settings)
        m.addSeparator()
        m.addAction("종료", QApplication.quit)
        self._tray.setContextMenu(m)
        self._tray.activated.connect(
            lambda r: self._toggle() if r == QSystemTrayIcon.ActivationReason.Trigger else None
        )
        self._tray.show()

    def _update_tray_tooltip(self):
        hk = self.settings.hotkeys
        self._tray.setToolTip(
            f"{APP_NAME}  |  {hk['open'].label} 열기/닫기  ·  {hk['color'].label} 색상  ·  {hk['link'].label} 링크"
        )

    def _on_hotkey(self, hk_id: int):
        if hk_id == HK_COLOR:
            e = do_color_capture()
            if e:
                self.palette.add(e)
                Toast(f"색상 캡처: {e.hex}", e.hex)
                self._refresh_win()

        elif hk_id == HK_LINK:
            e = do_link_capture()
            if e:
                self.palette.add(e)
                Toast(f"링크 캡처: {(e.title or e.url or '')[:30]}")
                self._refresh_win()
            else:
                Toast("브라우저 링크를 찾을 수 없어요.")

        elif hk_id == HK_COPY:
            c = self.palette.last_color
            if c:
                QApplication.clipboard().setText(c.hex)
                Toast(f"복사됨: {c.hex}", c.hex)

        elif hk_id == HK_OPEN:
            self._toggle()

    def _refresh_win(self):
        if self._win and self._win.isVisible():
            self._win.refresh()

    def _toggle(self):
        if self._win and self._win.isVisible():
            self._win.hide()
        else:
            if self._win is None:
                self._win = PaletteWindow(self.palette, self.settings)
                self._win.open_settings.connect(self._open_settings)
            self._win.refresh()
            self._win.show()
            screen = QApplication.primaryScreen().geometry()
            self._win.move(
                screen.right() - self._win.width() - 20,
                screen.bottom() - self._win.height() - 60,
            )
            self._win.raise_()
            self._win.activateWindow()

    def _open_settings(self):
        dlg = SettingsWindow(self.settings)
        dlg.hotkeys_changed.connect(self._restart_hotkeys)
        dlg.exec()
        if self._win:
            self._win.refresh()


# ── 진입점 ───────────────────────────────────────────────────
def main():
    mutex = ctypes.windll.kernel32.CreateMutexW(None, True, MUTEX_NAME)
    if ctypes.windll.kernel32.GetLastError() == 183:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"Utobit.{APP_NAME}")
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(make_app_icon())
    app.setFont(QFont("Malgun Gothic", 10))
    _cs = ColorScrapApp()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
