import ctypes
import ctypes.wintypes
import hashlib
import json
import os
import random
import threading
import time
import urllib.request
from datetime import datetime
from typing import Any, Callable, Dict, List, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFont
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QDoubleValidator, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core import AppConfig, TimeCalculator
from widgets import VectorIconButton


RECEIPT_HISTORY_FILENAME = "receipts_history.json"
DAILY_ACTIVITY_FILENAME = "daily_activity.json"
EXCHANGE_RATES_FILENAME = "exchange_rates.json"

RECEIPT_CURRENCIES: Tuple[Tuple[str, str, str, str, int], ...] = (
    ("CNY", "¥", "CNY ¥", "人民币 (CNY ¥)", 2),
    ("USD", "$", "USD $", "美元 (USD $)", 2),
    ("EUR", "€", "EUR €", "欧元 (EUR €)", 2),
    ("GBP", "£", "GBP £", "英镑 (GBP £)", 2),
    ("JPY", "JP¥", "JPY JP¥", "日元 (JPY JP¥)", 0),
    ("HKD", "HK$", "HKD HK$", "港币 (HKD HK$)", 2),
    ("KRW", "₩", "KRW ₩", "韩元 (KRW ₩)", 0),
)
CURRENCY_INFO_MAP: Dict[str, Tuple[str, str, int]] = {
    code: (symbol, short_label, decimals) for code, symbol, short_label, _full, decimals in RECEIPT_CURRENCIES
}


