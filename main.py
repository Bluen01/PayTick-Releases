import ctypes
import ctypes.wintypes
import json
import math
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import requests
from datetime import datetime, date
from typing import Callable


def _enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_enable_windows_dpi_awareness()
from PySide6.QtCore import (
    Qt,
    QObject,
    QTimer,
    QPoint,
    QPointF,
    QRectF,
    QTime,
    QThread,
    Signal,
    QSize,
    QEvent,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QBrush,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTimeEdit,
    QDoubleSpinBox,
    QSpinBox,
    QRadioButton,
    QCheckBox,
    QButtonGroup,
    QScrollArea,
    QSizePolicy,
    QFrame,
    QSystemTrayIcon,
    QMenu,
    QDialog,
    QFileDialog,
)

from core import (
    APP_VERSION,
    BASE_DIR,
    DATA_DIR,
    AppConfig,
    TimeCalculator,
    HolidayService,
    CacheManager,
    set_windows_autostart,
)
from widgets import (
    MAIN_WIDTH,
    SmoothProgressBar,
    VectorIconButton,
    CardFrame,
    CustomRestCalendarDialog,
    ThemedToolTipManager,
    CloseConfirmDialog,
    ToastPopup,
    UpdateDialog,
    FeedbackDialog,
    HolidayCalendarDialog,
)
from receipt import (
    LocalActivityTracker,
    WorkSummaryDialog,
    format_station_id,
)
from alarm import (
    AlarmStore,
    AlarmManagerDialog,
    AlarmAlertDialog,
    _WheelNumberColumn,
    _WheelTimePicker,
    _make_bell_pixmap,
)


APP_BRAND_NAME = "IdleMeter"
APP_BRAND_TITLE = "IdleMeter · 摸鱼小工具"
CURRENT_VERSION = "2.3.1"
GITHUB_OWNER = "Bluen01"
GITHUB_REPO = "PayTick-Releases"
PROXY_DOMAIN = "https://update.bluen01.ccwu.cc"
SILENT_UPDATE_DELAY_MS = 2000
SILENT_UPDATE_INTERVAL_MS = 4 * 60 * 60 * 1000

# 云端配置拉取与意见反馈接口配置
CLOUD_API_DOMAIN = "https://api.bluen01.ccwu.cc"
CLOUD_FETCH_INTERVAL_MS = 10 * 1000
FEEDBACK_COOLDOWN_SEC = 30
EXE_DIR = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else BASE_DIR
MESSAGES_CACHE_FILE = os.path.join(DATA_DIR, "messages_cache.json")


