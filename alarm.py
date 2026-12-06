import calendar
import json
import os
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List

from PySide6.QtCore import QPoint, QPointF, QRectF, QTime, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core import AppConfig, HolidayService, TimeCalculator
from widgets import VectorIconButton


ALARMS_FILENAME = "alarms.json"

ALARM_REPEAT_MODES = (
    ("once", "只提醒一次"),
    ("tomorrow", "次日提醒"),
    ("daily", "每日提醒"),
    ("workday", "工作日提醒"),
    ("monthly", "每月提醒"),
    ("monthly_workday", "每月工作日提醒"),
)
ALARM_REPEAT_MAP = dict(ALARM_REPEAT_MODES)
VALID_REPEAT_KEYS = set(ALARM_REPEAT_MAP.keys())


def _ui_font(size_pt: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setPointSize(size_pt)
    font.setWeight(weight)
    return font


def _make_bell_pixmap(color_hex: str, size: int = 34) -> QPixmap:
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

    s = size / 34.0
    pen = QPen(col, 1.8 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(10.5 * s, 8.5 * s, 13.0 * s, 14.0 * s), 0, 180 * 16)
    p.drawLine(QPointF(10.5 * s, 15.5 * s), QPointF(9.0 * s, 22.0 * s))
    p.drawLine(QPointF(23.5 * s, 15.5 * s), QPointF(25.0 * s, 22.0 * s))
    p.drawLine(QPointF(8.0 * s, 22.0 * s), QPointF(26.0 * s, 22.0 * s))
    p.drawLine(QPointF(17.0 * s, 6.5 * s), QPointF(17.0 * s, 8.5 * s))
    p.drawArc(QRectF(14.5 * s, 21.5 * s, 5.0 * s, 4.5 * s), 180 * 16, 180 * 16)
    p.end()
    return pm


def format_alarm_repeat_badge(item: Dict[str, Any]) -> str:
    rep = str(item.get("repeat") or "once")
    dom = max(1, min(31, int(item.get("day_of_month") or 1)))
    shift = "延后" if str(item.get("workday_shift") or "prev") == "next" else "提前"
    t_date = str(item.get("target_date") or "").strip()
    md = t_date[5:].replace("-", "/") if len(t_date) == 10 else ""
    if rep == "once":
        return f"单次 {md}" if md else "只提醒一次"
    if rep == "tomorrow":
        return f"次日 {md}" if md else "次日提醒"
    if rep == "daily":
        return "每日"
    if rep == "workday":
        return "工作日"
    if rep == "monthly":
        return f"每月{dom}日"
    if rep == "monthly_workday":
        return f"每月{dom}日·{shift}"
    return "只提醒一次"


def format_alarm_repeat_label(item: Dict[str, Any]) -> str:
    rep = str(item.get("repeat") or "once")
    dom = max(1, min(31, int(item.get("day_of_month") or 1)))
    shift = "延后" if str(item.get("workday_shift") or "prev") == "next" else "提前"
    if rep == "once":
        return "只提醒一次"
    if rep == "tomorrow":
        return "次日提醒"
    if rep == "daily":
        return "每日提醒"
    if rep == "workday":
        return "工作日提醒"
    if rep == "monthly":
        return f"每月{dom}日提醒"
    if rep == "monthly_workday":
        return f"每月{dom}日工作日({shift})"
    return "只提醒一次"


class _WheelNumberColumn(QWidget):
    """独立竖向循环数字滚轮列：支持滚轮滑动、点击上下相邻项快速切换。"""

    value_changed = Signal(int)

    def __init__(self, min_val: int, max_val: int, parent=None):
        super().__init__(parent)
        self._min = int(min_val)
        self._max = int(max_val)
        self._span = max(1, self._max - self._min + 1)
        self._val = self._min
        self._is_light = False
        self._accent = "#FF6B00"
        self._hovered_zone = 0  # -1=top, 0=mid/none, 1=bottom
        self.setFixedSize(78, 86)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def value(self) -> int:
        return self._val

    def set_value(self, val: int, emit_signal: bool = False) -> None:
        wrapped = self._min + ((int(val) - self._min) % self._span)
        if wrapped != self._val:
            self._val = wrapped
            self.update()
            if emit_signal:
                self.value_changed.emit(self._val)

    def step(self, delta: int) -> None:
        self.set_value(self._val + delta, emit_signal=True)

    def apply_theme(self, is_light: bool, accent_color: str) -> None:
        self._is_light = is_light
        self._accent = accent_color
        self.update()

    def wheelEvent(self, event) -> None:
        dy = event.angleDelta().y()
        if dy > 0:
            self.step(-1)
        elif dy < 0:
            self.step(1)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        y = event.position().y()
        h = self.height()
        zone = -1 if y < h / 3.0 else (1 if y > (2.0 * h / 3.0) else 0)
        if zone != self._hovered_zone:
            self._hovered_zone = zone
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hovered_zone != 0:
            self._hovered_zone = 0
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            y = event.position().y()
            h = self.height()
            if y < h / 3.0:
                self.step(-1)
            elif y > (2.0 * h / 3.0):
                self.step(1)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = float(self.width()), float(self.height())
        row_h = h / 3.0

        # 中间选中项极淡圆角底条
        sel_bg = QColor(self._accent)
        sel_bg.setAlpha(24 if self._is_light else 34)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(sel_bg))
        p.drawRoundedRect(QRectF(4.0, row_h, w - 8.0, row_h), 8.0, 8.0)

        prev_v = self._min + ((self._val - 1 - self._min) % self._span)
        next_v = self._min + ((self._val + 1 - self._min) % self._span)

        muted = QColor("#8A8D9A" if self._is_light else "#7E8090")
        muted_hover = QColor("#4A4D58" if self._is_light else "#B4B6C4")
        active_col = QColor(self._accent)

        # 上相邻项
        p.setFont(_ui_font(10, QFont.Weight.Normal))
        p.setPen(muted_hover if self._hovered_zone == -1 else muted)
        p.drawText(QRectF(0.0, 0.0, w, row_h), Qt.AlignmentFlag.AlignCenter, f"{prev_v:02d}")

        # 当前选中项
        p.setFont(_ui_font(15, QFont.Weight.Bold))
        p.setPen(active_col)
        p.drawText(QRectF(0.0, row_h, w, row_h), Qt.AlignmentFlag.AlignCenter, f"{self._val:02d}")

        # 下相邻项
        p.setFont(_ui_font(10, QFont.Weight.Normal))
        p.setPen(muted_hover if self._hovered_zone == 1 else muted)
        p.drawText(QRectF(0.0, row_h * 2.0, w, row_h), Qt.AlignmentFlag.AlignCenter, f"{next_v:02d}")
        p.end()


