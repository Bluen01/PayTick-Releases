import calendar
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
try:
    import winreg
except ImportError:
    winreg = None
from dataclasses import dataclass, asdict, field
from datetime import datetime, date, timedelta
from typing import Tuple, List, Dict, Any


APP_VERSION = "2.3.2"

BASE_DIR = sys._MEIPASS if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(os.path.expanduser("~"), ".摸鱼小工具")
os.makedirs(DATA_DIR, exist_ok=True)
PATH_CONFIG_FILE = os.path.join(DATA_DIR, "path_config.json")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
HOLIDAY_CACHE_FILE = os.path.join(DATA_DIR, "holidays_cache.json")


def _ensure_parent_dir(filepath: str) -> None:
    parent = os.path.dirname(filepath)
    if parent:
        os.makedirs(parent, exist_ok=True)


@dataclass
class AppConfig:
    work_start: str = "09:30"
    work_end: str = "18:30"
    lunch_start: str = "12:00"
    lunch_end: str = "13:00"
    monthly_salary: float = 0.0
    custom_receipt_amount: float = 0.0
    receipt_currency: str = "CNY"
    payday: int = 15
    work_mode: str = "double"
    always_on_top: bool = False
    accent_color: str = "#FF6B00"
    theme_mode: str = "dark"
    holiday_irrelevant: bool = False
    auto_start: bool = False
    auto_update: bool = False
    close_behavior: str = "tray"

    custom_rest_dates: List[str] = field(default_factory=list)
    custom_fixed_weekdays: List[int] = field(default_factory=list)
    custom_monthly_selected_days_enabled: bool = False

    device_id: str = ""
    read_reply_ids: List[str] = field(default_factory=list)
    read_reply_keys: List[str] = field(default_factory=list)
    holiday_view_mode: str = "list"
    cache_dir: str = ""
    keep_children_on_hide: bool = False

    @classmethod
    def load(cls, filepath: str = CONFIG_FILE) -> "AppConfig":
        cfg = None
        if os.path.exists(filepath):
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                valid_keys = cls.__dataclass_fields__.keys()
                filtered = {k: v for k, v in data.items() if k in valid_keys}
                if str(filtered.get("accent_color", "")).upper() == "#00E676":
                    filtered["accent_color"] = "#10B981"
                if filtered.get("work_mode") == "single":
                    filtered["work_mode"] = "double"
                for t_key, t_def in (
                    ("work_start", "09:30"),
                    ("work_end", "18:30"),
                    ("lunch_start", "12:00"),
                    ("lunch_end", "13:00"),
                ):
                    if not str(filtered.get(t_key, "") or "").strip():
                        filtered[t_key] = t_def
                cfg = cls(**filtered)
            except Exception:
                cfg = None
        if cfg is None:
            cfg = cls()
        if not cfg.device_id:
            cfg.device_id = f"DEV-{uuid.uuid4().hex[:8].upper()}"
            cfg.save(filepath)
        elif not os.path.exists(filepath):
            cfg.save(filepath)
        return cfg

    def save(self, filepath: str = CONFIG_FILE) -> None:
        try:
            _ensure_parent_dir(filepath)
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(asdict(self), f, ensure_ascii=False, indent=2)
        except Exception:
            pass


def set_windows_autostart(enabled: bool, app_name: str = "IdleMeter") -> bool:
    """
    通过 Windows 注册表 HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run 设置/取消开机自启
    """
    if winreg is None:
        return False
    run_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_SET_VALUE)
        try:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    main_py = os.path.join(BASE_DIR, "main.py")
                    py_dir = os.path.dirname(sys.executable)
                    pythonw_exe = os.path.join(py_dir, "pythonw.exe")
                    exe_path = pythonw_exe if os.path.exists(pythonw_exe) else sys.executable
                    cmd = f'"{exe_path}" "{main_py}"'
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, app_name)
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)
        return True
    except Exception:
        return False



@dataclass
class HolidayEntry:
    name: str
    start_date: date
    end_date: date
    holiday_days: int
    makeup_days: int
    makeup_dates: List[str]
    is_expired: bool
    is_ongoing: bool
    days_until: int
    status_col_text: str
    rest_col_text: str
    makeup_col_text: str
    hover_countdown_tip: str


@dataclass
class WorkMetrics:
    date_str: str
    time_hm: str
    time_s: str
    is_off_work: bool
    is_before_work: bool
    is_weekend_rest: bool
    countdown_text: str
    remain_hms: str
    progress_pct: float
    weekend_countdown_text: str
    weekend_progress_pct: float
    payday_countdown_text: str
    payday_progress_pct: float