def _ensure_spin_arrow_icons(color_hex: str) -> tuple[str, str]:
    """生成带圆角的上下三角形微调箭头图标，供 QSS url(...) 使用。"""
    tag = color_hex.lstrip("#")
    tmp_dir = tempfile.gettempdir()
    up_path = os.path.join(tmp_dir, f"moyu_spin_up_{tag}.png")
    down_path = os.path.join(tmp_dir, f"moyu_spin_down_{tag}.png")

    for path, points in (
        (up_path, [QPointF(12.0, 4.5), QPointF(5.5, 13.5), QPointF(18.5, 13.5)]),
        (down_path, [QPointF(5.5, 4.5), QPointF(18.5, 4.5), QPointF(12.0, 13.5)]),
    ):
        if not os.path.exists(path):
            img = QImage(24, 18, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            color = QColor(color_hex)
            p.setPen(QPen(color, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(QBrush(color))
            p.drawPolygon(QPolygonF(points))
            p.end()
            img.save(path, "PNG")

    return up_path.replace("\\", "/"), down_path.replace("\\", "/")


MORNING_QUOTES = [
    "☕ 咖啡还没喝，灵魂未上线",
    "💧 早安打工人，先喝口水润润",
    "🚽 带薪晨间如厕，开启美好一天",
    "🐟 上午不摸鱼，下午没精神",
    "👀 刚开机，先让大脑预热十分钟",
    "🌿 伸个懒腰，别让颈椎太早抗议",
    "💸 别急，今天的工资正在慢慢到账",
    "🪑 坐太久了，去茶水间巡视一圈",
    "🍱 人生终极难题：中午吃什么？",
    "⏳ 撑住，离午休干饭不远了",
]

AFTERNOON_QUOTES = [
    "😴 午后犯困是人类的出厂设置",
    "🧋 下午茶时间，点杯快乐水续命？",
    "🔋 电量低于 20%，正在后台充电",
    "👀 盯屏幕太久了，眺望下窗外吧",
    "🎧 戴上耳机，进入沉浸式摸鱼结界",
    "🚶 起来走两步，别和椅子融为一体",
    "🧠 大脑内存已满，建议放空两分钟",
    "🚽 下午茶消化完毕，带薪如厕去",
    "🌤️ 看看窗外，云朵都在自由飘荡",
    "🐟 稳住，下午的每一秒都在白嫖",
]

LAST_30M_QUOTES = [
    "📦 别开新任务了，准备收尾吧",
    "🧹 清理桌面，进入下班倒计时状态",
    "🚽 下班前最后一趟带薪厕所，冲！",
    "🎒 背包已就位，灵魂正在提前撤离",
    "👀 频繁看表，是下班前的标准动作",
    "🌅 夕阳已上线，自由即将到账",
]

LAST_5M_QUOTES = [
    "⚡ 引擎预热中，随时准备弹射起步",
    "🔓 自由倒计时，准备关闭所有窗口",
    "🏃 脚尖已朝向门口，读秒开始！",
    "🎉 今日搬砖圆满结束，准备开溜！",
]

SALARY_TIER_UNDER_3K = [
    "💸 上班还得倒贴？你到底在图什么？",
    "🙏 老板，我这叫来公司体验生活",
    "🍃 这点钱，多呼吸一口都是我亏了",
    "🪑 坐着不动，已经是对公司最大的仁慈",
    "💧 顺便接两杯水，勉强回个车费本",
    "🔋 薪资低电量模式：仅维持基础呼吸",
    "🐢 别催，这个价位只支持慢动作模式",
    "🔌 手机充满电再走，不然今天白干了",
    "🐟 摸鱼不是偷懒，是合理的成本止损",
    "🎭 老板画的饼，我已经吃撑了",
]

SALARY_TIER_3K_TO_10K = [
    "🛑 月薪几千块，你玩什么命啊！",
    "💼 拿多少钱办多少事，多一分算我输",
    "⏳ 准点下班是底线，加班是不可能的",
    "☕ 咖啡喝到位，工作全靠演技撑",
    "🐟 适当摸鱼，是对微薄薪水的基本尊重",
    "🧠 复杂问题别问我，不在薪资覆盖范围",
    "📉 情绪稳定，全靠把预期降到最低",
    "🚽 每天三趟带薪厕所，夺回定价权",
    "🛌 精神内耗？不存在的，又没给精神损失费",
    "🏃 到点就撤，多待一秒都是对自由的背叛",
]

SALARY_TIER_10K_TO_20K = [
    "😎 装装样子稍微努力下，很给面子了",
    "🎩 拿这份薪水，总得演得像个精英",
    "⌨️ 键盘敲得响一点，情绪价值拉满",
    "⚖️ 劳逸结合，优雅地完成 KPI",
    "🍵 喝口好茶，保持职场体面与松弛感",
    "📈 稍微出点力，对得起银行卡短信就行",
    "🎯 精准摸鱼，既要拿高薪也要保发际线",
    "🤝 老板客气，我也就顺手把活干了吧",
    "🧘 遇事不慌，这个价位包含情绪管理",
    "✨ 表面岁月静好，其实已高效搞定",
]

SALARY_TIER_OVER_20K = [
    "🔥 打工人不奋斗，什么时候奋斗？",
    "💰 只要钱给够，公司就是我第二个家",
    "🚀 哪里有需求，哪里就有我的身影",
    "⚡ 每一秒都在爆金币，根本停不下来",
    "🦁 老板说往东，我绝不往西看一眼",
    "🏆 熬的不是夜，是通往财富自由的阶梯",
    "💎 钞能力充能完毕，今日战斗力爆表",
    "🦾 谁说我摸鱼？我这叫战略性思考",
    "🌟 努力不一定成功，但高薪是真的香",
    "👑 扶我起来，我还能再为公司创收！",
]

GREEN_ACCENT = "#10B981"
ORANGE_ACCENT = "#FF6B00"
INVALID_RED = "#EF4444"


def get_source_han_font(size_pt: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    """
    统一使用思源黑体 (Source Han Sans CN)
    """
    font = QFont("Source Han Sans CN", size_pt, weight)
    font.setFamilies(["Source Han Sans CN", "思源黑体 CN", "Source Han Sans SC", "思源黑体", "Noto Sans SC", "SimHei"])
    return font


class HolidayFetchWorker(QThread):
    finished_signal = Signal(int, dict, bool)

    def __init__(self, year: int, parent=None):
        super().__init__(parent)
        self.year = year

    def run(self) -> None:
        raw_data, is_online = HolidayService.fetch_year_raw_online(self.year)
        self.finished_signal.emit(self.year, raw_data, is_online)


def _parse_version_tuple(ver_str: str) -> tuple[int, ...]:
    cleaned = str(ver_str or "").strip().lstrip("vV")
    parts: list[int] = []
    for seg in cleaned.split("."):
        seg = seg.strip()
        if seg.isdigit():
            parts.append(int(seg))
        else:
            m = re.match(r"(\d+)", seg)
            if m:
                parts.append(int(m.group(1)))
    return tuple(parts) if parts else (0,)


def _build_latest_release_url() -> str:
    return f"{PROXY_DOMAIN}/api/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"


def _fetch_latest_release_info(timeout_sec: int = 8) -> dict:
    if "【" in GITHUB_OWNER or "【" in GITHUB_REPO:
        raise ValueError("请先配置 GITHUB_OWNER 与 GITHUB_REPO")
    api_url = _build_latest_release_url()
    headers = {
        "User-Agent": f"IdleMeter/{CURRENT_VERSION}",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }
    resp = requests.get(api_url, headers=headers, timeout=timeout_sec)
    if resp.status_code != 200:
        raise RuntimeError(f"检测更新失败 (HTTP {resp.status_code})")
    data = resp.json()
    tag_name = str(data.get("tag_name", "")).strip()
    latest_ver = tag_name.lstrip("vV")
    if not latest_ver:
        raise RuntimeError("未获取到有效版本号")
    assets = data.get("assets") or []
    if not assets or not assets[0].get("browser_download_url"):
        raise RuntimeError("当前 Release 未包含可下载安装包")
    raw_url = str(assets[0]["browser_download_url"])
    return {
        "latest_version": latest_ver,
        "changelog": str(data.get("body") or ""),
        "download_url": _rewrite_download_url(raw_url),
    }


def _rewrite_download_url(raw_url: str) -> str:
    if raw_url.startswith("https://github.com"):
        return f"{PROXY_DOMAIN}/dl" + raw_url[len("https://github.com"):]
    return raw_url


def _cleanup_update_artifacts() -> None:
    """启动时自动清理同目录下残留的 update_temp.exe 与 install_update.bat。"""
    dirs_to_check = {os.path.dirname(os.path.abspath(sys.executable)), BASE_DIR}
    for folder in dirs_to_check:
        if not folder or not os.path.isdir(folder):
            continue
        for fname in ("update_temp.exe", "install_update.bat"):
            fpath = os.path.join(folder, fname)
            if os.path.exists(fpath):
                try:
                    os.remove(fpath)
                except Exception:
                    pass


class UpdateCheckWorker(QThread):
    """后台异步检测 GitHub Releases 最新版本（经由 Cloudflare Worker 代理）。"""

    finished_signal = Signal(dict)
    error_signal = Signal(str)

    def run(self) -> None:
        try:
            info = _fetch_latest_release_info(timeout_sec=8)
            self.finished_signal.emit(info)
        except ValueError as exc:
            self.error_signal.emit(str(exc))
        except RuntimeError as exc:
            self.error_signal.emit(str(exc))
        except Exception as exc:
            self.error_signal.emit(f"网络请求失败：{exc}")


class UpdateDownloadWorker(QThread):
    """流式下载更新包至运行目录 update_temp.exe。"""

    progress_signal = Signal(int, str)
    finished_signal = Signal(str)
    error_signal = Signal(str)

    def __init__(self, url: str, dest_path: str, parent=None):
        super().__init__(parent)
        self.url = url
        self.dest_path = dest_path

    def run(self) -> None:
        try:
            with requests.get(self.url, stream=True, timeout=20) as resp:
                if resp.status_code != 200:
                    self.error_signal.emit(f"下载失败 (HTTP {resp.status_code})")
                    return
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                with open(self.dest_path, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = int(downloaded * 100 / total)
                            mb_done = downloaded / (1024 * 1024)
                            mb_total = total / (1024 * 1024)
                            self.progress_signal.emit(pct, f"已下载 {mb_done:.1f} MB / {mb_total:.1f} MB ({pct}%)")
                        else:
                            mb_done = downloaded / (1024 * 1024)
                            self.progress_signal.emit(50, f"已下载 {mb_done:.1f} MB...")
            self.finished_signal.emit(self.dest_path)
        except Exception as exc:
            self.error_signal.emit(f"下载出错：{exc}")


def _load_messages_cache() -> dict:
    """读取本地 messages_cache.json；若不存在或损坏，则关闭云端开关回退本地文案。"""
    if os.path.exists(MESSAGES_CACHE_FILE):
        try:
            with open(MESSAGES_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"top_enabled": False, "salary_enabled": False}


def _save_messages_cache(data: dict) -> None:
    try:
        merged = dict(data) if isinstance(data, dict) else {}
        if "chat_messages" not in merged and os.path.exists(MESSAGES_CACHE_FILE):
            try:
                with open(MESSAGES_CACHE_FILE, "r", encoding="utf-8") as rf:
                    existing = json.load(rf)
                if isinstance(existing, dict) and isinstance(existing.get("chat_messages"), dict):
                    merged["chat_messages"] = existing["chat_messages"]
            except Exception:
                pass
        with open(MESSAGES_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


class CloudConfigBridge(QObject):
    """独立后台守护线程拉取云端配置并附带临时账号在线心跳，通过 Qt 信号安全通知主线程。"""

    config_ready = Signal(dict)

    def __init__(self, client_id: str, device_id: str, parent=None):
        super().__init__(parent)
        self._client_id = client_id
        self._device_id = device_id
        self._running = True
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._running = False
        self._stop_event.set()

    def _fetch_once(self) -> None:
        if not self._running:
            return
        url = f"{CLOUD_API_DOMAIN}/api/messages"
        params = {
            "cid": self._client_id,
            "did": self._device_id,
            "ver": CURRENT_VERSION,
            "os": platform.system(),
            "t": int(time.time() * 1000),
        }
        headers = {
            "User-Agent": f"IdleMeter/{CURRENT_VERSION}",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Connection": "close",
        }
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=4)
            if not self._running:
                return
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict):
                    _save_messages_cache(data)
                    if self._running:
                        self.config_ready.emit(data)
        except Exception:
            pass

    def start_polling(self, interval_sec: float = 15.0) -> None:
        """启动即刻执行首轮拉取，之后每 interval_sec 秒轮询一次。"""
        def _loop() -> None:
            while self._running:
                self._fetch_once()
                if self._stop_event.wait(interval_sec):
                    break

        threading.Thread(target=_loop, daemon=True).start()

    def fetch_async(self) -> None:
        if not self._running:
            return
        threading.Thread(target=self._fetch_once, daemon=True).start()


class FeedbackSubmitWorker(QThread):
    """后台线程提交用户反馈。"""

    success_signal = Signal()
    error_signal = Signal(str)

    def __init__(self, content: str, contact: str, device_id: str, parent=None):
        super().__init__(parent)
        self.content = content
        self.contact = contact
        self.device_id = device_id

    def run(self) -> None:
        url = f"{CLOUD_API_DOMAIN}/api/feedback"
        headers = {
            "User-Agent": f"IdleMeter/{CURRENT_VERSION}",
            "Content-Type": "application/json",
        }
        payload = {
            "content": self.content,
            "contact": self.contact,
            "device_id": self.device_id,
            "version": CURRENT_VERSION,
            "os": platform.platform(),
        }
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=8)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and data.get("ok") is True:
                    self.success_signal.emit()
                    return
            self.error_signal.emit(f"提交失败 ({resp.status_code})，请稍后重试")
        except Exception as exc:
            self.error_signal.emit(f"网络异常：{exc}")


class UpdateBadgeButton(QPushButton):
    """支持在右上角绘制醒目小红点徽标的按钮。"""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._has_badge = False

    def set_badge(self, visible: bool) -> None:
        if self._has_badge != visible:
            self._has_badge = visible
            self.update()

    def has_badge(self) -> bool:
        return self._has_badge

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._has_badge:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#EF4444"))
            painter.drawEllipse(self.width() - 8, 2, 6, 6)


class SilentUpdateBridge(QObject):
    """后台守护线程静默检测更新（超时 5 秒，异常静默忽略，信号投递至主线程）。"""

    update_found = Signal(dict)
    no_update_found = Signal()

    def check_async(self) -> None:
        def _worker() -> None:
            try:
                info = _fetch_latest_release_info(timeout_sec=5)
                if _parse_version_tuple(info["latest_version"]) > _parse_version_tuple(CURRENT_VERSION):
                    self.update_found.emit(info)
                else:
                    self.no_update_found.emit()
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()


def _parse_hex_rgb(hex_color: str, fallback: tuple[int, int, int] = (245, 158, 11)) -> tuple[int, int, int]:
    s = str(hex_color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        try:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        except Exception:
            pass
    return fallback


def generate_app_icon(accent_hex: str, size: int = 64):
    """【方案 A：纯净白底 · IM 律动三柱】动态矢量应用图标（Pillow 4× 超采样 + LANCZOS 抗锯齿渲染）。"""
    from PIL import Image, ImageDraw

    out_size = max(16, int(size))
    scale = 4
    S = out_size * scale
    nearest_filter = Image.Resampling.NEAREST if hasattr(Image, "Resampling") else Image.NEAREST
    lanczos_filter = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # 1. 纯净亮白超椭圆底座（Squircle）：四周留 4% 透明安全边距，圆角半径约 24%
    margin = max(1, round(S * 0.04))
    x0, y0 = margin, margin
    x1, y1 = S - margin - 1, S - margin - 1
    bw = float(x1 - x0)
    bh = float(y1 - y0)
    radius = round(S * 0.24)

    # 微垂直渐变：顶部 #FFFFFF -> 底部 #F8FAFC
    grad_col = Image.new("RGBA", (1, S), (0, 0, 0, 0))
    gpix = grad_col.load()
    span_y = max(1.0, float(y1 - y0))
    for y in range(S):
        t = max(0.0, min(1.0, (y - y0) / span_y))
        r = round(255 + (248 - 255) * t)
        g = round(255 + (250 - 255) * t)
        b = round(255 + (252 - 255) * t)
        gpix[0, y] = (r, g, b, 255)
    grad_bg = grad_col.resize((S, S), nearest_filter)

    squircle_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(squircle_mask).rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=255)
    canvas.paste(grad_bg, (0, 0), squircle_mask)

    draw = ImageDraw.Draw(canvas, "RGBA")
    # 1px 按比例极细高质感描边 #E2E8F0（确保在纯白 Win11 任务栏上边界分明）
    stroke_w = max(3, round(S * 0.016))
    draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius,
        outline=(226, 232, 240, 255),
        width=stroke_w,
    )

    # 2. IM 律动三柱几何图形（居中对齐，两端全圆角胶囊端头，纯净零多余装饰）
    bar_w = bw * 0.13
    gap = bw * 0.09
    total_w = 3.0 * bar_w + 2.0 * gap
    start_x = (S - total_w) / 2.0
    pill_r = bar_w / 2.0

    # 第 1 根立柱（I，左侧）：高度约 52%，垂直居中，深邃石板灰 #1E293B
    h1 = bh * 0.52
    top1 = (S - h1) / 2.0
    bot1 = top1 + h1
    b1_x0 = start_x
    b1_x1 = b1_x0 + bar_w
    draw.rounded_rectangle(
        [b1_x0, top1, b1_x1, bot1],
        radius=pill_r,
        fill=(30, 41, 59, 255),
    )

    ar, ag, ab = _parse_hex_rgb(accent_hex)

    # 第 2 根立柱（M 左峰，中间）：高度约 38%，与第 1 根立柱底部对齐，填充当前主题强调色
    h2 = bh * 0.38
    bot2 = bot1
    top2 = bot2 - h2
    b2_x0 = b1_x1 + gap
    b2_x1 = b2_x0 + bar_w
    draw.rounded_rectangle(
        [b2_x0, top2, b2_x1, bot2],
        radius=pill_r,
        fill=(ar, ag, ab, 255),
    )

    # 第 3 根立柱（M 右峰，右侧）：高度约 45%，底部对齐，强调色叠加轻微明度过渡增加通透层次感
    h3 = bh * 0.45
    bot3 = bot1
    top3 = bot3 - h3
    b3_x0 = b2_x1 + gap
    b3_x1 = b3_x0 + bar_w
    top_r = min(255, round(ar + (255 - ar) * 0.16))
    top_g = min(255, round(ag + (255 - ag) * 0.16))
    top_b = min(255, round(ab + (255 - ab) * 0.16))

    bar3_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(bar3_mask).rounded_rectangle([b3_x0, top3, b3_x1, bot3], radius=pill_r, fill=255)
    bar3_col = Image.new("RGBA", (1, S), (0, 0, 0, 0))
    b3pix = bar3_col.load()
    span3 = max(1.0, float(bot3 - top3))
    for y in range(max(0, int(top3) - 1), min(S, int(bot3) + 2)):
        t = max(0.0, min(1.0, (y - top3) / span3))
        cr = round(top_r + (ar - top_r) * t)
        cg = round(top_g + (ag - top_g) * t)
        cb = round(top_b + (ab - top_b) * t)
        b3pix[0, y] = (cr, cg, cb, 255)
    bar3_grad = bar3_col.resize((S, S), nearest_filter)
    canvas.paste(bar3_grad, (0, 0), bar3_mask)

    return canvas.resize((out_size, out_size), lanczos_filter)


def _pil_rgba_to_qpixmap(pil_img, device_pixel_ratio: float = 1.0) -> QPixmap:
    rgba = pil_img.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()
    pm = QPixmap.fromImage(qimg)
    if device_pixel_ratio > 1.0:
        pm.setDevicePixelRatio(device_pixel_ratio)
    return pm


def _build_app_qicon(accent_hex: str, sizes: tuple[int, ...] = (16, 32, 64)) -> QIcon:
    """生成包含 16x16 / 32x32 / 64x64 多分辨率位图的动态矢量 QIcon，适配托盘、任务栏与窗口标题栏。"""
    qicon = QIcon()
    for sz in sizes:
        qicon.addPixmap(_pil_rgba_to_qpixmap(generate_app_icon(accent_hex, size=sz)))
    return qicon


def _build_app_qpixmap(accent_hex: str, size: int = 64, hidpi: bool = True) -> QPixmap:
    """生成用于标题栏 / 关于弹窗名片的高清 QPixmap。"""
    if hidpi:
        return _pil_rgba_to_qpixmap(generate_app_icon(accent_hex, size=size * 2), device_pixel_ratio=2.0)
    return _pil_rgba_to_qpixmap(generate_app_icon(accent_hex, size=size))


def _make_tool_vector_icon(kind: str, color_hex: str) -> QIcon:
    """绘制简约单色矢量线条图标（16x16 @2x）：支持 ocr / picker / wifi / globe。"""
    pm = QPixmap(32, 32)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(color_hex)
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "ocr":
        # 简约扫描四角框 + 内部文字线条
        c = 3.0
        # 左上
        p.drawLine(QPointF(2.4, 2.4 + c), QPointF(2.4, 2.4))
        p.drawLine(QPointF(2.4, 2.4), QPointF(2.4 + c, 2.4))
        # 右上
        p.drawLine(QPointF(13.6 - c, 2.4), QPointF(13.6, 2.4))
        p.drawLine(QPointF(13.6, 2.4), QPointF(13.6, 2.4 + c))
        # 左下
        p.drawLine(QPointF(2.4, 13.6 - c), QPointF(2.4, 13.6))
        p.drawLine(QPointF(2.4, 13.6), QPointF(2.4 + c, 13.6))
        # 右下
        p.drawLine(QPointF(13.6 - c, 13.6), QPointF(13.6, 13.6))
        p.drawLine(QPointF(13.6, 13.6), QPointF(13.6, 13.6 - c))
        # 内部两行极简文字线
        p.drawLine(QPointF(5.0, 6.6), QPointF(11.0, 6.6))
        p.drawLine(QPointF(5.0, 9.6), QPointF(9.2, 9.6))
    elif kind == "picker":
        # 简约取色准星圆环 + 中心采样点
        p.drawEllipse(QRectF(3.5, 3.5, 9.0, 9.0))
        p.drawLine(QPointF(8.0, 1.8), QPointF(8.0, 3.5))
        p.drawLine(QPointF(8.0, 12.5), QPointF(8.0, 14.2))
        p.drawLine(QPointF(1.8, 8.0), QPointF(3.5, 8.0))
        p.drawLine(QPointF(12.5, 8.0), QPointF(14.2, 8.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(8.0, 8.0), 1.4, 1.4)
    elif kind == "wifi":
        # 简约 Wi-Fi 三重扇形信号弧 + 底部圆点
        p.drawArc(QRectF(1.6, 3.6, 12.8, 12.8), 45 * 16, 90 * 16)
        p.drawArc(QRectF(3.8, 5.8, 8.4, 8.4), 45 * 16, 90 * 16)
        p.drawArc(QRectF(5.9, 8.0, 4.2, 4.2), 45 * 16, 90 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(8.0, 12.6), 1.1, 1.1)
    elif kind == "globe":
        # 简约互联网经纬球体
        p.drawEllipse(QRectF(2.2, 2.2, 11.6, 11.6))
        p.drawEllipse(QRectF(5.4, 2.2, 5.2, 11.6))
        p.drawLine(QPointF(2.4, 8.0), QPointF(13.6, 8.0))
        thin_pen = QPen(col, 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(thin_pen)
        p.drawLine(QPointF(3.6, 5.1), QPointF(12.4, 5.1))
        p.drawLine(QPointF(3.6, 10.9), QPointF(12.4, 10.9))
    elif kind == "emoji":
        # 简约笑脸表情图标
        p.drawEllipse(QRectF(2.2, 2.2, 11.6, 11.6))
        p.drawArc(QRectF(5.0, 6.2, 6.0, 5.0), 205 * 16, 130 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(6.0, 6.8), 0.9, 0.9)
        p.drawEllipse(QPointF(10.0, 6.8), 0.9, 0.9)
    elif kind == "folder":
        # 简约文件夹图标
        p.drawRoundedRect(QRectF(2.0, 4.6, 12.0, 8.8), 1.6, 1.6)
        p.drawLine(QPointF(2.4, 4.6), QPointF(3.4, 2.8))
        p.drawLine(QPointF(3.4, 2.8), QPointF(6.8, 2.8))
        p.drawLine(QPointF(6.8, 2.8), QPointF(8.0, 4.6))
    elif kind == "scissors":
        # 简约截图剪刀图标
        p.drawEllipse(QRectF(2.2, 9.6, 3.6, 3.6))
        p.drawEllipse(QRectF(2.2, 2.8, 3.6, 3.6))
        p.drawLine(QPointF(5.4, 5.5), QPointF(13.4, 11.8))
        p.drawLine(QPointF(5.4, 10.5), QPointF(13.4, 4.2))
    elif kind == "voice_wave":
        # 简约声波图标
        p.drawArc(QRectF(3.2, 5.0, 6.0, 6.0), -45 * 16, 90 * 16)
        p.drawArc(QRectF(1.2, 3.0, 10.0, 10.0), -45 * 16, 90 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(4.2, 8.0), 1.1, 1.1)
    elif kind == "gear":
        # 简约齿轮图标（自定义隧道高级配置）
        p.drawEllipse(QRectF(5.2, 5.2, 5.6, 5.6))
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            x1 = 8.0 + math.cos(rad) * 4.4
            y1 = 8.0 + math.sin(rad) * 4.4
            x2 = 8.0 + math.cos(rad) * 6.0
            y2 = 8.0 + math.sin(rad) * 6.0
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    elif kind == "popout_window":
        # 精致外弹独立窗口图标（类似 ⧉ 外弹窗口）
        p.drawRoundedRect(QRectF(2.2, 4.6, 8.8, 9.0), 1.8, 1.8)
        p.drawLine(QPointF(2.2, 7.2), QPointF(11.0, 7.2))
        p.drawLine(QPointF(8.6, 2.4), QPointF(13.6, 2.4))
        p.drawLine(QPointF(13.6, 2.4), QPointF(13.6, 7.4))
        p.drawLine(QPointF(8.4, 7.6), QPointF(13.4, 2.6))
    elif kind == "clock_off":
        # 下班倒计时极简时钟图标
        p.drawEllipse(QRectF(2.2, 2.2, 11.6, 11.6))
        p.drawLine(QPointF(8.0, 5.0), QPointF(8.0, 8.2))
        p.drawLine(QPointF(8.0, 8.2), QPointF(10.6, 9.6))
    elif kind == "weekend_sun":
        # 周末/休假极简太阳图标
        p.drawEllipse(QRectF(5.0, 5.0, 6.0, 6.0))
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            p.drawLine(
                QPointF(8.0 + math.cos(rad) * 4.5, 8.0 + math.sin(rad) * 4.5),
                QPointF(8.0 + math.cos(rad) * 6.1, 8.0 + math.sin(rad) * 6.1),
            )
    elif kind == "payday_coin":
        # 发薪日极简金币 ¥ 图标
        p.drawEllipse(QRectF(2.2, 2.2, 11.6, 11.6))
        p.drawLine(QPointF(6.0, 5.2), QPointF(8.0, 7.8))
        p.drawLine(QPointF(10.0, 5.2), QPointF(8.0, 7.8))
        p.drawLine(QPointF(8.0, 7.8), QPointF(8.0, 11.4))
        p.drawLine(QPointF(5.8, 8.4), QPointF(10.2, 8.4))
        p.drawLine(QPointF(6.2, 10.1), QPointF(9.8, 10.1))

    p.end()
    return QIcon(pm)


class GlobalButtonPressFeedbackFilter(QObject):
    """全局按钮按压态微动效过滤器：统一监听全站按钮鼠标按下/松开，触发图标微缩与按压态刷新。"""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        et = event.type()
        if et == QEvent.Type.MouseButtonPress and isinstance(watched, QPushButton):
            try:
                if getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton and watched.isEnabled():
                    watched.setProperty("_im_pressed", True)
                    ico = watched.icon()
                    if ico is not None and not ico.isNull():
                        orig_sz = watched.property("_im_orig_icon_sz")
                        if orig_sz is None:
                            orig_sz = watched.iconSize()
                            watched.setProperty("_im_orig_icon_sz", orig_sz)
                        if isinstance(orig_sz, QSize) and orig_sz.width() > 6:
                            watched.setIconSize(QSize(max(6, orig_sz.width() - 1), max(6, orig_sz.height() - 1)))
                    watched.update()
            except RuntimeError:
                pass
        elif et in (QEvent.Type.MouseButtonRelease, QEvent.Type.Leave) and isinstance(watched, QPushButton):
            try:
                if watched.property("_im_pressed"):
                    watched.setProperty("_im_pressed", False)
                    orig_sz = watched.property("_im_orig_icon_sz")
                    if isinstance(orig_sz, QSize) and orig_sz.width() > 0:
                        watched.setIconSize(orig_sz)
                    watched.update()
            except RuntimeError:
                pass
        return super().eventFilter(watched, event)


class HamburgerMenuButton(QPushButton):
    """版本号右侧三条圆头横线菜单按钮（QPainter RoundCap + 5px 右上角小红点）。"""

    def __init__(self, parent=None, accent_color: str = "#FF6B00"):
        super().__init__("", parent)
        self.setFixedSize(24, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._accent = QColor(accent_color)
        self._line_color = QColor("#8B8C98")
        self._hover_bg = QColor("#232329")
        self._hovered = False
        self._has_badge = False

    def set_theme_colors(self, line_hex: str, accent_hex: str, hover_bg_hex: str) -> None:
        self._line_color = QColor(line_hex)
        self._accent = QColor(accent_hex)
        self._hover_bg = QColor(hover_bg_hex)
        self.update()

    def set_badge(self, visible: bool) -> None:
        if self._has_badge != bool(visible):
            self._has_badge = bool(visible)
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
        pressed = self.isDown()
        if pressed:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._hover_bg.darker(112))
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 6.0, 6.0)
        elif self._hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._hover_bg)
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 6.0, 6.0)

        if pressed:
            cx, cy = self.width() / 2.0, self.height() / 2.0
            p.translate(cx, cy + 0.6)
            p.scale(0.92, 0.92)
            p.translate(-cx, -cy)

        color = self._accent if (self._hovered or pressed) else self._line_color
        pen = QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for y in (6.5, 11.0, 15.5):
            p.drawLine(QPointF(5.5, y), QPointF(18.5, y))

        if self._has_badge:
            p.resetTransform()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FF3B30"))
            p.drawEllipse(QRectF(self.width() - 7.5, 1.5, 6.5, 6.5))
        p.end()


class ChangelogHoverCard(QFrame):
    """版本号旁侧边更新日志悬浮预览卡片（支持鼠标滚轮滚动，随主题自适应）。"""

    DEFAULT_CHANGELOG_TEXT = (
        "• 界面精修：顶部栏紧凑布局、时间日期居中排布、底部滚动状态栏；\n"
        "• 连接手机：支持局域网与公网跨网互传、右键复制网址及代理/TUN前置检测；\n"
        "• 文件快传：拖入文件或文件夹生成单次有效高速直链（15分钟自动过期）；\n"
        "• 效率工具：内置 6 线程分片下载、剪贴板历史、截图识字与屏幕取色。"
    )

    hovered_changed = Signal(bool)

    def __init__(self, version: str, changelog: str, theme_mode: str, accent_color: str, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._is_light = theme_mode == "light"
        self.setFixedSize(244, 188)

        bg = "#F5F6F8" if self._is_light else "#1E1E24"
        border = "#DCDFE6" if self._is_light else "#2E2E38"
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        scroll_handle = "#C5C8D4" if self._is_light else "#3A3A46"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame(self)
        card.setStyleSheet(f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 10px; }}")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 10, 10)
        cl.setSpacing(6)

        title = QLabel(f"更新日志 · v{version}", card)
        title.setFont(get_source_han_font(9, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {accent_color}; border: none;")
        cl.addWidget(title)

        scroll = QScrollArea(card)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            f"""
            QScrollArea {{ background: transparent; border: none; }}
            QScrollArea > QWidget > QWidget {{ background: transparent; }}
            QScrollBar:vertical {{ background: transparent; width: 4px; margin: 0px; }}
            QScrollBar::handle:vertical {{ background: {scroll_handle}; min-height: 20px; border-radius: 2px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
            """
        )
        body_text = (changelog or "").strip() or self.DEFAULT_CHANGELOG_TEXT
        body = QLabel(body_text, scroll)
        body.setFont(get_source_han_font(8))
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        body.setStyleSheet(f"color: {fg if not self._is_light else muted}; border: none; background: transparent;")
        scroll.setWidget(body)
        cl.addWidget(scroll, 1)

        outer.addWidget(card)

    def enterEvent(self, event) -> None:
        self.hovered_changed.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.hovered_changed.emit(False)
        super().leaveEvent(event)


class _MenuItemButton(QPushButton):
    """下拉菜单文字项按钮：支持在文字本身右上角紧贴绘制精致小红点。"""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self._has_badge = False

    def set_badge(self, visible: bool) -> None:
        if self._has_badge != bool(visible):
            self._has_badge = bool(visible)
            self.update()

    def badge_rect(self) -> QRectF:
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self.text())
        text_h = fm.height()
        dot_size = 6.5
        dot_x = min(self.width() - dot_size - 4.0, 12.0 + text_w + 2.5)
        dot_y = max(2.0, (self.height() - text_h) / 2.0 - 2.0)
        return QRectF(dot_x, dot_y, dot_size, dot_size)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._has_badge:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FF3B30"))
            p.drawEllipse(self.badge_rect())
            p.end()


class VersionMenuPopup(QFrame):
    """版本号菜单下拉浮动框（随系统主题自适应，失焦自动关闭，支持菜单文字右上角独立红点）。"""

    action_triggered = Signal(str)

    def __init__(
        self,
        theme_mode: str,
        accent_color: str,
        changelog_ver: str = "",
        changelog_text: str = "",
        has_update: bool = False,
        has_feedback_msg: bool = False,
        parent=None,
    ):
        super().__init__(
            parent,
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        self._theme_mode = theme_mode
        self._item_btns: dict[str, _MenuItemButton] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(2)

        text_fg = "#1D1E22" if self._is_light else "#F5F5F7"
        hover_bg = "#ECEDF2" if self._is_light else "#2A2A34"
        press_bg = "#DCE0EA" if self._is_light else "#343442"
        item_qss = f"""
            QPushButton {{
                background: transparent;
                color: {text_fg};
                border: none;
                border-radius: 6px;
                padding: 6px 12px;
                text-align: left;
            }}
            QPushButton:hover {{
                background-color: {hover_bg};
                color: {accent_color};
            }}
            QPushButton:pressed {{
                background-color: {press_bg};
                color: {accent_color};
                padding-top: 7px;
            }}
        """

        for key, label in (
            ("feedback", "反馈"),
            ("update", "版本更新"),
            ("download_link", "下载链接"),
            ("cache", "缓存文件"),
            ("about", "关于"),
        ):
            btn = _MenuItemButton(label, self)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFont(get_source_han_font(9))
            btn.setMinimumWidth(104)
            btn.setStyleSheet(item_qss)
            btn.clicked.connect(lambda checked=False, k=key: self._on_item_clicked(k))
            self._item_btns[key] = btn
            layout.addWidget(btn)

        self.set_notice_state(has_update=has_update, has_feedback_msg=has_feedback_msg)
        self.adjustSize()

    def set_notice_state(self, has_update: bool, has_feedback_msg: bool) -> None:
        if "update" in self._item_btns:
            self._item_btns["update"].set_badge(bool(has_update))
        if "feedback" in self._item_btns:
            self._item_btns["feedback"].set_badge(bool(has_feedback_msg))

    def _on_item_clicked(self, key: str) -> None:
        self.close()
        self.action_triggered.emit(key)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = QColor("#FFFFFF") if self._is_light else QColor("#1E1E24")
        border = QColor("#DCDFE6") if self._is_light else QColor("#2E2E38")
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QBrush(bg))
        p.setPen(QPen(border, 1.0))
        p.drawRoundedRect(rect, 10.0, 10.0)
        p.end()


class AboutDialog(QDialog):
    """非模态【关于】品牌名片弹窗（展示 72x72 动态矢量图标、同行品牌名与版本号胶囊，悬停版本号弹出更新日志浮窗）。"""

    def __init__(
        self,
        config: AppConfig,
        changelog_ver: str = "",
        changelog_text: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self._config = config
        self._changelog_ver = changelog_ver or CURRENT_VERSION
        self._changelog_text = changelog_text
        self._hover_card: ChangelogHoverCard | None = None
        self._ver_pill_hovered = False
        self._card_hovered = False
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._check_hide_hover_card)
        self._drag_pos: QPoint | None = None
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle(f"关于 {APP_BRAND_NAME}")
        self.setFixedWidth(MAIN_WIDTH)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._card = QFrame(self)
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(16, 14, 16, 16)
        cl.setSpacing(0)
        cl.setAlignment(Qt.AlignmentFlag.AlignTop)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(2)
        self._lbl_header = QLabel(f"关于 {APP_BRAND_NAME}", self._card)
        self._lbl_header.setFont(get_source_han_font(10, QFont.Weight.Bold))
        self._lbl_header.setFixedHeight(22)

        self._btn_min = VectorIconButton("min", self._card, self._config.accent_color)
        self._btn_min.set_light_mode(self._config.theme_mode == "light")
        self._btn_min.setToolTip("最小化")
        self._btn_min.clicked.connect(self.showMinimized)

        self._btn_close = VectorIconButton("close", self._card, self._config.accent_color)
        self._btn_close.set_light_mode(self._config.theme_mode == "light")
        self._btn_close.clicked.connect(self.close)

        top.addWidget(self._lbl_header)
        top.addStretch(1)
        top.addWidget(self._btn_min)
        top.addWidget(self._btn_close)
        cl.addLayout(top)
        cl.addSpacing(6)

        # 居中 72x72 动态矢量名片图标
        icon_row = QHBoxLayout()
        icon_row.setContentsMargins(0, 0, 0, 0)
        icon_row.setSpacing(0)
        icon_row.addStretch(1)
        self._lbl_icon = QLabel(self._card)
        self._lbl_icon.setFixedSize(72, 72)
        self._lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_row.addWidget(self._lbl_icon)
        icon_row.addStretch(1)
        cl.addLayout(icon_row)
        cl.addSpacing(8)

        # 英文名称 IdleMeter 与浅绿色版本号胶囊同行紧凑排布（悬停版本号弹出更新日志）
        brand_ver_row = QHBoxLayout()
        brand_ver_row.setContentsMargins(0, 0, 0, 0)
        brand_ver_row.setSpacing(6)
        brand_ver_row.addStretch(1)

        self._lbl_brand = QLabel(APP_BRAND_NAME, self._card)
        self._lbl_brand.setFont(get_source_han_font(11, QFont.Weight.Bold))
        self._lbl_brand.setFixedHeight(20)
        self._lbl_brand.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self._lbl_brand.setWordWrap(False)

        self._lbl_ver_pill = QLabel(f"v{CURRENT_VERSION}", self._card)
        self._lbl_ver_pill.setFont(get_source_han_font(7, QFont.Weight.Bold))
        self._lbl_ver_pill.setFixedHeight(18)
        self._lbl_ver_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_ver_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lbl_ver_pill.installEventFilter(self)

        brand_ver_row.addWidget(self._lbl_brand, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_ver_row.addWidget(self._lbl_ver_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_ver_row.addStretch(1)
        cl.addLayout(brand_ver_row)
        cl.addSpacing(12)

        # 合规与安全说明（柔和卡片式排版、次级灰调字体，随全站深浅主题动态适配）
        self._compliance_box = QFrame(self._card)
        self._compliance_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        cb_l = QVBoxLayout(self._compliance_box)
        cb_l.setContentsMargins(12, 10, 12, 10)
        cb_l.setSpacing(4)

        self._lbl_compliance_title = QLabel("合规与安全说明", self._compliance_box)
        self._lbl_compliance_title.setFont(get_source_han_font(8, QFont.Weight.Bold))
        cb_l.addWidget(self._lbl_compliance_title)

        self._lbl_compliance_1 = QLabel(
            "• 本地隐私承诺：本软件所有作息配置、节假日缓存与小票历史均仅在本地处理与存储，不向任何第三方服务器上传用户隐私数据；",
            self._compliance_box,
        )
        self._lbl_compliance_1.setFont(get_source_han_font(7))
        self._lbl_compliance_1.setWordWrap(True)

        self._lbl_compliance_2 = QLabel(
            "• 小票交互统计声明：小票模块仅在本地静默累计按键总次数、鼠标点击次数与常用快捷键触发频次，绝不读取、记录或上传任何具体按键内容；",
            self._compliance_box,
        )
        self._lbl_compliance_2.setFont(get_source_han_font(7))
        self._lbl_compliance_2.setWordWrap(True)

        self._lbl_compliance_3 = QLabel(
            "• 开源与联网说明：法定节假日数据来源于公开日历接口并自动本地缓存，选择外币结算时自动通过公开汇率接口获取并缓存当日参考汇率，意见反馈与版本检查仅在用户主动触发或启用自动更新时联网。",
            self._compliance_box,
        )
        self._lbl_compliance_3.setFont(get_source_han_font(7))
        self._lbl_compliance_3.setWordWrap(True)

        self._lbl_compliance_4 = QLabel("", self._compliance_box)
        self._lbl_compliance_4.setVisible(False)

        cb_l.addWidget(self._lbl_compliance_1)
        cb_l.addWidget(self._lbl_compliance_2)
        cb_l.addWidget(self._lbl_compliance_3)
        cb_l.addWidget(self._lbl_compliance_4)
        cl.addWidget(self._compliance_box)

        outer.addWidget(self._card)
        self.apply_theme(self._config.theme_mode, self._config.accent_color)
        self._fit_compact_height()

    def _fit_compact_height(self) -> None:
        """按主窗统一宽度精确计算所有折行文本的实际所需高度，彻底消除 QDialog.adjustSize() 过高撑出的空白断层。"""
        w = MAIN_WIDTH
        inner_text_w = w - 32 - 2 - 24 - 2  # card(16*2+border 2) + compliance_box(12*2+border 2)
        for lbl in (
            self._lbl_compliance_title,
            self._lbl_compliance_1,
            self._lbl_compliance_2,
            self._lbl_compliance_3,
            self._lbl_compliance_4,
        ):
            lbl.setFixedWidth(inner_text_w)
            h = lbl.heightForWidth(inner_text_w)
            if h <= 0:
                h = lbl.sizeHint().height()
            lbl.setFixedHeight(h)
        if self._compliance_box.layout() is not None:
            self._compliance_box.layout().activate()
            comp_h = self._compliance_box.layout().sizeHint().height() + 2
            self._compliance_box.setFixedHeight(comp_h)
        if self._card.layout() is not None:
            self._card.layout().activate()
            req_h = self._card.layout().sizeHint().height() + 2
            self.setFixedSize(w, req_h)

    def adjustSize(self) -> None:
        self._fit_compact_height()

    def set_changelog_info(self, version: str, changelog: str) -> None:
        self._changelog_ver = str(version or CURRENT_VERSION)
        self._changelog_text = str(changelog or "")
        if self._hover_card is not None:
            self._hover_card.close()
            self._hover_card = None

    def eventFilter(self, obj, event) -> bool:
        if obj is getattr(self, "_lbl_ver_pill", None):
            if event.type() == QEvent.Type.Enter:
                self._ver_pill_hovered = True
                self._hide_timer.stop()
                self._show_changelog_hover_card()
            elif event.type() == QEvent.Type.Leave:
                self._ver_pill_hovered = False
                self._hide_timer.start(140)
        return super().eventFilter(obj, event)

    def _show_changelog_hover_card(self) -> None:
        if self._hover_card is None:
            self._hover_card = ChangelogHoverCard(
                version=self._changelog_ver,
                changelog=self._changelog_text,
                theme_mode=self._config.theme_mode,
                accent_color=self._config.accent_color,
                parent=self,
            )
            self._hover_card.hovered_changed.connect(self._on_hover_card_entered)

        pill_global = self._lbl_ver_pill.mapToGlobal(QPoint(self._lbl_ver_pill.width() + 8, -6))
        card_w = self._hover_card.width()
        card_h = self._hover_card.height()
        screen = QApplication.screenAt(pill_global) or QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRectF(0, 0, 1920, 1080).toRect()

        x = pill_global.x()
        if x + card_w > avail.right() - 8:
            left_global = self._lbl_ver_pill.mapToGlobal(QPoint(-card_w - 8, -6))
            x = max(avail.left() + 8, left_global.x())
        y = min(pill_global.y(), avail.bottom() - card_h - 8)
        y = max(avail.top() + 8, y)
        self._hover_card.move(x, y)
        self._hover_card.show()
        self._hover_card.raise_()

    def _on_hover_card_entered(self, hovered: bool) -> None:
        self._card_hovered = hovered
        if hovered:
            self._hide_timer.stop()
        else:
            self._hide_timer.start(140)

    def _check_hide_hover_card(self) -> None:
        if not self._ver_pill_hovered and not self._card_hovered:
            if self._hover_card is not None:
                self._hover_card.hide()

    def closeEvent(self, event) -> None:
        if self._hover_card is not None:
            self._hover_card.close()
            self._hover_card = None
        super().closeEvent(event)

    def apply_theme(self, theme_mode: str, accent_color: str) -> None:
        is_light = theme_mode == "light"
        bg = "#F5F6F8" if is_light else "#18181D"
        border = "#DCDFE6" if is_light else "#2C2C36"
        fg = "#1D1E22" if is_light else "#F5F5F7"
        muted = "#6E707A" if is_light else "#9A9AA6"
        sub_muted = "#767985" if is_light else "#8C8C98"
        comp_bg = "#EFF1F6" if is_light else "#1C1C23"
        pill_hover = "#E2E4EC" if is_light else "#2D2D38"
        pill_press = "#D5D8E2" if is_light else "#363644"

        self._card.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 16px; }}"
        )
        self._lbl_header.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self._lbl_brand.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self._lbl_icon.setStyleSheet("border: none; background: transparent;")
        self._btn_min.set_light_mode(is_light)
        self._btn_min.set_accent_color(accent_color)
        self._btn_close.set_light_mode(is_light)
        self._btn_close.set_accent_color(accent_color)

        ver_bg = "#ECFDF5" if is_light else "#132920"
        ver_bd = "#A7F3D0" if is_light else "#1F4D3A"
        self._lbl_ver_pill.setStyleSheet(
            f"color: {GREEN_ACCENT}; background-color: {ver_bg}; border: 1px solid {ver_bd}; "
            "border-radius: 8px; padding: 1px 7px;"
        )

        self._compliance_box.setStyleSheet(
            f"QFrame {{ background-color: {comp_bg}; border: 1px solid {border}; border-radius: 10px; }}"
        )
        self._lbl_compliance_title.setStyleSheet(f"color: {accent_color}; border: none; background: transparent;")
        for lbl_c in (
            self._lbl_compliance_1,
            self._lbl_compliance_2,
            self._lbl_compliance_3,
            self._lbl_compliance_4,
        ):
            lbl_c.setStyleSheet(f"color: {sub_muted}; border: none; background: transparent;")

        if self._hover_card is not None:
            self._hover_card.close()
            self._hover_card = None
        self._lbl_icon.setPixmap(_build_app_qpixmap(accent_color, size=72, hidpi=True))
        self.setWindowIcon(_build_app_qicon(accent_color))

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