class _WheelTimePicker(QFrame):
    """分体式时:分滚轮时间选择器（左列 00~23，中冒号，右列 00~59）。"""

    time_changed = Signal(QTime)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(6)

        self.hour_col = _WheelNumberColumn(0, 23, self)
        self._lbl_colon = QLabel(":", self)
        self._lbl_colon.setFont(_ui_font(15, QFont.Weight.Bold))
        self._lbl_colon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_colon.setFixedWidth(14)
        self.minute_col = _WheelNumberColumn(0, 59, self)

        self.hour_col.value_changed.connect(lambda _v: self.time_changed.emit(self.time()))
        self.minute_col.value_changed.connect(lambda _v: self.time_changed.emit(self.time()))

        lay.addStretch(1)
        lay.addWidget(self.hour_col)
        lay.addWidget(self._lbl_colon)
        lay.addWidget(self.minute_col)
        lay.addStretch(1)

    def time(self) -> QTime:
        return QTime(self.hour_col.value(), self.minute_col.value())

    def setTime(self, t: QTime) -> None:
        if t.isValid():
            self.hour_col.set_value(t.hour(), emit_signal=False)
            self.minute_col.set_value(t.minute(), emit_signal=False)

    def apply_theme(self, is_light: bool, accent_color: str) -> None:
        bg = "#FFFFFF" if is_light else "#22222B"
        border = "#DCDFE6" if is_light else "#2C2C36"
        fg = "#1D1E22" if is_light else "#F5F5F7"
        self.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 10px; }}"
        )
        self._lbl_colon.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self.hour_col.apply_theme(is_light, accent_color)
        self.minute_col.apply_theme(is_light, accent_color)


