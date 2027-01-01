import csv
import io
import json
from pathlib import Path
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

router = APIRouter(prefix="/api/extra", tags=["extra"])

STATE_FILE = Path("data/guard_state.json")


class RulesUpdateIn(BaseModel):
    max_trades: Optional[int] = None
    max_daily_loss_pct: Optional[float] = None
    max_consec_losses: Optional[int] = None


def _read_state() -> dict:
    if not STATE_FILE.exists():
        return {"history": []}
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"history": []}


def _write_state(data: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


@router.get("/ping")
def ping():
    return {"ok": True}


@router.post("/rules")
def update_rules(payload: RulesUpdateIn):
    state = _read_state()
    if payload.max_trades is not None:
        state["max_trades"] = max(1, int(payload.max_trades))
    if payload.max_daily_loss_pct is not None:
        state["max_daily_loss_pct"] = abs(float(payload.max_daily_loss_pct))
    if payload.max_consec_losses is not None:
        state["max_consec_losses"] = max(1, int(payload.max_consec_losses))
    _write_state(state)
    return {
        "ok": True,
        "max_trades": state.get("max_trades"),
        "max_daily_loss_pct": state.get("max_daily_loss_pct"),
        "max_consec_losses": state.get("max_consec_losses"),
    }


@router.get("/export.json")
def export_json():
    state = _read_state()
    return JSONResponse(content=state)


@router.get("/export.csv", response_class=PlainTextResponse)
def export_csv():
    state = _read_state()
    history = state.get("history") or []
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["time", "pair", "pnl_pct", "note"])
    writer.writeheader()
    for row in history:
        writer.writerow(
            {
                "time": row.get("time", ""),
                "pair": row.get("pair", ""),
                "pnl_pct": row.get("pnl_pct", ""),
                "note": row.get("note", ""),
            }
        )
    return buf.getvalue()