class HolidayService:
    SPRING_SUB_NAMES = {"除夕", "初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "春节"}
    DISPLAY_NAME_MAP = {
        "元旦": "元旦",
        "春节": "春节",
        "清明节": "清明节",
        "劳动节": "劳动节",
        "端午节": "端午节",
        "中秋节": "中秋节",
        "国庆节": "国庆节",
    }

    FALLBACK_2026 = {
        "01-01": {"holiday": True, "name": "元旦", "date": "2026-01-01"},
        "01-02": {"holiday": True, "name": "元旦", "date": "2026-01-02"},
        "01-03": {"holiday": True, "name": "元旦", "date": "2026-01-03"},
        "01-04": {"holiday": False, "name": "元旦后补班", "target": "元旦", "date": "2026-01-04"},
        "02-14": {"holiday": False, "name": "春节前补班", "target": "春节", "date": "2026-02-14"},
        "02-15": {"holiday": True, "name": "春节", "date": "2026-02-15"},
        "02-16": {"holiday": True, "name": "除夕", "date": "2026-02-16"},
        "02-17": {"holiday": True, "name": "初一", "date": "2026-02-17"},
        "02-18": {"holiday": True, "name": "初二", "date": "2026-02-18"},
        "02-19": {"holiday": True, "name": "初三", "date": "2026-02-19"},
        "02-20": {"holiday": True, "name": "初四", "date": "2026-02-20"},
        "02-21": {"holiday": True, "name": "初五", "date": "2026-02-21"},
        "02-22": {"holiday": True, "name": "初六", "date": "2026-02-22"},
        "02-23": {"holiday": True, "name": "初七", "date": "2026-02-23"},
        "02-28": {"holiday": False, "name": "春节后补班", "target": "春节", "date": "2026-02-28"},
        "04-04": {"holiday": True, "name": "清明节", "date": "2026-04-04"},
        "04-05": {"holiday": True, "name": "清明节", "date": "2026-04-05"},
        "04-06": {"holiday": True, "name": "清明节", "date": "2026-04-06"},
        "05-01": {"holiday": True, "name": "劳动节", "date": "2026-05-01"},
        "05-02": {"holiday": True, "name": "劳动节", "date": "2026-05-02"},
        "05-03": {"holiday": True, "name": "劳动节", "date": "2026-05-03"},
        "05-04": {"holiday": True, "name": "劳动节", "date": "2026-05-04"},
        "05-05": {"holiday": True, "name": "劳动节", "date": "2026-05-05"},
        "05-09": {"holiday": False, "name": "劳动节后补班", "target": "劳动节", "date": "2026-05-09"},
        "06-19": {"holiday": True, "name": "端午节", "date": "2026-06-19"},
        "06-20": {"holiday": True, "name": "端午节", "date": "2026-06-20"},
        "06-21": {"holiday": True, "name": "端午节", "date": "2026-06-21"},
        "09-20": {"holiday": False, "name": "国庆节前补班", "target": "国庆节", "date": "2026-09-20"},
        "09-25": {"holiday": True, "name": "中秋节", "date": "2026-09-25"},
        "09-26": {"holiday": True, "name": "中秋节", "date": "2026-09-26"},
        "09-27": {"holiday": True, "name": "中秋节", "date": "2026-09-27"},
        "10-01": {"holiday": True, "name": "国庆节", "date": "2026-10-01"},
        "10-02": {"holiday": True, "name": "国庆节", "date": "2026-10-02"},
        "10-03": {"holiday": True, "name": "国庆节", "date": "2026-10-03"},
        "10-04": {"holiday": True, "name": "国庆节", "date": "2026-10-04"},
        "10-05": {"holiday": True, "name": "国庆节", "date": "2026-10-05"},
        "10-06": {"holiday": True, "name": "国庆节", "date": "2026-10-06"},
        "10-07": {"holiday": True, "name": "国庆节", "date": "2026-10-07"},
        "10-10": {"holiday": False, "name": "国庆节后补班", "target": "国庆节", "date": "2026-10-10"},
    }

    FALLBACK_2027 = {
        "01-01": {"holiday": True, "name": "元旦", "date": "2027-01-01"},
        "01-02": {"holiday": True, "name": "元旦", "date": "2027-01-02"},
        "01-03": {"holiday": True, "name": "元旦", "date": "2027-01-03"},
        "01-31": {"holiday": False, "name": "春节前补班", "target": "春节", "date": "2027-01-31"},
        "02-05": {"holiday": True, "name": "除夕", "date": "2027-02-05"},
        "02-06": {"holiday": True, "name": "初一", "date": "2027-02-06"},
        "02-07": {"holiday": True, "name": "初二", "date": "2027-02-07"},
        "02-08": {"holiday": True, "name": "初三", "date": "2027-02-08"},
        "02-09": {"holiday": True, "name": "初四", "date": "2027-02-09"},
        "02-10": {"holiday": True, "name": "初五", "date": "2027-02-10"},
        "02-11": {"holiday": True, "name": "初六", "date": "2027-02-11"},
        "02-12": {"holiday": True, "name": "初七", "date": "2027-02-12"},
        "02-13": {"holiday": True, "name": "初八", "date": "2027-02-13"},
        "02-14": {"holiday": False, "name": "春节后补班", "target": "春节", "date": "2027-02-14"},
        "04-03": {"holiday": True, "name": "清明节", "date": "2027-04-03"},
        "04-04": {"holiday": True, "name": "清明节", "date": "2027-04-04"},
        "04-05": {"holiday": True, "name": "清明节", "date": "2027-04-05"},
        "05-01": {"holiday": True, "name": "劳动节", "date": "2027-05-01"},
        "05-02": {"holiday": True, "name": "劳动节", "date": "2027-05-02"},
        "05-03": {"holiday": True, "name": "劳动节", "date": "2027-05-03"},
        "05-04": {"holiday": True, "name": "劳动节", "date": "2027-05-04"},
        "05-05": {"holiday": True, "name": "劳动节", "date": "2027-05-05"},
        "05-08": {"holiday": False, "name": "劳动节后补班", "target": "劳动节", "date": "2027-05-08"},
        "06-09": {"holiday": True, "name": "端午节", "date": "2027-06-09"},
        "09-15": {"holiday": True, "name": "中秋节", "date": "2027-09-15"},
        "09-26": {"holiday": False, "name": "国庆节前补班", "target": "国庆节", "date": "2027-09-26"},
        "10-01": {"holiday": True, "name": "国庆节", "date": "2027-10-01"},
        "10-02": {"holiday": True, "name": "国庆节", "date": "2027-10-02"},
        "10-03": {"holiday": True, "name": "国庆节", "date": "2027-10-03"},
        "10-04": {"holiday": True, "name": "国庆节", "date": "2027-10-04"},
        "10-05": {"holiday": True, "name": "国庆节", "date": "2027-10-05"},
        "10-06": {"holiday": True, "name": "国庆节", "date": "2027-10-06"},
        "10-07": {"holiday": True, "name": "国庆节", "date": "2027-10-07"},
        "10-09": {"holiday": False, "name": "国庆节后补班", "target": "国庆节", "date": "2027-10-09"},
    }

    @classmethod
    def normalize_festival_key(cls, raw_name: str, target_name: str = "") -> str:
        name = target_name.strip() if target_name else raw_name.strip()
        if name in cls.SPRING_SUB_NAMES or "春节" in name:
            return "春节"
        for k in ("元旦", "清明节", "劳动节", "端午节", "中秋节", "国庆节"):
            if k in name:
                return k
        return name

    @classmethod
    def fetch_year_raw_online(cls, year: int) -> Tuple[Dict[str, Any], bool]:
        url = f"https://timor.tech/api/holiday/year/{year}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw_bytes = resp.read()
                payload = json.loads(raw_bytes.decode("utf-8"))
                if payload.get("code") == 0 and isinstance(payload.get("holiday"), dict) and payload["holiday"]:
                    cls._save_cache(year, payload["holiday"])
                    return payload["holiday"], True
        except Exception:
            pass

        cached = cls._load_cache(year)
        if cached:
            return cached, False
        if year == 2026:
            return cls.FALLBACK_2026, False
        if year == 2027:
            return cls.FALLBACK_2027, False
        return {}, False

    @classmethod
    def _load_cache(cls, year: int) -> Dict[str, Any]:
        if os.path.exists(HOLIDAY_CACHE_FILE):
            try:
                with open(HOLIDAY_CACHE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                yr_data = data.get(str(year))
                if isinstance(yr_data, dict) and yr_data:
                    return yr_data
            except Exception:
                pass
        return {}

    @classmethod
    def _save_cache(cls, year: int, holiday_dict: Dict[str, Any]) -> None:
        data = {}
        if os.path.exists(HOLIDAY_CACHE_FILE):
            try:
                with open(HOLIDAY_CACHE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {}
        data[str(year)] = holiday_dict
        try:
            _ensure_parent_dir(HOLIDAY_CACHE_FILE)
            with open(HOLIDAY_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @classmethod
    def get_initial_raw_data(cls, year: int) -> Dict[str, Any]:
        cached = cls._load_cache(year)
        if cached:
            return cached
        if year == 2026:
            return cls.FALLBACK_2026
        if year == 2027:
            return cls.FALLBACK_2027
        return {}

    @classmethod
    def parse_holidays(cls, raw_dict: Dict[str, Any], today: date = None) -> List[HolidayEntry]:
        if today is None:
            today = date.today()

        groups: Dict[str, Dict[str, List[date]]] = {}
        order_keys: List[str] = []

        for _, item in sorted(raw_dict.items(), key=lambda x: x[0]):
            date_str = item.get("date", "")
            try:
                d = datetime.strptime(date_str, "%Y-%m-%d").date()
            except Exception:
                continue

            is_hol = bool(item.get("holiday", True))
            raw_name = str(item.get("name", ""))
            target_name = str(item.get("target", ""))
            fest_key = cls.normalize_festival_key(raw_name, target_name if not is_hol else "")

            if fest_key not in groups:
                groups[fest_key] = {"rest_dates": [], "makeup_dates": []}
                order_keys.append(fest_key)

            if is_hol:
                groups[fest_key]["rest_dates"].append(d)
            else:
                groups[fest_key]["makeup_dates"].append(d)

        entries: List[HolidayEntry] = []
        for fest_key in order_keys:
            rest_dates = sorted(groups[fest_key]["rest_dates"])
            makeup_dates = sorted(groups[fest_key]["makeup_dates"])
            if not rest_dates:
                continue

            start_d = rest_dates[0]
            end_d = rest_dates[-1]
            holiday_days = len(rest_dates)
            makeup_days = len(makeup_dates)
            makeup_str_list = [f"{md.month:02d}.{md.day:02d}" for md in makeup_dates]

            display_name = cls.DISPLAY_NAME_MAP.get(fest_key, fest_key[:3])

            if today > end_d:
                is_expired = True
                is_ongoing = False
                days_until = 0
                status_col_text = "已结束"
                hover_countdown_tip = "该假期已结束"
            elif start_d <= today <= end_d:
                is_expired = False
                is_ongoing = True
                days_until = 0
                status_col_text = "假期中"
                hover_countdown_tip = "当前正在假期中"
            else:
                is_expired = False
                is_ongoing = False
                days_until = (start_d - today).days
                status_col_text = f"还有 {days_until} 天"
                hover_countdown_tip = f"距离放假开始还有 {days_until} 天"

            entries.append(
                HolidayEntry(
                    name=display_name,
                    start_date=start_d,
                    end_date=end_d,
                    holiday_days=holiday_days,
                    makeup_days=makeup_days,
                    makeup_dates=makeup_str_list,
                    is_expired=is_expired,
                    is_ongoing=is_ongoing,
                    days_until=days_until,
                    status_col_text=status_col_text,
                    rest_col_text=f"休{holiday_days}天",
                    makeup_col_text=f"补班{makeup_days}天",
                    hover_countdown_tip=hover_countdown_tip,
                )
            )

        entries.sort(key=lambda e: e.start_date)
        return entries


class TimeCalculator:
    WEEKDAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

    @staticmethod
    def parse_hm(hm_str: str, default: Tuple[int, int] = (9, 30)) -> Tuple[int, int]:
        try:
            parts = hm_str.strip().split(":")
            h = max(0, min(23, int(parts[0])))
            m = max(0, min(59, int(parts[1])))
            return h, m
        except Exception:
            return default

    @classmethod
    def get_work_datetimes(cls, now: datetime, config: AppConfig) -> Tuple[datetime, datetime]:
        sh, sm = cls.parse_hm(config.work_start, (9, 30))
        eh, em = cls.parse_hm(config.work_end, (18, 30))

        start_dt = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
        end_dt = now.replace(hour=eh, minute=em, second=0, microsecond=0)

        if end_dt <= start_dt:
            if now < start_dt and now.hour < eh + 2:
                start_dt -= timedelta(days=1)
            else:
                end_dt += timedelta(days=1)
        return start_dt, end_dt

    @classmethod
    def is_custom_rest_day(cls, d: date, config: AppConfig) -> bool:
        d_str = d.strftime("%Y-%m-%d")
        if d_str in config.custom_rest_dates:
            return True
        if d.weekday() in config.custom_fixed_weekdays:
            return True
        if config.custom_monthly_selected_days_enabled and config.custom_rest_dates:
            selected_day_nums = set()
            for item in config.custom_rest_dates:
                try:
                    selected_day_nums.add(int(item.split("-")[2]))
                except Exception:
                    pass
            if d.day in selected_day_nums:
                return True
        return False

    @classmethod
    def is_rest_day(cls, d: date, config: AppConfig) -> bool:
        if config.work_mode == "custom":
            return cls.is_custom_rest_day(d, config)
        return d.weekday() in (5, 6)

    @classmethod
    def calc_salary_rates(cls, config: AppConfig, ref_date: date | None = None) -> Tuple[float, float, int, float]:
        """按当前休息制度统计当月应出勤天数并结合上下班工时换算日薪与时薪。"""
        d = ref_date or date.today()
        max_d = calendar.monthrange(d.year, d.month)[1]
        workdays = sum(1 for day in range(1, max_d + 1) if not cls.is_rest_day(date(d.year, d.month, day), config))
        workdays = max(1, workdays)

        sh, sm = cls.parse_hm(config.work_start, (9, 30))
        eh, em = cls.parse_hm(config.work_end, (18, 30))
        start_min = sh * 60 + sm
        end_min = eh * 60 + em
        if end_min <= start_min:
            end_min += 24 * 60
        daily_hours = max(0.25, (end_min - start_min) / 60.0)

        monthly = max(0.0, float(getattr(config, "monthly_salary", 0.0) or 0.0))
        if monthly <= 0.0:
            return 0.0, 0.0, workdays, daily_hours
        daily_pay = monthly / float(workdays)
        hourly_pay = daily_pay / daily_hours
        return daily_pay, hourly_pay, workdays, daily_hours

    @classmethod
    def _get_adjusted_payday(cls, yr: int, mo: int, payday_day: int, config: AppConfig) -> Tuple[date, bool]:
        max_d = calendar.monthrange(yr, mo)[1]
        actual_d = min(max(1, min(31, payday_day)), max_d)
        target = date(yr, mo, actual_d)
        adjusted = False
        guard = 0
        while cls.is_rest_day(target, config) and guard < 15:
            target -= timedelta(days=1)
            adjusted = True
            guard += 1
        return target, adjusted

    @classmethod
    def calc_payday(cls, now: datetime, payday_day: int, config: AppConfig) -> Tuple[str, float]:
        today = now.date()
        cur_payday, _ = cls._get_adjusted_payday(today.year, today.month, payday_day, config)

        if cur_payday >= today:
            next_payday = cur_payday
            if today.month == 1:
                prev_payday, _ = cls._get_adjusted_payday(today.year - 1, 12, payday_day, config)
            else:
                prev_payday, _ = cls._get_adjusted_payday(today.year, today.month - 1, payday_day, config)
        else:
            prev_payday = cur_payday
            if today.month == 12:
                next_payday, _ = cls._get_adjusted_payday(today.year + 1, 1, payday_day, config)
            else:
                next_payday, _ = cls._get_adjusted_payday(today.year, today.month + 1, payday_day, config)

        days_left = (next_payday - today).days
        if days_left == 0:
            text = f"🎉 今日发薪日 ({next_payday.month:02d}月{next_payday.day:02d}日)，注意查收"
            pct = 100.0
        else:
            text = f"距离发薪日还有 {days_left}天 ({next_payday.month:02d}月{next_payday.day:02d}日)"
            prev_dt = datetime(prev_payday.year, prev_payday.month, prev_payday.day, 0, 0, 0)
            next_dt = datetime(next_payday.year, next_payday.month, next_payday.day, 0, 0, 0)
            total_sec = max(1.0, (next_dt - prev_dt).total_seconds())
            elapsed_sec = max(0.0, (now - prev_dt).total_seconds())
            pct = min(100.0, max(0.0, (elapsed_sec / total_sec) * 100.0))

        return text, pct

    @classmethod
    def calc_weekend_countdown(cls, now: datetime, config: AppConfig) -> Tuple[str, float]:
        today = now.date()
        sh, sm = cls.parse_hm(config.work_start, (9, 30))
        eh, em = cls.parse_hm(config.work_end, (18, 30))

        if config.work_mode == "custom":
            if cls.is_rest_day(today, config):
                return "🎉 今日自定义休假中，享受生活", 100.0

            next_rest = None
            for offset in range(1, 62):
                cand = today + timedelta(days=offset)
                if cls.is_rest_day(cand, config):
                    next_rest = cand
                    break

            if next_rest is None:
                return "暂未设置后续休息日 (可在设置中勾选)", 0.0

            prev_work_start_d = today
            for back in range(1, 32):
                cand = today - timedelta(days=back)
                if cls.is_rest_day(cand, config):
                    break
                prev_work_start_d = cand

            cycle_start_dt = datetime(prev_work_start_d.year, prev_work_start_d.month, prev_work_start_d.day, sh, sm, 0)
            last_work_d = next_rest - timedelta(days=1)
            target_dt = datetime(last_work_d.year, last_work_d.month, last_work_d.day, eh, em, 0)

            if now >= target_dt:
                return "🎉 本轮工作已下班，即将开启休假", 100.0

            total_sec = max(1.0, (target_dt - cycle_start_dt).total_seconds())
            elapsed_sec = max(0.0, (now - cycle_start_dt).total_seconds())
            pct = min(100.0, max(0.0, (elapsed_sec / total_sec) * 100.0))

            diff_sec = int((target_dt - now).total_seconds())
            days = diff_sec // 86400
            rem = diff_sec % 86400
            hours, rem = divmod(rem, 3600)
            minutes, seconds = divmod(rem, 60)
            if days > 0:
                text = f"距离休假还有 {days}天 {hours:02d}:{minutes:02d}:{seconds:02d}"
            else:
                text = f"距离休假还有 {hours:02d}:{minutes:02d}:{seconds:02d}"
            return text, pct

        wd = now.weekday()
        last_work_weekday = 4

        if wd > last_work_weekday:
            return "🎉 周末假期中，尽情享受生活", 100.0

        monday_dt = (now - timedelta(days=wd)).replace(hour=sh, minute=sm, second=0, microsecond=0)
        days_until_last = last_work_weekday - wd
        target_dt = (now + timedelta(days=days_until_last)).replace(
            hour=eh, minute=em, second=0, microsecond=0
        )

        if target_dt <= monday_dt:
            target_dt += timedelta(days=1)

        if now >= target_dt:
            return "🎉 本周已下班，周末愉快", 100.0

        total_week_sec = max(1.0, (target_dt - monday_dt).total_seconds())
        elapsed_week_sec = max(0.0, (now - monday_dt).total_seconds())
        pct = min(100.0, max(0.0, (elapsed_week_sec / total_week_sec) * 100.0))

        diff_sec = int((target_dt - now).total_seconds())
        days = diff_sec // 86400
        rem = diff_sec % 86400
        hours, rem = divmod(rem, 3600)
        minutes, seconds = divmod(rem, 60)

        if days > 0:
            text = f"距离周末还有 {days}天 {hours:02d}:{minutes:02d}:{seconds:02d}"
        else:
            text = f"距离周末还有 {hours:02d}:{minutes:02d}:{seconds:02d}"

        return text, pct

    @classmethod
    def calculate(cls, config: AppConfig, now: datetime = None) -> WorkMetrics:
        if now is None:
            now = datetime.now()

        today = now.date()
        full_weekdays = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
        wd_name = full_weekdays[today.weekday()]
        date_str = f"{today.year}年{today.month:02d}月{today.day:02d}日 {wd_name}"
        time_hm = now.strftime("%H:%M")
        time_s = now.strftime("%S")

        start_dt, end_dt = cls.get_work_datetimes(now, config)
        total_work_seconds = max(1.0, (end_dt - start_dt).total_seconds())

        is_weekend_rest = cls.is_rest_day(today, config)
        is_before_work = False
        is_off_work = False

        if is_weekend_rest:
            is_off_work = True
            progress_pct = 100.0
            remain_hms = "00:00:00"
            countdown_text = "🎉 今日休息，享受生活"
        elif now < start_dt:
            is_before_work = True
            progress_pct = 0.0
            diff_sec = int((start_dt - now).total_seconds())
            h, rem = divmod(diff_sec, 3600)
            m, s = divmod(rem, 60)
            remain_hms = f"{h:02d}:{m:02d}:{s:02d}"
            countdown_text = f"距离上班还有 {remain_hms}"
        elif now >= end_dt:
            is_off_work = True
            progress_pct = 100.0
            remain_hms = "00:00:00"
            countdown_text = "🎉 今日已下班，享受生活"
        else:
            elapsed = (now - start_dt).total_seconds()
            remain = max(0.0, (end_dt - now).total_seconds())
            progress_pct = min(100.0, max(0.0, (elapsed / total_work_seconds) * 100.0))

            rem_int = int(remain)
            h, r = divmod(rem_int, 3600)
            m, s = divmod(r, 60)
            remain_hms = f"{h:02d}:{m:02d}:{s:02d}"
            countdown_text = f"距离下班还有 {remain_hms}"

        weekend_text, weekend_pct = cls.calc_weekend_countdown(now, config)
        payday_text, payday_pct = cls.calc_payday(now, config.payday, config)

        return WorkMetrics(
            date_str=date_str,
            time_hm=time_hm,
            time_s=time_s,
            is_off_work=is_off_work,
            is_before_work=is_before_work,
            is_weekend_rest=is_weekend_rest,
            countdown_text=countdown_text,
            remain_hms=remain_hms,
            progress_pct=progress_pct,
            weekend_countdown_text=weekend_text,
            weekend_progress_pct=weekend_pct,
            payday_countdown_text=payday_text,
            payday_progress_pct=payday_pct,
        )


class LunarCalendar:
    """1900-2100 公历转农历及常见中西方节日查询。"""

    LUNAR_INFO = [
        0x04BD8, 0x04AE0, 0x0A570, 0x054D5, 0x0D260, 0x0D950, 0x16554, 0x056A0, 0x09AD0, 0x055D2,
        0x04AE0, 0x0A5B6, 0x0A4D0, 0x0D250, 0x1D255, 0x0B540, 0x0D6A0, 0x0ADA2, 0x095B0, 0x14977,
        0x04970, 0x0A4B0, 0x0B4B5, 0x06A50, 0x06D40, 0x1AB54, 0x02B60, 0x09570, 0x052F2, 0x04970,
        0x06566, 0x0D4A0, 0x0EA50, 0x06E95, 0x05AD0, 0x02B60, 0x186E3, 0x092E0, 0x1C8D7, 0x0C950,
        0x0D4A0, 0x1D8A6, 0x0B550, 0x056A0, 0x1A5B4, 0x025D0, 0x092D0, 0x0D2B2, 0x0A950, 0x0B557,
        0x06CA0, 0x0B550, 0x15355, 0x04DA0, 0x0A5B0, 0x14573, 0x052B0, 0x0A9A8, 0x0E950, 0x06AA0,
        0x0AEA6, 0x0AB50, 0x04B60, 0x0AAE4, 0x0A570, 0x05260, 0x0F263, 0x0D950, 0x05B57, 0x056A0,
        0x096D0, 0x04DD5, 0x04AD0, 0x0A4D0, 0x0D4D4, 0x0D250, 0x0D558, 0x0B540, 0x0B6A0, 0x195A6,
        0x095B0, 0x049B0, 0x0A974, 0x0A4B0, 0x0B27A, 0x06A50, 0x06D40, 0x0AF46, 0x0AB60, 0x09570,
        0x04AF5, 0x04970, 0x064B0, 0x074A3, 0x0EA50, 0x06B58, 0x055C0, 0x0AB60, 0x096D5, 0x092E0,
        0x0C960, 0x0D954, 0x0D4A0, 0x0DA50, 0x07552, 0x056A0, 0x0ABB7, 0x025D0, 0x092D0, 0x0CAB5,
        0x0A950, 0x0B4A0, 0x0BAA4, 0x0AD50, 0x055D9, 0x04BA0, 0x0A5B0, 0x15176, 0x052B0, 0x0A930,
        0x07954, 0x06AA0, 0x0AD50, 0x05B52, 0x04B60, 0x0A6E6, 0x0A4E0, 0x0D260, 0x0EA65, 0x0D530,
        0x05AA0, 0x076A3, 0x096D0, 0x04AFB, 0x04AD0, 0x0A4D0, 0x1D0B6, 0x0D250, 0x0D520, 0x0DD45,
        0x0B5A0, 0x056D0, 0x055B2, 0x049B0, 0x0A577, 0x0A4B0, 0x0AA50, 0x1B255, 0x06D20, 0x0ADA0,
        0x14B63, 0x09370, 0x049F8, 0x04970, 0x064B0, 0x168A6, 0x0EA50, 0x06B20, 0x1A6C4, 0x0AAE0,
        0x0A2E0, 0x0D2E3, 0x0C960, 0x0D557, 0x0D4A0, 0x0DA50, 0x05D55, 0x056A0, 0x0A6D0, 0x055D4,
        0x052D0, 0x0A9B8, 0x0A950, 0x0B4A0, 0x0B6A6, 0x0AD50, 0x055A0, 0x0ABA4, 0x0A5B0, 0x052B0,
        0x0B273, 0x06930, 0x07337, 0x06AA0, 0x0AD50, 0x14B55, 0x04B60, 0x0A570, 0x054E4, 0x0D160,
        0x0E968, 0x0D520, 0x0DAA0, 0x16AA6, 0x056D0, 0x04AE0, 0x0A9D4, 0x0A2D0, 0x0D150, 0x0F252,
        0x0D520,
    ]
    BASE_DATE = date(1900, 1, 31)
    CN_MONTHS = ["", "正月", "二月", "三月", "四月", "五月", "六月", "七月", "八月", "九月", "十月", "冬月", "腊月"]
    CN_DAYS = [
        "", "初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "初九", "初十",
        "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
        "廿一", "廿二", "廿三", "廿四", "廿五", "廿六", "廿七", "廿八", "廿九", "三十",
    ]
    SOLAR_FESTIVALS = {
        (1, 1): "元旦",
        (2, 14): "情人节",
        (3, 8): "妇女节",
        (3, 12): "植树节",
        (4, 1): "愚人节",
        (5, 1): "劳动节",
        (5, 4): "青年节",
        (6, 1): "儿童节",
        (7, 1): "建党节",
        (8, 1): "建军节",
        (9, 10): "教师节",
        (10, 1): "国庆节",
        (10, 31): "万圣夜",
        (11, 11): "双十一",
        (12, 24): "平安夜",
        (12, 25): "圣诞节",
    }
    LUNAR_FESTIVALS = {
        (1, 1): "春节",
        (1, 15): "元宵",
        (2, 2): "龙抬头",
        (5, 5): "端午",
        (7, 7): "七夕",
        (7, 15): "中元",
        (8, 15): "中秋",
        (9, 9): "重阳",
        (12, 8): "腊八",
        (12, 23): "小年",
    }

    @classmethod
    def _leap_month(cls, year: int) -> int:
        return cls.LUNAR_INFO[year - 1900] & 0xF

    @classmethod
    def _leap_days(cls, year: int) -> int:
        if cls._leap_month(year):
            return 30 if (cls.LUNAR_INFO[year - 1900] & 0x10000) else 29
        return 0

    @classmethod
    def _month_days(cls, year: int, month: int) -> int:
        return 30 if (cls.LUNAR_INFO[year - 1900] & (0x10000 >> month)) else 29

    @classmethod
    def _year_days(cls, year: int) -> int:
        total = 348
        info = cls.LUNAR_INFO[year - 1900]
        mask = 0x8000
        while mask > 0x8:
            if info & mask:
                total += 1
            mask >>= 1
        return total + cls._leap_days(year)

    @classmethod
    def solar_to_lunar(cls, d: date) -> Tuple[int, int, int, bool]:
        if d < cls.BASE_DATE or d.year > 2100:
            return d.year, d.month, d.day, False
        offset = (d - cls.BASE_DATE).days
        year = 1900
        while year <= 2100:
            ydays = cls._year_days(year)
            if offset < ydays:
                break
            offset -= ydays
            year += 1

        leap = cls._leap_month(year)
        is_leap = False
        month = 1
        while month <= 12:
            if leap > 0 and month == leap + 1 and not is_leap:
                month -= 1
                is_leap = True
                mdays = cls._leap_days(year)
            else:
                mdays = cls._month_days(year, month)
            if offset < mdays:
                break
            offset -= mdays
            if is_leap and month == leap:
                is_leap = False
            month += 1
        day = offset + 1
        return year, month, day, is_leap

    @classmethod
    def get_day_info(cls, d: date) -> Tuple[str, str, bool]:
        """返回 (格子底部短文本, 完整农历与节日说明, 是否节日高亮)。"""
        _, l_month, l_day, is_leap = cls.solar_to_lunar(d)
        m_prefix = "闰" if is_leap else ""
        lunar_str = f"{m_prefix}{cls.CN_MONTHS[l_month]}{cls.CN_DAYS[l_day]}"

        festivals: List[str] = []
        if not is_leap:
            lf = cls.LUNAR_FESTIVALS.get((l_month, l_day))
            if lf:
                festivals.append(lf)
            # 除夕判断：下一天是正月初一
            _, nm, nd, nl = cls.solar_to_lunar(d + timedelta(days=1))
            if not nl and nm == 1 and nd == 1:
                festivals.append("除夕")
        sf = cls.SOLAR_FESTIVALS.get((d.month, d.day))
        if sf:
            festivals.append(sf)

        if festivals:
            sub_text = festivals[0]
            return sub_text, f"农历{lunar_str} · {' / '.join(festivals)}", True
        if l_day == 1:
            return f"{m_prefix}{cls.CN_MONTHS[l_month]}", f"农历{lunar_str}", False
        return cls.CN_DAYS[l_day], f"农历{lunar_str}", False



class CacheManager:
    """统一管理程序缓存目录统计与安全迁移（锚点文件 path_config.json 始终保留在用户主目录）。"""

    CACHE_FILES = ("receipts_history.json", "holidays_cache.json", "alarms.json")

    @staticmethod
    def format_size(num_bytes: int) -> str:
        val = float(max(0, int(num_bytes or 0)))
        for unit in ("B", "KB", "MB", "GB"):
            if val < 1024.0 or unit == "GB":
                return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
            val /= 1024.0
        return "0 B"

    @staticmethod
    def save_path_config(cache_dir: str) -> None:
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(PATH_CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump({"cache_dir": cache_dir}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @staticmethod
    def get_effective_cache_dir(cfg: AppConfig | None = None) -> str:
        if os.path.isfile(PATH_CONFIG_FILE):
            try:
                with open(PATH_CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                p = str(data.get("cache_dir") or "").strip()
                if p:
                    os.makedirs(p, exist_ok=True)
                    return p
            except Exception:
                pass
        custom = (getattr(cfg, "cache_dir", "") or "").strip() if cfg is not None else ""
        target = custom if custom else DATA_DIR
        os.makedirs(target, exist_ok=True)
        return target

    @classmethod
    def calc_cache_size_bytes(cls, cache_root: str) -> int:
        total = 0
        for fn in cls.CACHE_FILES:
            fp = os.path.join(cache_root, fn)
            if os.path.isfile(fp):
                try:
                    total += os.path.getsize(fp)
                except Exception:
                    pass
        return total

    @classmethod
    def migrate_cache(cls, old_root: str, new_root: str) -> Tuple[bool, str]:
        old_abs = os.path.abspath(old_root)
        new_abs = os.path.abspath(new_root)
        if old_abs == new_abs:
            return False, "新目录与当前缓存目录相同"
        try:
            if os.path.commonpath([old_abs, new_abs]) == old_abs:
                return False, "不能迁移到原缓存目录的子目录"
        except Exception:
            pass

        os.makedirs(new_abs, exist_ok=True)
        for fn in cls.CACHE_FILES:
            src_f = os.path.join(old_abs, fn)
            dst_f = os.path.join(new_abs, fn)
            if os.path.isfile(src_f):
                try:
                    if not os.path.exists(dst_f):
                        shutil.copy2(src_f, dst_f)
                    os.remove(src_f)
                except Exception:
                    pass

        cls.save_path_config(new_abs)
        return True, new_abs
