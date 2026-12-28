import os
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

app = FastAPI(title="Daily Discipline")

ADMIN_KEY = os.environ.get("ADMIN_KEY", "change-this-secret-key")
APP_TZ = ZoneInfo(os.environ.get("APP_TZ", "Asia/Dhaka"))

STATE = {
    "cycle_date": None,
    "locked_for_cycle": False,
    "rules": {
        "reset_hour_local": 6,
        "unlimited_trades": True,
        "max_trades_per_day": 999999,
        "max_daily_loss_pct": 2.0,
        "daily_profit_lock_pct": 4.0,
        "block_after_tp": True,
        "min_rr_ratio": 1.5,
        "cooldown_minutes_after_loss": 30,
        "trading_window_start": "08:00",
        "trading_window_end": "23:00",
        "broker_packages": [
            "com.metaquotes.metatrader5",
            "com.tradingview.tradingviewapp",
        ],
    },
    "metrics": {
        "trades_today": 0,
        "pnl_pct_today": 0.0,
        "tp_hit_today": False,
        "last_loss_at": None,
    },
    "calendar": {},
    "override_logs": [],
}


class DailyDisciplineUpdate(BaseModel):
    reset_hour_local: int = Field(ge=0, le=23, default=6)
    unlimited_trades: bool = True
    max_trades_per_day: int = Field(ge=1, le=1000000, default=999999)
    max_daily_loss_pct: float = Field(gt=0, le=100)
    daily_profit_lock_pct: float = Field(gt=0, le=200)
    block_after_tp: bool = True
    min_rr_ratio: float = Field(ge=0.5, le=20.0, default=1.5)
    cooldown_minutes_after_loss: int = Field(ge=0, le=1440, default=30)
    trading_window_start: str = "08:00"
    trading_window_end: str = "23:00"
    broker_packages: list[str]


class MetricsUpdate(BaseModel):
    trades_today: int = Field(ge=0)
    pnl_pct_today: float
    tp_hit_today: bool = False
    loss_occurred_now: bool = False
    note: str = ""


class EmergencyUnlockRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=200)


def now_local() -> datetime:
    return datetime.now(APP_TZ)


def current_cycle_date(dt: datetime, reset_hour: int) -> str:
    if dt.hour < reset_hour:
        return (dt.date() - timedelta(days=1)).isoformat()
    return dt.date().isoformat()


def next_reset_dt(dt: datetime, reset_hour: int) -> datetime:
    today_reset = datetime.combine(dt.date(), time(hour=reset_hour, minute=0), tzinfo=APP_TZ)
    if dt < today_reset:
        return today_reset
    return today_reset + timedelta(days=1)


def sync_calendar_entry(cycle_date: str, note: str = ""):
    cal = STATE.setdefault("calendar", {})
    m = STATE["metrics"]
    pnl = m["pnl_pct_today"]

    if m["tp_hit_today"] or pnl > 0:
        status = "PROFIT"
    elif pnl < 0:
        status = "LOSS"
    else:
        status = "FLAT"

    existing = cal.get(cycle_date, {})
    notes = list(existing.get("notes", []))
    if note:
        notes.append({"at": now_local().isoformat(), "note": note})

    cal[cycle_date] = {
        "date": cycle_date,
        "status": existing.get("status") if existing.get("status") == "OVERRIDED" else status,
        "trades_count": m["trades_today"],
        "pnl_pct": pnl,
        "loss_pct": abs(pnl) if pnl < 0 else 0.0,
        "tp_hit": m["tp_hit_today"],
        "last_loss_at": m["last_loss_at"],
        "rules_snapshot": STATE["rules"],
        "overrides": existing.get("overrides", []),
        "notes": notes,
        "updated_at": now_local().isoformat(),
    }


def record_day_override(cycle_date: str, reason: str, at_iso: str):
    cal = STATE.setdefault("calendar", {})
    entry = cal.setdefault(
        cycle_date,
        {
            "date": cycle_date,
            "status": "OVERRIDED",
            "trades_count": 0,
            "pnl_pct": 0.0,
            "loss_pct": 0.0,
            "tp_hit": False,
            "last_loss_at": None,
            "rules_snapshot": STATE["rules"],
            "overrides": [],
            "notes": [],
            "updated_at": at_iso,
        },
    )
    entry.setdefault("overrides", []).append({"at": at_iso})