class CacheManagerDialog(QDialog):
    """非模态缓存文件管理窗口（支持拖动、定位目录、自定义目录与后台自动迁移）。"""

    migration_done = Signal(bool, str)

    def __init__(
        self,
        config: AppConfig,
        on_migrated=None,
        is_internet_active_fn=None,
        parent=None,
    ):
        super().__init__(parent)
        self._config = config
        self._on_migrated = on_migrated
        self._is_internet_active_fn = is_internet_active_fn
        self._is_light = config.theme_mode == "light"
        self._accent = config.accent_color
        self._drag_pos: QPoint | None = None
        self._migrating = False
        self._msg_kind = "success"
        self._internet_blocked_tip = False

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setFixedWidth(MAIN_WIDTH)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._card = QFrame(self)
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(2)
        self._lbl_title = QLabel("缓存文件管理", self._card)
        self._lbl_title.setFont(get_source_han_font(10, QFont.Weight.Bold))
        self._btn_min = VectorIconButton("min", self._card, self._accent)
        self._btn_min.set_light_mode(self._is_light)
        self._btn_min.setToolTip("最小化")
        self._btn_min.clicked.connect(self.showMinimized)
        self._btn_close = VectorIconButton("close", self._card, self._accent)
        self._btn_close.set_light_mode(self._is_light)
        self._btn_close.clicked.connect(self.close)
        top.addWidget(self._lbl_title)
        top.addStretch(1)
        top.addWidget(self._btn_min)
        top.addWidget(self._btn_close)
        cl.addLayout(top)

        self._lbl_path_caption = QLabel("当前缓存目录", self._card)
        self._lbl_path_caption.setFont(get_source_han_font(8))
        cl.addWidget(self._lbl_path_caption)

        self._lbl_path = QLabel("", self._card)
        self._lbl_path.setFont(get_source_han_font(8))
        self._lbl_path.setWordWrap(True)
        cl.addWidget(self._lbl_path)

        self._lbl_size = QLabel("", self._card)
        self._lbl_size.setFont(get_source_han_font(8, QFont.Weight.Bold))
        cl.addWidget(self._lbl_size)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._btn_locate = QPushButton("定位当前位置", self._card)
        self._btn_locate.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_locate.setFixedHeight(32)
        self._btn_locate.setFont(get_source_han_font(8, QFont.Weight.Bold))
        self._btn_locate.clicked.connect(self._on_locate_clicked)

        self._btn_custom = QPushButton("自定义缓存位置", self._card)
        self._btn_custom.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_custom.setFixedHeight(32)
        self._btn_custom.setFont(get_source_han_font(8, QFont.Weight.Bold))
        self._btn_custom.clicked.connect(self._on_custom_clicked)

        btn_row.addWidget(self._btn_locate, 1)
        btn_row.addWidget(self._btn_custom, 1)
        cl.addLayout(btn_row)

        self._lbl_msg = QLabel("", self._card)
        self._lbl_msg.setFont(get_source_han_font(8))
        self._lbl_msg.setWordWrap(True)
        self._lbl_msg.setVisible(False)
        cl.addWidget(self._lbl_msg)

        outer.addWidget(self._card)
        self.migration_done.connect(self._handle_migration_done)
        self.refresh_info()
        self.apply_theme(config.theme_mode, config.accent_color)
        self.adjustSize()

    def _is_internet_blocked_now(self) -> bool:
        return False

    def clear_internet_blocked_tip(self) -> None:
        self._internet_blocked_tip = False
        self.refresh_info()

    def refresh_info(self) -> None:
        cur_dir = CacheManager.get_effective_cache_dir(self._config)
        size_b = CacheManager.calc_cache_size_bytes(cur_dir)
        self._lbl_path.setText(cur_dir)
        self._internet_blocked_tip = False
        self._lbl_size.setStyleSheet(f"color: {self._accent}; border: none;")
        self._lbl_size.setText(f"已占用 {CacheManager.format_size(size_b)}")

    def apply_theme(self, theme_mode: str, accent_color: str) -> None:
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        bg = "#F5F6F8" if self._is_light else "#18181D"
        border = "#DCDFE6" if self._is_light else "#2C2C36"
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        pill_bg = "#ECEDF2" if self._is_light else "#22222A"
        pill_hover = "#E2E4EC" if self._is_light else "#2D2D38"

        self._card.setStyleSheet(f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 16px; }}")
        self._lbl_title.setStyleSheet(f"color: {fg}; border: none;")
        self._lbl_path_caption.setStyleSheet(f"color: {muted}; border: none;")
        self._lbl_path.setStyleSheet(
            f"color: {fg}; background-color: {pill_bg}; border: 1px solid {border}; border-radius: 8px; padding: 6px 8px;"
        )
        self._lbl_size.setStyleSheet(
            f"color: {INVALID_RED if self._internet_blocked_tip else accent_color}; border: none;"
        )
        self._btn_min.set_light_mode(self._is_light)
        self._btn_min.set_accent_color(accent_color)
        self._btn_close.set_light_mode(self._is_light)
        self._btn_close.set_accent_color(accent_color)
        self._btn_locate.setStyleSheet(
            f"QPushButton {{ background-color: {pill_bg}; color: {fg}; border: 1px solid {border}; border-radius: 8px; }}"
            f"QPushButton:hover {{ background-color: {pill_hover}; border-color: {accent_color}; color: {accent_color}; }}"
        )
        self._btn_custom.setStyleSheet(
            f"QPushButton {{ background-color: {accent_color}; color: #FFFFFF; border: none; border-radius: 8px; }}"
        )
        self._apply_msg_style()
        self.update()

    def _apply_msg_style(self) -> None:
        if self._msg_kind == "warning":
            w_bg = "#FFFBEB" if self._is_light else "#2B2314"
            w_border = "#FCD34D" if self._is_light else "#78521A"
            w_fg = "#B45309" if self._is_light else "#FBBF24"
            self._lbl_msg.setStyleSheet(
                f"color: {w_fg}; background-color: {w_bg}; border: 1px solid {w_border}; border-radius: 8px; padding: 6px 8px;"
            )
        elif self._msg_kind == "error":
            self._lbl_msg.setStyleSheet(f"color: {INVALID_RED}; border: none; background: transparent;")
        elif self._msg_kind == "info":
            self._lbl_msg.setStyleSheet(f"color: {self._accent}; border: none; background: transparent;")
        else:
            self._lbl_msg.setStyleSheet(f"color: {GREEN_ACCENT}; border: none; background: transparent;")

    def _show_status_msg(self, text: str, kind: str = "info") -> None:
        self._msg_kind = kind
        self._apply_msg_style()
        self._lbl_msg.setText(text)
        self._lbl_msg.setVisible(True)
        self.adjustSize()

    def _on_locate_clicked(self) -> None:
        cur_dir = CacheManager.get_effective_cache_dir(self._config)
        os.makedirs(cur_dir, exist_ok=True)
        try:
            os.startfile(cur_dir)
        except Exception:
            pass

    def _on_custom_clicked(self) -> None:
        if self._migrating:
            return
        # 迁移前置检测：若【互联网】模式或 cloudflared 穿透进程正在运行，立即拦截并在“已占用”位置原地警示
        if self._is_internet_blocked_now():
            self._internet_blocked_tip = True
            self._lbl_msg.setVisible(False)
            self._lbl_size.setStyleSheet(f"color: {INVALID_RED}; border: none;")
            self._lbl_size.setText("请在连接手机  管理 关闭互联网模式")
            return
        if self._internet_blocked_tip:
            self.clear_internet_blocked_tip()

        cur_dir = CacheManager.get_effective_cache_dir(self._config)
        new_dir = QFileDialog.getExistingDirectory(self, "选择新的缓存存储目录", cur_dir)
        if not new_dir:
            return
        self._migrating = True
        self._btn_custom.setEnabled(False)
        self._btn_custom.setText("迁移中...")
        self._show_status_msg("正在迁移缓存文件，请稍候...", kind="info")

        def _worker() -> None:
            ok, msg = CacheManager.migrate_cache(cur_dir, new_dir)
            self.migration_done.emit(ok, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_migration_done(self, ok: bool, msg: str) -> None:
        self._migrating = False
        self._btn_custom.setEnabled(True)
        self._btn_custom.setText("自定义缓存位置")
        if ok:
            self._config.cache_dir = msg
            self._config.save()
            if self._on_migrated:
                self._on_migrated(msg)
            self.refresh_info()
            self._show_status_msg("✓ 缓存已迁移至新位置", kind="success")
        else:
            self._show_status_msg(msg, kind="error")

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


class _SquareEntryCard(CardFrame):
    """主面板正方形可点击入口卡片：整卡响应悬停与点击，内部无冗余按钮。"""

    clicked = Signal()

    def __init__(self, icon_kind: str, title: str, subtitle: str = "", size: int = 157, parent=None):
        super().__init__(parent, radius=16)
        self._icon_kind = icon_kind
        self._hovered = False
        self._pressed = False
        self._bg_idle = "#17171B"
        self._bg_hover = "#1F1F26"
        self._border_idle = "#232329"
        self._accent = "#FF6B00"
        self._primary_fg = "#FFFFFF"
        self._muted_fg = "#8A8A96"

        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 16, 10, 14)
        lay.setSpacing(8)
        lay.addStretch(1)

        self._lbl_icon = QLabel(self)
        self._lbl_icon.setFixedSize(34, 34)
        self._lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_icon.setStyleSheet("border: none; background: transparent;")
        lay.addWidget(self._lbl_icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self._lbl_title = QLabel(title, self)
        self._lbl_title.setFont(get_source_han_font(11, QFont.Weight.Bold))
        self._lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_title.setWordWrap(False)
        lay.addWidget(self._lbl_title)

        self._lbl_sub = QLabel(subtitle, self)
        self._lbl_sub.setFont(get_source_han_font(8))
        self._lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_sub.setWordWrap(False)
        lay.addWidget(self._lbl_sub)
        lay.addStretch(1)

    def set_subtitle(self, text: str) -> None:
        self._lbl_sub.setText(text)

    @staticmethod
    def _make_card_icon(kind: str, color_hex: str, size: int = 34) -> QPixmap:
        if kind == "bell":
            return _make_bell_pixmap(color_hex, size)
        dpr = 2.0
        pm = QPixmap(int(size * dpr), int(size * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        col = QColor(color_hex)
        soft = QColor(col)
        soft.setAlpha(28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(soft))
        p.drawRoundedRect(QRectF(1.0, 1.0, size - 2.0, size - 2.0), 10.0, 10.0)

        pen = QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "receipt":
            p.drawRoundedRect(QRectF(9.5, 7.5, 15.0, 19.0), 2.5, 2.5)
            p.drawLine(QPointF(12.5, 12.2), QPointF(21.5, 12.2))
            p.drawLine(QPointF(12.5, 16.5), QPointF(21.5, 16.5))
            p.drawLine(QPointF(12.5, 20.8), QPointF(18.0, 20.8))
        else:
            p.drawRoundedRect(QRectF(8.0, 9.5, 18.0, 16.5), 3.0, 3.0)
            p.drawLine(QPointF(8.0, 14.5), QPointF(26.0, 14.5))
            p.drawLine(QPointF(12.8, 7.2), QPointF(12.8, 11.2))
            p.drawLine(QPointF(21.2, 7.2), QPointF(21.2, 11.2))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(col))
            p.drawEllipse(QPointF(13.5, 19.5), 1.4, 1.4)
            p.drawEllipse(QPointF(20.5, 19.5), 1.4, 1.4)
        p.end()
        return pm

    def apply_card_theme(
        self,
        bg_idle: str,
        bg_hover: str,
        border_idle: str,
        accent: str,
        primary_fg: str,
        muted_fg: str,
    ) -> None:
        self._bg_idle = bg_idle
        self._bg_hover = bg_hover
        self._border_idle = border_idle
        self._accent = accent
        self._primary_fg = primary_fg
        self._muted_fg = muted_fg
        self._lbl_icon.setPixmap(self._make_card_icon(self._icon_kind, accent, 34))
        self._lbl_title.setStyleSheet(f"color: {primary_fg}; border: none; background: transparent;")
        self._lbl_sub.setStyleSheet(f"color: {muted_fg}; border: none; background: transparent;")
        self._sync_visual()

    def _sync_visual(self) -> None:
        bg = self._bg_hover if (self._hovered or self._pressed) else self._bg_idle
        bd = self._accent if (self._hovered or self._pressed) else self._border_idle
        self.set_colors(bg, bd)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._sync_visual()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._pressed = False
        self._sync_visual()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._sync_visual()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._sync_visual()
        if was_pressed and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _WideEntryCard(CardFrame):
    """通栏横向入口卡片（与上方时钟、倒计时卡片同宽，左侧图标+标题，右侧状态文案）。"""

    clicked = Signal()

    def __init__(self, icon_kind: str, title: str, subtitle: str = "", height: int = 62, parent=None):
        super().__init__(parent, radius=14)
        self._icon_kind = icon_kind
        self._hovered = False
        self._pressed = False
        self._bg_idle = "#17171B"
        self._bg_hover = "#1F1F26"
        self._border_idle = "#232329"
        self._accent = "#FF6B00"
        self._primary_fg = "#FFFFFF"
        self._muted_fg = "#8A8A96"

        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(10)

        self._lbl_icon = QLabel(self)
        self._lbl_icon.setFixedSize(34, 34)
        self._lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_icon.setStyleSheet("border: none; background: transparent;")

        self._lbl_title = QLabel(title, self)
        self._lbl_title.setFont(get_source_han_font(10, QFont.Weight.Bold))
        self._lbl_title.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        self._lbl_sub = QLabel(subtitle, self)
        self._lbl_sub.setFont(get_source_han_font(8))
        self._lbl_sub.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)

        lay.addWidget(self._lbl_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self._lbl_title, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addStretch(1)
        lay.addWidget(self._lbl_sub, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_subtitle(self, text: str) -> None:
        self._lbl_sub.setText(text)

    def apply_card_theme(
        self,
        bg_idle: str,
        bg_hover: str,
        border_idle: str,
        accent: str,
        primary_fg: str,
        muted_fg: str,
    ) -> None:
        self._bg_idle = bg_idle
        self._bg_hover = bg_hover
        self._border_idle = border_idle
        self._accent = accent
        self._primary_fg = primary_fg
        self._muted_fg = muted_fg
        self._lbl_icon.setPixmap(_SquareEntryCard._make_card_icon(self._icon_kind, accent, 34))
        self._lbl_title.setStyleSheet(f"color: {primary_fg}; border: none; background: transparent;")
        self._lbl_sub.setStyleSheet(f"color: {muted_fg}; border: none; background: transparent;")
        self._sync_visual()

    def _sync_visual(self) -> None:
        bg = self._bg_hover if (self._hovered or self._pressed) else self._bg_idle
        bd = self._accent if (self._hovered or self._pressed) else self._border_idle
        self.set_colors(bg, bd)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._sync_visual()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._pressed = False
        self._sync_visual()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._sync_visual()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._sync_visual()
        if was_pressed and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _ClickableCardFrame(CardFrame):
    """可点击圆角卡片容器（保持原有视觉不变，悬停呈现轻量高亮与手型光标）。"""

    clicked = Signal()

    def __init__(self, parent=None, radius: int = 14):
        super().__init__(parent, radius=radius)
        self._hovered = False
        self._pressed = False
        self._bg_idle = "#17171B"
        self._bg_hover = "#1F1F26"
        self._border_idle = "#232329"
        self._accent = "#FF6B00"
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_hover_colors(self, bg_idle: str, bg_hover: str, border_idle: str, accent: str) -> None:
        self._bg_idle = bg_idle
        self._bg_hover = bg_hover
        self._border_idle = border_idle
        self._accent = accent
        self._sync_visual()

    def _sync_visual(self) -> None:
        bg = self._bg_hover if (self._hovered or self._pressed) else self._bg_idle
        bd = self._accent if (self._hovered or self._pressed) else self._border_idle
        self.set_colors(bg, bd)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._sync_visual()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._pressed = False
        self._sync_visual()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._sync_visual()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._sync_visual()
        if was_pressed and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


def _decouple_win32_window_owner(widget: QWidget, decouple: bool = True, owner_widget: QWidget | None = None) -> bool:
    if os.name != "nt":
        return False
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        user32 = ctypes.windll.user32
        GWL_HWNDPARENT = -8
        new_owner = 0 if decouple else (int(owner_widget.winId()) if owner_widget is not None else 0)
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            fn = user32.SetWindowLongPtrW
            fn.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            fn.restype = ctypes.c_void_p
            fn(ctypes.wintypes.HWND(hwnd), GWL_HWNDPARENT, ctypes.c_void_p(new_owner))
        else:
            fn = user32.SetWindowLongW
            fn.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_long]
            fn.restype = ctypes.c_long
            fn(ctypes.wintypes.HWND(hwnd), GWL_HWNDPARENT, ctypes.c_long(new_owner))
        return True
    except Exception:
        return False


def _set_win32_topmost(widget: QWidget, topmost: bool) -> bool:
    if os.name != "nt":
        return False
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        hwnd_insert_after = ctypes.c_void_p(-1 if topmost else -2)
        flags = 0x0001 | 0x0002 | 0x0010  # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [
            ctypes.wintypes.HWND,
            ctypes.wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.wintypes.UINT,
        ]
        user32.SetWindowPos.restype = ctypes.wintypes.BOOL
        return bool(
            user32.SetWindowPos(
                ctypes.wintypes.HWND(hwnd),
                hwnd_insert_after,
                0,
                0,
                0,
                0,
                flags,
            )
        )
    except Exception:
        return False


class _CountdownWheelPopup(QFrame):
    """点击「时间与发薪设置」卡片后弹出的轻量滚轮选择浮窗（复用闹钟同款滚轮，失焦自动收起）。"""

    def __init__(
        self,
        kind: str,
        theme_mode: str,
        accent_color: str,
        init_time: QTime | None = None,
        init_day: int = 15,
        on_time_changed: Callable[[QTime], None] | None = None,
        on_day_changed: Callable[[int], None] | None = None,
        parent=None,
    ):
        super().__init__(
            parent,
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        is_light = theme_mode == "light"
        bg = "#FFFFFF" if is_light else "#1E1E26"
        border = "#DCDFE6" if is_light else "#2E2E3A"
        muted = "#6E707A" if is_light else "#9A9AA6"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame(self)
        card.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 12px; }}"
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(4)

        if kind == "time":
            lbl = QLabel("滚轮或点击微调时间", card)
            lbl.setFont(get_source_han_font(7))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
            cl.addWidget(lbl)

            picker = _WheelTimePicker(card)
            if init_time is not None and init_time.isValid():
                picker.setTime(init_time)
            picker.apply_theme(is_light, accent_color)
            if on_time_changed is not None:
                picker.time_changed.connect(on_time_changed)
            cl.addWidget(picker)
        else:
            lbl = QLabel("选择每月发薪日", card)
            lbl.setFont(get_source_han_font(7))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
            cl.addWidget(lbl)

            col = _WheelNumberColumn(1, 31, card)
            col.set_value(init_day, emit_signal=False)
            col.apply_theme(is_light, accent_color)
            if on_day_changed is not None:
                col.value_changed.connect(on_day_changed)
            cl.addWidget(col, 0, Qt.AlignmentFlag.AlignHCenter)

        outer.addWidget(card)
        self.adjustSize()