class _ChevronIcon(QWidget):
    """极简线条 V 形折叠箭头（收起朝下，展开朝上）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._expanded = False
        self._color = QColor("#8A8D9A")
        self.setFixedSize(12, 12)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_expanded(self, expanded: bool) -> None:
        if self._expanded != bool(expanded):
            self._expanded = bool(expanded)
            self.update()

    def set_color(self, color_hex: str) -> None:
        self._color = QColor(color_hex)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self._color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        if self._expanded:
            p.drawLine(QPointF(cx - 3.5, cy + 1.8), QPointF(cx, cy - 1.8))
            p.drawLine(QPointF(cx, cy - 1.8), QPointF(cx + 3.5, cy + 1.8))
        else:
            p.drawLine(QPointF(cx - 3.5, cy - 1.8), QPointF(cx, cy + 1.8))
            p.drawLine(QPointF(cx, cy + 1.8), QPointF(cx + 3.5, cy - 1.8))
        p.end()


class _ModeSelectorBar(QFrame):
    """标准现代提醒模式选择条：左侧弱化标题 + 右侧当前模式名 + 贴边线条 V 形箭头。"""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hovered = False
        self._expanded = False
        self._is_light = False
        self._accent = "#FF6B00"
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(6)

        self._lbl_title = QLabel("提醒模式", self)
        self._lbl_title.setFont(_ui_font(8, QFont.Weight.Normal))
        self._lbl_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._lbl_value = QLabel("每日提醒", self)
        self._lbl_value.setFont(_ui_font(8, QFont.Weight.Bold))
        self._lbl_value.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._chevron = _ChevronIcon(self)

        lay.addWidget(self._lbl_title)
        lay.addStretch(1)
        lay.addWidget(self._lbl_value)
        lay.addWidget(self._chevron)

    def set_value_text(self, text: str) -> None:
        self._lbl_value.setText(text)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self._chevron.set_expanded(self._expanded)
        self._sync_style()

    def click(self) -> None:
        self.clicked.emit()

    def apply_theme(self, is_light: bool, accent_color: str) -> None:
        self._is_light = is_light
        self._accent = accent_color
        self._sync_style()

    def _sync_style(self) -> None:
        bg = "#FFFFFF" if self._is_light else "#22222B"
        border = self._accent if (self._hovered or self._expanded) else ("#DCDFE6" if self._is_light else "#2C2C36")
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        chevron_col = self._accent if (self._hovered or self._expanded) else ("#9A9DA8" if self._is_light else "#7E8090")

        self.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 9px; }}"
        )
        self._lbl_title.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
        self._lbl_value.setStyleSheet(
            f"color: {self._accent if self._hovered else fg}; border: none; background: transparent;"
        )
        self._chevron.set_color(chevron_col)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._sync_style()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._sync_style()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class AlarmStore:
    """纯本地闹钟提醒持久化存储与 6 模式到点判定引擎。"""

    @staticmethod
    def _file_path(cache_dir: str) -> str:
        return os.path.join(cache_dir, ALARMS_FILENAME)

    @classmethod
    def _resolve_target_date(cls, repeat: str, time_str: str, now: datetime | None = None) -> str:
        now = now or datetime.now()
        if repeat == "tomorrow":
            return (now.date() + timedelta(days=1)).isoformat()
        if repeat == "once":
            now_hm = now.strftime("%H:%M")
            if time_str > now_hm:
                return now.date().isoformat()
            return (now.date() + timedelta(days=1)).isoformat()
        return ""

    @classmethod
    def is_workday(
        cls,
        d: date,
        config: AppConfig | None = None,
        raw_holidays_by_year: Dict[int, Dict[str, Any]] | None = None,
    ) -> bool:
        cfg = config or AppConfig()
        if not cfg.holiday_irrelevant:
            yr_map: Dict[str, Any] = {}
            if raw_holidays_by_year and d.year in raw_holidays_by_year:
                yr_map = raw_holidays_by_year.get(d.year) or {}
            elif d.year == 2026:
                yr_map = HolidayService.FALLBACK_2026
            elif d.year == 2027:
                yr_map = HolidayService.FALLBACK_2027
            mmdd = d.strftime("%m-%d")
            info = yr_map.get(mmdd)
            if isinstance(info, dict):
                return not bool(info.get("holiday", True))
        return not TimeCalculator.is_rest_day(d, cfg)

    @classmethod
    def get_monthly_workday_target(
        cls,
        year: int,
        month: int,
        day_of_month: int,
        shift: str = "prev",
        config: AppConfig | None = None,
        raw_holidays_by_year: Dict[int, Dict[str, Any]] | None = None,
    ) -> date:
        max_d = calendar.monthrange(year, month)[1]
        actual_d = min(max(1, min(31, int(day_of_month))), max_d)
        target = date(year, month, actual_d)
        step = 1 if str(shift) == "next" else -1
        guard = 0
        while not cls.is_workday(target, config=config, raw_holidays_by_year=raw_holidays_by_year) and guard < 20:
            target += timedelta(days=step)
            guard += 1
        return target

    @classmethod
    def _matches_date(
        cls,
        cur: Dict[str, Any],
        today: date,
        config: AppConfig | None = None,
        raw_holidays_by_year: Dict[int, Dict[str, Any]] | None = None,
    ) -> bool:
        rep = str(cur.get("repeat") or "once")
        if rep == "daily":
            return True
        if rep in ("once", "tomorrow"):
            t_date = str(cur.get("target_date") or "").strip()
            if not t_date:
                return True
            return today.isoformat() == t_date
        if rep == "workday":
            return cls.is_workday(today, config=config, raw_holidays_by_year=raw_holidays_by_year)
        if rep == "monthly":
            dom = max(1, min(31, int(cur.get("day_of_month") or 1)))
            actual_d = min(dom, calendar.monthrange(today.year, today.month)[1])
            return today.day == actual_d
        if rep == "monthly_workday":
            dom = max(1, min(31, int(cur.get("day_of_month") or 1)))
            shift = "next" if str(cur.get("workday_shift") or "prev") == "next" else "prev"
            prev_yr, prev_mo = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
            next_yr, next_mo = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
            for yr, mo in ((prev_yr, prev_mo), (today.year, today.month), (next_yr, next_mo)):
                if today == cls.get_monthly_workday_target(
                    yr, mo, dom, shift=shift, config=config, raw_holidays_by_year=raw_holidays_by_year
                ):
                    return True
            return False
        return False

    @classmethod
    def load(cls, cache_dir: str) -> List[Dict[str, Any]]:
        fp = cls._file_path(cache_dir)
        if not os.path.exists(fp):
            return []
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                items = [x for x in data if isinstance(x, dict) and x.get("id") and x.get("time")]
                items.sort(key=lambda x: str(x.get("time") or ""))
                return items
        except Exception:
            pass
        return []

    @classmethod
    def save(cls, cache_dir: str, items: List[Dict[str, Any]]) -> None:
        fp = cls._file_path(cache_dir)
        try:
            os.makedirs(cache_dir, exist_ok=True)
            ordered = sorted(items, key=lambda x: str(x.get("time") or ""))
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(ordered, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @classmethod
    def upsert(cls, cache_dir: str, item: Dict[str, Any], now: datetime | None = None) -> List[Dict[str, Any]]:
        items = cls.load(cache_dir)
        aid = str(item.get("id") or f"ALM-{uuid.uuid4().hex[:8]}")
        rep = str(item.get("repeat") or "once")
        if rep not in VALID_REPEAT_KEYS:
            rep = "once"
        t_str = str(item.get("time") or "09:00")[:5]
        dom = max(1, min(31, int(item.get("day_of_month") or (now or datetime.now()).day)))
        shift = "next" if str(item.get("workday_shift") or "prev") == "next" else "prev"
        t_date = str(item.get("target_date") or "").strip()
        if rep in ("once", "tomorrow") and not t_date:
            t_date = cls._resolve_target_date(rep, t_str, now=now)
        elif rep not in ("once", "tomorrow"):
            t_date = ""

        clean = {
            "id": aid,
            "time": t_str,
            "title": str(item.get("title") or "定时提醒").strip() or "定时提醒",
            "repeat": rep,
            "day_of_month": dom,
            "workday_shift": shift,
            "target_date": t_date,
            "enabled": bool(item.get("enabled", True)),
            "last_fired": str(item.get("last_fired") or ""),
        }
        updated = False
        for i, cur in enumerate(items):
            if str(cur.get("id")) == aid:
                items[i] = clean
                updated = True
                break
        if not updated:
            items.append(clean)
        cls.save(cache_dir, items)
        return cls.load(cache_dir)

    @classmethod
    def set_enabled(
        cls,
        cache_dir: str,
        alarm_id: str,
        enabled: bool,
        now: datetime | None = None,
    ) -> List[Dict[str, Any]]:
        items = cls.load(cache_dir)
        for cur in items:
            if str(cur.get("id")) == str(alarm_id):
                cur["enabled"] = bool(enabled)
                if enabled:
                    cur["last_fired"] = ""
                    rep = str(cur.get("repeat") or "once")
                    if rep in ("once", "tomorrow"):
                        cur["target_date"] = cls._resolve_target_date(rep, str(cur.get("time") or "09:00")[:5], now=now)
                break
        cls.save(cache_dir, items)
        return items

    @classmethod
    def delete(cls, cache_dir: str, alarm_id: str) -> List[Dict[str, Any]]:
        items = [x for x in cls.load(cache_dir) if str(x.get("id")) != str(alarm_id)]
        cls.save(cache_dir, items)
        return items

    @classmethod
    def check_due_alarms(
        cls,
        cache_dir: str,
        now: datetime | None = None,
        config: AppConfig | None = None,
        raw_holidays_by_year: Dict[int, Dict[str, Any]] | None = None,
    ) -> List[Dict[str, Any]]:
        now = now or datetime.now()
        today = now.date()
        hm = now.strftime("%H:%M")
        stamp = now.strftime("%Y-%m-%d %H:%M")
        items = cls.load(cache_dir)
        due: List[Dict[str, Any]] = []
        changed = False
        for cur in items:
            if not cur.get("enabled"):
                continue
            if str(cur.get("time")) != hm or str(cur.get("last_fired") or "") == stamp:
                continue
            if not cls._matches_date(cur, today, config=config, raw_holidays_by_year=raw_holidays_by_year):
                continue
            cur["last_fired"] = stamp
            if str(cur.get("repeat") or "once") in ("once", "tomorrow"):
                cur["enabled"] = False
            due.append(dict(cur))
            changed = True
        if changed:
            cls.save(cache_dir, items)
        return due

    @classmethod
    def get_summary_text(cls, items: List[Dict[str, Any]], now: datetime | None = None) -> str:
        active = sorted((x for x in items if x.get("enabled")), key=lambda x: str(x.get("time") or ""))
        if not active:
            return "暂无开启提醒"
        now_hm = (now or datetime.now()).strftime("%H:%M")
        later = [x for x in active if str(x.get("time") or "") > now_hm]
        nxt = later[0] if later else active[0]
        t_str = str(nxt.get("time") or "")
        title = str(nxt.get("title") or "定时提醒").strip()
        if len(title) > 8:
            title = title[:8] + "…"
        return f"下次 {t_str} · {title}"


class AlarmAlertDialog(QDialog):
    """到点轻量提醒弹窗（置顶、跟随全局深浅主题与点缀色）。"""

    def __init__(
        self,
        alarm_item: Dict[str, Any],
        theme_mode: str = "dark",
        accent_color: str = "#FF6B00",
        parent=None,
    ):
        super().__init__(parent)
        self._item = dict(alarm_item)
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        self._drag_pos: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setFixedSize(316, 178)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._card = QFrame(self)
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        self._lbl_icon = QLabel(self._card)
        self._lbl_icon.setFixedSize(34, 34)
        self._lbl_icon.setStyleSheet("border: none; background: transparent;")

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        self._lbl_time = QLabel(str(self._item.get("time") or ""), self._card)
        self._lbl_time.setFont(_ui_font(15, QFont.Weight.Bold))
        rep_txt = format_alarm_repeat_label(self._item)
        self._lbl_tag = QLabel(f"闹钟提醒 · {rep_txt}", self._card)
        self._lbl_tag.setFont(_ui_font(8))
        info_col.addWidget(self._lbl_time)
        info_col.addWidget(self._lbl_tag)

        head.addWidget(self._lbl_icon)
        head.addLayout(info_col, 1)
        cl.addLayout(head)

        self._lbl_title = QLabel(str(self._item.get("title") or "定时提醒"), self._card)
        self._lbl_title.setFont(_ui_font(11, QFont.Weight.Bold))
        self._lbl_title.setWordWrap(True)
        cl.addWidget(self._lbl_title, 1)

        self._btn_ok = QPushButton("知道了", self._card)
        self._btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_ok.setFixedHeight(34)
        self._btn_ok.setFont(_ui_font(9, QFont.Weight.Bold))
        self._btn_ok.clicked.connect(self.close)
        cl.addWidget(self._btn_ok)

        outer.addWidget(self._card)
        self.apply_theme(theme_mode, accent_color)

    def apply_theme(self, theme_mode: str, accent_color: str) -> None:
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        bg = "#FFFFFF" if self._is_light else "#18181D"
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"

        self._card.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1.4px solid {accent_color}; border-radius: 16px; }}"
        )
        self._lbl_icon.setPixmap(_make_bell_pixmap(accent_color, 34))
        self._lbl_time.setStyleSheet(f"color: {accent_color}; border: none; background: transparent;")
        self._lbl_tag.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
        self._lbl_title.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self._btn_ok.setStyleSheet(
            f"QPushButton {{ background-color: {accent_color}; color: #FFFFFF; border: none; border-radius: 9px; }}"
            f"QPushButton:hover {{ background-color: {QColor(accent_color).lighter(110).name()}; }}"
        )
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


class AlarmManagerDialog(QDialog):
    """「闹钟提醒」管理子窗口：分体式滚轮选时、折叠式 6 模式选择、1~31 日历网格与节假日提前/延后配置。"""

    def __init__(
        self,
        cache_dir: str,
        theme_mode: str = "dark",
        accent_color: str = "#FF6B00",
        on_changed: Callable[[], None] | None = None,
        width: int = 360,
        parent=None,
    ):
        super().__init__(parent)
        self._cache_dir = cache_dir
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        self._on_changed = on_changed
        self._drag_pos: QPoint | None = None
        self._editing_id: str | None = None
        self._repeat_mode: str = "daily"
        self._selected_day: int = datetime.now().day
        self._workday_shift: str = "prev"
        self._mode_expanded: bool = False
        self._repeat_btns: Dict[str, QPushButton] = {}
        self._day_btns: Dict[int, QPushButton] = {}

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setFixedSize(width, 600)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._card = QFrame(self)
        root = QVBoxLayout(self._card)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(2)
        self._lbl_title = QLabel("闹钟提醒", self._card)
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

        self._editor_box = QFrame(self._card)
        el = QVBoxLayout(self._editor_box)
        el.setContentsMargins(12, 10, 12, 10)
        el.setSpacing(8)

        # 1. 分体式滚轮时间选择器
        self._time_picker = _WheelTimePicker(self._editor_box)
        self._time_picker.setTime(QTime.currentTime().addSecs(600))
        el.addWidget(self._time_picker)

        # 2. 折叠式提醒模式选择器（左标题 + 右选项 + 贴边线条 V 箭头）
        self._btn_mode_toggle = _ModeSelectorBar(self._editor_box)
        self._btn_mode_toggle.clicked.connect(self._toggle_mode_dropdown)
        el.addWidget(self._btn_mode_toggle)

        self._mode_dropdown = QFrame(self._editor_box)
        md_grid = QGridLayout(self._mode_dropdown)
        md_grid.setContentsMargins(6, 6, 6, 6)
        md_grid.setHorizontalSpacing(6)
        md_grid.setVerticalSpacing(6)
        for col in range(2):
            md_grid.setColumnStretch(col, 1)

        for idx, (key, label) in enumerate(ALARM_REPEAT_MODES):
            btn = QPushButton(label, self._mode_dropdown)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(26)
            btn.setFont(_ui_font(8, QFont.Weight.Bold))
            btn.clicked.connect(lambda _c=False, k=key: self._select_mode_and_collapse(k))
            self._repeat_btns[key] = btn
            md_grid.addWidget(btn, idx // 2, idx % 2)
        self._mode_dropdown.setVisible(False)
        el.addWidget(self._mode_dropdown)

        # 3. 动态展开的 1~31 日历网格 + 节假日/周末提前或延后选项
        self._monthly_panel = QFrame(self._editor_box)
        mp_lay = QVBoxLayout(self._monthly_panel)
        mp_lay.setContentsMargins(8, 8, 8, 8)
        mp_lay.setSpacing(6)

        self._lbl_day_head = QLabel("", self._monthly_panel)
        self._lbl_day_head.setFont(_ui_font(8, QFont.Weight.Bold))
        mp_lay.addWidget(self._lbl_day_head)

        day_grid = QGridLayout()
        day_grid.setContentsMargins(0, 0, 0, 0)
        day_grid.setHorizontalSpacing(4)
        day_grid.setVerticalSpacing(4)
        for col in range(7):
            day_grid.setColumnStretch(col, 1)

        for day_num in range(1, 32):
            dbtn = QPushButton(str(day_num), self._monthly_panel)
            dbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            dbtn.setFixedHeight(22)
            dbtn.setFont(_ui_font(8, QFont.Weight.Bold))
            dbtn.clicked.connect(lambda _c=False, d=day_num: self._set_selected_day(d))
            self._day_btns[day_num] = dbtn
            day_grid.addWidget(dbtn, (day_num - 1) // 7, (day_num - 1) % 7)
        mp_lay.addLayout(day_grid)

        self._shift_box = QWidget(self._monthly_panel)
        sh_col = QVBoxLayout(self._shift_box)
        sh_col.setContentsMargins(0, 2, 0, 0)
        sh_col.setSpacing(4)

        sh_row = QHBoxLayout()
        sh_row.setSpacing(6)
        self._lbl_shift_cap = QLabel("遇节假日/周末", self._shift_box)
        self._lbl_shift_cap.setFont(_ui_font(8))

        self._btn_shift_prev = QPushButton("提前", self._shift_box)
        self._btn_shift_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_shift_prev.setFixedSize(56, 24)
        self._btn_shift_prev.setFont(_ui_font(8, QFont.Weight.Bold))
        self._btn_shift_prev.clicked.connect(lambda: self._set_workday_shift("prev"))

        self._btn_shift_next = QPushButton("延后", self._shift_box)
        self._btn_shift_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_shift_next.setFixedSize(56, 24)
        self._btn_shift_next.setFont(_ui_font(8, QFont.Weight.Bold))
        self._btn_shift_next.clicked.connect(lambda: self._set_workday_shift("next"))

        sh_row.addWidget(self._lbl_shift_cap)
        sh_row.addStretch(1)
        sh_row.addWidget(self._btn_shift_prev)
        sh_row.addWidget(self._btn_shift_next)
        sh_col.addLayout(sh_row)

        self._lbl_shift_hint = QLabel("", self._shift_box)
        self._lbl_shift_hint.setFont(_ui_font(7))
        self._lbl_shift_hint.setWordWrap(True)
        sh_col.addWidget(self._lbl_shift_hint)

        mp_lay.addWidget(self._shift_box)
        self._monthly_panel.setVisible(False)
        el.addWidget(self._monthly_panel)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self._edit_title = QLineEdit(self._editor_box)
        self._edit_title.setFixedHeight(32)
        self._edit_title.setFont(_ui_font(8))
        self._edit_title.setPlaceholderText("输入提醒内容，如 喝水、开会、发薪")
        self._edit_title.returnPressed.connect(self._on_submit)

        self._btn_submit = QPushButton("添加", self._editor_box)
        self._btn_submit.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_submit.setFixedSize(58, 32)
        self._btn_submit.setFont(_ui_font(8, QFont.Weight.Bold))
        self._btn_submit.clicked.connect(self._on_submit)

        self._btn_cancel_edit = QPushButton("取消", self._editor_box)
        self._btn_cancel_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_cancel_edit.setFixedSize(44, 32)
        self._btn_cancel_edit.setFont(_ui_font(8))
        self._btn_cancel_edit.setVisible(False)
        self._btn_cancel_edit.clicked.connect(self._cancel_edit)

        row2.addWidget(self._edit_title, 1)
        row2.addWidget(self._btn_submit)
        row2.addWidget(self._btn_cancel_edit)
        el.addLayout(row2)
        root.addWidget(self._editor_box)

        self._list_panel = QFrame(self._card)
        lp = QVBoxLayout(self._list_panel)
        lp.setContentsMargins(10, 8, 8, 8)
        lp.setSpacing(6)

        self._scroll = QScrollArea(self._list_panel)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.viewport().setStyleSheet("background: transparent;")

        self._list_widget = QWidget()
        self._list_widget.setStyleSheet("background: transparent;")
        self._list_layout = QVBoxLayout(self._list_widget)
        self._list_layout.setContentsMargins(0, 2, 4, 2)
        self._list_layout.setSpacing(7)
        self._scroll.setWidget(self._list_widget)
        lp.addWidget(self._scroll, 1)
        root.addWidget(self._list_panel, 1)

        outer.addWidget(self._card)
        self._set_repeat(self._repeat_mode)
        self.apply_theme(theme_mode, accent_color)

    def set_cache_dir(self, cache_dir: str) -> None:
        self._cache_dir = cache_dir
        self.refresh_list()

    def _toggle_mode_dropdown(self) -> None:
        self._mode_expanded = not self._mode_expanded
        self._mode_dropdown.setVisible(self._mode_expanded)
        self._update_mode_header_text()

    def _select_mode_and_collapse(self, mode: str) -> None:
        self._mode_expanded = False
        self._mode_dropdown.setVisible(False)
        self._set_repeat(mode)

    def _update_mode_header_text(self) -> None:
        label = ALARM_REPEAT_MAP.get(self._repeat_mode, "只提醒一次")
        self._btn_mode_toggle.set_value_text(label)
        self._btn_mode_toggle.set_expanded(self._mode_expanded)

    def _set_repeat(self, mode: str) -> None:
        self._repeat_mode = mode if mode in VALID_REPEAT_KEYS else "once"
        is_monthly = self._repeat_mode in ("monthly", "monthly_workday")
        self._monthly_panel.setVisible(is_monthly)
        self._shift_box.setVisible(self._repeat_mode == "monthly_workday")
        self._update_mode_header_text()
        self._update_day_header_text()
        self._update_shift_hint()
        self._update_selector_styles()

    def _set_selected_day(self, day_num: int) -> None:
        self._selected_day = max(1, min(31, int(day_num)))
        self._update_day_header_text()
        self._update_day_btn_styles()

    def _set_workday_shift(self, shift: str) -> None:
        self._workday_shift = "next" if shift == "next" else "prev"
        self._update_shift_hint()
        self._update_shift_btn_styles()

    def _update_day_header_text(self) -> None:
        if self._repeat_mode == "monthly":
            self._lbl_day_head.setText(f"每月 {self._selected_day} 日（无该日则适配当月最后一天）")
        else:
            self._lbl_day_head.setText(f"目标日期：每月 {self._selected_day} 日")

    def _update_shift_hint(self) -> None:
        if self._workday_shift == "next":
            self._lbl_shift_hint.setText("遇周末或法定节假日，延后至后一个工作日（如周一）")
        else:
            self._lbl_shift_hint.setText("遇周末或法定节假日，提前至前一个工作日（如周五）")

    def _update_selector_styles(self) -> None:
        acc = self._accent
        idle_bg = "#ECEDF2" if self._is_light else "#262632"
        idle_fg = "#686874" if self._is_light else "#9A9AA8"
        for key, btn in self._repeat_btns.items():
            if self._repeat_mode == key:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {acc}; color: #FFFFFF; border: none; border-radius: 7px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {idle_bg}; color: {idle_fg}; border: none; border-radius: 7px; }}"
                    f"QPushButton:hover {{ color: {acc}; }}"
                )
        self._update_day_btn_styles()
        self._update_shift_btn_styles()

    def _update_day_btn_styles(self) -> None:
        acc = self._accent
        idle_bg = "#ECEDF2" if self._is_light else "#262632"
        idle_fg = "#1D1E22" if self._is_light else "#D8D9E2"
        for day_num, btn in self._day_btns.items():
            if day_num == self._selected_day:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {acc}; color: #FFFFFF; border: none; border-radius: 6px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {idle_bg}; color: {idle_fg}; border: none; border-radius: 6px; }}"
                    f"QPushButton:hover {{ color: {acc}; }}"
                )

    def _update_shift_btn_styles(self) -> None:
        acc = self._accent
        idle_bg = "#ECEDF2" if self._is_light else "#262632"
        idle_fg = "#686874" if self._is_light else "#9A9AA8"
        for btn, key in ((self._btn_shift_prev, "prev"), (self._btn_shift_next, "next")):
            if self._workday_shift == key:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {acc}; color: #FFFFFF; border: none; border-radius: 6px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {idle_bg}; color: {idle_fg}; border: none; border-radius: 6px; }}"
                    f"QPushButton:hover {{ color: {acc}; }}"
                )

    def _on_submit(self) -> None:
        t_str = self._time_picker.time().toString("HH:mm")
        title = self._edit_title.text().strip() or "定时提醒"
        AlarmStore.upsert(
            self._cache_dir,
            {
                "id": self._editing_id or f"ALM-{uuid.uuid4().hex[:8]}",
                "time": t_str,
                "title": title,
                "repeat": self._repeat_mode,
                "day_of_month": self._selected_day,
                "workday_shift": self._workday_shift,
                "enabled": True,
                "last_fired": "",
            },
        )
        self._cancel_edit()
        self.refresh_list()
        if self._on_changed:
            self._on_changed()

    def _start_edit(self, item: Dict[str, Any]) -> None:
        self._editing_id = str(item.get("id"))
        parts = str(item.get("time") or "09:00").split(":")
        try:
            self._time_picker.setTime(QTime(int(parts[0]), int(parts[1])))
        except Exception:
            pass
        self._edit_title.setText(str(item.get("title") or ""))
        self._selected_day = max(1, min(31, int(item.get("day_of_month") or datetime.now().day)))
        self._workday_shift = "next" if str(item.get("workday_shift") or "prev") == "next" else "prev"
        self._mode_expanded = False
        self._mode_dropdown.setVisible(False)
        self._set_repeat(str(item.get("repeat") or "once"))
        self._btn_submit.setText("更新")
        self._btn_cancel_edit.setVisible(True)
        self._edit_title.setFocus()

    def _cancel_edit(self) -> None:
        self._editing_id = None
        self._edit_title.clear()
        self._btn_submit.setText("添加")
        self._btn_cancel_edit.setVisible(False)

    def _on_toggle_item(self, aid: str, checked: bool) -> None:
        AlarmStore.set_enabled(self._cache_dir, aid, checked)
        self.refresh_list()
        if self._on_changed:
            self._on_changed()

    def _on_delete_item(self, aid: str) -> None:
        if self._editing_id == aid:
            self._cancel_edit()
        AlarmStore.delete(self._cache_dir, aid)
        self.refresh_list()
        if self._on_changed:
            self._on_changed()

    def refresh_list(self) -> None:
        while self._list_layout.count():
            it = self._list_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        items = AlarmStore.load(self._cache_dir)
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        row_bg = "#FFFFFF" if self._is_light else "#22222B"
        border = "#E2E5EC" if self._is_light else "#2F2F3B"
        pill_bg = "#ECEDF2" if self._is_light else "#2B2B36"
        pill_hover = "#DFE2EC" if self._is_light else "#363646"
        input_bg = "#F7F8FA" if self._is_light else "#1C1C24"

        if not items:
            empty = QLabel("暂无闹钟提醒，在上方添加即可生效", self._list_widget)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setFont(_ui_font(9))
            empty.setStyleSheet(f"color: {muted}; padding: 36px 8px; border: none; background: transparent;")
            self._list_layout.addWidget(empty)
            self._list_layout.addStretch(1)
            return

        chk_qss = f"""
            QCheckBox {{ spacing: 4px; background: transparent; border: none; }}
            QCheckBox::indicator {{
                width: 14px; height: 14px; border-radius: 7px;
                border: 1.5px solid {muted}; background-color: {input_bg};
            }}
            QCheckBox::indicator:checked {{
                border-color: {self._accent}; background-color: {self._accent};
            }}
        """
        btn_qss = (
            f"QPushButton {{ background-color: {pill_bg}; color: {fg}; border: none; border-radius: 6px; padding: 2px 8px; }}"
            f"QPushButton:hover {{ background-color: {pill_hover}; color: {self._accent}; }}"
        )

        for item in items:
            aid = str(item["id"])
            card = QFrame(self._list_widget)
            card.setStyleSheet(
                f"QFrame {{ background-color: {row_bg}; border: 1px solid {border}; border-radius: 10px; }}"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(5)

            top_r = QHBoxLayout()
            top_r.setSpacing(6)
            chk = QCheckBox("", card)
            chk.setCursor(Qt.CursorShape.PointingHandCursor)
            chk.setChecked(bool(item.get("enabled", True)))
            chk.setStyleSheet(chk_qss)
            chk.toggled.connect(lambda c, i=aid: self._on_toggle_item(i, c))

            lbl_t = QLabel(str(item.get("time") or ""), card)
            lbl_t.setFont(_ui_font(11, QFont.Weight.Bold))
            lbl_t.setStyleSheet(
                f"color: {self._accent if item.get('enabled') else muted}; border: none; background: transparent;"
            )

            rep_txt = format_alarm_repeat_badge(item)
            lbl_rep = QLabel(rep_txt, card)
            lbl_rep.setFont(_ui_font(7, QFont.Weight.Bold))
            lbl_rep.setStyleSheet(
                f"color: {muted}; background-color: {pill_bg}; border: none; border-radius: 5px; padding: 1px 6px;"
            )

            btn_edit = QPushButton("编辑", card)
            btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_edit.setFixedHeight(22)
            btn_edit.setFont(_ui_font(8))
            btn_edit.setStyleSheet(btn_qss)
            btn_edit.clicked.connect(lambda _c=False, it=dict(item): self._start_edit(it))

            btn_del = QPushButton("删除", card)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setFixedHeight(22)
            btn_del.setFont(_ui_font(8))
            btn_del.setStyleSheet(btn_qss)
            btn_del.clicked.connect(lambda _c=False, i=aid: self._on_delete_item(i))

            top_r.addWidget(chk)
            top_r.addWidget(lbl_t)
            top_r.addWidget(lbl_rep)
            top_r.addStretch(1)
            top_r.addWidget(btn_edit)
            top_r.addWidget(btn_del)
            cl.addLayout(top_r)

            lbl_name = QLabel(str(item.get("title") or "定时提醒"), card)
            lbl_name.setFont(_ui_font(8))
            lbl_name.setStyleSheet(
                f"color: {fg if item.get('enabled') else muted}; border: none; background: transparent; padding-left: 20px;"
            )
            cl.addWidget(lbl_name)

            self._list_layout.addWidget(card)

        self._list_layout.addStretch(1)

    def apply_theme(self, theme_mode: str, accent_color: str) -> None:
        self._is_light = theme_mode == "light"
        self._accent = accent_color
        bg = "#F5F6F8" if self._is_light else "#151519"
        panel_bg = "#ECEEF3" if self._is_light else "#1B1B22"
        sub_bg = "#FFFFFF" if self._is_light else "#202028"
        border = "#DCDFE6" if self._is_light else "#2C2C36"
        fg = "#1D1E22" if self._is_light else "#F5F5F7"
        muted = "#6E707A" if self._is_light else "#9A9AA6"
        input_bg = "#FFFFFF" if self._is_light else "#22222B"
        scroll_handle = "#C5C8D4" if self._is_light else "#3A3A46"

        self._card.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 16px; }}"
        )
        panel_qss = f"QFrame {{ background-color: {panel_bg}; border: 1px solid {border}; border-radius: 12px; }}"
        sub_panel_qss = f"QFrame {{ background-color: {sub_bg}; border: 1px solid {border}; border-radius: 9px; }}"
        self._editor_box.setStyleSheet(panel_qss)
        self._list_panel.setStyleSheet(panel_qss)
        self._mode_dropdown.setStyleSheet(sub_panel_qss)
        self._monthly_panel.setStyleSheet(sub_panel_qss)

        self._lbl_title.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self._lbl_day_head.setStyleSheet(f"color: {muted}; border: none; background: transparent;")
        self._lbl_shift_cap.setStyleSheet(f"color: {fg}; border: none; background: transparent;")
        self._lbl_shift_hint.setStyleSheet(f"color: {muted}; border: none; background: transparent;")

        self._time_picker.apply_theme(self._is_light, accent_color)
        self._btn_min.set_light_mode(self._is_light)
        self._btn_min.set_accent_color(accent_color)
        self._btn_close.set_light_mode(self._is_light)
        self._btn_close.set_accent_color(accent_color)

        self._btn_mode_toggle.apply_theme(self._is_light, accent_color)
        self._edit_title.setStyleSheet(
            f"QLineEdit {{ background-color: {input_bg}; color: {fg}; border: 1px solid {border}; "
            f"border-radius: 9px; padding: 0px 10px; }}"
            f"QLineEdit:focus {{ border-color: {accent_color}; }}"
        )
        self._btn_submit.setStyleSheet(
            f"QPushButton {{ background-color: {accent_color}; color: #FFFFFF; border: none; border-radius: 7px; }}"
            f"QPushButton:hover {{ background-color: {QColor(accent_color).lighter(110).name()}; }}"
        )
        self._btn_cancel_edit.setStyleSheet(
            f"QPushButton {{ background-color: {input_bg}; color: {muted}; border: 1px solid {border}; border-radius: 7px; }}"
            f"QPushButton:hover {{ color: {fg}; border-color: {accent_color}; }}"
        )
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
        self._update_selector_styles()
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
