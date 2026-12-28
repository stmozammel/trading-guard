from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Trading Discipline Guard MVP")

STATE = {
    "locked_until": None,
    "rules": {
        "max_trades_per_day": 3,
        "max_daily_loss_pct": 2.0,
        "daily_profit_lock_pct": 4.0,
        "block_after_tp": True,
        "broker_packages": [
            "com.metaquotes.metatrader5",
            "com.tradingview.tradingviewapp",
        ],
    },
    "metrics": {
        "trades_today": 0,
        "pnl_pct_today": 0.0,
        "tp_hit_today": False,
    },
}


class RulesUpdate(BaseModel):
    max_trades_per_day: int = Field(ge=1, le=50)
    max_daily_loss_pct: float = Field(gt=0, le=50)
    daily_profit_lock_pct: float = Field(gt=0, le=100)
    block_after_tp: bool = True
    broker_packages: list[str]


class MetricsUpdate(BaseModel):
    trades_today: int = Field(ge=0)
    pnl_pct_today: float
    tp_hit_today: bool = False


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


@app.post("/admin/rules/lock-24h")
def set_and_lock_rules(payload: RulesUpdate):
    current