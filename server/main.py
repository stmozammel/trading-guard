import os
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

app = FastAPI(title="Daily Discipline")

# Environment variables with safe defaults
ADMIN_KEY = os.environ.get("ADMIN_KEY", "change-this-secret-key")
APP_TZ = ZoneInfo(os.environ.get("APP_TZ", "Asia/Dhaka"))

# In-memory state storage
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


def ensure_cycle_current():
    dt = now_local()
    reset_hour = STATE["rules"]["reset_hour_local"]
    c_date = current_cycle_date(dt, reset_hour)

    if STATE["cycle_date"] != c_date:
        STATE["cycle_date"] = c_date
        STATE["locked_for_cycle"] = False
        STATE["metrics"] = {
            "trades_today": 0,
            "pnl_pct_today": 0.0,
            "tp_hit_today": False,
            "last_loss_at": None,
        }
        sync_calendar_entry(c_date, note="New cycle started")
    return c_date, dt


def verify_admin(x_admin_key: str | None):
    if not x_admin_key or x_admin_key != ADMIN_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing X-Admin-Key")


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
    entry.setdefault("overrides", []).append({"reason": reason, "at": at_iso})
    entry["status"] = "OVERRIDED"
    entry["updated_at"] = at_iso


def evaluate_lock_status(dt: datetime) -> tuple[bool, list[str]]:
    rules = STATE["rules"]
    m = STATE["metrics"]
    reasons = []

    if STATE["locked_for_cycle"]:
        reasons.append("Manually or previously locked for this cycle")

    if not rules["unlimited_trades"] and m["trades_today"] >= rules["max_trades_per_day"]:
        reasons.append(f"Max trades reached ({m['trades_today']}/{rules['max_trades_per_day']})")

    if m["pnl_pct_today"] <= -abs(rules["max_daily_loss_pct"]):
        reasons.append(f"Max daily loss limit hit ({m['pnl_pct_today']}% <= -{rules['max_daily_loss_pct']}%)")

    if m["pnl_pct_today"] >= abs(rules["daily_profit_lock_pct"]):
        reasons.append(f"Daily profit lock hit ({m['pnl_pct_today']}% >= {rules['daily_profit_lock_pct']}%)")

    if rules["block_after_tp"] and m["tp_hit_today"]:
        reasons.append("TP hit today (block_after_tp is enabled)")

    if m["last_loss_at"] and rules["cooldown_minutes_after_loss"] > 0:
        try:
            last_loss_dt = datetime.fromisoformat(m["last_loss_at"])
            cooldown_end = last_loss_dt + timedelta(minutes=rules["cooldown_minutes_after_loss"])
            if dt < cooldown_end:
                remaining = int((cooldown_end - dt).total_seconds() // 60) + 1
                reasons.append(f"Loss cooldown active ({remaining} min remaining)")
        except Exception:
            pass

    try:
        sh, sm = map(int, rules["trading_window_start"].split(":"))
        eh, em = map(int, rules["trading_window_end"].split(":"))
        start_t = time(sh, sm)
        end_t = time(eh, em)
        curr_t = dt.time()
        if not (start_t <= curr_t <= end_t):
            reasons.append(
                f"Outside trading window ({rules['trading_window_start']} - {rules['trading_window_end']})"
            )
    except Exception:
        pass

    return len(reasons) > 0, reasons


@app.get("/", response_class=HTMLResponse)
def dashboard():
    c_date, dt = ensure_cycle_current()
    blocked, reasons = evaluate_lock_status(dt)
    nxt = next_reset_dt(dt, STATE["rules"]["reset_hour_local"])
    m = STATE["metrics"]
    rules = STATE["rules"]
    cal = STATE.get("calendar", {})

    status_color = "#ef4444" if blocked else "#10b981"
    status_text = "LOCKED / BLOCKED" if blocked else "ACTIVE / ALLOWED"
    reasons_html = "".join(f"<li>{r}</li>" for r in reasons) if reasons else "<li>All discipline rules passed.</li>"

    cal_cards = ""
    for d_key in sorted(cal.keys(), reverse=True)[:14]:
        entry = cal[d_key]
        st = entry.get("status", "FLAT")
        bg = "#065f46" if st == "PROFIT" else ("#7f1d1d" if st == "LOSS" else ("#78350f" if st == "OVERRIDED" else "#1e293b"))
        cal_cards += f"""
        <div class="cal-item" style="background:{bg};">
            <div style="font-weight:700;font-size:0.85rem;">{d_key}</div>
            <div style="font-size:0.75rem;opacity:0.9;">{st}</div>
            <div style="font-size:0.85rem;margin-top:4px;">{entry.get('pnl_pct', 0)}% ({entry.get('trades_count', 0)} trades)</div>
        </div>
        """
    if not cal_cards:
        cal_cards = "<p style='color:#94a3b8;font-size:0.85rem;'>No calendar history yet.</p>"

    html = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1.0" />
        <title>Daily Discipline — Trading Guard</title>
        <style>
            * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
            body {{ background: #0f172a; color: #f8fafc; padding: 16px; display: flex; justify-content: center; }}
            .container {{ max-width: 680px; width: 100%; display: flex; flex-direction: column; gap: 14px; }}
            .card {{ background: #1e293b; border-radius: 14px; padding: 18px; border: 1px solid #334155; }}
            .header {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }}
            .badge {{ background: {status_color}; color: white; padding: 6px 12px; border-radius: 999px; font-weight: 700; font-size: 0.85rem; }}
            h1 {{ font-size: 1.35rem; }}
            h2 {{ font-size: 1.05rem; margin-bottom: 10px; color: #e2e8f0; }}
            .grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-top: 8px; }}
            .stat {{ background: #0f172a; padding: 12px; border-radius: 10px; border: 1px solid #334155; }}
            .stat .label {{ font-size: 0.78rem; color: #94a3b8; }}
            .stat .value {{ font-size: 1.2rem; font-weight: 700; margin-top: 4px; }}
            .cal-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 8px; }}
            .cal-item {{ padding: 10px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.12); }}
            label {{ display: block; font-size: 0.8rem; color: #cbd5e1; margin-top: 8px; margin-bottom: 4px; }}
            input[type="text"], input[type="number"], input[type="password"] {{
                width: 100%; padding: 9px 10px; border-radius: 8px; border: 1px solid #475569;
                background: #0f172a; color: #f8fafc; font-size: 0.9rem;
            }}
            .row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }}
            .chk {{ display: flex; align-items: center; gap: 8px; margin-top: 10px; font-size: 0.85rem; color: #cbd5e1; }}
            button {{
                margin-top: 12px; width: 100%; padding: 10px; border: none; border-radius: 8px;
                background: #2563eb; color: white; font-weight: 700; font-size: 0.92rem; cursor: pointer;
            }}
            button:hover {{ background: #1d4ed8; }}
            button.danger {{ background: #dc2626; }}
            button.danger:hover {{ background: #b91c1c; }}
            ul {{ padding-left: 18px; color: #cbd5e1; line-height: 1.6; font-size: 0.9rem; }}
            #msg {{ font-size: 0.85rem; margin-top: 8px; color: #38bdf8; min-height: 18px; }}
            .links a {{ color: #38bdf8; text-decoration: none; margin-right: 14px; font-size: 0.88rem; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="card">
                <div class="header">
                    <div>
                        <h1>Daily Discipline Guard</h1>
                        <p style="color:#94a3b8; font-size:0.82rem; margin-top:4px;">Cycle: {c_date} • Local Time: {dt.strftime('%Y-%m-%d %H:%M')}</p>
                    </div>
                    <span class="badge">{status_text}</span>
                </div>
            </div>

            <div class="card">
                <h2>Admin Key (কন্ট্রোল ব্যবহারের জন্য)</h2>
                <input type="password" id="adminKey" placeholder="Enter your ADMIN_KEY" />
                <div id="msg"></div>
            </div>

            <div class="card">
                <h2>Today's Metrics</h2>
                <div class="grid">
                    <div class="stat"><div class="label">Trades Today</div><div class="value">{m['trades_today']}</div></div>
                    <div class="stat"><div class="label">PnL Today</div><div class="value">{m['pnl_pct_today']}%</div></div>
                    <div class="stat"><div class="label">TP Hit Today</div><div class="value">{'Yes' if m['tp_hit_today'] else 'No'}</div></div>
                    <div class="stat"><div class="label">Next Reset</div><div class="value">{nxt.strftime('%H:%M')}</div></div>
                </div>
            </div>

            <div class="card">
                <h2>Update Today's Metrics</h2>
                <div class="row">
                    <div><label>Trades Today</label><input type="number" id="mTrades" value="{m['trades_today']}" /></div>
                    <div><label>PnL Today (%)</label><input type="number" step="0.1" id="mPnl" value="{m['pnl_pct_today']}" /></div>
                </div>
                <label>Note (optional)</label>
                <input type="text" id="mNote" placeholder="e.g. Good setup on XAUUSD" />
                <div class="chk"><input type="checkbox" id="mTp" {'checked' if m['tp_hit_today'] else ''} /> <span>TP Hit Today</span></div>
                <div class="chk"><input type="checkbox" id="mLossNow" /> <span>Loss Occurred Just Now (starts cooldown)</span></div>
                <button onclick="saveMetrics()">Save Metrics</button>
            </div>

            <div class="card">
                <h2>Rule Status & Reasons</h2>
                <ul>{reasons_html}</ul>
            </div>

            <div class="card">
                <h2>Edit Active Rules</h2>
                <div class="row">
                    <div><label>Max Daily Loss (%)</label><input type="number" step="0.1" id="rLoss" value="{rules['max_daily_loss_pct']}" /></div>
                    <div><label>Daily Profit Lock (%)</label><input type="number" step="0.1" id="rProfit" value="{rules['daily_profit_lock_pct']}" /></div>
                </div>
                <div class="row">
                    <div><label>Cooldown After Loss (min)</label><input type="number" id="rCool" value="{rules['cooldown_minutes_after_loss']}" /></div>
                    <div><label>Reset Hour (0-23)</label><input type="number" id="rReset" value="{rules['reset_hour_local']}" /></div>
                </div>
                <div class="row">
                    <div><label>Window Start (HH:MM)</label><input type="text" id="rStart" value="{rules['trading_window_start']}" /></div>
                    <div><label>Window End (HH:MM)</label><input type="text" id="rEnd" value="{rules['trading_window_end']}" /></div>
                </div>
                <div class="chk"><input type="checkbox" id="rBlockTp" {'checked' if rules['block_after_tp'] else ''} /> <span>Block After TP Hit</span></div>
                <button onclick="saveRules()">Save Rules</button>
            </div>

            <div class="card">
                <h2>Emergency Unlock</h2>
                <label>Reason (minimum 5 characters)</label>
                <input type="text" id="uReason" placeholder="Why are you unlocking?" />
                <button class="danger" onclick="emergencyUnlock()">Unlock For This Cycle</button>
            </div>

            <div class="card">
                <h2>Calendar History (Last 14 Days)</h2>
                <div class="cal-grid">{cal_cards}</div>
            </div>

            <div class="card links">
                <h2>API Endpoints</h2>
                <a href="/docs">Swagger Docs (/docs)</a>
                <a href="/status">Status JSON (/status)</a>
                <a href="/calendar">Calendar JSON (/calendar)</a>
                <a href="/health">Health (/health)</a>
            </div>
        </div>

        <script>
            const keyInput = document.getElementById('adminKey');
            keyInput.value = localStorage.getItem('dd_admin_key') || '';
            keyInput.addEventListener('input', () => localStorage.setItem('dd_admin_key', keyInput.value));

            function showMsg(text, isErr=false) {{
                const el = document.getElementById('msg');
                el.style.color = isErr ? '#f87171' : '#34d399';
                el.textContent = text;
            }}

            async function apiCall(path, method, body) {{
                const key = keyInput.value.trim();
                if (!key) {{ showMsg('Please enter your ADMIN_KEY first!', true); return; }}
                const res = await fetch(path, {{
                    method,
                    headers: {{ 'Content-Type': 'application/json', 'X-Admin-Key': key }},
                    body: JSON.stringify(body)
                }});
                const data = await res.json();
                if (!res.ok) {{
                    showMsg(data.detail || 'Error occurred', true);
                    return;
                }}
                showMsg('Saved! Reloading...');
                setTimeout(() => location.reload(), 600);
            }}

            function saveMetrics() {{
                apiCall('/metrics', 'POST', {{
                    trades_today: parseInt(document.getElementById('mTrades').value || '0'),
                    pnl_pct_today: parseFloat(document.getElementById('mPnl').value || '0'),
                    tp_hit_today: document.getElementById('mTp').checked,
                    loss_occurred_now: document.getElementById('mLossNow').checked,
                    note: document.getElementById('mNote').value || ''
                }});
            }}

            function saveRules() {{
                apiCall('/rules', 'PUT', {{
                    reset_hour_local: parseInt(document.getElementById('rReset').value || '6'),
                    unlimited_trades: true,
                    max_trades_per_day: 999999,
                    max_daily_loss_pct: parseFloat(document.getElementById('rLoss').value || '2.0'),
                    daily_profit_lock_pct: parseFloat(document.getElementById('rProfit').value || '4.0'),
                    block_after_tp: document.getElementById('rBlockTp').checked,
                    min_rr_ratio: 1.5,
                    cooldown_minutes_after_loss: parseInt(document.getElementById('rCool').value || '30'),
                    trading_window_start: document.getElementById('rStart').value || '08:00',
                    trading_window_end: document.getElementById('rEnd').value || '23:00',
                    broker_packages: ["com.metaquotes.metatrader5", "com.tradingview.tradingviewapp"]
                }});
            }}

            function emergencyUnlock() {{
                apiCall('/emergency-unlock', 'POST', {{
                    reason: document.getElementById('uReason').value.trim()
                }});
            }}
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=html)


@app.get("/health")
def health():
    return {"ok": True, "service": "Daily Discipline", "time": now_local().isoformat()}


@app.get("/status")
def get_status():
    c_date, dt = ensure_cycle_current()
    blocked, reasons = evaluate_lock_status(dt)
    return {
        "cycle_date": c_date,
        "server_time": dt.isoformat(),
        "next_reset": next_reset_dt(dt, STATE["rules"]["reset_hour_local"]).isoformat(),
        "blocked": blocked,
        "reasons": reasons,
        "rules": STATE["rules"],
        "metrics": STATE["metrics"],
    }


@app.get("/calendar")
def get_calendar(limit: int = Query(default=30, ge=1, le=365)):
    ensure_cycle_current()
    cal = STATE.get("calendar", {})
    sorted_keys = sorted(cal.keys(), reverse=True)[:limit]
    return {"days": [cal[k] for k in sorted_keys], "override_logs": STATE.get("override_logs", [])}


@app.put("/rules")
def update_rules(payload: DailyDisciplineUpdate, x_admin_key: str | None = Header(default=None)):
    verify_admin(x_admin_key)
    c_date, _ = ensure_cycle_current()
    STATE["rules"] = payload.model_dump()
    sync_calendar_entry(c_date, note="Rules updated")
    return {"ok": True, "rules": STATE["rules"]}


@app.post("/metrics")
def update_metrics(payload: MetricsUpdate, x_admin_key: str | None = Header(default=None)):
    verify_admin(x_admin_key)
    c_date, dt = ensure_cycle_current()
    STATE["metrics"]["trades_today"] = payload.trades_today
    STATE["metrics"]["pnl_pct_today"] = payload.pnl_pct_today
    STATE["metrics"]["tp_hit_today"] = payload.tp_hit_today
    if payload.loss_occurred_now:
        STATE["metrics"]["last_loss_at"] = dt.isoformat()

    blocked, reasons = evaluate_lock_status(dt)
    if blocked:
        STATE["locked_for_cycle"] = True

    sync_calendar_entry(c_date, note=payload.note)
    return {"ok": True, "blocked": blocked, "reasons": reasons, "metrics": STATE["metrics"]}


@app.post("/emergency-unlock")
def emergency_unlock(payload: EmergencyUnlockRequest, x_admin_key: str | None = Header(default=None)):
    verify_admin(x_admin_key)
    c_date, dt = ensure_cycle_current()
    at_iso = dt.isoformat()
    STATE["locked_for_cycle"] = False
    STATE["override_logs"].append({"cycle_date": c_date, "reason": payload.reason, "at": at_iso})
    record_day_override(c_date, payload.reason, at_iso)
    return {"ok": True, "cycle_date": c_date, "unlocked_at": at_iso, "reason": payload.reason}