class _CurrencyComboBox(QComboBox):
    """极简圆角换算单位下拉框：CNY 时显示「换算单位」，外币时显示对应币种，右侧自绘精致浅灰 V 形箭头。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_light = False
        self._accent = "#FF6B00"
        self._hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(88, 28)
        self.setFont(_ui_font(8, QFont.Weight.Bold))
        for code, _sym, _short, full_label, _dec in RECEIPT_CURRENCIES:
            self.addItem(full_label, code)
        self.view().setMinimumWidth(144)

    def display_text(self) -> str:
        code = str(self.currentData() or "CNY").upper()
        if code == "CNY":
            return "换算单位"
        info = CURRENCY_INFO_MAP.get(code)
        return info[1] if info else code

    def apply_theme(self, is_light: bool, accent_color: str) -> None:
        self._is_light = is_light
        self._accent = accent_color
        input_bg = "#FFFFFF" if is_light else "#22222B"
        fg = "#1D1E22" if is_light else "#F5F5F7"
        border = "#DCDFE6" if is_light else "#2C2C36"
        self.setStyleSheet(
            f"""
            QComboBox {{
                background-color: {input_bg};
                color: {fg};
                border: 1px solid {border};
                border-radius: 7px;
                padding: 0px;
            }}
            QComboBox::drop-down {{ border: none; width: 0px; }}
            QComboBox QAbstractItemView {{
                background-color: {input_bg};
                color: {fg};
                border: 1px solid {border};
                border-radius: 7px;
                padding: 3px;
                selection-background-color: {accent_color};
                selection-color: #FFFFFF;
                outline: none;
            }}
            """
        )
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        bg = QColor("#FFFFFF" if self._is_light else "#22222B")
        border = QColor(self._accent if self._hovered else ("#DCDFE6" if self._is_light else "#2C2C36"))
        code = str(self.currentData() or "CNY").upper()
        muted = QColor("#6E707A" if self._is_light else "#9A9AA6")
        fg = QColor("#1D1E22" if self._is_light else "#F5F5F7")
        text_col = QColor(self._accent) if self._hovered else (muted if code == "CNY" else fg)
        arrow_col = QColor(self._accent) if self._hovered else QColor("#9A9DA8" if self._is_light else "#7E8090")

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.0))
        p.drawRoundedRect(rect, 7.0, 7.0)

        p.setFont(self.font())
        p.setPen(text_col)
        p.drawText(
            QRectF(8.0, 0.0, self.width() - 24.0, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.display_text(),
        )

        # 右侧精致浅灰 V 形向下箭头
        ax = self.width() - 11.0
        ay = self.height() / 2.0
        p.setPen(QPen(arrow_col, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(ax - 3.2, ay - 1.5), QPointF(ax, ay + 1.8))
        p.drawLine(QPointF(ax, ay + 1.8), QPointF(ax + 3.2, ay - 1.5))
        p.end()


class ExchangeRateService:
    """免费公开汇率接口（open.er-api + frankfurter 备用）与 24 小时本地缓存服务。"""

    CACHE_TTL_SECONDS = 86400.0
    PRIMARY_URL = "https://open.er-api.com/v6/latest/CNY"
    BACKUP_URL = "https://api.frankfurter.app/latest?from=CNY"
    FALLBACK_RATES: Dict[str, float] = {
        "CNY": 1.0,
        "USD": 0.138,
        "EUR": 0.129,
        "GBP": 0.109,
        "JPY": 21.1,
        "HKD": 1.075,
        "KRW": 193.0,
    }

    @staticmethod
    def _file_path(cache_dir: str) -> str:
        return os.path.join(cache_dir, EXCHANGE_RATES_FILENAME)

    @classmethod
    def load_cached(cls, cache_dir: str) -> Tuple[Dict[str, float], bool]:
        rates = dict(cls.FALLBACK_RATES)
        fp = cls._file_path(cache_dir)
        if not fp or not os.path.exists(fp):
            return rates, False
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                raw_rates = data.get("rates")
                if isinstance(raw_rates, dict):
                    for code in cls.FALLBACK_RATES:
                        val = raw_rates.get(code)
                        if isinstance(val, (int, float)) and float(val) > 0:
                            rates[code] = float(val)
                rates["CNY"] = 1.0
                fetched_at = float(data.get("fetched_at") or 0.0)
                is_fresh = (time.time() - fetched_at) < cls.CACHE_TTL_SECONDS
                return rates, is_fresh
        except Exception:
            pass
        return rates, False

    @classmethod
    def save_cached(cls, cache_dir: str, rates: Dict[str, float]) -> None:
        fp = cls._file_path(cache_dir)
        try:
            os.makedirs(cache_dir, exist_ok=True)
            payload = {
                "fetched_at": time.time(),
                "base": "CNY",
                "rates": {k: float(rates.get(k, v)) for k, v in cls.FALLBACK_RATES.items()},
            }
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @classmethod
    def _fetch_json(cls, url: str, timeout_sec: float = 5.0) -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "IdleMeter/2.3.1"},
        )
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))

    @classmethod
    def fetch_online_and_cache(cls, cache_dir: str, timeout_sec: float = 5.0) -> Dict[str, float]:
        merged = dict(cls.FALLBACK_RATES)
        fetched = False
        for url in (cls.PRIMARY_URL, cls.BACKUP_URL):
            try:
                payload = cls._fetch_json(url, timeout_sec=timeout_sec)
                raw_rates = payload.get("rates") if isinstance(payload, dict) else None
                if isinstance(raw_rates, dict) and raw_rates:
                    for code in cls.FALLBACK_RATES:
                        if code == "CNY":
                            continue
                        val = raw_rates.get(code)
                        if isinstance(val, (int, float)) and float(val) > 0:
                            merged[code] = float(val)
                    merged["CNY"] = 1.0
                    fetched = True
                    break
            except Exception:
                continue
        if fetched and cache_dir:
            cls.save_cached(cache_dir, merged)
        return merged

    @classmethod
    def format_amount(
        cls,
        cny_amount: float,
        currency: str = "CNY",
        rate: float | None = None,
        mask: bool = False,
    ) -> str:
        code = str(currency or "CNY").upper()
        if code not in CURRENCY_INFO_MAP:
            code = "CNY"
        symbol, _label, decimals = CURRENCY_INFO_MAP[code]
        if mask:
            return f"{symbol} ****"
        r = float(rate) if (rate is not None and float(rate) > 0) else cls.FALLBACK_RATES.get(code, 1.0)
        converted = max(0.0, float(cny_amount)) * (1.0 if code == "CNY" else r)
        if decimals == 0:
            return f"{symbol}{int(round(converted)):,}"
        if code == "CNY":
            return f"{symbol} {converted:.2f}"
        return f"{symbol}{converted:,.2f}"


class _RateFetchBridge(QObject):
    """后台异步拉取汇率并通过 Qt 队列信号回调至主线程。"""

    rates_ready = Signal(dict)

    def fetch_async(self, cache_dir: str) -> None:
        def _worker() -> None:
            rates = ExchangeRateService.fetch_online_and_cache(cache_dir, timeout_sec=5.0)
            self.rates_ready.emit(rates)

        threading.Thread(target=_worker, daemon=True).start()

_SETTLEMENT_POOL: List[str] = [
    "结算方式：青春透支 / 薪资待到账",
    "结算方式：头发抵扣 / 月底统一结算",
    "结算方式：工位驻守 / 带薪慢慢到账",
    "结算方式：咖啡续命 / 绩效随缘折现",
]

_FOOTER_TIP_POOL: List[str] = [
    "离柜概不退还今日青春",
    "凭此小票可兑换准点下班的快乐",
    "本小票不作为加薪凭证，仅供精神慰藉",
    "温馨提示：摸鱼有度，谨防身后经过",
    "祝您今日平安下班，明日继续带薪冲浪",
]


def _ui_font(size_pt: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setPointSize(size_pt)
    font.setWeight(weight)
    return font


def _pil_to_qimage(pil_img: Image.Image) -> QImage:
    rgba = pil_img.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    return QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()


def _parse_hex_rgb(hex_color: str, fallback: Tuple[int, int, int] = (255, 107, 0)) -> Tuple[int, int, int]:
    s = str(hex_color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        try:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        except Exception:
            pass
    return fallback


def _format_duration_cn(seconds: int) -> str:
    sec = max(0, int(seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}小时{m:02d}分{s:02d}秒"
    if m > 0:
        return f"{m}分{s:02d}秒"
    return f"{s}秒"


def format_station_id(device_id: str) -> str:
    raw = str(device_id or "").strip()
    if raw.upper().startswith("IM-") and len(raw) >= 6:
        return raw.upper()
    digest = hashlib.md5((raw or "IDLEMETER").encode("utf-8")).hexdigest()
    num = int(digest[:6], 16) % 9000 + 1000
    return f"IM-{num}"


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.wintypes.DWORD),
        ("scanCode", ctypes.wintypes.DWORD),
        ("flags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class LocalActivityTracker:
    """纯本地静默交互统计器：仅统计频次、灵魂快捷键触发次数及忙碌/摸鱼时长，绝不记录任何输入内容。"""

    WH_KEYBOARD_LL = 13
    WH_MOUSE_LL = 14
    WM_KEYDOWN = 0x0100
    WM_SYSKEYDOWN = 0x0104
    WM_MOUSEMOVE = 0x0200
    WM_LBUTTONDOWN = 0x0201
    WM_RBUTTONDOWN = 0x0204
    WM_MBUTTONDOWN = 0x0207
    WM_MOUSEWHEEL = 0x020A
    WM_QUIT = 0x0012

    VK_BACK = 0x08
    VK_CONTROL = 0x11
    VK_LCONTROL = 0xA2
    VK_RCONTROL = 0xA3
    VK_MENU = 0x12
    VK_LMENU = 0xA4
    VK_RMENU = 0xA5
    VK_C = 0x43
    VK_S = 0x53
    VK_V = 0x56
    VK_Z = 0x5A

    IDLE_THRESHOLD_SECONDS = 120.0
    _PERSIST_INTERVAL_SECONDS = 15.0

    def __init__(self, cache_dir: str | None = None) -> None:
        self._lock = threading.Lock()
        self._cache_dir: str | None = cache_dir
        now_mono = time.monotonic()
        self._active_date: str = datetime.now().strftime("%Y-%m-%d")
        self._last_activity_mono: float = now_mono
        self._last_tick_mono: float = now_mono
        self._last_persist_mono: float = now_mono
        self._key_count: int = 0
        self._click_count: int = 0
        self._cv_count: int = 0
        self._undo_count: int = 0
        self._backspace_count: int = 0
        self._save_count: int = 0
        self._busy_seconds: float = 0.0
        self._idle_seconds: float = 0.0
        self._running: bool = False
        self._thread: threading.Thread | None = None
        self._ticker_thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._kb_proc = None
        self._ms_proc = None
        if self._cache_dir:
            self._load_daily_state()

    def _state_file_path(self) -> str | None:
        if not self._cache_dir:
            return None
        return os.path.join(self._cache_dir, DAILY_ACTIVITY_FILENAME)

    def set_cache_dir(self, cache_dir: str) -> None:
        with self._lock:
            self._cache_dir = cache_dir
        self._persist_daily_state()

    def _load_daily_state(self) -> None:
        fp = self._state_file_path()
        if not fp or not os.path.exists(fp):
            return
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return
            today = datetime.now().strftime("%Y-%m-%d")
            if str(data.get("date") or "") != today:
                return
            with self._lock:
                self._active_date = today
                self._key_count = max(0, int(data.get("key_count", 0)))
                self._click_count = max(0, int(data.get("click_count", 0)))
                self._cv_count = max(0, int(data.get("cv_count", 0)))
                self._undo_count = max(0, int(data.get("undo_count", 0)))
                self._backspace_count = max(0, int(data.get("backspace_count", 0)))
                self._save_count = max(0, int(data.get("save_count", 0)))
                self._busy_seconds = max(0.0, float(data.get("busy_seconds", 0.0)))
                self._idle_seconds = max(0.0, float(data.get("idle_seconds", 0.0)))
        except Exception:
            pass

    def _persist_daily_state(self) -> None:
        fp = self._state_file_path()
        if not fp:
            return
        with self._lock:
            payload = {
                "date": self._active_date,
                "key_count": self._key_count,
                "click_count": self._click_count,
                "cv_count": self._cv_count,
                "undo_count": self._undo_count,
                "backspace_count": self._backspace_count,
                "save_count": self._save_count,
                "busy_seconds": round(self._busy_seconds, 2),
                "idle_seconds": round(self._idle_seconds, 2),
            }
        try:
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _reset_if_new_day_locked(self, now_mono: float) -> None:
        today = datetime.now().strftime("%Y-%m-%d")
        if today != self._active_date:
            self._active_date = today
            self._key_count = 0
            self._click_count = 0
            self._cv_count = 0
            self._undo_count = 0
            self._backspace_count = 0
            self._save_count = 0
            self._busy_seconds = 0.0
            self._idle_seconds = 0.0
            self._last_activity_mono = now_mono
            self._last_tick_mono = now_mono

    def _tick_activity(self, now_mono: float | None = None) -> None:
        cur = time.monotonic() if now_mono is None else now_mono
        should_persist = False
        with self._lock:
            self._reset_if_new_day_locked(cur)
            dt = cur - self._last_tick_mono
            if dt > 0.0:
                if dt <= 15.0:
                    if (cur - self._last_activity_mono) >= self.IDLE_THRESHOLD_SECONDS:
                        self._idle_seconds += dt
                    else:
                        self._busy_seconds += dt
                self._last_tick_mono = cur
            if (cur - self._last_persist_mono) >= self._PERSIST_INTERVAL_SECONDS:
                self._last_persist_mono = cur
                should_persist = True
        if should_persist:
            self._persist_daily_state()

    def _process_vk_keydown(self, vk_code: int, ctrl_down: bool, alt_down: bool = False) -> None:
        now_mono = time.monotonic()
        with self._lock:
            self._reset_if_new_day_locked(now_mono)
            self._key_count += 1
            self._last_activity_mono = now_mono
            if vk_code == self.VK_BACK:
                self._backspace_count += 1
            elif ctrl_down and not alt_down:
                if vk_code in (self.VK_C, self.VK_V):
                    self._cv_count += 1
                elif vk_code == self.VK_Z:
                    self._undo_count += 1
                elif vk_code == self.VK_S:
                    self._save_count += 1

    def _ticker_loop(self) -> None:
        while self._running:
            time.sleep(1.0)
            if not self._running:
                break
            self._tick_activity()

    def start(self) -> None:
        if self._running or os.name != "nt":
            return
        self._running = True
        now_mono = time.monotonic()
        with self._lock:
            self._last_tick_mono = now_mono
            self._last_activity_mono = now_mono
        self._thread = threading.Thread(target=self._hook_loop, daemon=True)
        self._thread.start()
        self._ticker_thread = threading.Thread(target=self._ticker_loop, daemon=True)
        self._ticker_thread.start()

    def stop(self) -> None:
        self._running = False
        self._tick_activity()
        self._persist_daily_state()
        tid = self._thread_id
        if tid and os.name == "nt":
            try:
                ctypes.windll.user32.PostThreadMessageW(tid, self.WM_QUIT, 0, 0)
            except Exception:
                pass

    def _hook_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()

        lresult_t = ctypes.c_longlong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long
        wparam_t = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32
        lparam_t = ctypes.c_int64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_int32
        hook_proc_t = ctypes.WINFUNCTYPE(lresult_t, ctypes.c_int, wparam_t, lparam_t)

        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_proc_t, ctypes.c_void_p, ctypes.wintypes.DWORD]
        user32.SetWindowsHookExW.restype = ctypes.c_void_p
        user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wparam_t, lparam_t]
        user32.CallNextHookEx.restype = lresult_t
        user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        user32.UnhookWindowsHookEx.restype = ctypes.wintypes.BOOL
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short

        def _on_keyboard(n_code: int, w_param: int, l_param: int):
            if n_code >= 0 and w_param in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN):
                vk_code = 0
                if l_param:
                    try:
                        vk_code = int(ctypes.cast(l_param, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents.vkCode)
                    except Exception:
                        vk_code = 0
                ctrl_down = bool(
                    (
                        user32.GetAsyncKeyState(self.VK_CONTROL)
                        | user32.GetAsyncKeyState(self.VK_LCONTROL)
                        | user32.GetAsyncKeyState(self.VK_RCONTROL)
                    )
                    & 0x8000
                )
                alt_down = bool(
                    (
                        user32.GetAsyncKeyState(self.VK_MENU)
                        | user32.GetAsyncKeyState(self.VK_LMENU)
                        | user32.GetAsyncKeyState(self.VK_RMENU)
                    )
                    & 0x8000
                )
                self._process_vk_keydown(vk_code, ctrl_down, alt_down)
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        def _on_mouse(n_code: int, w_param: int, l_param: int):
            if n_code >= 0:
                if w_param in (self.WM_LBUTTONDOWN, self.WM_RBUTTONDOWN, self.WM_MBUTTONDOWN):
                    now_mono = time.monotonic()
                    with self._lock:
                        self._reset_if_new_day_locked(now_mono)
                        self._click_count += 1
                        self._last_activity_mono = now_mono
                elif w_param in (self.WM_MOUSEMOVE, self.WM_MOUSEWHEEL):
                    now_mono = time.monotonic()
                    with self._lock:
                        self._last_activity_mono = now_mono
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        self._kb_proc = hook_proc_t(_on_keyboard)
        self._ms_proc = hook_proc_t(_on_mouse)

        h_kb = user32.SetWindowsHookExW(self.WH_KEYBOARD_LL, self._kb_proc, None, 0)
        h_ms = user32.SetWindowsHookExW(self.WH_MOUSE_LL, self._ms_proc, None, 0)

        msg = ctypes.wintypes.MSG()
        try:
            while self._running:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            pass
        finally:
            if h_kb:
                try:
                    user32.UnhookWindowsHookEx(h_kb)
                except Exception:
                    pass
            if h_ms:
                try:
                    user32.UnhookWindowsHookEx(h_ms)
                except Exception:
                    pass

    def get_live_stats(self, earned_money: float = 0.0) -> Dict[str, Any]:
        self._tick_activity()
        with self._lock:
            keys = self._key_count
            clicks = self._click_count
            cv_count = self._cv_count
            undo_count = self._undo_count
            backspace_count = self._backspace_count
            save_count = self._save_count
            busy_sec = int(round(self._busy_seconds))
            idle_sec = int(round(self._idle_seconds))
        elapsed = max(1, busy_sec + idle_sec)
        day_status = "忙" if busy_sec >= idle_sec else "闲"
        return {
            "key_count": keys,
            "click_count": clicks,
            "cv_count": cv_count,
            "undo_count": undo_count,
            "backspace_count": backspace_count,
            "save_count": save_count,
            "busy_seconds": busy_sec,
            "idle_seconds": idle_sec,
            "day_status": day_status,
            "elapsed_seconds": elapsed,
            "earned_money": round(max(0.0, float(earned_money)), 2),
        }

    def build_receipt_record(
        self,
        earned_money: float = 0.0,
        station_id: str = "IM-1024",
        custom_items: List[Dict[str, Any]] | None = None,
        use_preset: bool = True,
        show_amount: bool = False,
        currency: str = "CNY",
        exchange_rate: float = 1.0,
    ) -> Dict[str, Any]:
        now = datetime.now()
        stats = self.get_live_stats(earned_money=earned_money)
        self._persist_daily_state()
        rid = f"IM-{now.strftime('%Y%m%d-%H%M%S')}"

        code = str(currency or "CNY").upper()
        if code not in CURRENCY_INFO_MAP:
            code = "CNY"
        rate = 1.0 if code == "CNY" else max(1e-6, float(exchange_rate or ExchangeRateService.FALLBACK_RATES.get(code, 1.0)))

        cleaned_custom = [
            {"name": str(it.get("name") or "").strip(), "qty": max(1, int(it.get("qty") or 1))}
            for it in (custom_items or [])
            if isinstance(it, dict) and str(it.get("name") or "").strip()
        ]
        return {
            "id": rid,
            "station_id": str(station_id or "IM-1024"),
            "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "date_str": now.strftime("%Y/%m/%d"),
            "time_str": now.strftime("%H:%M:%S"),
            "use_preset": bool(use_preset),
            "show_amount": bool(show_amount),
            "currency": code,
            "exchange_rate": rate,
            "elapsed_seconds": stats["elapsed_seconds"],
            "elapsed_str": _format_duration_cn(stats["elapsed_seconds"]),
            "key_count": stats["key_count"],
            "click_count": stats["click_count"],
            "cv_count": stats["cv_count"],
            "undo_count": stats["undo_count"],
            "backspace_count": stats["backspace_count"],
            "save_count": stats["save_count"],
            "busy_seconds": stats["busy_seconds"],
            "idle_seconds": stats["idle_seconds"],
            "day_status": stats["day_status"],
            "earned_money": stats["earned_money"],
            "custom_items": cleaned_custom,
            "settlement_text": random.choice(_SETTLEMENT_POOL),
            "footer_tip": random.choice(_FOOTER_TIP_POOL),
            "stamp_text": "IDLEMETER",
            "stamp_sub": "工作结算",
        }


class ReceiptStore:
    """本地小票历史记录持久化存储（JSON）。"""

    @staticmethod
    def _file_path(cache_dir: str) -> str:
        return os.path.join(cache_dir, RECEIPT_HISTORY_FILENAME)

    @classmethod
    def load(cls, cache_dir: str) -> List[Dict[str, Any]]:
        fp = cls._file_path(cache_dir)
        if not os.path.exists(fp):
            return []
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [item for item in data if isinstance(item, dict) and item.get("id")]
        except Exception:
            pass
        return []

    @classmethod
    def save(cls, cache_dir: str, items: List[Dict[str, Any]]) -> None:
        fp = cls._file_path(cache_dir)
        try:
            os.makedirs(cache_dir, exist_ok=True)
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(items[:200], f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @classmethod
    def add_record(cls, cache_dir: str, record: Dict[str, Any]) -> List[Dict[str, Any]]:
        items = cls.load(cache_dir)
        items.insert(0, dict(record))
        items = items[:200]
        cls.save(cache_dir, items)
        return items

    @classmethod
    def delete_record(cls, cache_dir: str, receipt_id: str) -> List[Dict[str, Any]]:
        items = [x for x in cls.load(cache_dir) if str(x.get("id")) != str(receipt_id)]
        cls.save(cache_dir, items)
        return items


def _load_pil_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    candidates = (
        ["msyhbd.ttc", "msyh.ttc", "simhei.ttf", "arialbd.ttf"]
        if bold
        else ["msyh.ttc", "simsun.ttc", "simhei.ttf", "arial.ttf"]
    )
    for name in candidates:
        p = os.path.join(win_fonts, name)
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _build_colored_logo(accent_hex: str, size: int = 32) -> Image.Image:
    """绘制与当前主题强调色实时联动的彩色矢量三柱应用 Logo（4x 超采样抗锯齿）。"""
    s = max(16, int(size)) * 4
    lanczos = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im, "RGBA")

    pad = max(2, round(s * 0.05))
    radius = round(s * 0.24)
    d.rounded_rectangle(
        [pad, pad, s - pad - 1, s - pad - 1],
        radius=radius,
        fill=(255, 255, 255, 255),
        outline=(216, 222, 232, 255),
        width=max(3, round(s * 0.024)),
    )

    bw = (s - 2 * pad) * 0.14
    gap = (s - 2 * pad) * 0.09
    total_w = 3.0 * bw + 2.0 * gap
    sx = (s - total_w) / 2.0
    pill_r = bw / 2.0
    bh = float(s - 2 * pad)

    h1 = bh * 0.52
    top1 = (s - h1) / 2.0
    bot = top1 + h1
    d.rounded_rectangle([sx, top1, sx + bw, bot], radius=pill_r, fill=(30, 41, 59, 255))

    ar, ag, ab = _parse_hex_rgb(accent_hex)
    h2 = bh * 0.38
    x2 = sx + bw + gap
    d.rounded_rectangle([x2, bot - h2, x2 + bw, bot], radius=pill_r, fill=(ar, ag, ab, 255))

    h3 = bh * 0.45
    x3 = x2 + bw + gap
    r3 = min(255, round(ar + (255 - ar) * 0.18))
    g3 = min(255, round(ag + (255 - ag) * 0.18))
    b3 = min(255, round(ab + (255 - ab) * 0.18))
    d.rounded_rectangle([x3, bot - h3, x3 + bw, bot], radius=pill_r, fill=(r3, g3, b3, 255))

    return im.resize((size, size), lanczos)


def _create_oval_stamp_image(scale: int = 1) -> Image.Image:
    """生成椭圆形红色倾斜工具名称印章（IDLEMETER · 工作结算），支持 1x/2x 高清渲染。"""
    k = max(1, int(scale))
    stamp_col = (210, 56, 48, 196)
    w, h = 136 * k, 74 * k
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(layer, "RGBA")
    sd.ellipse([4 * k, 4 * k, w - 5 * k, h - 5 * k], outline=stamp_col, width=3 * k)
    sd.ellipse([9 * k, 9 * k, w - 10 * k, h - 10 * k], outline=stamp_col, width=1 * k)

    f_main = _load_pil_font(15 * k, bold=True)
    f_sub = _load_pil_font(10 * k, bold=True)
    main_txt = "IDLEMETER"
    sub_txt = "工作结算"
    mb = sd.textbbox((0, 0), main_txt, font=f_main)
    sd.text(((w - (mb[2] - mb[0])) // 2, 17 * k), main_txt, font=f_main, fill=stamp_col)
    sb = sd.textbbox((0, 0), sub_txt, font=f_sub)
    sd.text(((w - (sb[2] - sb[0])) // 2, 41 * k), sub_txt, font=f_sub, fill=stamp_col)

    bicubic = Image.Resampling.BICUBIC if hasattr(Image, "Resampling") else Image.BICUBIC
    return layer.rotate(13, expand=True, resample=bicubic)


def _apply_multiply_stamp(base_img: Image.Image, stamp_img: Image.Image, pos: Tuple[int, int]) -> Image.Image:
    out = base_img.copy()
    sx, sy = pos
    sw, sh = stamp_img.size
    bw, bh = out.size
    x0 = max(0, sx)
    y0 = max(0, sy)
    x1 = min(bw, sx + sw)
    y1 = min(bh, sy + sh)
    if x1 <= x0 or y1 <= y0:
        return out

    crop_base = out.crop((x0, y0, x1, y1)).convert("RGBA")
    crop_stamp = stamp_img.crop((x0 - sx, y0 - sy, x1 - sx, y1 - sy)).convert("RGBA")
    mult_rgb = ImageChops.multiply(crop_base.convert("RGB"), crop_stamp.convert("RGB"))
    mult_rgba = mult_rgb.convert("RGBA")
    alpha = crop_stamp.getchannel("A")
    blended = Image.composite(mult_rgba, crop_base, alpha)
    out.paste(blended, (x0, y0))
    return out


_CODE128_PATTERNS: Tuple[str, ...] = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312",
    "132212", "221213", "221312", "231212", "112232", "122132", "122231", "113222",
    "123122", "123221", "223211", "221132", "221231", "213212", "223112", "312131",
    "311222", "321122", "321221", "312212", "322112", "322211", "212123", "212321",
    "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121",
    "313121", "211331", "231131", "213113", "213311", "213131", "311123", "311321",
    "331121", "312113", "312311", "332111", "314111", "221411", "431111", "111224",
    "111422", "121124", "121421", "141122", "141221", "112214", "112412", "122114",
    "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112",
    "421211", "212141", "214121", "412121", "111143", "111341", "131141", "114113",
    "114311", "411113", "411311", "113141", "114131", "311141", "411131", "211412",
    "211214", "211232", "2331112",
)


def _encode_code128b_runs(text: str) -> List[int]:
    """按标准 Code 128B 编码将字符串转为黑白交替模块宽度序列（1~4 模块，含 Start B、Mod-103 校验位、Stop）。"""
    clean = "".join(ch if 32 <= ord(ch) <= 126 else "-" for ch in str(text or "IM-000000"))
    codes = [104]  # Start Code B
    checksum = 104
    for idx, ch in enumerate(clean, start=1):
        val = ord(ch) - 32
        codes.append(val)
        checksum += idx * val
    codes.append(checksum % 103)
    codes.append(106)  # Stop Code (13 modules)

    runs: List[int] = []
    for code in codes:
        for ch in _CODE128_PATTERNS[code]:
            runs.append(int(ch))
    return runs


def _load_pil_mono_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for name in ("consola.ttf", "cour.ttf", "lucon.ttf", "arial.ttf"):
        p = os.path.join(win_fonts, name)
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return _load_pil_font(size, bold=False)


def _resolve_record_extras(record: Dict[str, Any]) -> Tuple[str, str]:
    rid = str(record.get("id") or "IM-000000")
    seed = int.from_bytes(hashlib.sha256(rid.encode("utf-8")).digest()[:4], "big")
    rng = random.Random(seed)
    settlement = str(record.get("settlement_text") or "").strip() or rng.choice(_SETTLEMENT_POOL)
    footer_tip = str(record.get("footer_tip") or "").strip() or rng.choice(_FOOTER_TIP_POOL)
    return settlement, footer_tip


def render_receipt_image(
    record: Dict[str, Any],
    mask_amount: bool = False,
    accent_color: str = "#FF6B00",
    scale: int = 1,
) -> Image.Image:
    """
    渲染热敏小票完整图像（含直接烘焙到纸面的椭圆形印章），支持 scale=1 (420px) 与 scale=2 (840px 2x 高清)。
    """
    k = max(1, int(scale))
    W = 420 * k
    PAD_X = 28 * k
    PAPER_BG = (252, 251, 247, 255)
    INK_DARK = (30, 32, 38, 255)
    INK_MUTED = (118, 122, 134, 255)
    DASH_COL = (182, 186, 196, 255)

    f_title = _load_pil_font(22 * k, bold=True)
    f_row = _load_pil_font(14 * k, bold=False)
    f_row_b = _load_pil_font(14 * k, bold=True)
    f_total = _load_pil_font(21 * k, bold=True)
    f_small = _load_pil_font(12 * k, bold=False)
    f_code = _load_pil_font(11 * k, bold=False)

    settlement_text, footer_tip = _resolve_record_extras(record)
    custom_items = [
        it for it in (record.get("custom_items") or [])
        if isinstance(it, dict) and str(it.get("name") or "").strip()
    ]
    use_preset = bool(record.get("use_preset", True))
    day_status = str(record.get("day_status") or "").strip()
    if day_status == "摸鱼":
        day_status = "闲"
    if day_status not in ("忙", "闲"):
        busy_sec = int(record.get("busy_seconds", 0))
        idle_sec = int(record.get("idle_seconds", 0))
        day_status = "忙" if busy_sec >= idle_sec else "闲"

    MAX_H = (1500 + len(custom_items) * 40) * k
    content = Image.new("RGBA", (W, MAX_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(content, "RGBA")

    def draw_center(y_pos: int, text: str, font, fill) -> int:
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        draw.text(((W - tw) // 2, y_pos), text, font=font, fill=fill)
        return y_pos + th

    def draw_dash(y_pos: int) -> int:
        cur_x = PAD_X
        while cur_x < W - PAD_X:
            draw.line([(cur_x, y_pos), (min(W - PAD_X, cur_x + 6 * k), y_pos)], fill=DASH_COL, width=k)
            cur_x += 11 * k
        return y_pos + 13 * k

    def draw_kv(y_pos: int, left: str, right: str, f_l=f_row, f_r=f_row_b, c_l=INK_DARK, c_r=INK_DARK) -> int:
        lb = draw.textbbox((0, 0), left, font=f_l)
        rb = draw.textbbox((0, 0), right, font=f_r)
        rw = rb[2] - rb[0]
        row_h = max(lb[3] - lb[1], rb[3] - rb[1])
        draw.text((PAD_X, y_pos), left, font=f_l, fill=c_l)
        draw.text((W - PAD_X - rw, y_pos), right, font=f_r, fill=c_r)
        return y_pos + row_h + 9 * k

    y = 24 * k
    logo = _build_colored_logo(accent_color, size=32 * k)
    title_txt = "IDLEMETER"
    tb = draw.textbbox((0, 0), title_txt, font=f_title)
    tw = tb[2] - tb[0]
    th = tb[3] - tb[1]
    gap_x = 10 * k
    total_header_w = logo.width + gap_x + tw
    header_h = max(logo.height, th)
    start_x = (W - total_header_w) // 2
    content.alpha_composite(logo, (start_x, y + (header_h - logo.height) // 2))
    draw.text((start_x + logo.width + gap_x, y + (header_h - th) // 2 - tb[1]), title_txt, font=f_title, fill=INK_DARK)
    y += header_h + 14 * k

    y = draw_dash(y)
    station_id = str(record.get("station_id") or "IM-1024")
    y = draw_kv(y, "单号", str(record.get("id") or ""), f_small, f_small, INK_MUTED, INK_DARK)
    y = draw_kv(y, "时间", str(record.get("created_at") or ""), f_small, f_small, INK_MUTED, INK_DARK)
    y = draw_kv(y, station_id, "牛马员工", f_small, f_small, INK_MUTED, INK_DARK)
    y = draw_dash(y)

    stats_top_y = y
    if use_preset:
        y = draw_kv(y, "工作时长", str(record.get("elapsed_str") or "0秒"))
        y = draw_kv(y, "键盘敲击", f"{int(record.get('key_count', 0)):,} 次")
        y = draw_kv(y, "鼠标点击", f"{int(record.get('click_count', 0)):,} 次")
        y = draw_kv(y, "Ctrl+C / V", f"{int(record.get('cv_count', 0)):,} 次")
        y = draw_kv(y, "Ctrl+Z", f"{int(record.get('undo_count', 0)):,} 次")
        y = draw_kv(y, "Backspace", f"{int(record.get('backspace_count', 0)):,} 次")
        y = draw_kv(y, "Ctrl+S", f"{int(record.get('save_count', 0)):,} 次")

    if custom_items:
        if use_preset:
            y += 2 * k
            y = draw_dash(y)
        for item in custom_items:
            cname = str(item.get("name") or "").strip()
            cqty = max(1, int(item.get("qty") or 1))
            y = draw_kv(y, cname, f"x{cqty}", f_row, f_row_b, INK_DARK, INK_DARK)
    elif not use_preset:
        y += 64 * k

    y += 2 * k
    y = draw_dash(y)

    show_amount = bool(record.get("show_amount", False))
    stamp_anchor_y = y
    if use_preset:
        status_txt = f"今日状态：{day_status}"
        stb = draw.textbbox((0, 0), status_txt, font=f_row_b if show_amount else f_total)
        draw.text((PAD_X, y), status_txt, font=f_row_b if show_amount else f_total, fill=INK_DARK)
        y += (stb[3] - stb[1]) + 10 * k
        stamp_anchor_y = y

    if show_amount:
        earned = max(0.0, float(record.get("earned_money", 0.0)))
        currency = str(record.get("currency") or "CNY").upper()
        ex_rate = record.get("exchange_rate")
        amount_str = ExchangeRateService.format_amount(earned, currency=currency, rate=ex_rate, mask=mask_amount)
        amt_label = "今日已赚金额" if use_preset else "结算金额"
        y = draw_kv(y, amt_label, amount_str, f_row_b, f_total, INK_DARK, INK_DARK) + 1 * k

    sb = draw.textbbox((0, 0), settlement_text, font=f_small)
    draw.text((PAD_X, y), settlement_text, font=f_small, fill=INK_MUTED)
    y += (sb[3] - sb[1]) + 14 * k

    rid = str(record.get("id") or "IM-000000")
    runs = _encode_code128b_runs(rid)
    total_modules = sum(runs)
    quiet_x = int(round(W * 0.11))
    avail_w = W - 2 * quiet_x
    mod_w = avail_w / float(max(1, total_modules))
    bar_h = 40 * k
    bar_y = y

    cursor_mod = 0
    for idx, width_mod in enumerate(runs):
        x0 = quiet_x + int(round(cursor_mod * mod_w))
        x1 = quiet_x + int(round((cursor_mod + width_mod) * mod_w)) - 1
        if idx % 2 == 0:
            if x1 < x0:
                x1 = x0
            draw.rectangle([x0, bar_y, x1, bar_y + bar_h], fill=INK_DARK)
        cursor_mod += width_mod

    f_mono = _load_pil_mono_font(12 * k)
    char_gap = 2 * k
    char_boxes = [draw.textbbox((0, 0), ch, font=f_mono) for ch in rid]
    char_ws = [max(1, b[2] - b[0]) for b in char_boxes]
    total_id_w = sum(char_ws) + char_gap * max(0, len(rid) - 1)
    id_h = max((b[3] - b[1] for b in char_boxes), default=12 * k)
    cur_id_x = (W - total_id_w) // 2
    id_y = bar_y + bar_h + 3 * k
    for ch, cw, cb in zip(rid, char_ws, char_boxes):
        draw.text((cur_id_x - cb[0], id_y - cb[1]), ch, font=f_mono, fill=INK_DARK)
        cur_id_x += cw + char_gap

    y = id_y + id_h + 10 * k
    y = draw_center(y, footer_tip, f_small, INK_DARK) + 6 * k
    y = draw_center(y, "纯本地隐私记录 · 仅统计频次与时长", f_code, INK_MUTED)

    tooth_w = 12 * k
    tooth_h = 8 * k
    H = y + 20 * k + tooth_h

    paper = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(paper, "RGBA")
    pts: List[Tuple[int, int]] = []
    xx = 0
    while xx < W:
        pts.append((xx, tooth_h))
        pts.append((min(W, xx + tooth_w // 2), 0))
        xx += tooth_w
    pts.append((W, tooth_h))
    pts.append((W, H - tooth_h))
    xx = W
    while xx > 0:
        pts.append((xx, H - tooth_h))
        pts.append((max(0, xx - tooth_w // 2), H))
        xx -= tooth_w
    pts.append((0, H - tooth_h))
    pd.polygon(pts, fill=PAPER_BG, outline=(226, 224, 218, 255))

    cropped_content = content.crop((0, 0, W, H))
    paper.alpha_composite(cropped_content, (0, 0))

    stamp_img = _create_oval_stamp_image(scale=k)
    stamp_x = W - stamp_img.width - 14 * k
    stamp_y = max(stamp_anchor_y - stamp_img.height + 2 * k, stats_top_y - 16 * k)
    return _apply_multiply_stamp(paper, stamp_img, (stamp_x, stamp_y))


class _ReceiptPrinterCanvas(QWidget):
    """热敏打印机出纸画布：初始留空，点击开始打印后以步进顿挫感自上而下吐出含印章的完整小票。"""

    def __init__(self, target_width: int, parent=None):
        super().__init__(parent)
        self._target_w = target_width
        self._full_pm: QPixmap | None = None
        self._pm_dpr: float = 2.0
        self._reveal_h: int = 0
        self._total_h: int = 1
        self._animating_feed: bool = False
        self._step_counter: int = 0

        self._feed_timer = QTimer(self)
        self._feed_timer.timeout.connect(self._on_feed_tick)
        self.setFixedSize(self._target_w, 16)

    def clear_display(self) -> None:
        self.stop_animations()
        self._full_pm = None
        self._reveal_h = 0
        self._total_h = 16
        self.setFixedSize(self._target_w, 16)
        self.update()

    def set_receipt_image(self, full_pil: Image.Image, animate: bool = False) -> None:
        self.stop_animations()
        scale = self._target_w / float(max(1, full_pil.width))
        self._total_h = max(1, int(round(full_pil.height * scale)))

        dpr = max(2.0, float(self.devicePixelRatioF() or 1.0))
        self._pm_dpr = dpr
        phys_w = max(1, int(round(self._target_w * dpr)))
        phys_h = max(1, int(round(self._total_h * dpr)))

        pm = QPixmap.fromImage(_pil_to_qimage(full_pil)).scaled(
            phys_w,
            phys_h,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        pm.setDevicePixelRatio(dpr)
        self._full_pm = pm
        self.setFixedSize(self._target_w, self._total_h)

        if animate:
            self._reveal_h = 0
            self._animating_feed = True
            self._step_counter = 0
            self._feed_timer.start(40)
        else:
            self._reveal_h = self._total_h
            self._animating_feed = False
        self.update()

    def _on_feed_tick(self) -> None:
        self._step_counter += 1
        if self._step_counter % 9 == 0:
            self._feed_timer.setInterval(48)
            return
        step_px = max(12, min(16, int(round(self._total_h / 36.0))))
        self._reveal_h = min(self._total_h, self._reveal_h + step_px)
        self._feed_timer.setInterval(38 + (self._step_counter % 3) * 4)
        self.update()
        if self._reveal_h >= self._total_h:
            self._feed_timer.stop()
            self._animating_feed = False
            self.update()

    def stop_animations(self) -> None:
        self._feed_timer.stop()
        self._animating_feed = False

    def clear_resources(self) -> None:
        self.stop_animations()
        self._full_pm = None

    def paintEvent(self, event) -> None:
        if self._full_pm is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        if not self._animating_feed:
            painter.drawPixmap(0, 0, self._full_pm)
            return

        rh = max(0, min(self._total_h, self._reveal_h))
        if rh > 0:
            dpr = self._pm_dpr
            src_y_phys = int(round((self._total_h - rh) * dpr))
            src_w_phys = self._full_pm.width()
            src_h_phys = max(1, self._full_pm.height() - src_y_phys)
            painter.drawPixmap(
                QRect(0, 0, self._target_w, rh),
                self._full_pm,
                QRect(0, src_y_phys, src_w_phys, src_h_phys),
            )


class ReceiptHistoryDialog(QDialog):
    """历史小票列表弹窗：按时间展示本地持久化小票记录，按需加载至工作总结右侧预览或 2x 高清复制。"""

    def __init__(
        self,
        cache_dir: str,
        theme_mode: str = "dark",
        accent_color: str = "#FF6B00",
        on_select_record: Callable[[Dict[str, Any]], None] | None = None,
        on_toast: Callable[[str], None] | None = None,
        width: int = 360,
        parent=None,
    ):
        super().__init__(parent)
        self._cache_dir = cache_dir
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        self._on_select_record = on_select_record
        self._on_toast = on_toast
        self._drag_pos: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setFixedSize(width, 480)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._card = QFrame(self)
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(2)
        self._lbl_title = QLabel("历史小票", self._card)
        self._lbl_title.setFont(_ui_font(10, QFont.Weight.Bold))

        self._btn_min = VectorIconButton("min", self._card, accent_color)
        self._btn_min.set_light_mode(self._is_light)
        self._btn_min.setToolTip("最小化")
        self._btn_min.clicked.connect(self.showMinimized)

        self._btn_close = VectorIconButton("close", self._card, accent_color)
        self._btn_close.set_light_mode(self._is_light)
        self._btn_close.clicked.connect(self.close)

        top.addWidget(self._lbl_title)
        top.addStretch(1)
        top.addWidget(self._btn_min)
        top.addWidget(self._btn_close)
        cl.addLayout(top)

        self._scroll = QScrollArea(self._card)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.viewport().setStyleSheet("background: transparent;")

        self._list_widget = QWidget()
        self._list_widget.setStyleSheet("background: transparent;")
        self._list_layout = QVBoxLayout(self._list_widget)
        self._list_layout.setContentsMargins(0, 2, 2, 2)
        self._list_layout.setSpacing(8)
        self._scroll.setWidget(self._list_widget)
        cl.addWidget(self._scroll, 1)

        outer.addWidget(self._card)
        self.apply_theme(theme_mode, accent_color)

    def set_cache_dir(self, cache_dir: str) -> None:
        self._cache_dir = cache_dir
        self.refresh_list()

    def _copy_record(self, rec: Dict[str, Any]) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            img_hd = render_receipt_image(rec, mask_amount=False, accent_color=self._accent, scale=2)
            cb.setImage(_pil_to_qimage(img_hd))
            if self._on_toast:
                self._on_toast("已复制 2x 高清小票到剪贴板")

    def _delete_record(self, rid: str) -> None:
        ReceiptStore.delete_record(self._cache_dir, rid)
        self.refresh_list()

    def refresh_list(self) -> None:
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

        records = ReceiptStore.load(self._cache_dir)
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        row_bg = "#FFFFFF" if self._is_light else "#202028"
        border = "#DCDFE6" if self._is_light else "#2C2C36"
        pill_bg = "#ECEDF2" if self._is_light else "#292934"
        pill_hover = "#E2E4EC" if self._is_light else "#343442"

        if not records:
            empty = QLabel("暂无历史小票，点击「开始打印」即可生成", self._list_widget)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setFont(_ui_font(9))
            empty.setStyleSheet(f"color: {muted}; padding: 40px 8px; border: none; background: transparent;")
            self._list_layout.addWidget(empty)
            self._list_layout.addStretch(1)
            return

        for rec in records:
            card = QFrame(self._list_widget)
            card.setStyleSheet(
                f"QFrame {{ background-color: {row_bg}; border: 1px solid {border}; border-radius: 10px; }}"
            )
            rl = QVBoxLayout(card)
            rl.setContentsMargins(10, 8, 10, 8)
            rl.setSpacing(5)

            head = QHBoxLayout()
            head.setSpacing(6)
            lbl_dt = QLabel(str(rec.get("created_at") or ""), card)
            lbl_dt.setFont(_ui_font(8, QFont.Weight.Bold))
            lbl_dt.setStyleSheet(f"color: {fg}; border: none; background: transparent;")

            day_status = str(rec.get("day_status") or "").strip()
            if day_status == "摸鱼":
                day_status = "闲"
            if day_status not in ("忙", "闲"):
                day_status = "忙" if int(rec.get("busy_seconds", 0)) >= int(rec.get("idle_seconds", 0)) else "闲"

            badge_text = f"今日{day_status}" if rec.get("use_preset", True) else "自定义"
            lbl_status = QLabel(badge_text, card)
            lbl_status.setFont(_ui_font(8, QFont.Weight.Bold))
            lbl_status.setStyleSheet(
                f"color: {self._accent}; background-color: {pill_bg}; border: none; border-radius: 5px; padding: 1px 6px;"
            )
            head.addWidget(lbl_dt)
            head.addStretch(1)
            head.addWidget(lbl_status)
            rl.addLayout(head)

            summary = (
                f"按键 {int(rec.get('key_count', 0))} · "
                f"点击 {int(rec.get('click_count', 0))} · {rec.get('elapsed_str', '')}"
            )
            lbl_sum = QLabel(summary, card)
            lbl_sum.setFont(_ui_font(8))
            lbl_sum.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
            rl.addWidget(lbl_sum)

            act_row = QHBoxLayout()
            act_row.setSpacing(6)
            act_row.addStretch(1)

            btn_qss = (
                f"QPushButton {{ background-color: {pill_bg}; color: {fg}; border: none; border-radius: 6px; padding: 2px 10px; }}"
                f"QPushButton:hover {{ background-color: {pill_hover}; color: {self._accent}; }}"
            )
            btn_view = QPushButton("查看", card)
            btn_view.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_view.setFixedHeight(22)
            btn_view.setFont(_ui_font(8))
            btn_view.setStyleSheet(btn_qss)
            btn_view.clicked.connect(
                lambda _c=False, r=dict(rec): self._on_select_record(r) if self._on_select_record else None
            )

            btn_copy = QPushButton("复制", card)
            btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_copy.setFixedHeight(22)
            btn_copy.setFont(_ui_font(8))
            btn_copy.setStyleSheet(btn_qss)
            btn_copy.clicked.connect(lambda _c=False, r=dict(rec): self._copy_record(r))

            btn_del = QPushButton("删除", card)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setFixedHeight(22)
            btn_del.setFont(_ui_font(8))
            btn_del.setStyleSheet(btn_qss)
            btn_del.clicked.connect(lambda _c=False, rid=str(rec.get("id")): self._delete_record(rid))

            act_row.addWidget(btn_view)
            act_row.addWidget(btn_copy)
            act_row.addWidget(btn_del)
            rl.addLayout(act_row)

            self._list_layout.addWidget(card)

        self._list_layout.addStretch(1)

    def apply_theme(self, theme_mode: str, accent_color: str) -> None:
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        bg = "#F5F6F8" if self._is_light else "#18181D"
        border = "#DCDFE6" if self._is_light else "#2C2C36"
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        pill_hover = "#E2E4EC" if self._is_light else "#2D2D38"
        scroll_handle = "#C5C8D4" if self._is_light else "#3A3A46"

        self._card.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 16px; }}"
        )
        self._lbl_title.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self._btn_min.set_light_mode(self._is_light)
        self._btn_min.set_accent_color(accent_color)
        self._btn_close.set_light_mode(self._is_light)
        self._btn_close.set_accent_color(accent_color)
        self._scroll.setStyleSheet(
            f"""
            QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
            QScrollBar:vertical {{ background: transparent; width: 5px; }}
            QScrollBar::handle:vertical {{ background: {scroll_handle}; border-radius: 2px; min-height: 24px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
            """
        )
        self._scroll.viewport().setStyleSheet("background: transparent;")
        self._list_widget.setStyleSheet("background: transparent;")
        self.refresh_list()
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)


class WorkSummaryDialog(QDialog):
    """左右分栏「工作总结」热敏小票打印窗口（右侧初始留空，点击开始打印后出纸，支持 2x 高清复制）。"""

    def __init__(
        self,
        tracker: LocalActivityTracker,
        get_earned_fn: Callable[[], float],
        station_id: str,
        cache_dir: str,
        theme_mode: str = "dark",
        accent_color: str = "#FF6B00",
        on_toast: Callable[[str], None] | None = None,
        on_position_window: Callable[[QWidget, int, int], None] | None = None,
        config: AppConfig | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._tracker = tracker
        self._get_earned_fn = get_earned_fn
        self._station_id = station_id
        self._cache_dir = cache_dir
        self._config = config or AppConfig()
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        self._on_toast = on_toast
        self._on_position_window = on_position_window
        self._drag_pos: QPoint | None = None
        self._loading_salary = False
        self._rates, self._rates_fresh = ExchangeRateService.load_cached(cache_dir)
        self._rate_fetching = False
        self._rate_bridge = _RateFetchBridge(self)
        self._rate_bridge.rates_ready.connect(self._on_rates_fetched, Qt.ConnectionType.QueuedConnection)

        self._custom_items: List[Dict[str, Any]] = []
        self._printed_record: Dict[str, Any] | None = None
        self._history_dlg: ReceiptHistoryDialog | None = None

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setFixedSize(776, 654)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._card = QFrame(self)
        root = QVBoxLayout(self._card)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(2)
        self._lbl_title = QLabel("今日结算", self._card)
        self._lbl_title.setFont(_ui_font(10, QFont.Weight.Bold))

        self._btn_min = VectorIconButton("min", self._card, accent_color)
        self._btn_min.set_light_mode(self._is_light)
        self._btn_min.setToolTip("最小化")
        self._btn_min.clicked.connect(self.showMinimized)

        self._btn_close = VectorIconButton("close", self._card, accent_color)
        self._btn_close.set_light_mode(self._is_light)
        self._btn_close.clicked.connect(self.close)

        top.addWidget(self._lbl_title)
        top.addStretch(1)
        top.addWidget(self._btn_min)
        top.addWidget(self._btn_close)
        root.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(12)

        # ==================== 左侧：小票类目配置 ====================
        self._left_panel = QFrame(self._card)
        self._left_panel.setFixedWidth(310)
        lp = QVBoxLayout(self._left_panel)
        lp.setContentsMargins(12, 10, 12, 12)
        lp.setSpacing(8)

        left_head = QHBoxLayout()
        left_head.setSpacing(6)
        self._lbl_left_head = QLabel("小票类目", self._left_panel)
        self._lbl_left_head.setFont(_ui_font(9, QFont.Weight.Bold))
        self._chk_use_preset = QCheckBox("使用预设", self._left_panel)
        self._chk_use_preset.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chk_use_preset.setFont(_ui_font(8))
        self._chk_use_preset.setChecked(True)
        self._chk_use_preset.toggled.connect(self._on_use_preset_toggled)
        self._btn_history = QPushButton("历史小票", self._left_panel)
        self._btn_history.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_history.setFixedHeight(22)
        self._btn_history.setFont(_ui_font(8))
        self._btn_history.clicked.connect(self._on_open_history_clicked)
        left_head.addWidget(self._lbl_left_head)
        left_head.addStretch(1)
        left_head.addWidget(self._chk_use_preset)
        left_head.addWidget(self._btn_history)
        lp.addLayout(left_head)

        self._salary_box = QFrame(self._left_panel)
        sb_l = QVBoxLayout(self._salary_box)
        sb_l.setContentsMargins(9, 7, 9, 7)
        sb_l.setSpacing(4)
        sb_top = QHBoxLayout()
        sb_top.setSpacing(6)
        self._edit_salary = QLineEdit(self._salary_box)
        self._edit_salary.setFixedHeight(28)
        self._edit_salary.setFont(_ui_font(8, QFont.Weight.Bold))
        self._edit_salary.setPlaceholderText("月薪（选填）")
        val = QDoubleValidator(0.0, 9999999.0, 2, self._edit_salary)
        val.setNotation(QDoubleValidator.Notation.StandardNotation)
        self._edit_salary.setValidator(val)
        cur_sal = max(0.0, float(getattr(self._config, "monthly_salary", 0.0) or 0.0))
        if cur_sal > 0.0:
            self._edit_salary.setText(f"{cur_sal:g}")
        self._edit_salary.textChanged.connect(self._on_salary_text_changed)

        self._lbl_yuan = QLabel("元", self._salary_box)
        self._lbl_yuan.setFont(_ui_font(8, QFont.Weight.Bold))

        self._cmb_currency = _CurrencyComboBox(self._salary_box)
        saved_cur = str(getattr(self._config, "receipt_currency", "CNY") or "CNY").upper()
        cur_idx = next((i for i, (c, *_) in enumerate(RECEIPT_CURRENCIES) if c == saved_cur), 0)
        self._cmb_currency.setCurrentIndex(cur_idx)
        self._cmb_currency.currentIndexChanged.connect(self._on_currency_changed)

        sb_top.addWidget(self._edit_salary, 1)
        sb_top.addWidget(self._lbl_yuan)
        sb_top.addSpacing(2)
        sb_top.addWidget(self._cmb_currency)
        sb_l.addLayout(sb_top)

        self._lbl_salary_rate = QLabel("", self._salary_box)
        self._lbl_salary_rate.setFont(_ui_font(7))
        self._lbl_salary_rate.setWordWrap(True)
        sb_l.addWidget(self._lbl_salary_rate)
        lp.addWidget(self._salary_box)
        self._ensure_rates_for_currency(saved_cur)
        self.refresh_salary_rates()

        self._items_scroll = QScrollArea(self._left_panel)
        self._items_scroll.setWidgetResizable(True)
        self._items_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._items_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._items_scroll.viewport().setStyleSheet("background: transparent;")
        self._items_container = QWidget()
        self._items_container.setStyleSheet("background: transparent;")
        self._items_layout = QVBoxLayout(self._items_container)
        self._items_layout.setContentsMargins(0, 2, 2, 2)
        self._items_layout.setSpacing(6)
        self._items_scroll.setWidget(self._items_container)
        lp.addWidget(self._items_scroll, 1)

        # 精简自定义类目添加栏（仅保留输入框与添加按钮，默认数量为 1）
        self._lbl_add_cap = QLabel("添加自定义工作类目", self._left_panel)
        self._lbl_add_cap.setFont(_ui_font(8))
        lp.addWidget(self._lbl_add_cap)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self._edit_item_name = QLineEdit(self._left_panel)
        self._edit_item_name.setFixedHeight(30)
        self._edit_item_name.setFont(_ui_font(8))
        self._edit_item_name.setPlaceholderText("如：报表、方案修改")
        self._edit_item_name.returnPressed.connect(self._on_add_custom_item)

        self._btn_add_item = QPushButton("添加", self._left_panel)
        self._btn_add_item.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_add_item.setFixedSize(56, 30)
        self._btn_add_item.setFont(_ui_font(8, QFont.Weight.Bold))
        self._btn_add_item.clicked.connect(self._on_add_custom_item)

        add_row.addWidget(self._edit_item_name, 1)
        add_row.addWidget(self._btn_add_item)
        lp.addLayout(add_row)

        self._btn_print = QPushButton("开始打印", self._left_panel)
        self._btn_print.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_print.setFixedHeight(38)
        self._btn_print.setFont(_ui_font(10, QFont.Weight.Bold))
        self._btn_print.clicked.connect(self._on_start_print)
        lp.addWidget(self._btn_print)

        body.addWidget(self._left_panel)

        # ==================== 右侧：小票打印与预览区（初始留空，支持上下滚动） ====================
        self._right_panel = QFrame(self._card)
        rp = QVBoxLayout(self._right_panel)
        rp.setContentsMargins(12, 10, 12, 12)
        rp.setSpacing(8)

        right_head = QHBoxLayout()
        right_head.setSpacing(6)
        self._lbl_right_head = QLabel("小票预览", self._right_panel)
        self._lbl_right_head.setFont(_ui_font(9, QFont.Weight.Bold))
        right_head.addWidget(self._lbl_right_head)
        right_head.addStretch(1)
        rp.addLayout(right_head)

        self._preview_scroll = QScrollArea(self._right_panel)
        self._preview_scroll.setWidgetResizable(True)
        self._preview_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._preview_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._preview_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._preview_scroll.viewport().setStyleSheet("background: transparent;")
        self._preview_wrap = QWidget()
        self._preview_wrap.setStyleSheet("background: transparent;")
        img_l = QVBoxLayout(self._preview_wrap)
        img_l.setContentsMargins(0, 2, 0, 4)
        img_l.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._canvas = _ReceiptPrinterCanvas(384, self._preview_wrap)
        self._canvas.setStyleSheet("background: transparent;")
        img_l.addWidget(self._canvas)
        self._preview_scroll.setWidget(self._preview_wrap)
        rp.addWidget(self._preview_scroll, 1)

        copy_row = QHBoxLayout()
        copy_row.setContentsMargins(0, 0, 0, 0)
        copy_row.setSpacing(10)

        self._chk_mask = QCheckBox("隐藏金额", self._right_panel)
        self._chk_mask.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chk_mask.setFont(_ui_font(8))
        self._chk_mask.toggled.connect(self._on_mask_toggled)

        self._btn_copy = QPushButton("复制", self._right_panel)
        self._btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_copy.setFixedHeight(36)
        self._btn_copy.setFont(_ui_font(9, QFont.Weight.Bold))
        self._btn_copy.clicked.connect(self._on_copy_clicked)

        copy_row.addWidget(self._chk_mask, 0, Qt.AlignmentFlag.AlignVCenter)
        copy_row.addWidget(self._btn_copy, 1)
        rp.addLayout(copy_row)

        body.addWidget(self._right_panel, 1)
        root.addLayout(body, 1)

        outer.addWidget(self._card)

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(1000)
        self._refresh_timer.timeout.connect(self._rebuild_item_list)
        self._refresh_timer.start()

        self.apply_theme(theme_mode, accent_color)
        # 初始状态不显示任何小票，等待点击「开始打印」
        self._canvas.clear_display()

    def set_cache_dir(self, cache_dir: str) -> None:
        self._cache_dir = cache_dir
        if self._history_dlg is not None and self._history_dlg.isVisible():
            self._history_dlg.set_cache_dir(cache_dir)

    def _on_add_custom_item(self) -> None:
        name = self._edit_item_name.text().strip()
        if not name:
            return
        for existing in self._custom_items:
            if existing["name"] == name:
                existing["qty"] = min(99, int(existing["qty"]) + 1)
                break
        else:
            self._custom_items.append({"name": name, "qty": 1})
        self._edit_item_name.clear()
        self._rebuild_item_list()

    def _adjust_custom_qty(self, index: int, delta: int) -> None:
        if 0 <= index < len(self._custom_items):
            new_q = max(1, min(99, int(self._custom_items[index]["qty"]) + delta))
            self._custom_items[index]["qty"] = new_q
            self._rebuild_item_list()

    def _remove_custom_item(self, index: int) -> None:
        if 0 <= index < len(self._custom_items):
            self._custom_items.pop(index)
            self._rebuild_item_list()

    def _parse_amount_input(self) -> float:
        raw = self._edit_salary.text().strip()
        if not raw:
            return 0.0
        try:
            v = float(raw)
            return max(0.0, v)
        except ValueError:
            return 0.0

    def _on_salary_text_changed(self, _text: str) -> None:
        if self._loading_salary:
            return
        val = self._parse_amount_input()
        if self._chk_use_preset.isChecked():
            self._config.monthly_salary = val
            self._config.save()
            self.refresh_salary_rates()
        else:
            self._config.custom_receipt_amount = val
            self._config.save()

    def _current_currency(self) -> str:
        data = self._cmb_currency.currentData()
        code = str(data or "CNY").upper()
        return code if code in CURRENCY_INFO_MAP else "CNY"

    def _current_rate(self, code: str | None = None) -> float:
        c = (code or self._current_currency()).upper()
        if c == "CNY":
            return 1.0
        return float(self._rates.get(c, ExchangeRateService.FALLBACK_RATES.get(c, 1.0)))

    def _ensure_rates_for_currency(self, code: str) -> None:
        if code == "CNY":
            return
        rates, is_fresh = ExchangeRateService.load_cached(self._cache_dir)
        self._rates = rates
        self._rates_fresh = is_fresh
        if not is_fresh and not self._rate_fetching:
            self._rate_fetching = True
            self._rate_bridge.fetch_async(self._cache_dir)

    def _on_rates_fetched(self, rates: Dict[str, float]) -> None:
        self._rate_fetching = False
        if isinstance(rates, dict) and rates:
            self._rates = dict(rates)
            self._rates_fresh = True
        self.refresh_salary_rates()
        if self._printed_record is not None:
            cur = self._current_currency()
            self._printed_record["currency"] = cur
            self._printed_record["exchange_rate"] = self._current_rate(cur)
            self._render_printed_receipt(animate=False)

    def _on_currency_changed(self, _index: int) -> None:
        code = self._current_currency()
        self._config.receipt_currency = code
        self._config.save()
        self._ensure_rates_for_currency(code)
        self._sync_amount_box_mode()
        if self._printed_record is not None:
            self._printed_record["currency"] = code
            self._printed_record["exchange_rate"] = self._current_rate(code)
            self._render_printed_receipt(animate=False)

    def _sync_amount_box_mode(self) -> None:
        use_preset = self._chk_use_preset.isChecked()
        code = self._current_currency()
        self._loading_salary = True
        try:
            if use_preset:
                self._edit_salary.setPlaceholderText("月薪（选填）")
                cur = max(0.0, float(getattr(self._config, "monthly_salary", 0.0) or 0.0))
                self._edit_salary.setText(f"{cur:g}" if cur > 0.0 else "")
                self._lbl_salary_rate.setVisible(True)
            else:
                self._edit_salary.setPlaceholderText("结算金额（选填）")
                cur = max(0.0, float(getattr(self._config, "custom_receipt_amount", 0.0) or 0.0))
                self._edit_salary.setText(f"{cur:g}" if cur > 0.0 else "")
                self._lbl_salary_rate.setVisible(code != "CNY")
            self.refresh_salary_rates()
        finally:
            self._loading_salary = False

    def refresh_salary_rates(self) -> None:
        use_preset = self._chk_use_preset.isChecked()
        code = self._current_currency()
        rate = self._current_rate(code)
        rate_note = f"参考汇率：1 CNY ≈ {rate:.4g} {code}" if code != "CNY" else ""

        if not use_preset:
            self._lbl_salary_rate.setVisible(bool(rate_note))
            if rate_note:
                self._lbl_salary_rate.setText(rate_note)
            return

        self._lbl_salary_rate.setVisible(True)
        daily_pay, hourly_pay, workdays, _daily_hours = TimeCalculator.calc_salary_rates(self._config)
        if daily_pay > 0.0:
            d_str = ExchangeRateService.format_amount(daily_pay, code, rate)
            h_str = ExchangeRateService.format_amount(hourly_pay, code, rate)
            base_txt = f"日薪 {d_str} · 时薪 {h_str}（本月出勤 {workdays} 天）"
            self._lbl_salary_rate.setText(f"{base_txt}\n{rate_note}" if rate_note else base_txt)
        else:
            hint = "输入月薪（人民币）后自动按当前休息制度换算"
            self._lbl_salary_rate.setText(f"{hint} · {rate_note}" if rate_note else hint)

    def _on_use_preset_toggled(self, _checked: bool) -> None:
        self._sync_amount_box_mode()
        self._rebuild_item_list()

    def _on_mask_toggled(self, _checked: bool) -> None:
        if self._printed_record is not None:
            self._render_printed_receipt(animate=False)

    def _on_start_print(self) -> None:
        use_preset = self._chk_use_preset.isChecked()
        code = self._current_currency()
        rate = self._current_rate(code)
        if use_preset:
            daily_pay, hourly_pay, _workdays, _daily_hours = TimeCalculator.calc_salary_rates(self._config)
            show_amount = bool(daily_pay > 0.0)
            earned = 0.0
            if show_amount:
                st = self._tracker.get_live_stats()
                earned = min(daily_pay, (float(st["elapsed_seconds"]) / 3600.0) * hourly_pay)
        else:
            custom_amt = max(0.0, float(getattr(self._config, "custom_receipt_amount", 0.0) or 0.0))
            show_amount = bool(custom_amt > 0.0)
            earned = custom_amt if show_amount else 0.0
        rec = self._tracker.build_receipt_record(
            earned_money=earned,
            station_id=self._station_id,
            custom_items=self._custom_items,
            use_preset=use_preset,
            show_amount=show_amount,
            currency=code,
            exchange_rate=rate,
        )
        self._printed_record = rec
        ReceiptStore.add_record(self._cache_dir, rec)
        if self._history_dlg is not None and self._history_dlg.isVisible():
            self._history_dlg.refresh_list()
        self._preview_scroll.verticalScrollBar().setValue(0)
        self._render_printed_receipt(animate=True)

    def _render_printed_receipt(self, animate: bool) -> None:
        if self._printed_record is None:
            return
        full_img = render_receipt_image(
            self._printed_record,
            mask_amount=self._chk_mask.isChecked(),
            accent_color=self._accent,
            scale=2,
        )
        self._canvas.set_receipt_image(full_img, animate=animate)

    def _on_copy_clicked(self) -> None:
        if self._printed_record is None:
            if self._on_toast:
                self._on_toast("请先点击「开始打印」生成小票")
            return
        cb = QApplication.clipboard()
        if cb is not None:
            hd_img = render_receipt_image(
                self._printed_record,
                mask_amount=self._chk_mask.isChecked(),
                accent_color=self._accent,
                scale=2,
            )
            cb.setImage(_pil_to_qimage(hd_img))
            if self._on_toast:
                self._on_toast("已复制 2x 高清小票到剪贴板")

    def _on_open_history_clicked(self) -> None:
        if self._history_dlg is not None and self._history_dlg.isVisible():
            self._history_dlg.set_cache_dir(self._cache_dir)
            self._history_dlg.showNormal()
            self._history_dlg.raise_()
            self._history_dlg.activateWindow()
            return
        dlg = ReceiptHistoryDialog(
            cache_dir=self._cache_dir,
            theme_mode="light" if self._is_light else "dark",
            accent_color=self._accent,
            on_select_record=self._load_historical_record,
            on_toast=self._on_toast,
            width=360,
            parent=self,
        )
        dlg.finished.connect(lambda _res: setattr(self, "_history_dlg", None))
        self._history_dlg = dlg
        if self._on_position_window is not None:
            self._on_position_window(dlg, dlg.width(), dlg.height())
        else:
            dlg.move(self.x() + self.width() + 10, self.y())
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _load_historical_record(self, rec: Dict[str, Any]) -> None:
        self._printed_record = dict(rec)
        self._preview_scroll.verticalScrollBar().setValue(0)
        self._render_printed_receipt(animate=False)
        self.raise_()
        self.activateWindow()

    def _rebuild_item_list(self) -> None:
        while self._items_layout.count():
            it = self._items_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        row_bg = "#FFFFFF" if self._is_light else "#202028"
        border = "#E2E5EC" if self._is_light else "#2C2C36"
        pill_bg = "#ECEDF2" if self._is_light else "#2A2A35"
        pill_hover = "#DFE2EC" if self._is_light else "#353544"

        use_preset = self._chk_use_preset.isChecked()
        if use_preset:
            st = self._tracker.get_live_stats()
            base_rows = [
                ("今日状态", st["day_status"]),
                ("工作时长", _format_duration_cn(st["elapsed_seconds"])),
                ("键盘敲击", f"{st['key_count']:,} 次"),
                ("鼠标点击", f"{st['click_count']:,} 次"),
                ("Ctrl+C / V", f"{st['cv_count']:,} 次"),
                ("Ctrl+Z", f"{st['undo_count']:,} 次"),
                ("Backspace", f"{st['backspace_count']:,} 次"),
                ("Ctrl+S", f"{st['save_count']:,} 次"),
            ]

            for label, val in base_rows:
                row = QFrame(self._items_container)
                row.setStyleSheet(
                    f"QFrame {{ background-color: {row_bg}; border: 1px solid {border}; border-radius: 8px; }}"
                )
                rl = QHBoxLayout(row)
                rl.setContentsMargins(10, 6, 10, 6)
                lbl_k = QLabel(label, row)
                lbl_k.setFont(_ui_font(8))
                lbl_k.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
                lbl_v = QLabel(val, row)
                lbl_v.setFont(_ui_font(8, QFont.Weight.Bold))
                lbl_v.setStyleSheet(
                    f"color: {self._accent if label == '今日状态' else fg}; border: none; background: transparent;"
                )
                rl.addWidget(lbl_k)
                rl.addStretch(1)
                rl.addWidget(lbl_v)
                self._items_layout.addWidget(row)
        elif not self._custom_items:
            lbl_empty = QLabel("未启用预设，可直接打印空白小票或添加自定义类目", self._items_container)
            lbl_empty.setWordWrap(True)
            lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_empty.setFont(_ui_font(8))
            lbl_empty.setStyleSheet(f"color: {muted}; padding: 28px 10px; border: none; background: transparent;")
            self._items_layout.addWidget(lbl_empty)

        mini_btn_qss = (
            f"QPushButton {{ background-color: {pill_bg}; color: {fg}; border: none; border-radius: 5px; }}"
            f"QPushButton:hover {{ background-color: {pill_hover}; color: {self._accent}; }}"
        )
        for idx, item in enumerate(self._custom_items):
            row = QFrame(self._items_container)
            row.setStyleSheet(
                f"QFrame {{ background-color: {row_bg}; border: 1px solid {border}; border-radius: 8px; }}"
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 5, 8, 5)
            rl.setSpacing(4)

            lbl_n = QLabel(str(item["name"]), row)
            lbl_n.setFont(_ui_font(8, QFont.Weight.Bold))
            lbl_n.setStyleSheet(f"color: {fg}; border: none; background: transparent;")

            btn_minus = QPushButton("-", row)
            btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_minus.setFixedSize(20, 20)
            btn_minus.setStyleSheet(mini_btn_qss)
            btn_minus.clicked.connect(lambda _c=False, i=idx: self._adjust_custom_qty(i, -1))

            lbl_q = QLabel(f"x{int(item['qty'])}", row)
            lbl_q.setFont(_ui_font(8, QFont.Weight.Bold))
            lbl_q.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_q.setFixedWidth(28)
            lbl_q.setStyleSheet(f"color: {self._accent}; border: none; background: transparent;")

            btn_plus = QPushButton("+", row)
            btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_plus.setFixedSize(20, 20)
            btn_plus.setStyleSheet(mini_btn_qss)
            btn_plus.clicked.connect(lambda _c=False, i=idx: self._adjust_custom_qty(i, 1))

            btn_del = QPushButton("✕", row)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setFixedSize(20, 20)
            btn_del.setStyleSheet(mini_btn_qss)
            btn_del.clicked.connect(lambda _c=False, i=idx: self._remove_custom_item(i))

            rl.addWidget(lbl_n, 1)
            rl.addWidget(btn_minus)
            rl.addWidget(lbl_q)
            rl.addWidget(btn_plus)
            rl.addWidget(btn_del)
            self._items_layout.addWidget(row)

        self._items_layout.addStretch(1)

    def apply_theme(self, theme_mode: str, accent_color: str) -> None:
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        bg = "#F5F6F8" if self._is_light else "#151519"
        panel_bg = "#ECEEF3" if self._is_light else "#1B1B22"
        border = "#DCDFE6" if self._is_light else "#2C2C36"
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        input_bg = "#FFFFFF" if self._is_light else "#22222B"
        pill_bg = "#FFFFFF" if self._is_light else "#24242E"
        pill_hover = "#E2E4EC" if self._is_light else "#30303D"
        scroll_handle = "#C5C8D4" if self._is_light else "#3A3A46"
        acc_hover = QColor(accent_color).lighter(110).name()
        acc_press = QColor(accent_color).darker(115).name()

        self._card.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 16px; }}"
        )
        panel_qss = f"QFrame {{ background-color: {panel_bg}; border: 1px solid {border}; border-radius: 12px; }}"
        self._left_panel.setStyleSheet(panel_qss)
        self._right_panel.setStyleSheet(panel_qss)

        self._lbl_title.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self._lbl_left_head.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self._lbl_right_head.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self._lbl_add_cap.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
        self._salary_box.setStyleSheet(
            f"QFrame {{ background-color: {pill_bg}; border: 1px solid {border}; border-radius: 9px; }}"
        )
        self._lbl_yuan.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
        self._lbl_salary_rate.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
        self._edit_salary.setStyleSheet(
            f"QLineEdit {{ background-color: {input_bg}; color: {fg}; border: 1px solid {border}; border-radius: 7px; padding: 0px 8px; }}"
            f"QLineEdit:focus {{ border-color: {accent_color}; }}"
        )
        self._cmb_currency.apply_theme(self._is_light, accent_color)

        self._btn_min.set_light_mode(self._is_light)
        self._btn_min.set_accent_color(accent_color)
        self._btn_close.set_light_mode(self._is_light)
        self._btn_close.set_accent_color(accent_color)

        chk_qss = f"""
            QCheckBox {{ color: {muted}; spacing: 4px; background: transparent; border: none; }}
            QCheckBox::indicator {{
                width: 13px; height: 13px; border-radius: 4px;
                border: 1.5px solid {muted}; background-color: {input_bg};
            }}
            QCheckBox::indicator:checked {{
                border-color: {accent_color}; background-color: {accent_color};
            }}
        """
        self._chk_use_preset.setStyleSheet(chk_qss)
        self._chk_mask.setStyleSheet(chk_qss)
        self._btn_history.setStyleSheet(
            f"QPushButton {{ background-color: {pill_bg}; color: {muted}; border: 1px solid {border}; border-radius: 6px; padding: 0px 8px; }}"
            f"QPushButton:hover {{ background-color: {pill_hover}; color: {accent_color}; border-color: {accent_color}; }}"
        )
        self._edit_item_name.setStyleSheet(
            f"QLineEdit {{ background-color: {input_bg}; color: {fg}; border: 1px solid {border}; border-radius: 7px; padding: 0px 8px; }}"
            f"QLineEdit:focus {{ border-color: {accent_color}; }}"
        )
        self._btn_add_item.setStyleSheet(
            f"QPushButton {{ background-color: {pill_bg}; color: {fg}; border: 1px solid {border}; border-radius: 7px; }}"
            f"QPushButton:hover {{ background-color: {pill_hover}; border-color: {accent_color}; color: {accent_color}; }}"
        )
        primary_qss = (
            f"QPushButton {{ background-color: {accent_color}; color: #FFFFFF; border: none; border-radius: 9px; }}"
            f"QPushButton:hover {{ background-color: {acc_hover}; }}"
            f"QPushButton:pressed {{ background-color: {acc_press}; padding-top: 1px; }}"
        )
        self._btn_print.setStyleSheet(primary_qss)
        self._btn_copy.setStyleSheet(
            f"QPushButton {{ background-color: {pill_bg}; color: {fg}; border: 1px solid {border}; border-radius: 9px; }}"
            f"QPushButton:hover {{ background-color: {pill_hover}; border-color: {accent_color}; color: {accent_color}; }}"
        )
        scroll_qss = f"""
            QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
            QScrollBar:vertical {{ background: transparent; width: 5px; }}
            QScrollBar::handle:vertical {{ background: {scroll_handle}; border-radius: 2px; min-height: 24px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        """
        self._items_scroll.setStyleSheet(scroll_qss)
        self._items_scroll.viewport().setStyleSheet("background: transparent;")
        self._items_container.setStyleSheet("background: transparent;")
        self._preview_scroll.setStyleSheet(scroll_qss)
        self._preview_scroll.viewport().setStyleSheet("background: transparent;")
        self._preview_wrap.setStyleSheet("background: transparent;")

        self._rebuild_item_list()
        if self._printed_record is not None:
            self._render_printed_receipt(animate=False)
        if self._history_dlg is not None:
            try:
                self._history_dlg.apply_theme(theme_mode, accent_color)
            except RuntimeError:
                self._history_dlg = None
        self.update()

    def closeEvent(self, event) -> None:
        self._refresh_timer.stop()
        self._canvas.clear_resources()
        self._printed_record = None
        if self._history_dlg is not None:
            try:
                self._history_dlg.close()
            except Exception:
                pass
            self._history_dlg = None
        super().closeEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)


CashierReceiptDialog = WorkSummaryDialog