class _CountdownMetricCard(QFrame):
    """极简圆角数值卡片：纯 QLabel 居中清晰显示（杜绝 SpinBox 裁切），支持滚轮微调与点击弹出滚轮选择。"""

    changed = Signal()

    def __init__(self, caption: str, kind: str, parent=None):
        super().__init__(parent)
        self._kind = kind  # "time" | "day"
        self._time = QTime(9, 30)
        self._day = 15
        self._hovered = False
        self._is_light = False
        self._accent = "#FF6B00"
        self._popup: _CountdownWheelPopup | None = None

        self.setMinimumHeight(74)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 12, 6, 12)
        lay.setSpacing(6)

        self._lbl_cap = QLabel(caption, self)
        self._lbl_cap.setFont(get_source_han_font(8))
        self._lbl_cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_cap.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._lbl_val = QLabel("", self)
        self._lbl_val.setFont(get_source_han_font(13, QFont.Weight.Bold))
        self._lbl_val.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_val.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        lay.addWidget(self._lbl_cap)
        lay.addWidget(self._lbl_val)
        self._sync_text()

    def time(self) -> QTime:
        return QTime(self._time)

    def setTime(self, t: QTime) -> None:
        if t.isValid() and t != self._time:
            self._time = QTime(t.hour(), t.minute())
            self._sync_text()

    def value(self) -> int:
        return self._day

    def setValue(self, val: int) -> None:
        v = max(1, min(31, int(val)))
        if v != self._day:
            self._day = v
            self._sync_text()

    def _sync_text(self) -> None:
        if self._kind == "time":
            self._lbl_val.setText(self._time.toString("HH:mm"))
        else:
            self._lbl_val.setText(f"{self._day} 日")

    def apply_theme(self, is_light: bool, accent_color: str) -> None:
        self._is_light = is_light
        self._accent = accent_color
        self._sync_style()

    def _sync_style(self) -> None:
        bg = "#FFFFFF" if self._is_light else "#22222B"
        border = self._accent if self._hovered else ("#DCDFE6" if self._is_light else "#2C2C36")
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        self.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 10px; }}"
        )
        self._lbl_cap.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
        self._lbl_val.setStyleSheet(
            f"color: {self._accent if self._hovered else fg}; border: none; background: transparent;"
        )

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._sync_style()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._sync_style()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        dy = event.angleDelta().y()
        if dy == 0:
            return
        step = 1 if dy > 0 else -1
        if self._kind == "time":
            mins = (self._time.hour() * 60 + self._time.minute() + step * 5) % (24 * 60)
            self._time = QTime(mins // 60, mins % 60)
        else:
            self._day = 1 + ((self._day - 1 + step) % 31)
        self._sync_text()
        self.changed.emit()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._open_wheel_popup()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _open_wheel_popup(self) -> None:
        def _on_time(t: QTime) -> None:
            self._time = QTime(t.hour(), t.minute())
            self._sync_text()
            self.changed.emit()

        def _on_day(d: int) -> None:
            self._day = max(1, min(31, int(d)))
            self._sync_text()
            self.changed.emit()

        popup = _CountdownWheelPopup(
            kind=self._kind,
            theme_mode="light" if self._is_light else "dark",
            accent_color=self._accent,
            init_time=self._time,
            init_day=self._day,
            on_time_changed=_on_time,
            on_day_changed=_on_day,
            parent=self.window() or self,
        )
        self._popup = popup
        anchor = self.mapToGlobal(QPoint(self.width() // 2, self.height() + 4))
        px = anchor.x() - popup.width() // 2
        py = anchor.y()
        screen = QApplication.screenAt(anchor) or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            px = max(avail.left() + 8, min(px, avail.right() - popup.width() - 8))
            if py + popup.height() > avail.bottom() - 8:
                py = self.mapToGlobal(QPoint(0, 0)).y() - popup.height() - 4
        popup.move(px, py)
        popup.show()


class CountdownSettingsDialog(QDialog):
    """独立「时间与发薪设置」弹窗：上下班时间、休息制度（双休/自定义）与发薪日，修改即时生效并自动保存。"""

    def __init__(
        self,
        config: AppConfig,
        on_changed: Callable[[], None],
        on_position_child: Callable[[QWidget, int, int], None] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._config = config
        self._on_changed = on_changed
        self._on_position_child = on_position_child
        self._drag_pos: QPoint | None = None
        self._loading = False

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setFixedWidth(MAIN_WIDTH)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._card = QFrame(self)
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(16, 14, 16, 16)
        cl.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(2)
        self._lbl_title = QLabel("时间与发薪设置", self._card)
        self._lbl_title.setFont(get_source_han_font(10, QFont.Weight.Bold))

        self._btn_min = VectorIconButton("min", self._card, config.accent_color)
        self._btn_min.set_light_mode(config.theme_mode == "light")
        self._btn_min.setToolTip("最小化")
        self._btn_min.clicked.connect(self.showMinimized)

        self._btn_close = VectorIconButton("close", self._card, config.accent_color)
        self._btn_close.set_light_mode(config.theme_mode == "light")
        self._btn_close.clicked.connect(self.close)

        top.addWidget(self._lbl_title)
        top.addStretch(1)
        top.addWidget(self._btn_min)
        top.addWidget(self._btn_close)
        cl.addLayout(top)

        triple_grid = QGridLayout()
        triple_grid.setContentsMargins(0, 0, 0, 0)
        triple_grid.setHorizontalSpacing(8)
        for col in range(3):
            triple_grid.setColumnStretch(col, 1)

        self.edit_work_start = _CountdownMetricCard("上班时间", "time", self._card)
        self.edit_work_start.changed.connect(self._save_and_notify)

        self.edit_work_end = _CountdownMetricCard("下班时间", "time", self._card)
        self.edit_work_end.changed.connect(self._save_and_notify)

        self.spin_payday = _CountdownMetricCard("发薪日", "day", self._card)
        self.spin_payday.changed.connect(self._save_and_notify)

        self._box_start = self.edit_work_start
        self._box_end = self.edit_work_end
        self._box_pay = self.spin_payday

        triple_grid.addWidget(self.edit_work_start, 0, 0)
        triple_grid.addWidget(self.edit_work_end, 0, 1)
        triple_grid.addWidget(self.spin_payday, 0, 2)
        cl.addLayout(triple_grid)

        self._lbl_scroll_hint = QLabel("滚轮滑动或点击数字可直接微调", self._card)
        self._lbl_scroll_hint.setFont(get_source_han_font(7))
        self._lbl_scroll_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(self._lbl_scroll_hint)

        mode_col = QVBoxLayout()
        mode_col.setSpacing(6)
        self._lbl_mode = QLabel("休息制度", self._card)
        self._lbl_mode.setFont(get_source_han_font(9))

        mode_grid = QGridLayout()
        mode_grid.setContentsMargins(0, 0, 0, 0)
        mode_grid.setHorizontalSpacing(10)
        mode_grid.setColumnStretch(0, 1)
        mode_grid.setColumnStretch(1, 1)

        self.rb_double = QRadioButton("双休", self._card)
        self.rb_custom = QRadioButton("自定义休息日", self._card)
        self.rb_double.setFont(get_source_han_font(10))
        self.rb_custom.setFont(get_source_han_font(10))
        self.rb_double.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.rb_custom.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.rb_double.clicked.connect(self._save_and_notify)
        self.rb_custom.clicked.connect(self._open_custom_rest_dialog)

        self._mode_group = QButtonGroup(self._card)
        self._mode_group.addButton(self.rb_double)
        self._mode_group.addButton(self.rb_custom)

        mode_grid.addWidget(self.rb_double, 0, 0)
        mode_grid.addWidget(self.rb_custom, 0, 1)
        mode_col.addWidget(self._lbl_mode)
        mode_col.addLayout(mode_grid)
        cl.addLayout(mode_col)

        outer.addWidget(self._card)
        self.load_from_config()
        self.apply_theme(config.theme_mode, config.accent_color)
        self.adjustSize()
        self.setFixedSize(MAIN_WIDTH, self.sizeHint().height())

    def load_from_config(self) -> None:
        self._loading = True
        try:
            sh, sm = TimeCalculator.parse_hm(self._config.work_start, (9, 30))
            eh, em = TimeCalculator.parse_hm(self._config.work_end, (18, 30))
            self.edit_work_start.setTime(QTime(sh, sm))
            self.edit_work_end.setTime(QTime(eh, em))
            self.spin_payday.setValue(int(self._config.payday))
            if self._config.work_mode == "custom":
                self.rb_custom.setChecked(True)
            else:
                self.rb_double.setChecked(True)
        finally:
            self._loading = False

    def _open_custom_rest_dialog(self) -> None:
        self.rb_custom.setChecked(True)
        dlg = CustomRestCalendarDialog(
            parent=self,
            rest_dates=list(self._config.custom_rest_dates),
            fixed_weekdays=list(self._config.custom_fixed_weekdays),
            monthly_selected_days_enabled=bool(self._config.custom_monthly_selected_days_enabled),
            theme_mode=self._config.theme_mode,
            accent_color=self._config.accent_color,
        )
        dlg.adjustSize()
        if self._on_position_child is not None:
            self._on_position_child(dlg, dlg.width(), dlg.height())
        if dlg.exec():
            res = dlg.get_result()
            self._config.custom_rest_dates = list(res["custom_rest_dates"])
            self._config.custom_fixed_weekdays = list(res["custom_fixed_weekdays"])
            self._config.custom_monthly_selected_days_enabled = bool(res["custom_monthly_selected_days_enabled"])
            self._save_and_notify()

    def _save_and_notify(self) -> None:
        if self._loading:
            return
        self._config.work_start = self.edit_work_start.time().toString("HH:mm")
        self._config.work_end = self.edit_work_end.time().toString("HH:mm")
        self._config.payday = int(self.spin_payday.value())
        self._config.work_mode = "custom" if self.rb_custom.isChecked() else "double"
        self._config.save()
        if self._on_changed:
            self._on_changed()

    def apply_theme(self, theme_mode: str, accent_color: str) -> None:
        is_light = theme_mode == "light"
        bg = "#F5F6F8" if is_light else "#18181D"
        border = "#DCDFE6" if is_light else "#2C2C36"
        fg = "#1D1E22" if is_light else "#F5F5F7"
        secondary = "#5A5A66" if is_light else "#C2C2CC"
        muted = "#6E707A" if is_light else "#9A9AA6"
        input_bg = "#FFFFFF" if is_light else "#22222B"
        pill_hover = "#E8EAF0" if is_light else "#2A2A34"

        self._card.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 16px; }}"
        )
        self._lbl_title.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        for lbl in (self._lbl_mode, self._lbl_scroll_hint):
            lbl.setStyleSheet(f"color: {muted}; border: none; background: transparent;")

        self._btn_min.set_light_mode(is_light)
        self._btn_min.set_accent_color(accent_color)
        self._btn_close.set_light_mode(is_light)
        self._btn_close.set_accent_color(accent_color)

        for card in (self.edit_work_start, self.edit_work_end, self.spin_payday):
            card.apply_theme(is_light, accent_color)

        radio_qss = f"""
            QRadioButton {{
                color: {secondary};
                font-family: 'Source Han Sans CN', '思源黑体 CN', 'SimHei';
                font-size: 12px;
                spacing: 6px;
                background: transparent;
                border: none;
            }}
            QRadioButton::indicator {{
                width: 14px;
                height: 14px;
                border-radius: 7px;
                border: 1.5px solid {muted};
                background-color: {input_bg};
            }}
            QRadioButton::indicator:checked {{
                border-color: {accent_color};
                background-color: {accent_color};
            }}
        """
        self.rb_double.setStyleSheet(radio_qss)
        self.rb_custom.setStyleSheet(radio_qss)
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


class SettingsDialog(QDialog):
    """独立「设置」弹窗：仅保留全局基础选项（常规选项、界面主题风格、核心点缀色）与版本菜单，修改即时生效。"""

    def __init__(
        self,
        config: AppConfig,
        on_settings_changed: Callable[[], None],
        on_theme_changed: Callable[[], None],
        on_keep_children_changed: Callable[[bool], None],
        on_version_menu_clicked: Callable[[QWidget], None],
        parent=None,
    ):
        super().__init__(parent)
        self._config = config
        self._on_settings_changed = on_settings_changed
        self._on_theme_changed = on_theme_changed
        self._on_keep_children_changed = on_keep_children_changed
        self._on_version_menu_clicked = on_version_menu_clicked
        self._drag_pos: QPoint | None = None
        self._loading = False

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setFixedWidth(MAIN_WIDTH)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._card = QFrame(self)
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(2)
        self._lbl_title = QLabel("设置", self._card)
        self._lbl_title.setFont(get_source_han_font(10, QFont.Weight.Bold))

        self._btn_min = VectorIconButton("min", self._card, config.accent_color)
        self._btn_min.set_light_mode(config.theme_mode == "light")
        self._btn_min.setToolTip("最小化")
        self._btn_min.clicked.connect(self.showMinimized)

        self._btn_close = VectorIconButton("close", self._card, config.accent_color)
        self._btn_close.set_light_mode(config.theme_mode == "light")
        self._btn_close.clicked.connect(self.close)

        top.addWidget(self._lbl_title)
        top.addStretch(1)
        top.addWidget(self._btn_min)
        top.addWidget(self._btn_close)
        cl.addLayout(top)

        sw_col = QVBoxLayout()
        sw_col.setSpacing(6)
        self._lbl_switches = QLabel("常规选项", self._card)
        self._lbl_switches.setFont(get_source_han_font(9))

        sw_grid = QGridLayout()
        sw_grid.setContentsMargins(0, 0, 0, 0)
        sw_grid.setHorizontalSpacing(10)
        sw_grid.setVerticalSpacing(7)
        sw_grid.setColumnStretch(0, 1)
        sw_grid.setColumnStretch(1, 1)

        self.chk_holiday_irrelevant = QCheckBox("节假日与我无关", self._card)
        self.chk_auto_start = QCheckBox("开机自启", self._card)
        self.chk_close_ask = QCheckBox("退出每次询问", self._card)
        self.chk_close_to_tray = QCheckBox("退出缩小到任务栏", self._card)
        self.chk_auto_update = QCheckBox("自动更新", self._card)
        self.chk_keep_children_on_hide = QCheckBox("关闭窗口保留子级", self._card)

        for chk in (
            self.chk_holiday_irrelevant,
            self.chk_auto_start,
            self.chk_close_ask,
            self.chk_close_to_tray,
            self.chk_auto_update,
            self.chk_keep_children_on_hide,
        ):
            chk.setFont(get_source_han_font(10))
            chk.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        self.chk_holiday_irrelevant.toggled.connect(lambda _c: self._save_general())
        self.chk_auto_start.toggled.connect(lambda _c: self._save_general())
        self.chk_close_ask.toggled.connect(self._on_close_ask_toggled)
        self.chk_close_to_tray.toggled.connect(self._on_close_tray_toggled)
        self.chk_auto_update.toggled.connect(lambda _c: self._save_general())
        self.chk_keep_children_on_hide.toggled.connect(self._on_keep_children_toggled)

        sw_grid.addWidget(self.chk_holiday_irrelevant, 0, 0)
        sw_grid.addWidget(self.chk_auto_start, 0, 1)
        sw_grid.addWidget(self.chk_close_ask, 1, 0)
        sw_grid.addWidget(self.chk_close_to_tray, 1, 1)
        sw_grid.addWidget(self.chk_auto_update, 2, 0)
        sw_grid.addWidget(self.chk_keep_children_on_hide, 2, 1)
        sw_col.addWidget(self._lbl_switches)
        sw_col.addLayout(sw_grid)
        cl.addLayout(sw_col)

        theme_col = QVBoxLayout()
        theme_col.setSpacing(6)
        self._lbl_theme = QLabel("界面主题风格", self._card)
        self._lbl_theme.setFont(get_source_han_font(9))

        theme_grid = QGridLayout()
        theme_grid.setContentsMargins(0, 0, 0, 0)
        theme_grid.setHorizontalSpacing(10)
        theme_grid.setColumnStretch(0, 1)
        theme_grid.setColumnStretch(1, 1)

        self.rb_theme_dark = QRadioButton("暗黑高级", self._card)
        self.rb_theme_light = QRadioButton("白色简约", self._card)
        for rb in (self.rb_theme_dark, self.rb_theme_light):
            rb.setFont(get_source_han_font(10))
            rb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            rb.clicked.connect(self._on_theme_clicked)

        self._theme_group = QButtonGroup(self._card)
        self._theme_group.addButton(self.rb_theme_dark)
        self._theme_group.addButton(self.rb_theme_light)
        theme_grid.addWidget(self.rb_theme_dark, 0, 0)
        theme_grid.addWidget(self.rb_theme_light, 0, 1)
        theme_col.addWidget(self._lbl_theme)
        theme_col.addLayout(theme_grid)
        cl.addLayout(theme_col)

        color_col = QVBoxLayout()
        color_col.setSpacing(6)
        self._lbl_color = QLabel("核心点缀色", self._card)
        self._lbl_color.setFont(get_source_han_font(9))

        color_grid = QGridLayout()
        color_grid.setContentsMargins(0, 0, 0, 0)
        color_grid.setHorizontalSpacing(10)
        color_grid.setColumnStretch(0, 1)
        color_grid.setColumnStretch(1, 1)

        self.rb_orange = QRadioButton("琥珀橙", self._card)
        self.rb_green = QRadioButton("翡翠绿", self._card)
        for rb in (self.rb_orange, self.rb_green):
            rb.setFont(get_source_han_font(10))
            rb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            rb.clicked.connect(self._on_theme_clicked)

        self._color_group = QButtonGroup(self._card)
        self._color_group.addButton(self.rb_orange)
        self._color_group.addButton(self.rb_green)
        color_grid.addWidget(self.rb_orange, 0, 0)
        color_grid.addWidget(self.rb_green, 0, 1)
        color_col.addWidget(self._lbl_color)
        color_col.addLayout(color_grid)
        cl.addLayout(color_col)

        ver_row = QHBoxLayout()
        ver_row.setContentsMargins(0, 4, 0, 0)
        ver_row.setSpacing(4)
        self._lbl_version = QLabel(f"IdleMeter · v{CURRENT_VERSION}", self._card)
        self._lbl_version.setFont(get_source_han_font(9))
        self.btn_version_menu = HamburgerMenuButton(self._card, config.accent_color)
        self.btn_version_menu.setToolTip("菜单")
        self.btn_version_menu.clicked.connect(lambda: self._on_version_menu_clicked(self.btn_version_menu))
        ver_row.addStretch(1)
        ver_row.addWidget(self._lbl_version)
        ver_row.addWidget(self.btn_version_menu)
        ver_row.addStretch(1)
        cl.addLayout(ver_row)

        outer.addWidget(self._card)
        self.load_from_config()
        self.apply_theme(config.theme_mode, config.accent_color)
        self.adjustSize()
        self.setFixedSize(MAIN_WIDTH, self.sizeHint().height())

    def load_from_config(self) -> None:
        self._loading = True
        try:
            self.chk_holiday_irrelevant.setChecked(bool(self._config.holiday_irrelevant))
            self.chk_auto_start.setChecked(bool(self._config.auto_start))
            behavior = getattr(self._config, "close_behavior", "ask")
            self.chk_close_ask.setChecked(behavior == "ask")
            self.chk_close_to_tray.setChecked(behavior == "tray")
            self.chk_auto_update.setChecked(bool(getattr(self._config, "auto_update", False)))
            self.chk_keep_children_on_hide.setChecked(bool(getattr(self._config, "keep_children_on_hide", False)))
            if self._config.theme_mode == "light":
                self.rb_theme_light.setChecked(True)
            else:
                self.rb_theme_dark.setChecked(True)
            if self._config.accent_color.upper() in (GREEN_ACCENT, "#00E676"):
                self.rb_green.setChecked(True)
            else:
                self.rb_orange.setChecked(True)
        finally:
            self._loading = False

    def _on_close_ask_toggled(self, checked: bool) -> None:
        if checked and self.chk_close_to_tray.isChecked():
            self.chk_close_to_tray.blockSignals(True)
            self.chk_close_to_tray.setChecked(False)
            self.chk_close_to_tray.blockSignals(False)
        self._save_general()

    def _on_close_tray_toggled(self, checked: bool) -> None:
        if checked and self.chk_close_ask.isChecked():
            self.chk_close_ask.blockSignals(True)
            self.chk_close_ask.setChecked(False)
            self.chk_close_ask.blockSignals(False)
        self._save_general()

    def _on_keep_children_toggled(self, checked: bool) -> None:
        if self._loading:
            return
        self._on_keep_children_changed(bool(checked))

    def _save_general(self) -> None:
        if self._loading:
            return
        self._config.holiday_irrelevant = self.chk_holiday_irrelevant.isChecked()
        prev_auto_start = self._config.auto_start
        self._config.auto_start = self.chk_auto_start.isChecked()
        self._config.auto_update = self.chk_auto_update.isChecked()
        if self.chk_close_to_tray.isChecked():
            self._config.close_behavior = "tray"
        elif self.chk_close_ask.isChecked():
            self._config.close_behavior = "ask"
        else:
            self._config.close_behavior = "exit"
        self._config.save()
        if self._config.auto_start != prev_auto_start:
            set_windows_autostart(self._config.auto_start)
        self._on_settings_changed()

    def _on_theme_clicked(self) -> None:
        if self._loading:
            return
        new_theme = "light" if self.rb_theme_light.isChecked() else "dark"
        new_acc = GREEN_ACCENT if self.rb_green.isChecked() else ORANGE_ACCENT
        if new_theme == self._config.theme_mode and new_acc == self._config.accent_color:
            return
        self._config.theme_mode = new_theme
        self._config.accent_color = new_acc
        self._config.save()
        self._on_theme_changed()

    def apply_theme(self, theme_mode: str, accent_color: str) -> None:
        is_light = theme_mode == "light"
        bg = "#F5F6F8" if is_light else "#18181D"
        border = "#DCDFE6" if is_light else "#2C2C36"
        fg = "#1D1E22" if is_light else "#F5F5F7"
        secondary = "#5A5A66" if is_light else "#C2C2CC"
        muted = "#6E707A" if is_light else "#9A9AA6"
        input_bg = "#FFFFFF" if is_light else "#22222B"
        pill_hover = "#E8EAF0" if is_light else "#2A2A34"

        self._card.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 16px; }}"
        )
        self._lbl_title.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        for lbl in (self._lbl_switches, self._lbl_theme, self._lbl_color, self._lbl_version):
            lbl.setStyleSheet(f"color: {muted}; border: none; background: transparent;")

        self._btn_min.set_light_mode(is_light)
        self._btn_min.set_accent_color(accent_color)
        self._btn_close.set_light_mode(is_light)
        self._btn_close.set_accent_color(accent_color)
        self.btn_version_menu.set_theme_colors(muted, accent_color, pill_hover)

        chk_qss = f"""
            QCheckBox {{
                color: {secondary};
                font-family: 'Source Han Sans CN', '思源黑体 CN', 'SimHei';
                font-size: 12px;
                spacing: 6px;
                background: transparent;
                border: none;
            }}
            QCheckBox::indicator {{
                width: 14px;
                height: 14px;
                border-radius: 7px;
                border: 1.5px solid {muted};
                background-color: {input_bg};
            }}
            QCheckBox::indicator:checked {{
                border-color: {accent_color};
                background-color: {accent_color};
            }}
        """
        for chk in (
            self.chk_holiday_irrelevant,
            self.chk_auto_start,
            self.chk_close_ask,
            self.chk_close_to_tray,
            self.chk_auto_update,
            self.chk_keep_children_on_hide,
        ):
            chk.setStyleSheet(chk_qss)

        radio_qss = f"""
            QRadioButton {{
                color: {secondary};
                font-family: 'Source Han Sans CN', '思源黑体 CN', 'SimHei';
                font-size: 12px;
                spacing: 6px;
                background: transparent;
                border: none;
            }}
            QRadioButton::indicator {{
                width: 14px;
                height: 14px;
                border-radius: 7px;
                border: 1.5px solid {muted};
                background-color: {input_bg};
            }}
            QRadioButton::indicator:checked {{
                border-color: {accent_color};
                background-color: {accent_color};
            }}
        """
        for rb in (self.rb_theme_dark, self.rb_theme_light, self.rb_orange, self.rb_green):
            rb.setStyleSheet(radio_qss)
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


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = AppConfig.load()

        # 法定节假日年份与数据缓存
        self.base_year = datetime.now().year
        self.selected_holiday_year = self.base_year
        self.raw_holidays_by_year = {
            self.base_year: HolidayService.get_initial_raw_data(self.base_year),
            self.base_year + 1: HolidayService.get_initial_raw_data(self.base_year + 1),
        }
        self._last_holiday_render_date: date | None = None
        self._holiday_workers: list[HolidayFetchWorker] = []
        self._synced_holiday_years: set[int] = set()
        self._holiday_popout_dlg: HolidayCalendarDialog | None = None
        self._active_cashier_dlg: WorkSummaryDialog | None = None
        self._active_alarm_dlg: AlarmManagerDialog | None = None
        self._active_countdown_dlg: CountdownSettingsDialog | None = None
        self._active_settings_dlg: SettingsDialog | None = None
        self._active_alarm_alerts: list[AlarmAlertDialog] = []
        self._last_alarm_check_sec: int = -1

        self._drag_pos: QPoint | None = None

        self._tooltip_manager = ThemedToolTipManager(self)
        self._btn_feedback_filter = GlobalButtonPressFeedbackFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._tooltip_manager)
            app.installEventFilter(self._btn_feedback_filter)

        self._dashboard_height = 556
        self.setFixedSize(MAIN_WIDTH, self._dashboard_height)
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        if self.config.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle(APP_BRAND_TITLE)

        self._force_quit = False
        self._client_id: str = f"PT-{uuid.uuid4().hex[:6].upper()}"
        self._cloud_cfg: dict = _load_messages_cache()
        self._my_feedbacks: list[dict] = list(self._cloud_cfg.get("my_feedbacks") or [])
        self._last_feedback_success_ts: float = 0.0
        self._update_check_worker: UpdateCheckWorker | None = None
        self._update_download_worker: UpdateDownloadWorker | None = None
        self._feedback_worker: FeedbackSubmitWorker | None = None
        self._active_feedback_dlg: FeedbackDialog | None = None
        self._active_update_dlg: UpdateDialog | None = None
        self._active_cache_dlg: CacheManagerDialog | None = None
        self._active_about_dlg: AboutDialog | None = None
        self._app_qicon: QIcon | None = None
        self._pending_update_info: dict | None = None
        self._has_new_update: bool = False
        self._has_unread_feedback: bool = False
        self._active_version_menu: VersionMenuPopup | None = None
        self._toast = ToastPopup(self)
        self._cloud_bridge = CloudConfigBridge(self._client_id, self.config.device_id, self)
        self._cloud_bridge.config_ready.connect(self._on_cloud_config_ready)
        self._silent_update_bridge = SilentUpdateBridge(self)
        self._silent_update_bridge.update_found.connect(
            self._on_silent_update_found, Qt.ConnectionType.QueuedConnection
        )
        self._silent_update_bridge.no_update_found.connect(
            lambda: self._set_update_red_dot(False), Qt.ConnectionType.QueuedConnection
        )

        self._activity_tracker = LocalActivityTracker(
            cache_dir=CacheManager.get_effective_cache_dir(self.config)
        )
        self._activity_tracker.start()

        self._init_ui()
        self._init_tray_icon()
        self._apply_theme()
        self.centralWidget().layout().activate()
        self._dashboard_height = self.centralWidget().sizeHint().height()
        self.setFixedSize(MAIN_WIDTH, self._dashboard_height)
        self._update_feedback_badge()
        self._rebuild_holiday_rows()
        self._refresh_alarm_summary()
        self._refresh_metrics()

        self._start_holiday_online_sync(self.base_year)
        self._start_holiday_online_sync(self.base_year + 1)

        # 核心定时器：200ms 刷新一次
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_tick)
        self.timer.start(200)

        self._cloud_bridge.start_polling(CLOUD_FETCH_INTERVAL_MS / 1000.0)

        QTimer.singleShot(SILENT_UPDATE_DELAY_MS, self._silent_update_bridge.check_async)
        self.silent_update_timer = QTimer(self)
        self.silent_update_timer.timeout.connect(self._silent_update_bridge.check_async)
        self.silent_update_timer.start(SILENT_UPDATE_INTERVAL_MS)

    def _refresh_app_icons(self) -> None:
        """按当前主题强调色实时重绘多尺寸（16/32/64）动态矢量应用图标，并同步刷新任务栏、标题栏、托盘与关于窗口。"""
        acc = self.config.accent_color
        qicon = _build_app_qicon(acc, sizes=(16, 32, 64))
        self._app_qicon = qicon
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(qicon)
        self.setWindowIcon(qicon)
        if hasattr(self, "lbl_app_icon"):
            self.lbl_app_icon.setPixmap(_build_app_qpixmap(acc, size=20, hidpi=True))
        if hasattr(self, "tray_icon"):
            self.tray_icon.setIcon(qicon)
            self.tray_icon.setToolTip(APP_BRAND_TITLE)

    def _init_tray_icon(self) -> None:
        tray_icon_obj = _build_app_qicon(self.config.accent_color, sizes=(16, 32, 64))
        self._app_qicon = tray_icon_obj
        self.tray_icon = QSystemTrayIcon(tray_icon_obj, self)
        self.tray_icon.setToolTip(APP_BRAND_TITLE)

        self.tray_menu = QMenu(self)
        self.act_tray_open = QAction("打开", self)
        self.act_tray_open.triggered.connect(self._restore_from_tray)
        self.act_tray_quit = QAction("退出", self)
        self.act_tray_quit.triggered.connect(self._quit_app)
        self.tray_menu.addAction(self.act_tray_open)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(self.act_tray_quit)

        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._restore_from_tray()

    def _get_managed_child_windows(self) -> list[QWidget]:
        cashier = getattr(self, "_active_cashier_dlg", None)
        history = getattr(cashier, "_history_dlg", None) if cashier is not None else None
        candidates = [
            getattr(self, "_holiday_popout_dlg", None),
            cashier,
            history,
            getattr(self, "_active_alarm_dlg", None),
            getattr(self, "_active_countdown_dlg", None),
            getattr(self, "_active_settings_dlg", None),
            getattr(self, "_active_cache_dlg", None),
            getattr(self, "_active_about_dlg", None),
            getattr(self, "_active_feedback_dlg", None),
            getattr(self, "_active_update_dlg", None),
            *(getattr(self, "_active_alarm_alerts", None) or []),
        ]
        res: list[QWidget] = []
        for w in candidates:
            if w is not None:
                try:
                    _ = w.isVisible()
                    res.append(w)
                except RuntimeError:
                    pass
        return res

    def _ensure_child_not_topmost(self, w: QWidget) -> None:
        if w is None or isinstance(w, AlarmAlertDialog):
            return
        try:
            _decouple_win32_window_owner(w, decouple=True, owner_widget=self)
            _set_win32_topmost(w, False)
        except RuntimeError:
            pass

    def _sync_children_win32_ownership(self) -> None:
        decouple = bool(getattr(self.config, "keep_children_on_hide", False) or self.config.always_on_top)
        for w in self._get_managed_child_windows():
            if isinstance(w, AlarmAlertDialog):
                continue
            _decouple_win32_window_owner(w, decouple=decouple, owner_widget=self)
            if self.config.always_on_top:
                _set_win32_topmost(w, False)

    def _on_keep_children_on_hide_toggled(self, checked: bool) -> None:
        self.config.keep_children_on_hide = bool(checked)
        self.config.save()
        self._sync_children_win32_ownership()

    def _on_minimize_main_window(self) -> None:
        keep = bool(getattr(self.config, "keep_children_on_hide", False))
        visible_children = [w for w in self._get_managed_child_windows() if w.isVisible() and not w.isMinimized()]
        if keep:
            for w in visible_children:
                _decouple_win32_window_owner(w, decouple=True, owner_widget=self)
            self.showMinimized()
            for w in visible_children:
                try:
                    if not w.isVisible() or w.isMinimized():
                        w.showNormal()
                    _decouple_win32_window_owner(w, decouple=True, owner_widget=self)
                except RuntimeError:
                    pass
        else:
            self._children_hidden_with_main = list(visible_children)
            for w in visible_children:
                try:
                    w.hide()
                except RuntimeError:
                    pass
            self.showMinimized()

    def _minimize_to_tray(self) -> None:
        if not self.tray_icon.isVisible():
            self.tray_icon.show()
        keep = bool(getattr(self.config, "keep_children_on_hide", False))
        visible_children = [w for w in self._get_managed_child_windows() if w.isVisible() and not w.isMinimized()]
        if keep:
            for w in visible_children:
                _decouple_win32_window_owner(w, decouple=True, owner_widget=self)
            self.hide()
            for w in visible_children:
                try:
                    if not w.isVisible():
                        w.showNormal()
                    _decouple_win32_window_owner(w, decouple=True, owner_widget=self)
                except RuntimeError:
                    pass
        else:
            self._children_hidden_with_main = list(visible_children)
            for w in visible_children:
                try:
                    w.hide()
                except RuntimeError:
                    pass
            self.hide()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._restore_children_hidden_with_main()

    def _restore_children_hidden_with_main(self) -> None:
        hidden_list = list(getattr(self, "_children_hidden_with_main", None) or [])
        self._children_hidden_with_main = []
        for w in hidden_list:
            try:
                w.showNormal()
                w.raise_()
            except RuntimeError:
                pass
        self._sync_children_win32_ownership()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            if not self.isMinimized() and self.isVisible():
                QTimer.singleShot(10, self._restore_children_hidden_with_main)

    def _quit_app(self) -> None:
        self._force_quit = True
        self.close()

    def closeEvent(self, event) -> None:
        if not self._force_quit:
            behavior = getattr(self.config, "close_behavior", "ask")
            if behavior == "tray":
                event.ignore()
                self._minimize_to_tray()
                return
            if behavior == "ask":
                dlg = CloseConfirmDialog(
                    theme_mode=self.config.theme_mode,
                    accent_color=self.config.accent_color,
                    parent=self,
                )
                dlg.exec()
                if dlg.choice == "yes":
                    event.ignore()
                    self._minimize_to_tray()
                    return
                if dlg.choice == "no":
                    self._force_quit = True
                else:
                    event.ignore()
                    return

        if hasattr(self, "_activity_tracker"):
            self._activity_tracker.stop()
        if hasattr(self, "_cloud_bridge"):
            self._cloud_bridge.stop()
        if hasattr(self, "tray_icon"):
            self.tray_icon.hide()
        for w in self._holiday_workers:
            if w.isRunning():
                w.wait(1000)
        super().closeEvent(event)
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        is_light = self.config.theme_mode == "light"
        bg_color = QColor("#F5F6F8") if is_light else QColor("#121214")
        border_color = QColor("#DCDFE6") if is_light else QColor("#26262C")

        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        painter.setBrush(QBrush(bg_color))
        painter.setPen(QPen(border_color, 1.2))
        painter.drawRoundedRect(rect, 20.0, 20.0)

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

    # ------------------------------------------------------------------
    # 子窗口智能侧边定位（多屏工作区感知、左右避障、顶部对齐防底溢出）
    # ------------------------------------------------------------------
    def _get_current_monitor_work_area(self) -> tuple[int, int, int, int]:
        """获取主窗口当前所在显示器的真实工作区边界 (mon_left, mon_top, mon_right, mon_bottom)。"""
        screen = self.screen() or QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()

        if sys.platform == "win32":
            try:
                class _RECT(ctypes.Structure):
                    _fields_ = [
                        ("left", ctypes.c_long),
                        ("top", ctypes.c_long),
                        ("right", ctypes.c_long),
                        ("bottom", ctypes.c_long),
                    ]

                class _MONITORINFO(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", ctypes.c_ulong),
                        ("rcMonitor", _RECT),
                        ("rcWork", _RECT),
                        ("dwFlags", ctypes.c_ulong),
                    ]

                user32 = ctypes.windll.user32
                user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                user32.MonitorFromWindow.restype = ctypes.c_void_p
                user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MONITORINFO)]
                user32.GetMonitorInfoW.restype = ctypes.c_int

                MONITOR_DEFAULTTONEAREST = 2
                hmon = user32.MonitorFromWindow(int(self.winId()), MONITOR_DEFAULTTONEAREST)
                if hmon:
                    mi = _MONITORINFO()
                    mi.cbSize = ctypes.sizeof(_MONITORINFO)
                    if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                        rc_m = mi.rcMonitor
                        rc_w = mi.rcWork
                        if screen is not None:
                            sg = screen.geometry()
                            dpr = max(1.0, float(screen.devicePixelRatio()))
                            mon_left = sg.x() + int(round((rc_w.left - rc_m.left) / dpr))
                            mon_top = sg.y() + int(round((rc_w.top - rc_m.top) / dpr))
                            mon_right = sg.x() + int(round((rc_w.right - rc_m.left) / dpr))
                            mon_bottom = sg.y() + int(round((rc_w.bottom - rc_m.top) / dpr))
                            if mon_right > mon_left and mon_bottom > mon_top:
                                return mon_left, mon_top, mon_right, mon_bottom
                        else:
                            dpr = max(1.0, float(self.devicePixelRatioF()))
                            mon_left = int(round(rc_w.left / dpr))
                            mon_top = int(round(rc_w.top / dpr))
                            mon_right = int(round(rc_w.right / dpr))
                            mon_bottom = int(round(rc_w.bottom / dpr))
                            if mon_right > mon_left and mon_bottom > mon_top:
                                return mon_left, mon_top, mon_right, mon_bottom
            except Exception:
                pass

        if screen is not None:
            avail = screen.availableGeometry()
            return avail.x(), avail.y(), avail.x() + avail.width(), avail.y() + avail.height()
        return 0, 0, 1920, 1080

    def _collect_occupied_window_rects(self, exclude_win: QWidget | None = None) -> list[tuple[int, int, int, int]]:
        """收集主窗口及所有当前已打开可见的功能子窗口屏幕坐标矩形 (x1, y1, x2, y2)，排除 Tooltip/Toast 等临时浮层。"""
        rects: list[tuple[int, int, int, int]] = []
        main_geo = self.frameGeometry()
        rects.append((main_geo.x(), main_geo.y(), main_geo.x() + max(1, main_geo.width()), main_geo.y() + max(1, main_geo.height())))

        skip_types = (ToastPopup, VersionMenuPopup)
        for w in QApplication.topLevelWidgets():
            if w is None or w is self or w is exclude_win:
                continue
            try:
                if not w.isVisible():
                    continue
                if isinstance(w, skip_types):
                    continue
                wtype = w.windowFlags() & Qt.WindowType.WindowType_Mask
                if wtype in (Qt.WindowType.ToolTip, Qt.WindowType.Popup):
                    continue
                if w.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents):
                    continue
                fg = w.frameGeometry()
                if fg.width() <= 1 or fg.height() <= 1:
                    continue
                rects.append((fg.x(), fg.y(), fg.x() + fg.width(), fg.y() + fg.height()))
            except RuntimeError:
                continue
        return rects

    @staticmethod
    def _rect_overlap_area(r1: tuple[int, int, int, int], r2: tuple[int, int, int, int]) -> int:
        dx = max(0, min(r1[2], r2[2]) - max(r1[0], r2[0]))
        dy = max(0, min(r1[3], r2[3]) - max(r1[1], r2[1]))
        return dx * dy

    def position_beside_main(
        self,
        win: QWidget,
        win_w: int | None = None,
        win_h: int | None = None,
        gap: int = 10,
    ) -> tuple[int, int]:
        """全局多窗口智能避障定位：不遮挡主窗口，也不遮挡任何已打开的功能子窗口，并严格限定在当前显示器工作区内。"""
        QApplication.processEvents()
        main_geo = self.frameGeometry()
        main_x = main_geo.x()
        main_y = main_geo.y()
        main_w = max(1, main_geo.width())
        main_h = max(1, main_geo.height())

        if win_w is None or win_w <= 0 or win_h is None or win_h <= 0:
            win.adjustSize()
            hint = win.sizeHint()
            if win_w is None or win_w <= 0:
                win_w = win.width() if win.width() > 0 else max(1, hint.width())
            if win_h is None or win_h <= 0:
                win_h = win.height() if win.height() > 0 else max(1, hint.height())
        win_w = int(win_w)
        win_h = int(win_h)

        mon_left, mon_top, mon_right, mon_bottom = self._get_current_monitor_work_area()
        occupied_rects = self._collect_occupied_window_rects(exclude_win=win)
        main_rect = occupied_rects[0]
        sub_rects = occupied_rects[1:]

        # 统计主窗口右侧 / 左侧已开子窗口的最底边界
        main_mid_x = main_x + main_w / 2.0
        right_bottoms = [r[3] for r in sub_rects if r[0] >= main_x + main_w - 4 or ((r[0] + r[2]) / 2.0) > main_mid_x]
        left_bottoms = [r[3] for r in sub_rects if r[2] <= main_x + 4 or ((r[0] + r[2]) / 2.0) <= main_mid_x]

        raw_candidates: list[tuple[int, int]] = []
        # 候选 1：主窗口右侧，顶部对齐
        raw_candidates.append((main_x + main_w + gap, main_y))
        # 候选 2：主窗口右侧，已占右侧最底部子窗口的下方
        if right_bottoms:
            raw_candidates.append((main_x + main_w + gap, max(right_bottoms) + gap))
        # 候选 3：主窗口左侧，顶部对齐
        raw_candidates.append((main_x - win_w - gap, main_y))
        # 候选 4：主窗口左侧，已占左侧最底部子窗口的下方
        if left_bottoms:
            raw_candidates.append((main_x - win_w - gap, max(left_bottoms) + gap))
        # 候选 5：主窗口正下方 / 正上方
        raw_candidates.append((main_x, main_y + main_h + gap))
        raw_candidates.append((main_x, main_y - win_h - gap))
        # 候选 6：每个已打开子窗口的右侧、左侧、下方、上方邻接点
        for ox1, oy1, ox2, oy2 in sub_rects:
            raw_candidates.append((ox2 + gap, oy1))
            raw_candidates.append((ox1 - win_w - gap, oy1))
            raw_candidates.append((ox1, oy2 + gap))
            raw_candidates.append((ox1, oy1 - win_h - gap))

        # 展开候选列表（若原始 y 略超底部工作区，补充一个底部贴齐微调候选）
        candidates: list[tuple[int, int]] = []
        seen: set[tuple[int, int]] = set()
        for cx, cy in raw_candidates:
            pt = (int(cx), int(cy))
            if pt not in seen:
                seen.add(pt)
                candidates.append(pt)
            if cy + win_h > mon_bottom or cy < mon_top:
                adj_y = max(mon_top, min(int(cy), mon_bottom - win_h))
                pt2 = (int(cx), adj_y)
                if pt2 not in seen:
                    seen.add(pt2)
                    candidates.append(pt2)

        def _in_work_area(cx: int, cy: int) -> bool:
            return (
                cx >= mon_left
                and cy >= mon_top
                and cx + win_w <= mon_right
                and cy + win_h <= mon_bottom
            )

        # 第一优先：寻找完全位于工作区内且与所有已占窗口零重叠的首个候选点
        chosen: tuple[int, int] | None = None
        for cx, cy in candidates:
            if not _in_work_area(cx, cy):
                continue
            cand_rect = (cx, cy, cx + win_w, cy + win_h)
            if all(self._rect_overlap_area(cand_rect, occ) == 0 for occ in occupied_rects):
                chosen = (cx, cy)
                break

        # 极端兜底：屏幕极小无法完全零重叠时，钳制至工作区内并选取重叠面积最小的候选点
        if chosen is None:
            max_x = max(mon_left, mon_right - win_w)
            max_y = max(mon_top, mon_bottom - win_h)
            best_score: tuple[int, int, int] | None = None
            for idx, (cx, cy) in enumerate(candidates):
                clx = max(mon_left, min(int(cx), max_x))
                cly = max(mon_top, min(int(cy), max_y))
                cand_rect = (clx, cly, clx + win_w, cly + win_h)
                total_ov = sum(self._rect_overlap_area(cand_rect, occ) for occ in occupied_rects)
                main_ov = self._rect_overlap_area(cand_rect, main_rect)
                score = (total_ov, main_ov, idx)
                if best_score is None or score < best_score:
                    best_score = score
                    chosen = (clx, cly)

        final_x, final_y = chosen if chosen is not None else (mon_left, mon_top)
        win.resize(win_w, win_h)
        win.move(int(final_x), int(final_y))
        QTimer.singleShot(0, lambda w=win: self._ensure_child_not_topmost(w))
        return int(final_x), int(final_y)


    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------
    def _init_ui(self) -> None:
        central = QWidget(self)
        central.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCentralWidget(central)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(16, 14, 16, 16)
        root_layout.setSpacing(10)

        top_bar = self._build_top_bar()
        root_layout.addWidget(top_bar)

        self.dashboard_page = self._build_dashboard_page()
        root_layout.addWidget(self.dashboard_page, 1)

    def _build_top_bar(self) -> QWidget:
        bar = QWidget(self)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(2, 0, 0, 0)
        layout.setSpacing(2)

        self.lbl_app_icon = QLabel(bar)
        self.lbl_app_icon.setFixedSize(20, 20)
        self.lbl_app_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_app_icon.setToolTip(APP_BRAND_NAME)
        self.lbl_app_icon.setPixmap(_build_app_qpixmap(self.config.accent_color, size=20, hidpi=True))

        self.lbl_app_brand = QLabel(APP_BRAND_NAME, bar)
        self.lbl_app_brand.setFont(get_source_han_font(10, QFont.Weight.Bold))
        self.lbl_app_brand.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        layout.addWidget(self.lbl_app_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addSpacing(4)
        layout.addWidget(self.lbl_app_brand, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)

        self.btn_pin = VectorIconButton("pin", bar, self.config.accent_color)
        self.btn_pin.setToolTip("窗口置顶 (Pin)")
        self.btn_pin.set_active(self.config.always_on_top)
        self.btn_pin.clicked.connect(self._toggle_always_on_top)

        self.btn_gear = VectorIconButton("gear", bar, self.config.accent_color)
        self.btn_gear.setToolTip("偏好设置")
        self.btn_gear.clicked.connect(self._open_settings_dialog)

        self.btn_min = VectorIconButton("min", bar, self.config.accent_color)
        self.btn_min.setToolTip("最小化窗口")
        self.btn_min.clicked.connect(self._on_minimize_main_window)

        self.btn_close = VectorIconButton("close", bar, self.config.accent_color)
        self.btn_close.setToolTip("关闭窗口")
        self.btn_close.clicked.connect(self.close)

        layout.addWidget(self.btn_pin)
        layout.addWidget(self.btn_gear)
        layout.addWidget(self.btn_min)
        layout.addWidget(self.btn_close)
        return bar

    def _build_dashboard_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.setSpacing(10)

        # 2. 主视觉时钟区（大号时间 + 正下方居中当前日期）
        self.clock_card = CardFrame(page, radius=16)
        clock_layout = QVBoxLayout(self.clock_card)
        clock_layout.setContentsMargins(16, 14, 16, 14)
        clock_layout.setSpacing(6)

        time_row = QHBoxLayout()
        time_row.setSpacing(0)
        time_row.addStretch(1)

        clock_font = get_source_han_font(36, QFont.Weight.Bold)
        self.lbl_time_hm = QLabel("11:28", self.clock_card)
        self.lbl_time_hm.setFont(clock_font)
        self.lbl_time_hm.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)

        self.lbl_time_s = QLabel(":33", self.clock_card)
        self.lbl_time_s.setFont(clock_font)
        self.lbl_time_s.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        time_row.addWidget(self.lbl_time_hm)
        time_row.addWidget(self.lbl_time_s)
        time_row.addStretch(1)
        clock_layout.addLayout(time_row)

        self.date_label = QLabel("2026年11月21日 星期六", self.clock_card)
        self.date_label.setFont(get_source_han_font(10, QFont.Weight.Bold))
        self.date_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        clock_layout.addWidget(self.date_label)

        layout.addWidget(self.clock_card)

        self.progress_card = _ClickableCardFrame(page, radius=14)
        self.progress_card.setToolTip("点击设置上下班时间、休息制度与发薪日")
        self.progress_card.clicked.connect(self._open_countdown_settings_dialog)
        prog_layout = QVBoxLayout(self.progress_card)
        prog_layout.setContentsMargins(16, 18, 16, 18)
        prog_layout.setSpacing(12)

        prog_grid = QGridLayout()
        prog_grid.setContentsMargins(0, 0, 0, 0)
        prog_grid.setHorizontalSpacing(6)
        prog_grid.setVerticalSpacing(15)
        prog_grid.setColumnStretch(1, 1)

        # 行 0：下班倒计时
        work_tag_box = QWidget(self.progress_card)
        wt_l = QHBoxLayout(work_tag_box)
        wt_l.setContentsMargins(0, 0, 0, 0)
        wt_l.setSpacing(4)
        self.lbl_icon_work = QLabel(work_tag_box)
        self.lbl_icon_work.setFixedSize(13, 13)
        self.lbl_tag_work = QLabel("下班", work_tag_box)
        self.lbl_tag_work.setFont(get_source_han_font(9, QFont.Weight.Bold))
        wt_l.addWidget(self.lbl_icon_work)
        wt_l.addWidget(self.lbl_tag_work)
        work_tag_box.setFixedWidth(48)

        self.progress_bar = SmoothProgressBar(self.progress_card, self.config.accent_color)
        self.progress_bar.setFixedHeight(9)

        self.lbl_countdown = QLabel("03:42:18", self.progress_card)
        self.lbl_countdown.setFont(get_source_han_font(8, QFont.Weight.Bold))
        self.lbl_countdown.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_countdown.setFixedWidth(74)

        self.lbl_progress_pct = QLabel("68.4%", self.progress_card)
        self.lbl_progress_pct.setFont(get_source_han_font(8, QFont.Weight.Bold))
        self.lbl_progress_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_progress_pct.setFixedWidth(42)

        prog_grid.addWidget(work_tag_box, 0, 0)
        prog_grid.addWidget(self.progress_bar, 0, 1)
        prog_grid.addWidget(self.lbl_countdown, 0, 2)
        prog_grid.addWidget(self.lbl_progress_pct, 0, 3)

        # 行 1：周末 / 休假倒计时
        wk_tag_box = QWidget(self.progress_card)
        wkt_l = QHBoxLayout(wk_tag_box)
        wkt_l.setContentsMargins(0, 0, 0, 0)
        wkt_l.setSpacing(4)
        self.lbl_icon_weekend = QLabel(wk_tag_box)
        self.lbl_icon_weekend.setFixedSize(13, 13)
        self.lbl_tag_weekend = QLabel("周末", wk_tag_box)
        self.lbl_tag_weekend.setFont(get_source_han_font(9, QFont.Weight.Bold))
        wkt_l.addWidget(self.lbl_icon_weekend)
        wkt_l.addWidget(self.lbl_tag_weekend)
        wk_tag_box.setFixedWidth(48)

        self.weekend_bar = SmoothProgressBar(self.progress_card, self.config.accent_color)
        self.weekend_bar.setFixedHeight(9)

        self.lbl_weekend_countdown = QLabel("1天06:08", self.progress_card)
        self.lbl_weekend_countdown.setFont(get_source_han_font(8, QFont.Weight.Bold))
        self.lbl_weekend_countdown.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_weekend_countdown.setFixedWidth(74)

        self.lbl_weekend_pct = QLabel("72.5%", self.progress_card)
        self.lbl_weekend_pct.setFont(get_source_han_font(8, QFont.Weight.Bold))
        self.lbl_weekend_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_weekend_pct.setFixedWidth(42)

        prog_grid.addWidget(wk_tag_box, 1, 0)
        prog_grid.addWidget(self.weekend_bar, 1, 1)
        prog_grid.addWidget(self.lbl_weekend_countdown, 1, 2)
        prog_grid.addWidget(self.lbl_weekend_pct, 1, 3)

        # 行 2：发薪日倒计时
        pd_tag_box = QWidget(self.progress_card)
        pdt_l = QHBoxLayout(pd_tag_box)
        pdt_l.setContentsMargins(0, 0, 0, 0)
        pdt_l.setSpacing(4)
        self.lbl_icon_payday = QLabel(pd_tag_box)
        self.lbl_icon_payday.setFixedSize(13, 13)
        self.lbl_tag_payday = QLabel("发薪", pd_tag_box)
        self.lbl_tag_payday.setFont(get_source_han_font(9, QFont.Weight.Bold))
        pdt_l.addWidget(self.lbl_icon_payday)
        pdt_l.addWidget(self.lbl_tag_payday)
        pd_tag_box.setFixedWidth(48)

        self.payday_bar = SmoothProgressBar(self.progress_card, self.config.accent_color)
        self.payday_bar.setFixedHeight(9)

        self.lbl_payday_countdown = QLabel("26天", self.progress_card)
        self.lbl_payday_countdown.setFont(get_source_han_font(8, QFont.Weight.Bold))
        self.lbl_payday_countdown.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_payday_countdown.setFixedWidth(74)

        self.lbl_payday_pct = QLabel("15.0%", self.progress_card)
        self.lbl_payday_pct.setFont(get_source_han_font(8, QFont.Weight.Bold))
        self.lbl_payday_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_payday_pct.setFixedWidth(42)

        prog_grid.addWidget(pd_tag_box, 2, 0)
        prog_grid.addWidget(self.payday_bar, 2, 1)
        prog_grid.addWidget(self.lbl_payday_countdown, 2, 2)
        prog_grid.addWidget(self.lbl_payday_pct, 2, 3)

        prog_layout.addLayout(prog_grid)
        layout.addWidget(self.progress_card)

        # 4. 第 3 层：通栏横条卡片（闹钟提醒）
        self.card_alarm = _WideEntryCard("bell", "闹钟提醒", "暂无开启提醒", height=62, parent=page)
        self.card_alarm.clicked.connect(self._open_alarm_dialog)
        layout.addWidget(self.card_alarm)

        # 5. 第 4 层（最底部）：等宽双列方块卡片（今日结算 / 节假日历），左右边缘与上方通栏卡片严格齐平
        square_row = QHBoxLayout()
        square_row.setContentsMargins(0, 0, 0, 0)
        square_row.setSpacing(10)

        self.card_work_summary = _SquareEntryCard("receipt", "今日结算", "今日忙", size=159, parent=page)
        self.card_work_summary.clicked.connect(self._open_work_summary_dialog)

        self.card_holiday_cal = _SquareEntryCard("calendar", "节假日历", "法定节假日", size=159, parent=page)
        self.card_holiday_cal.clicked.connect(self._open_holiday_popout_window)

        square_row.addWidget(self.card_work_summary)
        square_row.addWidget(self.card_holiday_cal)
        layout.addLayout(square_row)
        return page

    def _open_holiday_popout_window(self) -> None:
        if self._holiday_popout_dlg is not None and self._holiday_popout_dlg.isVisible():
            self._holiday_popout_dlg.raise_()
            self._holiday_popout_dlg.activateWindow()
            return
        dlg = HolidayCalendarDialog(
            theme_mode=self.config.theme_mode,
            accent_color=self.config.accent_color,
            raw_by_year=self.raw_holidays_by_year,
            holiday_irrelevant=bool(self.config.holiday_irrelevant),
            parent=self,
        )
        dlg.setModal(False)
        dlg.month_changed.connect(self._on_holiday_calendar_month_changed)
        cal_year, _ = dlg.calendar.current_year_month()
        if cal_year not in self._synced_holiday_years:
            self._start_holiday_online_sync(cal_year)
        self._holiday_popout_dlg = dlg
        dlg.adjustSize()
        self.position_beside_main(dlg, dlg.width(), dlg.height(), gap=10)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_holiday_calendar_month_changed(self, year: int, month: int) -> None:
        if year not in self.raw_holidays_by_year:
            self.raw_holidays_by_year[year] = HolidayService.get_initial_raw_data(year)
        if self._holiday_popout_dlg is not None and self._holiday_popout_dlg.isVisible():
            self._holiday_popout_dlg.set_holiday_data(self.raw_holidays_by_year)
        if year not in self._synced_holiday_years:
            self._start_holiday_online_sync(year)

    def _start_holiday_online_sync(self, year: int) -> None:
        self._synced_holiday_years.add(year)
        worker = HolidayFetchWorker(year, self)
        worker.finished_signal.connect(self._on_holiday_synced)
        self._holiday_workers.append(worker)
        worker.start()

    def _on_holiday_synced(self, year: int, raw_data: dict, is_online: bool) -> None:
        if raw_data:
            self.raw_holidays_by_year[year] = raw_data
        self._rebuild_holiday_rows()
        if self._holiday_popout_dlg is not None:
            try:
                self._holiday_popout_dlg.set_holiday_data(self.raw_holidays_by_year)
            except RuntimeError:
                self._holiday_popout_dlg = None

    def _rebuild_holiday_rows(self) -> None:
        """更新「节假日历」正方形入口卡片的近期节假日摘要提示。"""
        today = date.today()
        self._last_holiday_render_date = today
        if not hasattr(self, "card_holiday_cal"):
            return
        if self.config.holiday_irrelevant:
            self.card_holiday_cal.set_subtitle("已设节假日无关")
            return
        entries = []
        for yr in (self.base_year, self.base_year + 1):
            raw = self.raw_holidays_by_year.get(yr, {})
            entries.extend(HolidayService.parse_holidays(raw, today))
        upcoming = [e for e in entries if e.is_ongoing or not e.is_expired]
        if upcoming:
            first = upcoming[0]
            if first.is_ongoing:
                self.card_holiday_cal.set_subtitle(f"{first.name}假期中")
            else:
                self.card_holiday_cal.set_subtitle(f"距{first.name} {first.days_until}天")
        else:
            self.card_holiday_cal.set_subtitle("点击查看日历")

    def _open_countdown_settings_dialog(self) -> None:
        if self._active_countdown_dlg is not None and self._active_countdown_dlg.isVisible():
            self._active_countdown_dlg.load_from_config()
            self._active_countdown_dlg.apply_theme(self.config.theme_mode, self.config.accent_color)
            self._active_countdown_dlg.showNormal()
            self._active_countdown_dlg.raise_()
            self._active_countdown_dlg.activateWindow()
            return
        dlg = CountdownSettingsDialog(
            config=self.config,
            on_changed=self._on_countdown_settings_changed,
            on_position_child=lambda w, ww, wh: self.position_beside_main(w, ww, wh, gap=10),
            parent=self,
        )
        dlg.finished.connect(lambda _r: setattr(self, "_active_countdown_dlg", None))
        self._active_countdown_dlg = dlg
        self.position_beside_main(dlg, dlg.width(), dlg.height(), gap=10)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_countdown_settings_changed(self) -> None:
        self._rebuild_holiday_rows()
        self._refresh_metrics()
        if self._holiday_popout_dlg is not None:
            try:
                self._holiday_popout_dlg.set_holiday_data(self.raw_holidays_by_year)
            except RuntimeError:
                self._holiday_popout_dlg = None
        if self._active_cashier_dlg is not None:
            try:
                self._active_cashier_dlg.refresh_salary_rates()
            except RuntimeError:
                self._active_cashier_dlg = None

    def _open_settings_dialog(self) -> None:
        if self._active_settings_dlg is not None and self._active_settings_dlg.isVisible():
            self._active_settings_dlg.load_from_config()
            self._active_settings_dlg.apply_theme(self.config.theme_mode, self.config.accent_color)
            self._refresh_version_menu_badge()
            self._active_settings_dlg.showNormal()
            self._active_settings_dlg.raise_()
            self._active_settings_dlg.activateWindow()
            return
        dlg = SettingsDialog(
            config=self.config,
            on_settings_changed=self._on_general_settings_changed,
            on_theme_changed=self._apply_theme,
            on_keep_children_changed=self._on_keep_children_on_hide_toggled,
            on_version_menu_clicked=self._on_version_menu_clicked,
            parent=self,
        )
        dlg.finished.connect(self._on_settings_dialog_closed)
        self._active_settings_dlg = dlg
        self.btn_gear.set_active(True)
        self._refresh_version_menu_badge()
        self.position_beside_main(dlg, dlg.width(), dlg.height(), gap=10)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_settings_dialog_closed(self, _res: int = 0) -> None:
        self._active_settings_dlg = None
        self.btn_gear.set_active(False)

    def _on_general_settings_changed(self) -> None:
        self._rebuild_holiday_rows()
        self._refresh_metrics()
        if self._holiday_popout_dlg is not None:
            try:
                self._holiday_popout_dlg.set_holiday_irrelevant(bool(self.config.holiday_irrelevant))
            except RuntimeError:
                self._holiday_popout_dlg = None

    # ------------------------------------------------------------------
    # 主题与配色动态渲染
    # ------------------------------------------------------------------
    def _apply_theme(self) -> None:
        acc = self.config.accent_color
        is_light = self.config.theme_mode == "light"

        if is_light:
            card_bg = "#FFFFFF"
            card_border = "#E4E6EC"
            primary_text = "#18181C"
            secondary_text = "#5A5A66"
            muted_text = "#888894"
            track_color = "#EAECEF"
            pill_bg = "#F2F3F7"
            pill_border = "#E0E2EA"
            pill_text = "#484854"
            pill_hover_bg = "#E8EAF0"
            input_bg = "#F7F8FA"
            input_border = "#D6D8E0"
            cancel_bg = "#EFF0F4"
            cancel_text = "#50505C"
            cancel_border = "#DCDFE6"
            scroll_handle = "#D0D3DC"
            scroll_handle_hover = "#B4B8C4"
        else:
            card_bg = "#17171B"
            card_border = "#232329"
            primary_text = "#FFFFFF"
            secondary_text = "#EAEAEF"
            muted_text = "#7D7D87"
            track_color = "#232329"
            pill_bg = "#1F1F25"
            pill_border = "#2C2C34"
            pill_text = "#C8C8D2"
            pill_hover_bg = "#282830"
            input_bg = "#1F1F25"
            input_border = "#2E2E38"
            cancel_bg = "#23232A"
            cancel_text = "#B0B0BA"
            cancel_border = "#30303A"
            scroll_handle = "#2E2E38"
            scroll_handle_hover = "#444452"

        self.update()
        self._tooltip_manager.set_light_mode(is_light)

        self._refresh_app_icons()
        if hasattr(self, "lbl_app_brand"):
            self.lbl_app_brand.setStyleSheet(f"color: {primary_text}; border: none; background: transparent;")
        self.date_label.setStyleSheet(f"color: {secondary_text};")
        for btn in (self.btn_pin, self.btn_gear, self.btn_min, self.btn_close):
            btn.set_accent_color(acc)
            btn.set_light_mode(is_light)

        self.clock_card.set_colors(card_bg, card_border)
        self.clock_card.update()

        square_hover_bg = "#F7F8FC" if is_light else "#1E1E25"
        self.progress_card.set_hover_colors(card_bg, square_hover_bg, card_border, acc)
        for sq_card in (self.card_work_summary, self.card_holiday_cal, self.card_alarm):
            sq_card.apply_card_theme(
                bg_idle=card_bg,
                bg_hover=square_hover_bg,
                border_idle=card_border,
                accent=acc,
                primary_fg=primary_text,
                muted_fg=muted_text,
            )

        self.lbl_time_hm.setStyleSheet(f"color: {primary_text};")
        self.lbl_time_s.setStyleSheet(f"color: {acc};")

        if hasattr(self, "lbl_icon_work"):
            self.lbl_icon_work.setPixmap(_make_tool_vector_icon("clock_off", acc).pixmap(13, 13))
            self.lbl_icon_weekend.setPixmap(_make_tool_vector_icon("weekend_sun", acc).pixmap(13, 13))
            self.lbl_icon_payday.setPixmap(_make_tool_vector_icon("payday_coin", acc).pixmap(13, 13))
            for lbl_tag in (self.lbl_tag_work, self.lbl_tag_weekend, self.lbl_tag_payday):
                lbl_tag.setStyleSheet(f"color: {primary_text}; border: none; background: transparent;")

        for lbl_cd in (self.lbl_countdown, self.lbl_weekend_countdown, self.lbl_payday_countdown):
            lbl_cd.setStyleSheet(f"color: {secondary_text}; border: none; background: transparent;")

        for lbl_pct in (self.lbl_progress_pct, self.lbl_weekend_pct, self.lbl_payday_pct):
            lbl_pct.setStyleSheet(f"color: {acc}; border: none; background: transparent;")

        for bar in (self.progress_bar, self.weekend_bar, self.payday_bar):
            bar.set_accent_color(acc)
            bar.set_track_color(track_color)

        for dlg in (
            getattr(self, "_active_cashier_dlg", None),
            getattr(self, "_active_alarm_dlg", None),
            getattr(self, "_active_countdown_dlg", None),
            getattr(self, "_active_settings_dlg", None),
            getattr(self, "_active_feedback_dlg", None),
            getattr(self, "_active_update_dlg", None),
            getattr(self, "_active_cache_dlg", None),
            getattr(self, "_active_about_dlg", None),
            *(getattr(self, "_active_alarm_alerts", None) or []),
        ):
            if dlg is not None and hasattr(dlg, "apply_theme"):
                try:
                    dlg.apply_theme(self.config.theme_mode, self.config.accent_color)
                except RuntimeError:
                    pass
        if getattr(self, "_holiday_popout_dlg", None) is not None:
            try:
                self._holiday_popout_dlg.apply_theme(is_light, self.config.accent_color)
            except RuntimeError:
                self._holiday_popout_dlg = None

        if hasattr(self, "tray_menu"):
            self.tray_menu.setStyleSheet(
                f"""
                QMenu {{
                    background-color: {card_bg};
                    color: {primary_text};
                    border: 1px solid {card_border};
                    border-radius: 6px;
                    padding: 4px;
                }}
                QMenu::item {{
                    padding: 5px 18px;
                    border-radius: 4px;
                }}
                QMenu::item:selected {{
                    background-color: {pill_hover_bg};
                    color: {acc};
                }}
                QMenu::separator {{
                    height: 1px;
                    background: {card_border};
                    margin: 3px 6px;
                }}
                """
            )

        self.repaint()

    # ------------------------------------------------------------------
    # 在线检测更新、后台静默检测与原地静默替换
    # ------------------------------------------------------------------
    def _on_auto_update_toggled(self, checked: bool) -> None:
        self.config.auto_update = bool(checked)
        self.config.save()

    @property
    def has_update(self) -> bool:
        return bool(self._has_new_update)

    @property
    def has_feedback_msg(self) -> bool:
        return bool(self._has_unread_feedback)

    @property
    def has_any_notice(self) -> bool:
        return bool(self._has_new_update or self._has_unread_feedback)

    def _refresh_version_menu_badge(self) -> None:
        has_any = self.has_any_notice
        tips: list[str] = []
        if self._has_new_update:
            ver = (self._pending_update_info or {}).get("latest_version", "")
            tips.append(f"发现新版本 v{ver}" if ver else "发现新版本")
        if self._has_unread_feedback:
            tips.append("收到开发者回复")

        if hasattr(self, "btn_gear"):
            self.btn_gear.set_badge(has_any)
            self.btn_gear.setToolTip(f"偏好设置（{'；'.join(tips)}）" if tips else "偏好设置")
            self.btn_gear.update()

        dlg = getattr(self, "_active_settings_dlg", None)
        if dlg is not None and hasattr(dlg, "btn_version_menu"):
            try:
                dlg.btn_version_menu.set_badge(has_any)
                dlg.btn_version_menu.setToolTip("；".join(tips) if tips else "菜单")
                dlg.btn_version_menu.update()
            except RuntimeError:
                pass

        popup = getattr(self, "_active_version_menu", None)
        if popup is not None:
            try:
                popup.set_notice_state(
                    has_update=self._has_new_update,
                    has_feedback_msg=self._has_unread_feedback,
                )
            except RuntimeError:
                self._active_version_menu = None

    def _position_all_red_dots(self) -> None:
        self._refresh_version_menu_badge()

    def _set_update_red_dot(self, visible: bool) -> None:
        self._has_new_update = bool(visible)
        self._refresh_version_menu_badge()

    def _on_version_menu_clicked(self, anchor_btn: QWidget | None = None) -> None:
        ver = CURRENT_VERSION
        log_text = ""
        if self._pending_update_info:
            ver = str(self._pending_update_info.get("latest_version") or CURRENT_VERSION)
            log_text = str(self._pending_update_info.get("changelog") or "")
        anchor = anchor_btn or getattr(getattr(self, "_active_settings_dlg", None), "btn_version_menu", None) or self.btn_gear
        host = anchor.window() or self
        popup = VersionMenuPopup(
            theme_mode=self.config.theme_mode,
            accent_color=self.config.accent_color,
            changelog_ver=ver,
            changelog_text=log_text,
            has_update=self._has_new_update,
            has_feedback_msg=self._has_unread_feedback,
            parent=host,
        )
        self._active_version_menu = popup
        popup.destroyed.connect(lambda _obj=None: setattr(self, "_active_version_menu", None))
        popup.action_triggered.connect(self._on_version_menu_action)
        btn_global = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        x = min(btn_global.x(), host.x() + host.width() - popup.width() - 8)
        x = max(host.x() + 8, x)
        popup.move(x, btn_global.y())
        popup.show()

    def _on_version_menu_action(self, key: str) -> None:
        if key == "feedback":
            self._on_feedback_clicked()
        elif key == "update":
            self._on_check_update_clicked()
        elif key == "download_link":
            self._on_copy_download_link_clicked()
        elif key == "cache":
            self._open_cache_manager_dialog()
        elif key == "about":
            self._open_about_dialog()

    def _open_about_dialog(self) -> None:
        ver = CURRENT_VERSION
        log_text = ""
        if self._pending_update_info:
            ver = str(self._pending_update_info.get("latest_version") or CURRENT_VERSION)
            log_text = str(self._pending_update_info.get("changelog") or "")
        if self._active_about_dlg is not None and self._active_about_dlg.isVisible():
            self._active_about_dlg.set_changelog_info(ver, log_text)
            self._active_about_dlg.apply_theme(self.config.theme_mode, self.config.accent_color)
            self._active_about_dlg.showNormal()
            self._active_about_dlg.raise_()
            self._active_about_dlg.activateWindow()
            return
        dlg = AboutDialog(
            config=self.config,
            changelog_ver=ver,
            changelog_text=log_text,
            parent=self,
        )
        dlg.setModal(False)
        dlg.finished.connect(lambda _res: setattr(self, "_active_about_dlg", None))
        self._active_about_dlg = dlg
        dlg.adjustSize()
        self.position_beside_main(dlg, dlg.width(), dlg.height(), gap=10)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _open_cache_manager_dialog(self) -> None:
        if self._active_cache_dlg is not None and self._active_cache_dlg.isVisible():
            self._active_cache_dlg.refresh_info()
            self._active_cache_dlg.showNormal()
            self._active_cache_dlg.raise_()
            self._active_cache_dlg.activateWindow()
            return
        dlg = CacheManagerDialog(
            config=self.config,
            on_migrated=self._on_cache_migrated,
            parent=self,
        )
        dlg.setModal(False)
        dlg.finished.connect(lambda _res: setattr(self, "_active_cache_dlg", None))
        self._active_cache_dlg = dlg
        dlg.adjustSize()
        self.position_beside_main(dlg, dlg.width(), dlg.height(), gap=10)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_cache_migrated(self, new_root: str) -> None:
        if hasattr(self, "_activity_tracker"):
            self._activity_tracker.set_cache_dir(new_root)
        if self._active_cashier_dlg is not None:
            try:
                self._active_cashier_dlg.set_cache_dir(new_root)
            except RuntimeError:
                self._active_cashier_dlg = None
        if self._active_alarm_dlg is not None:
            try:
                self._active_alarm_dlg.set_cache_dir(new_root)
            except RuntimeError:
                self._active_alarm_dlg = None
        self._refresh_alarm_summary()

    def _on_copy_download_link_clicked(self) -> None:
        exe_name = "IdleMeter.exe"
        accel_url = (
            f"https://ghfast.top/https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}"
            f"/releases/latest/download/{exe_name}"
        )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(accel_url)
        self._toast.show_message(
            "✓ 已复制下载链接",
            is_light=(self.config.theme_mode == "light"),
            duration_ms=1500,
        )

    def _on_silent_update_found(self, info: dict) -> None:
        self._pending_update_info = info
        self._set_update_red_dot(True)
        if self.config.auto_update:
            self._start_silent_auto_update(info)

    def _start_silent_auto_update(self, info: dict) -> None:
        if self._update_download_worker is not None and self._update_download_worker.isRunning():
            return
        exe_dir = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else BASE_DIR
        dest_path = os.path.join(exe_dir, "update_temp.exe")
        latest_ver = info["latest_version"]

        worker = UpdateDownloadWorker(info["download_url"], dest_path, self)

        def _on_silent_dl_done(_path: str) -> None:
            is_light = self.config.theme_mode == "light"
            if not getattr(sys, "frozen", False):
                self._toast.show_message(f"已自动下载新版本 v{latest_ver}（源码模式跳过自动替换）", is_light=is_light)
                return
            self._toast.show_message(f"已自动下载新版本 v{latest_ver}，即将重启完成升级", is_light=is_light)
            QTimer.singleShot(1500, self._execute_bat_update_restart)

        worker.finished_signal.connect(_on_silent_dl_done)
        self._update_download_worker = worker
        worker.start()

    def _open_update_dialog(self, info: dict) -> None:
        if self._active_update_dlg is not None and self._active_update_dlg.isVisible():
            self._active_update_dlg.showNormal()
            self._active_update_dlg.raise_()
            self._active_update_dlg.activateWindow()
            return
        dlg = UpdateDialog(
            current_version=CURRENT_VERSION,
            latest_version=info["latest_version"],
            changelog=info["changelog"],
            theme_mode=self.config.theme_mode,
            accent_color=self.config.accent_color,
            parent=self,
        )
        dlg.setModal(False)
        dlg.download_requested.connect(lambda: self._start_update_download(dlg, info["download_url"]))
        dlg.install_requested.connect(lambda: self._install_update_and_restart(dlg))
        dlg.finished.connect(lambda _res: setattr(self, "_active_update_dlg", None))
        self._active_update_dlg = dlg
        dlg.adjustSize()
        self.position_beside_main(dlg, dlg.width(), dlg.height(), gap=10)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_check_update_clicked(self) -> None:
        if (
            self._pending_update_info is not None
            and _parse_version_tuple(self._pending_update_info.get("latest_version", ""))
            > _parse_version_tuple(CURRENT_VERSION)
        ):
            self._set_update_red_dot(True)
            self._open_update_dialog(self._pending_update_info)
            return

        if self._update_check_worker is not None and self._update_check_worker.isRunning():
            return

        worker = UpdateCheckWorker(self)
        worker.finished_signal.connect(self._on_update_check_done)
        worker.error_signal.connect(self._on_update_check_error)
        self._update_check_worker = worker
        worker.start()

    def _on_update_check_done(self, info: dict) -> None:
        is_light = self.config.theme_mode == "light"

        latest_ver = info["latest_version"]
        if _parse_version_tuple(latest_ver) <= _parse_version_tuple(CURRENT_VERSION):
            self._pending_update_info = None
            self._set_update_red_dot(False)
            self._toast.show_message(f"当前已是最新版本 (v{CURRENT_VERSION})", is_light=is_light)
            return

        self._pending_update_info = info
        self._set_update_red_dot(True)
        self._open_update_dialog(info)

    def _on_update_check_error(self, msg: str) -> None:
        self._toast.show_message(msg, is_light=(self.config.theme_mode == "light"))

    def _start_update_download(self, dlg: UpdateDialog, url: str) -> None:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else BASE_DIR
        dest_path = os.path.join(exe_dir, "update_temp.exe")

        worker = UpdateDownloadWorker(url, dest_path, self)
        worker.progress_signal.connect(dlg.set_progress)
        worker.finished_signal.connect(lambda _path: dlg.set_download_finished())
        worker.error_signal.connect(dlg.set_error)
        self._update_download_worker = worker
        worker.start()

    def _execute_bat_update_restart(self) -> bool:
        exe_path = os.path.abspath(sys.executable)
        exe_dir = os.path.dirname(exe_path)
        exe_name = os.path.basename(exe_path)
        temp_exe = os.path.join(exe_dir, "update_temp.exe")
        bat_path = os.path.join(exe_dir, "install_update.bat")

        if not os.path.exists(temp_exe):
            return False

        bat_content = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            'pushd "%~dp0"\r\n'
            "timeout /t 2 /nobreak >nul\r\n"
            f'move /y "update_temp.exe" "{exe_name}" >nul\r\n'
            "ie4uinit.exe -show >nul 2>&1\r\n"
            "set _MEIPASS=\r\n"
            "set _MEIPASS2=\r\n"
            "set TCL_LIBRARY=\r\n"
            "set TK_LIBRARY=\r\n"
            f'explorer.exe "{exe_path}"\r\n'
            'del "%~f0"\r\n'
        )
        with open(bat_path, "w", encoding="utf-8") as f:
            f.write(bat_content)

        clean_env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("_MEI") and k not in ("TCL_LIBRARY", "TK_LIBRARY")
        }
        subprocess.Popen(
            ["cmd.exe", "/c", bat_path],
            env=clean_env,
            creationflags=subprocess.CREATE_NO_WINDOW,
            close_fds=True,
        )
        if hasattr(self, "_activity_tracker"):
            self._activity_tracker.stop()
        if hasattr(self, "_cloud_bridge"):
            self._cloud_bridge.stop()
        if hasattr(self, "tray_icon"):
            self.tray_icon.hide()
        os._exit(0)

    def _install_update_and_restart(self, dlg: UpdateDialog) -> None:
        if not getattr(sys, "frozen", False):
            dlg.set_error("当前为源码模式，打包为 exe 后可测试替换")
            self._toast.show_message(
                "当前为源码模式，打包为 exe 后可测试替换",
                is_light=(self.config.theme_mode == "light"),
            )
            return

        if not self._execute_bat_update_restart():
            dlg.set_error("未找到更新包 update_temp.exe，请重新下载")

    # ------------------------------------------------------------------
    # 意见反馈弹窗与云端配置处理
    # ------------------------------------------------------------------
    @staticmethod
    def _reply_key(item: dict) -> str:
        return f"{item.get('id', '')}_{item.get('reply_time', '')}"

    def _update_feedback_badge(self) -> None:
        read_set = set(str(x) for x in (self.config.read_reply_keys or []))
        self._has_unread_feedback = any(
            isinstance(item, dict)
            and str(item.get("reply") or "").strip()
            and self._reply_key(item) not in read_set
            for item in self._my_feedbacks
        )
        self._refresh_version_menu_badge()

    def _mark_feedback_replies_read(self) -> None:
        read_list = list(self.config.read_reply_keys or [])
        read_set = set(str(x) for x in read_list)
        changed = False
        for item in self._my_feedbacks:
            if not isinstance(item, dict):
                continue
            if str(item.get("reply") or "").strip():
                rkey = self._reply_key(item)
                if rkey not in read_set:
                    read_list.append(rkey)
                    read_set.add(rkey)
                    changed = True
        if changed:
            self.config.read_reply_keys = read_list
            self.config.save()
        self._has_unread_feedback = False
        self._refresh_version_menu_badge()

    def _on_feedback_clicked(self) -> None:
        self._mark_feedback_replies_read()
        if self._active_feedback_dlg is not None and self._active_feedback_dlg.isVisible():
            self._active_feedback_dlg.showNormal()
            self._active_feedback_dlg.raise_()
            self._active_feedback_dlg.activateWindow()
            return
        dlg = FeedbackDialog(
            theme_mode=self.config.theme_mode,
            accent_color=self.config.accent_color,
            history_items=self._my_feedbacks,
            parent=self,
        )
        dlg.setModal(False)
        dlg.submit_requested.connect(lambda content, contact: self._submit_feedback(dlg, content, contact))
        dlg.finished.connect(lambda _res: setattr(self, "_active_feedback_dlg", None))
        self._active_feedback_dlg = dlg
        self._cloud_bridge.fetch_async()
        dlg.adjustSize()
        self.position_beside_main(dlg, dlg.width(), dlg.height(), gap=10)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _submit_feedback(self, dlg: FeedbackDialog, content: str, contact: str) -> None:
        remain = int(FEEDBACK_COOLDOWN_SEC - (time.monotonic() - self._last_feedback_success_ts))
        if self._last_feedback_success_ts > 0 and remain > 0:
            dlg.set_error(f"提交过于频繁，请等待 {remain} 秒后再试")
            return

        dlg.set_submitting(True)
        worker = FeedbackSubmitWorker(content, contact, self.config.device_id, self)

        def _on_ok() -> None:
            self._last_feedback_success_ts = time.monotonic()
            dlg.accept()
            self._toast.show_message(
                "感谢反馈，已发送至开发者！",
                is_light=(self.config.theme_mode == "light"),
            )

        worker.success_signal.connect(_on_ok)
        worker.error_signal.connect(dlg.set_error)
        self._feedback_worker = worker
        worker.start()

    def _sync_feedback_ui(self) -> None:
        if self._active_feedback_dlg is not None:
            if self._my_feedbacks != self._active_feedback_dlg._history_items:
                self._active_feedback_dlg.update_history(self._my_feedbacks)
            self._mark_feedback_replies_read()
        else:
            self._update_feedback_badge()

    def _on_cloud_config_ready(self, data: dict) -> None:
        if not isinstance(data, dict):
            return
        raw_fb = data.get("my_feedbacks")
        self._my_feedbacks = [item for item in raw_fb if isinstance(item, dict)] if isinstance(raw_fb, list) else []
        self._sync_feedback_ui()
        if data != self._cloud_cfg:
            self._cloud_cfg = data

    # ------------------------------------------------------------------
    # 纯本地「工作总结」交互逻辑
    # ------------------------------------------------------------------
    def _refresh_receipt_summary(self) -> None:
        if not hasattr(self, "card_work_summary"):
            return
        st = self._activity_tracker.get_live_stats()
        self.card_work_summary.set_subtitle(f"今日{st['day_status']}")

    def _open_work_summary_dialog(self) -> None:
        if self._active_cashier_dlg is not None and self._active_cashier_dlg.isVisible():
            self._active_cashier_dlg.refresh_salary_rates()
            self._active_cashier_dlg.showNormal()
            self._active_cashier_dlg.raise_()
            self._active_cashier_dlg.activateWindow()
            return
        cache_dir = CacheManager.get_effective_cache_dir(self.config)
        station_id = format_station_id(self.config.device_id)
        dlg = WorkSummaryDialog(
            tracker=self._activity_tracker,
            get_earned_fn=lambda: 0.0,
            station_id=station_id,
            cache_dir=cache_dir,
            config=self.config,
            theme_mode=self.config.theme_mode,
            accent_color=self.config.accent_color,
            on_toast=lambda msg: self._toast.show_message(msg, is_light=(self.config.theme_mode == "light")),
            on_position_window=lambda w, ww, wh: self.position_beside_main(w, ww, wh, gap=10),
            parent=self,
        )
        dlg.finished.connect(lambda _res: setattr(self, "_active_cashier_dlg", None))
        self._active_cashier_dlg = dlg
        self.position_beside_main(dlg, dlg.width(), dlg.height(), gap=10)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    # ------------------------------------------------------------------
    # 纯本地「闹钟提醒」模块交互与到点弹窗
    # ------------------------------------------------------------------
    def _refresh_alarm_summary(self) -> None:
        if not hasattr(self, "card_alarm"):
            return
        cache_dir = CacheManager.get_effective_cache_dir(self.config)
        items = AlarmStore.load(cache_dir)
        self.card_alarm.set_subtitle(AlarmStore.get_summary_text(items))

    def _open_alarm_dialog(self) -> None:
        cache_dir = CacheManager.get_effective_cache_dir(self.config)
        if self._active_alarm_dlg is not None and self._active_alarm_dlg.isVisible():
            self._active_alarm_dlg.set_cache_dir(cache_dir)
            self._active_alarm_dlg.showNormal()
            self._active_alarm_dlg.raise_()
            self._active_alarm_dlg.activateWindow()
            return
        dlg = AlarmManagerDialog(
            cache_dir=cache_dir,
            theme_mode=self.config.theme_mode,
            accent_color=self.config.accent_color,
            on_changed=self._refresh_alarm_summary,
            width=MAIN_WIDTH,
            parent=self,
        )
        dlg.finished.connect(lambda _res: setattr(self, "_active_alarm_dlg", None))
        self._active_alarm_dlg = dlg
        self.position_beside_main(dlg, dlg.width(), dlg.height(), gap=10)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _check_due_alarms(self) -> None:
        now = datetime.now()
        if now.second == self._last_alarm_check_sec:
            return
        self._last_alarm_check_sec = now.second
        cache_dir = CacheManager.get_effective_cache_dir(self.config)
        due = AlarmStore.check_due_alarms(
            cache_dir,
            now=now,
            config=self.config,
            raw_holidays_by_year=self.raw_holidays_by_year,
        )
        if not due:
            return
        self._refresh_alarm_summary()
        if self._active_alarm_dlg is not None and self._active_alarm_dlg.isVisible():
            self._active_alarm_dlg.refresh_list()
        for item in due:
            alert = AlarmAlertDialog(
                alarm_item=item,
                theme_mode=self.config.theme_mode,
                accent_color=self.config.accent_color,
                parent=self,
            )
            alert.finished.connect(
                lambda _r, d=alert: self._active_alarm_alerts.remove(d) if d in self._active_alarm_alerts else None
            )
            self._active_alarm_alerts.append(alert)
            self.position_beside_main(alert, alert.width(), alert.height(), gap=10)
            alert.show()
            alert.raise_()
            alert.activateWindow()

    # ------------------------------------------------------------------
    # 摸鱼模式 / 工作模式切换 & 极速下载板块
    # ------------------------------------------------------------------
    def _toggle_always_on_top(self) -> None:
        self.config.always_on_top = not self.config.always_on_top
        self.config.save()
        self.btn_pin.set_active(self.config.always_on_top)
        if self.config.always_on_top:
            for w in self._get_managed_child_windows():
                self._ensure_child_not_topmost(w)
        if not _set_win32_topmost(self, self.config.always_on_top):
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.config.always_on_top)
            self.show()
        self._sync_children_win32_ownership()

    @staticmethod
    def _format_compact_pct(pct: float) -> str:
        if pct >= 99.95:
            return "100%"
        return f"{pct:.1f}%"

    @staticmethod
    def _format_compact_work_cd(metrics) -> tuple[str, str]:
        txt = str(metrics.countdown_text or "")
        if "今日休息" in txt:
            return "下班", "今日休息"
        if "已下班" in txt:
            return "下班", "已下班"
        if "距离上班" in txt:
            return "上班", metrics.remain_hms
        return "下班", metrics.remain_hms

    @staticmethod
    def _format_compact_weekend_cd(text: str, is_custom: bool) -> tuple[str, str]:
        tag = "休假" if is_custom else "周末"
        s = str(text or "")
        if "假期中" in s or "休假中" in s:
            return tag, "休假中"
        if "已下班" in s:
            return tag, "已开启"
        if "暂未设置" in s:
            return tag, "未设置"
        m = re.search(r"(\d+)天\s*(\d{2}:\d{2})", s)
        if m:
            return tag, f"{m.group(1)}天{m.group(2)}"
        m2 = re.search(r"(\d{2}:\d{2}:\d{2})", s)
        if m2:
            return tag, m2.group(1)
        return tag, s[:10]

    @staticmethod
    def _format_compact_payday_cd(text: str) -> str:
        s = str(text or "")
        if "今日发薪" in s:
            return "今日发薪"
        m = re.search(r"(\d+)天\s*\((\d+月\d+日)\)", s)
        if m:
            return f"{m.group(1)}天 · {m.group(2).replace('月', '/').replace('日', '')}"
        m2 = re.search(r"(\d+)天", s)
        if m2:
            return f"{m2.group(1)}天"
        return s[:10]

    # ------------------------------------------------------------------
    # 定时刷新逻辑
    # ------------------------------------------------------------------
    def _on_tick(self) -> None:
        self._refresh_metrics()

    def _refresh_metrics(self) -> None:
        metrics = TimeCalculator.calculate(self.config)

        today = date.today()
        if self._last_holiday_render_date != today:
            self._rebuild_holiday_rows()

        self.date_label.setText(metrics.date_str)
        self.lbl_time_hm.setText(metrics.time_hm)
        self.lbl_time_s.setText(f":{metrics.time_s}")
        self._refresh_receipt_summary()
        self._check_due_alarms()

        work_tag, work_cd = self._format_compact_work_cd(metrics)
        self.lbl_tag_work.setText(work_tag)
        self.lbl_countdown.setText(work_cd)
        self.lbl_countdown.setToolTip(metrics.countdown_text)
        self.lbl_progress_pct.setText(self._format_compact_pct(metrics.progress_pct))
        self.lbl_progress_pct.setToolTip(metrics.countdown_text)
        self.progress_bar.set_value(metrics.progress_pct)

        wk_tag, wk_cd = self._format_compact_weekend_cd(
            metrics.weekend_countdown_text,
            getattr(self.config, "work_mode", "double") == "custom",
        )
        self.lbl_tag_weekend.setText(wk_tag)
        self.lbl_weekend_countdown.setText(wk_cd)
        self.lbl_weekend_countdown.setToolTip(metrics.weekend_countdown_text)
        self.lbl_weekend_pct.setText(self._format_compact_pct(metrics.weekend_progress_pct))
        self.lbl_weekend_pct.setToolTip(metrics.weekend_countdown_text)
        self.weekend_bar.set_value(metrics.weekend_progress_pct)

        pd_cd = self._format_compact_payday_cd(metrics.payday_countdown_text)
        self.lbl_payday_countdown.setText(pd_cd)
        self.lbl_payday_countdown.setToolTip(metrics.payday_countdown_text)
        self.lbl_payday_pct.setText(self._format_compact_pct(metrics.payday_progress_pct))
        self.lbl_payday_pct.setToolTip(metrics.payday_countdown_text)
        self.payday_bar.set_value(metrics.payday_progress_pct)


SINGLE_INSTANCE_KEY = "IdleMeter_SingleInstance_Lock"


def main():
    _cleanup_update_artifacts()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)

    # 单实例锁：若已有实例在运行，通知其唤醒并立即退出
    probe = QLocalSocket()
    probe.connectToServer(SINGLE_INSTANCE_KEY)
    if probe.waitForConnected(250):
        probe.write(b"SHOW")
        probe.waitForBytesWritten(250)
        probe.disconnectFromServer()
        sys.exit(0)

    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    instance_server = QLocalServer(app)
    instance_server.listen(SINGLE_INSTANCE_KEY)

    # IdleMeter 启动自检：初始化主窗口并保持与既有统一缓存/配置目录（C:\Users\<用户名>\.摸鱼小工具）完全兼容
    window = MainWindow()
    window._refresh_app_icons()

    def _on_new_instance() -> None:
        conn = instance_server.nextPendingConnection()
        if conn is not None:
            conn.waitForReadyRead(100)
            conn.readAll()
            conn.close()
            conn.deleteLater()
        window._restore_from_tray()

    instance_server.newConnection.connect(_on_new_instance)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
