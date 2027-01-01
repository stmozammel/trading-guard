import os
import json
import datetime
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

app = FastAPI(title="Trading Guard & Sufia v5")

# ============================================================
# Persistent State (data/guard_state.json)
# ============================================================
DATA_DIR = Path("data")
DATA_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = DATA_DIR / "guard_state.json"

DEFAULT_STATE = {
    "date": str(datetime.date.today()),
    "trades": 0,
    "pnl_pct": 0.0,
    "consec_losses": 0,
    "max_trades": 5,
    "max_daily_loss_pct": 3.0,
    "max_consec_losses": 3,
    "unlocked_until": None,
    "history": [],
    "pin": "1234",
}


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                merged = dict(DEFAULT_STATE)
                merged.update(data)
                return merged
        except Exception:
            pass
    return dict(DEFAULT_STATE)


def save_state() -> None:
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(STATE, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


STATE = load_state()


def reset_if_new_day() -> None:
    today = str(datetime.date.today())
    if STATE.get("date") != today:
        STATE["date"] = today
        STATE["trades"] = 0
        STATE["pnl_pct"] = 0.0
        STATE["consec_losses"] = 0
        STATE["unlocked_until"] = None
        STATE["history"] = []
        save_state()


def evaluate_guard() -> dict:
    reset_if_new_day()
    blocked_reasons = []
    if STATE["trades"] >= STATE["max_trades"]:
        blocked_reasons.append(f"Daily trade limit reached ({STATE['trades']}/{STATE['max_trades']})")
    if STATE["pnl_pct"] <= -abs(STATE["max_daily_loss_pct"]):
        blocked_reasons.append(f"Max daily loss hit ({STATE['pnl_pct']}%)")
    if STATE["consec_losses"] >= STATE["max_consec_losses"]:
        blocked_reasons.append(f"Max consecutive losses ({STATE['consec_losses']})")

    unlocked = False
    if STATE.get("unlocked_until"):
        try:
            until = datetime.datetime.fromisoformat(STATE["unlocked_until"])
            if datetime.datetime.now() < until:
                unlocked = True
        except Exception:
            pass

    allowed = (len(blocked_reasons) == 0) or unlocked
    return {
        "allowed": allowed,
        "unlocked": unlocked,
        "reasons": blocked_reasons,
        "date": STATE["date"],
        "trades": STATE["trades"],
        "max_trades": STATE["max_trades"],
        "pnl_pct": round(STATE["pnl_pct"], 2),
        "max_daily_loss_pct": STATE["max_daily_loss_pct"],
        "consec_losses": STATE["consec_losses"],
        "max_consec_losses": STATE["max_consec_losses"],
        "history": STATE["history"][-20:],
    }


# ============================================================
# Pydantic Models
# ============================================================
class TradeLogIn(BaseModel):
    pnl_pct: float
    pair: Optional[str] = "EURUSD"
    note: Optional[str] = ""


class UnlockIn(BaseModel):
    pin: str
    minutes: int = 30


class ScanIn(BaseModel):
    api_key: str
    image_base64: str
    mime_type: str = "image/jpeg"
    mode: str = "deep_all_snr"
    pair: str = "EURUSD"
    timeframe: str = "5m"


# ============================================================
# Gemini Vision Scan with Fallback
# ============================================================
def _call_gemini_vision(api_key: str, image_b64: str, mime_type: str, prompt: str) -> str:
    models = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": image_b64}},
                ]
            }
        ],
        "generationConfig": {"temperature": 0.2},
    }
    data = json.dumps(payload).encode("utf-8")
    last_err = ""
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                return body["candidates"][0]["content"]["parts"][0]["text"]
        except urllib.error.HTTPError as e:
            last_err = f"{model}: HTTP {e.code}"
        except Exception as e:
            last_err = f"{model}: {str(e)}"
    raise RuntimeError(last_err or "Vision model failed")


# ============================================================
# API Endpoints
# ============================================================
@app.get("/api/status")
def api_status():
    return evaluate_guard()


@app.post("/api/log_trade")
def api_log_trade(item: TradeLogIn):
    reset_if_new_day()
    STATE["trades"] += 1
    STATE["pnl_pct"] = round(STATE["pnl_pct"] + item.pnl_pct, 2)
    if item.pnl_pct < 0:
        STATE["consec_losses"] += 1
    else:
        STATE["consec_losses"] = 0
    STATE["history"].append(
        {
            "time": datetime.datetime.now().strftime("%H:%M:%S"),
            "pair": item.pair,
            "pnl_pct": item.pnl_pct,
            "note": item.note,
        }
    )
    save_state()
    return evaluate_guard()


@app.post("/api/unlock")
def api_unlock(item: UnlockIn):
    if item.pin != STATE.get("pin", "1234"):
        return JSONResponse(status_code=403, content={"ok": False, "error": "Wrong PIN"})
    until = datetime.datetime.now() + datetime.timedelta(minutes=max(1, item.minutes))
    STATE["unlocked_until"] = until.isoformat()
    save_state()
    return {"ok": True, "status": evaluate_guard()}


@app.post("/api/reset_day")
def api_reset_day():
    STATE["date"] = str(datetime.date.today())
    STATE["trades"] = 0
    STATE["pnl_pct"] = 0.0
    STATE["consec_losses"] = 0
    STATE["unlocked_until"] = None
    STATE["history"] = []
    save_state()
    return evaluate_guard()


@app.post("/api/scan")
def api_scan(item: ScanIn):
    prompt = (
        f"You are Sufia v5, an expert trading chart analyst (Pair: {item.pair}, TF: {item.timeframe}). "
        "Analyze this image in crisp, natural, friendly Bengali (বাংলা). Also identify OCR text (LIVE/OTC, balance, price) "
        "and detect ALL key horizontal Support, Resistance, and SNR/EQ levels from top (5%) to bottom (95%) of the chart height.\n"
        "At the very end, output a single line strictly in this format:\n"
        'LEVELS_JSON: {"resistance":[{"pct":18,"label":"R2"},{"pct":28,"label":"R1"}],'
        '"mid":[{"pct":48,"label":"SNR1"},{"pct":58,"label":"EQ"}],'
        '"support":[{"pct":72,"label":"S1"},{"pct":84,"label":"S2"}]}'
    )
    try:
        text = _call_gemini_vision(item.api_key, item.image_base64, item.mime_type, prompt)
        levels = {"resistance": [], "mid": [], "support": []}
        if "LEVELS_JSON:" in text:
            json_part = text.split("LEVELS_JSON:", 1)[1].strip()
            start = json_part.find("{")
            end = json_part.rfind("}")
            if start != -1 and end != -1:
                levels = json.loads(json_part[start : end + 1])
        return {"ok": True, "analysis": text, "levels": levels}
    except Exception as e:
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})


# ============================================================
# Unified Frontend UI (সুফিয়া v5)
# ============================================================
COACH_HTML = r"""<!DOCTYPE html>
<html lang="bn">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0, user-scalable=yes" />
  <title>সুফিয়া v5 — AI Trading & Discipline Guard</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://s3.tradingview.com/tv.js"></script>
  <style>
    body { background: #070b14; color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; }
    .card { background: rgba(15, 23, 42, 0.92); border: 1px solid rgba(51, 65, 85, 0.7); }
    @keyframes pulseRing {
      0%, 100% { box-shadow: 0 0 0 0 rgba(52, 211, 153,
