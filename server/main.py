```python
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
    "admin_key": ADMIN_KEY,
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


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=1)
    new_password: str = Field(min_length=4, max_length=100)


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
    current_key = STATE.get("admin_key", ADMIN_KEY)
    if not x_admin_key or x_admin_key != current_key:
        raise HTTPException(status_code=401, detail="Invalid or missing Password / X-Admin-Key")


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
    sorted_days = sorted(cal.keys(), reverse=True)[:14]

    status_color = "#ef4444" if blocked else "#10b981"
    status_text = "LOCKED / BLOCKED" if blocked else "ACTIVE / ALLOWED"
    reasons_html = "".join(f"<li>{r}</li>" for r in reasons) if reasons else "<li>All discipline rules passed.</li>"

    cal_cards = ""
    for k in sorted_days:
        d = cal[k]
        st = d.get("status", "FLAT")
        badge_bg = {"PROFIT": "#10b981", "LOSS": "#ef4444", "OVERRIDED": "#f59e0b"}.get(st, "#64748b")
        cal_cards += f"""
        <div class="cal-item">
            <div>
                <div style="font-weight:700;">{d['date']}</div>
                <div style="font-size:0.8rem; color:#94a3b8;">Trades: {d['trades_count']} | PnL: {d['pnl_pct']}%</div>
            </div>
            <span class="mini-badge" style="background:{badge_bg};">{st}</span>
        </div>
        """
    if not cal_cards:
        cal_cards = "<p style='color:#94a3b8; font-size:0.9rem;'>No calendar history yet.</p>"

    brokers_str = ", ".join(rules["broker_packages"])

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
            .nav-bar {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; }}
            .nav-btn {{
                background: #1e293b; color: #f8fafc; border: 1px solid #334155;
                padding: 8px 14px; border-radius: 10px; font-size: 0.85rem; font-weight: 600;
                cursor: pointer; width: auto; margin-top: 0;
            }}
            .card {{ background: #1e293b; border-radius: 14px; padding: 18px; border: 1px solid #334155; }}
            .header {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }}
            .badge {{ background: {status_color}; color: white; padding: 6px 12px; border-radius: 999px; font-weight: 700; font-size: 0.8rem; }}
            .mini-badge {{ color: #0f172a; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 0.72rem; }}
            h1 {{ font-size: 1.35rem; }}
            h2 {{ font-size: 1rem; margin-bottom: 10px; color: #e2e8f0; }}
            .grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-top: 8px; }}
            .stat {{ background: #0f172a; padding: 12px; border-radius: 10px; border: 1px solid #334155; }}
            .stat .label {{ font-size: 0.75rem; color: #94a3b8; }}
            .stat .value {{ font-size: 1.15rem; font-weight: 700; margin-top: 4px; }}
            ul {{ padding-left: 18px; color: #cbd5e1; line-height: 1.6; font-size: 0.9rem; }}
            label {{ display: block; font-size: 0.8rem; color: #94a3b8; margin-top: 8px; margin-bottom: 4px; }}
            input[type="text"], input[type="number"], input[type="password"] {{
                width: 100%; padding: 10px; border-radius: 8px; border: 1px solid #475569;
                background: #0f172a; color: #f8fafc; font-size: 0.9rem;
            }}
            .row-check {{ display: flex; align-items: center; gap: 8px; margin-top: 10px; font-size: 0.85rem; color: #e2e8f0; }}
            button {{
                margin-top: 12px; width: 100%; padding: 11px; border: none; border-radius: 10px;
                background: #38bdf8; color: #0f172a; font-weight: 700; font-size: 0.92rem; cursor: pointer;
            }}
            button.danger {{ background: #f59e0b; color: #0f172a; }}
            button.secondary {{ background: #64748b; color: #f8fafc; }}
            button:active {{ opacity: 0.85; }}
            .msg {{ margin-top: 8px; font-size: 0.85rem; color: #38bdf8; min-height: 18px; }}
            .cal-item {{
                display: flex; justify-content: space-between; align-items: center;
                background: #0f172a; padding: 10px 12px; border-radius: 10px; border: 1px solid #334155; margin-bottom: 8px;
            }}
            .links a {{ color: #38bdf8; text-decoration: none; margin-right: 12px; font-size: 0.85rem; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="nav-bar">
                <button class="nav-btn" onclick="if (history.length > 1) { history.back(); } else { window.location.href = '/'; }">← Back</button>
                <a href="/coach" class="nav-btn" style="text-decoration:none; background:#10b981; color:#0f172a; border-color:#10b981;">🤖 Live AI Coach</a>
                <button class="nav-btn" onclick="location.reload()">↻ Refresh</button>
            </div>

            <div class="card">
                <div class="header">
                    <div>
                        <h1>Daily Discipline Guard</h1>
                        <p style="color:#94a3b8; font-size:0.8rem; margin-top:4px;">Cycle: {c_date} • Local Time: {dt.strftime('%Y-%m-%d %H:%M')}</p>
                    </div>
                    <span class="badge">{status_text}</span>
                </div>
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
                <h2>Rule Status & Reasons</h2>
                <ul>{reasons_html}</ul>
            </div>

            <div class="card">
                <h2>Password / Admin Key (Required to Save Changes)</h2>
                <input type="password" id="adminKey" placeholder="Enter your Password (default: change-this-secret-key)" />
                <div id="globalMsg" class="msg"></div>
            </div>

            <div class="card">
                <h2>Update Today's Metrics</h2>
                <div class="grid">
                    <div>
                        <label>Trades Today</label>
                        <input type="number" id="m_trades" value="{m['trades_today']}" min="0" />
                    </div>
                    <div>
                        <label>PnL % Today (e.g. 1.5 or -2.0)</label>
                        <input type="number" step="0.1" id="m_pnl" value="{m['pnl_pct_today']}" />
                    </div>
                </div>
                <div class="row-check"><input type="checkbox" id="m_tp" {'checked' if m['tp_hit_today'] else ''} /> TP Hit Today</div>
                <div class="row-check"><input type="checkbox" id="m_loss" /> Loss Occurred Just Now (Start Cooldown)</div>
                <label>Note (optional)</label>
                <input type="text" id="m_note" placeholder="e.g. Good setup on XAUUSD" />
                <button onclick="saveMetrics()">Save Metrics</button>
            </div>

            <div class="card">
                <h2>Edit Discipline Rules</h2>
                <div class="grid">
                    <div>
                        <label>Max Daily Loss %</label>
                        <input type="number" step="0.1" id="r_loss" value="{rules['max_daily_loss_pct']}" />
                    </div>
                    <div>
                        <label>Daily Profit Lock %</label>
                        <input type="number" step="0.1" id="r_profit" value="{rules['daily_profit_lock_pct']}" />
                    </div>
                    <div>
                        <label>Cooldown After Loss (min)</label>
                        <input type="number" id="r_cool" value="{rules['cooldown_minutes_after_loss']}" />
                    </div>
                    <div>
                        <label>Reset Hour (0-23)</label>
                        <input type="number" id="r_reset" value="{rules['reset_hour_local']}" />
                    </div>
                    <div>
                        <label>Trading Window Start</label>
                        <input type="text" id="r_start" value="{rules['trading_window_start']}" />
                    </div>
                    <div>
                        <label>Trading Window End</label>
                        <input type="text" id="r_end" value="{rules['trading_window_end']}" />
                    </div>
                </div>
                <div class="row-check"><input type="checkbox" id="r_block_tp" {'checked' if rules['block_after_tp'] else ''} /> Block Trading After TP</div>
                <input type="hidden" id="r_brokers" value="{brokers_str}" />
                <button onclick="saveRules()">Save Rules</button>
            </div>

            <div class="card">
                <h2>Change Password Settings</h2>
                <label>Current Password</label>
                <input type="password" id="p_old" placeholder="Enter current password" />
                <label>New Password (min 4 characters)</label>
                <input type="password" id="p_new" placeholder="Enter new password" />
                <label>Confirm New Password</label>
                <input type="password" id="p_confirm" placeholder="Re-enter new password" />
                <button class="secondary" onclick="changePassword()">Update Password</button>
                <div id="pwdMsg" class="msg"></div>
            </div>

            <div class="card">
                <h2>Emergency Unlock</h2>
                <label>Reason (min 5 characters)</label>
                <input type="text" id="u_reason" placeholder="Why are you overriding the lock?" />
                <button class="danger" onclick="emergencyUnlock()">Unlock For Current Cycle</button>
            </div>

            <div class="card">
                <h2>Calendar History (Last 14 Days)</h2>
                {cal_cards}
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
            function getKey() {{
                const saved = localStorage.getItem('dd_admin_key') || '';
                const input = document.getElementById('adminKey');
                if (!input.value && saved) input.value = saved;
                return input.value.trim();
            }}
            function setMsg(txt, isErr=false) {{
                const el = document.getElementById('globalMsg');
                el.style.color = isErr ? '#ef4444' : '#10b981';
                el.textContent = txt;
            }}
            function setPwdMsg(txt, isErr=false) {{
                const el = document.getElementById('pwdMsg');
                el.style.color = isErr ? '#ef4444' : '#10b981';
                el.textContent = txt;
            }}
            window.addEventListener('DOMContentLoaded', () => {{
                const saved = localStorage.getItem('dd_admin_key');
                if (saved) document.getElementById('adminKey').value = saved;
            }});

            async function saveMetrics() {{
                const key = getKey();
                if (!key) return setMsg('Please enter Password / ADMIN_KEY first!', true);
                localStorage.setItem('dd_admin_key', key);
                const payload = {{
                    trades_today: parseInt(document.getElementById('m_trades').value || '0', 10),
                    pnl_pct_today: parseFloat(document.getElementById('m_pnl').value || '0'),
                    tp_hit_today: document.getElementById('m_tp').checked,
                    loss_occurred_now: document.getElementById('m_loss').checked,
                    note: document.getElementById('m_note').value || ''
                }};
                const res = await fetch('/metrics', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json', 'X-Admin-Key': key }},
                    body: JSON.stringify(payload)
                }});
                const data = await res.json();
                if (!res.ok) return setMsg(data.detail || 'Error saving metrics', true);
                setMsg('Metrics saved! Reloading...');
                setTimeout(() => location.reload(), 600);
            }}

            async function saveRules() {{
                const key = getKey();
                if (!key) return setMsg('Please enter Password / ADMIN_KEY first!', true);
                localStorage.setItem('dd_admin_key', key);
                const brokers = document.getElementById('r_brokers').value.split(',').map(s => s.trim()).filter(Boolean);
                const payload = {{
                    reset_hour_local: parseInt(document.getElementById('r_reset').value || '6', 10),
                    unlimited_trades: true,
                    max_trades_per_day: 999999,
                    max_daily_loss_pct: parseFloat(document.getElementById('r_loss').value || '2.0'),
                    daily_profit_lock_pct: parseFloat(document.getElementById('r_profit').value || '4.0'),
                    block_after_tp: document.getElementById('r_block_tp').checked,
                    min_rr_ratio: 1.5,
                    cooldown_minutes_after_loss: parseInt(document.getElementById('r_cool').value || '30', 10),
                    trading_window_start: document.getElementById('r_start').value || '08:00',
                    trading_window_end: document.getElementById('r_end').value || '23:00',
                    broker_packages: brokers
                }};
                const res = await fetch('/rules', {{
                    method: 'PUT',
                    headers: {{ 'Content-Type': 'application/json', 'X-Admin-Key': key }},
                    body: JSON.stringify(payload)
                }});
                const data = await res.json();
                if (!res.ok) return setMsg(data.detail || 'Error saving rules', true);
                setMsg('Rules updated! Reloading...');
                setTimeout(() => location.reload(), 600);
            }}

            async function changePassword() {{
                const old_password = document.getElementById('p_old').value.trim();
                const new_password = document.getElementById('p_new').value.trim();
                const confirm_password = document.getElementById('p_confirm').value.trim();

                if (!old_password || !new_password) {{
                    return setPwdMsg('Please fill in all password fields.', true);
                }}
                if (new_password.length < 4) {{
                    return setPwdMsg('New password must be at least 4 characters.', true);
                }}
                if (new_password !== confirm_password) {{
                    return setPwdMsg('New passwords do not match!', true);
                }}

                const res = await fetch('/change-password', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json', 'X-Admin-Key': old_password }},
                    body: JSON.stringify({{ old_password, new_password }})
                }});
                const data = await res.json();
                if (!res.ok) return setPwdMsg(data.detail || 'Failed to change password', true);

                localStorage.setItem('dd_admin_key', new_password);
                document.getElementById('adminKey').value = new_password;
                document.getElementById('p_old').value = '';
                document.getElementById('p_new').value = '';
                document.getElementById('p_confirm').value = '';
                setPwdMsg('Password updated successfully!');
            }}

            async function emergencyUnlock() {{
                const key = getKey();
                if (!key) return setMsg('Please enter Password / ADMIN_KEY first!', true);
                localStorage.setItem('dd_admin_key', key);
                const reason = document.getElementById('u_reason').value.trim();
                if (reason.length < 5) return setMsg('Reason must be at least 5 characters.', true);
                const res = await fetch('/emergency-unlock', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json', 'X-Admin-Key': key }},
                    body: JSON.stringify({{ reason }})
                }});
                const data = await res.json();
                if (!res.ok) return setMsg(data.detail || 'Error unlocking', true);
                setMsg('Unlocked! Reloading...');
                setTimeout(() => location.reload(), 600);
            }}
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=html)


@app.get("/health")
def health():
    return {"ok": True, "service": "Daily Discipline", "time": now_local().isoformat()}


@app.get("/coach", response_class=HTMLResponse)
def live_ai_coach():
    html = r"""<!DOCTYPE html>
<html lang="bn">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Live AI Trading Coach — Daily Discipline Guard</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        body { font-family: 'Inter', sans-serif; background-color: #0b1120; color: #f8fafc; }
        @keyframes pulse-ring { 0% { transform: scale(0.8); opacity: 0.8; } 100% { transform: scale(1.6); opacity: 0; } }
        .pulse-active::before {
            content: ''; position: absolute; inset: 0; border-radius: 9999px;
            background-color: currentColor; animation: pulse-ring 1.5s cubic-bezier(0.215, 0.61, 0.355, 1) infinite; z-index: -1;
        }
    </style>
</head>
<body class="min-h-screen flex flex-col items-center p-4 sm:p-6">
    <div class="w-full max-w-4xl flex flex-col gap-5">
        <header class="bg-slate-800/80 border border-slate-700 rounded-2xl p-4 sm:p-5 flex flex-wrap items-center justify-between gap-4 shadow-lg backdrop-blur">
            <div>
                <h1 class="text-xl sm:text-2xl font-bold text-white flex items-center gap-2">
                    <span class="w-3 h-3 rounded-full bg-emerald-400 inline-block"></span>
                    Live AI Trading Coach
                </h1>
                <p class="text-xs sm:text-sm text-slate-400 mt-1">স্ক্রিন শেয়ার + ভয়েস কোচিং + ডেইলি ডিসিপ্লিন গার্ড ইন্টিগ্রেশন</p>
            </div>
            <div class="flex items-center gap-2">
                <a href="/" class="px-3 py-1.5 rounded-full text-xs font-semibold bg-slate-700 hover:bg-slate-600 text-white border border-slate-600">← Dashboard</a>
                <div id="serverBadge" class="px-3 py-1.5 rounded-full text-xs font-semibold bg-slate-700 text-slate-300 border border-slate-600">Server: Checking...</div>
            </div>
        </header>

        <section class="bg-slate-800/70 border border-slate-700 rounded-2xl p-4 sm:p-5 shadow-lg">
            <div class="flex items-center justify-between mb-3">
                <h2 class="text-sm font-semibold text-slate-200">কনফিগারেশন (আপনার ব্রাউজারে সেভ থাকবে)</h2>
                <button onclick="saveConfig()" class="px-3 py-1.5 bg-sky-500 hover:bg-sky-400 text-slate-950 text-xs font-bold rounded-lg transition">সেভ করুন</button>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                    <label class="block text-xs text-slate-400 mb-1">Gemini API Key</label>
                    <input type="password" id="apiKeyInput" placeholder="আপনার API Key এখানে দিন"
                        class="w-full px-3 py-2 rounded-xl bg-slate-900 border border-slate-600 text-sm text-white focus:outline-none focus:border-sky-400">
                </div>
                <div>
                    <label class="block text-xs text-slate-400 mb-1">Render Server URL</label>
                    <input type="text" id="serverUrlInput" value=""
                        class="w-full px-3 py-2 rounded-xl bg-slate-900 border border-slate-600 text-sm text-white focus:outline-none focus:border-sky-400">
                </div>
            </div>
            <p id="configMsg" class="text-xs text-emerald-400 mt-2 h-4"></p>
        </section>

        <section class="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <div class="lg:col-span-2 bg-slate-800/70 border border-slate-700 rounded-2xl p-4 shadow-lg flex flex-col gap-3">
                <div class="flex items-center justify-between">
                    <h2 class="text-sm font-semibold text-slate-200">স্ক্রিন প্রিভিউ (MT5 / TradingView চার্ট)</h2>
                    <span id="screenStatus" class="text-xs px-2.5 py-1 rounded-full bg-slate-700 text-slate-300">বন্ধ</span>
                </div>
                <div class="relative w-full aspect-video bg-slate-950 rounded-xl border border-slate-700 overflow-hidden flex items-center justify-center">
                    <video id="screenVideo" autoplay playsinline muted class="w-full h-full object-contain hidden"></video>
                    <div id="videoPlaceholder" class="text-center p-4">
                        <p class="text-slate-400 text-sm font-medium">কোনো স্ক্রিন শেয়ার করা নেই</p>
                        <p class="text-slate-500 text-xs mt-1">চার্ট দেখাতে নিচের "Share Screen" বাটনে ক্লিক করুন</p>
                    </div>
                </div>
                <canvas id="captureCanvas" class="hidden"></canvas>
                <div class="flex flex-wrap gap-3 mt-1">
                    <button id="shareBtn" onclick="toggleScreenShare()" class="flex-1 min-w-[140px] py-2.5 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-sm transition shadow">🖥️ Share Screen</button>
                    <button id="analyzeBtn" onclick="analyzeScreenWithVoice()" class="flex-1 min-w-[140px] py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-sm transition shadow">🔍 Analyze Chart Now</button>
                    <button id="micBtn" onclick="toggleVoiceInput()" class="relative flex-1 min-w-[140px] py-2.5 px-4 rounded-xl bg-sky-600 hover:bg-sky-500 text-white font-semibold text-sm transition shadow">🎙️ Ask by Voice</button>
                </div>
            </div>

            <div class="bg-slate-800/70 border border-slate-700 rounded-2xl p-4 shadow-lg flex flex-col justify-between gap-4">
                <div>
                    <div class="flex items-center justify-between mb-3">
                        <h2 class="text-sm font-semibold text-slate-200">ডিসিপ্লিন গার্ড স্ট্যাটাস</h2>
                        <button onclick="fetchServerStatus()" class="text-xs text-sky-400 hover:underline">↻ Refresh</button>
                    </div>
                    <div class="space-y-2.5 text-sm">
                        <div class="bg-slate-900 p-3 rounded-xl border border-slate-700 flex justify-between"><span class="text-slate-400">Status</span><span id="dgBlocked" class="font-bold text-slate-200">—</span></div>
                        <div class="bg-slate-900 p-3 rounded-xl border border-slate-700 flex justify-between"><span class="text-slate-400">Trades Today</span><span id="dgTrades" class="font-bold text-white">—</span></div>
                        <div class="bg-slate-900 p-3 rounded-xl border border-slate-700 flex justify-between"><span class="text-slate-400">PnL Today</span><span id="dgPnl" class="font-bold text-white">—</span></div>
                        <div class="bg-slate-900 p-3 rounded-xl border border-slate-700 flex justify-between"><span class="text-slate-400">Max Loss Limit</span><span id="dgMaxLoss" class="font-bold text-amber-400">—</span></div>
                    </div>
                </div>
                <div class="bg-slate-900/80 p-3 rounded-xl border border-slate-700">
                    <p class="text-[11px] text-slate-400 font-semibold uppercase tracking-wider mb-1">Active Rules / Warnings</p>
                    <ul id="dgReasons" class="text-xs text-slate-300 list-disc pl-4 space-y-1"><li>লোড হচ্ছে...</li></ul>
                </div>
            </div>
        </section>

        <section class="bg-slate-800/70 border border-slate-700 rounded-2xl p-4 sm:p-5 shadow-lg flex flex-col gap-3">
            <div class="flex items-center justify-between">
                <h2 class="text-sm font-semibold text-slate-200">AI কোচের পরামর্শ (টেক্সট + অডিও)</h2>
                <label class="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                    <input type="checkbox" id="autoSpeakToggle" checked class="rounded text-sky-500">
                    উত্তর জোরে পড়ে শোনাও (Voice)
                </label>
            </div>
            <div id="chatBox" class="bg-slate-950/80 border border-slate-700 rounded-xl p-4 h-56 overflow-y-auto space-y-3 text-sm">
                <div class="text-slate-400 text-xs">স্বাগতম! আপনার Gemini API Key সেভ করুন, তারপর "Share Screen" দিয়ে চার্ট দেখান এবং "Ask by Voice" বা "Analyze Chart Now" বাটনে ক্লিক করুন।</div>
            </div>
            <div class="flex gap-2">
                <input type="text" id="textPrompt" placeholder="এখানে প্রশ্ন লিখুন (যেমন: এখন কি XAUUSD-তে এন্ট্রি নেওয়া ঠিক হবে?)"
                    onkeydown="if(event.key==='Enter') sendManualPrompt()"
                    class="flex-1 px-4 py-2.5 rounded-xl bg-slate-900 border border-slate-600 text-sm text-white focus:outline-none focus:border-sky-400">
                <button onclick="sendManualPrompt()" class="px-5 py-2.5 rounded-xl bg-sky-500 hover:bg-sky-400 text-slate-950 font-bold text-sm transition">পাঠান</button>
            </div>
        </section>
    </div>

    <script>
        let screenStream = null, lastServerStatus = null, recognition = null, isListening = false;
        window.addEventListener('DOMContentLoaded', () => {
            const savedKey = localStorage.getItem('gemini_api_key');
            const savedUrl = localStorage.getItem('dd_server_url') || window.location.origin;
            if (savedKey) document.getElementById('apiKeyInput').value = savedKey;
            document.getElementById('serverUrlInput').value = savedUrl;
            fetchServerStatus();
        });
        function saveConfig() {
            const key = document.getElementById('apiKeyInput').value.trim();
            const url = (document.getElementById('serverUrlInput').value.trim() || window.location.origin).replace(/\/$/, '');
            localStorage.setItem('gemini_api_key', key);
            localStorage.setItem('dd_server_url', url);
            const msg = document.getElementById('configMsg');
            msg.textContent = '✅ কনফিগারেশন সফলভাবে সেভ হয়েছে!';
            setTimeout(() => msg.textContent = '', 3000);
            fetchServerStatus();
        }
        async function fetchServerStatus() {
            const url = (document.getElementById('serverUrlInput').value.trim() || window.location.origin).replace(/\/$/, '');
            const badge = document.getElementById('serverBadge');
            try {
                const res = await fetch(`${url}/status`);
                if (!res.ok) throw new Error('Server unreachable');
                const data = await res.json();
                lastServerStatus = data;
                badge.textContent = data.blocked ? 'Server: LOCKED' : 'Server: ACTIVE';
                badge.className = data.blocked
                    ? 'px-3 py-1.5 rounded-full text-xs font-semibold bg-red-500/20 text-red-400 border border-red-500/40'
                    : 'px-3 py-1.5 rounded-full text-xs font-semibold bg-emerald-500/20 text-emerald-400 border border-emerald-500/40';
                document.getElementById('dgBlocked').textContent = data.blocked ? 'LOCKED' : 'ALLOWED';
                document.getElementById('dgBlocked').className = data.blocked ? 'font-bold text-red-400' : 'font-bold text-emerald-400';
                document.getElementById('dgTrades').textContent = data.metrics?.trades_today ?? 0;
                document.getElementById('dgPnl').textContent = `${data.metrics?.pnl_pct_today ?? 0}%`;
                document.getElementById('dgMaxLoss').textContent = `${data.rules?.max_daily_loss_pct ?? 2.0}%`;
                const reasonsUl = document.getElementById('dgReasons');
                reasonsUl.innerHTML = (data.reasons && data.reasons.length > 0)
                    ? data.reasons.map(r => `<li>${r}</li>`).join('')
                    : '<li class="text-emerald-400">সব ডিসিপ্লিন রুলস ঠিক আছে।</li>';
            } catch (err) {
                badge.textContent = 'Server: Offline';
                badge.className = 'px-3 py-1.5 rounded-full text-xs font-semibold bg-amber-500/20 text-amber-400 border border-amber-500/40';
                document.getElementById('dgReasons').innerHTML = '<li class="text-amber-400">সার্ভারের সাথে সংযোগ করা যায়নি।</li>';
            }
        }
        async function toggleScreenShare() {
            const video = document.getElementById('screenVideo'), placeholder = document.getElementById('videoPlaceholder');
            const status = document.getElementById('screenStatus'), btn = document.getElementById('shareBtn');
            if (screenStream) {
                screenStream.getTracks().forEach(t => t.stop()); screenStream = null;
                video.classList.add('hidden'); placeholder.classList.remove('hidden');
                status.textContent = 'বন্ধ'; status.className = 'text-xs px-2.5 py-1 rounded-full bg-slate-700 text-slate-300';
                btn.textContent = '🖥️ Share Screen'; return;
            }
            try {
                screenStream = await navigator.mediaDevices.getDisplayMedia({ video: { cursor: 'always' }, audio: false });
                video.srcObject = screenStream; video.classList.remove('hidden'); placeholder.classList.add('hidden');
                status.textContent = 'লাইভ'; status.className = 'text-xs px-2.5 py-1 rounded-full bg-emerald-500/20 text-emerald-400 border border-emerald-500/30';
                btn.textContent = '⏹ Stop Sharing';
                screenStream.getVideoTracks()[0].onended = () => { if (screenStream) toggleScreenShare(); };
            } catch (err) { appendMessage('System', 'স্ক্রিন শেয়ার বাতিল করা হয়েছে বা ব্রাউজার সাপোর্ট করছে না।', 'error'); }
        }
        function captureScreenFrame() {
            if (!screenStream) return null;
            const video = document.getElementById('screenVideo'), canvas = document.getElementById('captureCanvas');
            if (video.videoWidth === 0 || video.videoHeight === 0) return null;
            canvas.width = Math.min(video.videoWidth, 1280);
            canvas.height = Math.round((canvas.width / video.videoWidth) * video.videoHeight);
            canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
            return canvas.toDataURL('image/jpeg', 0.7).split(',')[1];
        }
        function appendMessage(sender, text, type = 'normal') {
            const box = document.getElementById('chatBox'), div = document.createElement('div');
            if (type === 'user') {
                div.className = 'bg-sky-900/40 border border-sky-700/50 rounded-xl p-3 text-sky-100 ml-6';
                div.innerHTML = `<span class="text-[11px] font-bold text-sky-400 block mb-1">আপনি</span>${text}`;
            } else if (type === 'ai') {
                div.className = 'bg-emerald-900/30 border border-emerald-700/50 rounded-xl p-3 text-slate-100 mr-6';
                div.innerHTML = `<span class="text-[11px] font-bold text-emerald-400 block mb-1">AI Trading Coach</span>${text.replace(/\n/g, '<br>')}`;
            } else { div.className = 'text-xs text-amber-400 italic px-2'; div.textContent = `[${sender}] ${text}`; }
            box.appendChild(div); box.scrollTop = box.scrollHeight;
        }
        function speakText(text) {
            if (!document.getElementById('autoSpeakToggle').checked || !('speechSynthesis' in window)) return;
            window.speechSynthesis.cancel();
            const utter = new SpeechSynthesisUtterance(text);
            utter.lang = /[ঀ-৿]/.test(text) ? 'bn-BD' : 'en-US'; utter.rate = 1.02;
            window.speechSynthesis.speak(utter);
        }
        async function askGemini(userQuestion) {
            const apiKey = document.getElementById('apiKeyInput').value.trim();
            if (!apiKey) { appendMessage('System', 'অনুগ্রহ করে ওপরে আপনার Gemini API Key দিয়ে "সেভ করুন" বাটনে চাপ দিন।', 'error'); return; }
            appendMessage('আপনি', userQuestion, 'user');
            const loadingDiv = document.createElement('div');
            loadingDiv.className = 'text-xs text-slate-400 italic px-2';
            loadingDiv.textContent = 'AI আপনার স্ক্রিন ও ডিসিপ্লিন রুলস বিশ্লেষণ করছে...';
            document.getElementById('chatBox').appendChild(loadingDiv);
            await fetchServerStatus();
            const statusContext = lastServerStatus
                ? `Current Trading Guard Status: blocked=${lastServerStatus.blocked}, trades_today=${lastServerStatus.metrics?.trades_today}, pnl_today=${lastServerStatus.metrics?.pnl_pct_today}%, max_daily_loss=${lastServerStatus.rules?.max_daily_loss_pct}%, reasons=${JSON.stringify(lastServerStatus.reasons)}.`
                : 'Trading Guard server status unavailable.';
            const systemPrompt = `You are an expert, calm, human-like Live AI Trading Coach. Always reply concisely in Bengali (unless the user explicitly asks in English). Analyze any attached chart screenshot (pair, timeframe, trend, support/resistance, risk-reward setup, candlestick signals). CRITICAL DISCIPLINE RULE: If blocked=true or loss limit is hit, strongly warn the user NOT to take any new trade. ${statusContext}`;
            const parts = [{ text: userQuestion }];
            const frameBase64 = captureScreenFrame();
            if (frameBase64) parts.push({ inlineData: { mimeType: 'image/jpeg', data: frameBase64 } });
            try {
                const res = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${apiKey}`, {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ systemInstruction: { parts: [{ text: systemPrompt }] }, contents: [{ role: 'user', parts }] })
                });
                const data = await res.json(); loadingDiv.remove();
                if (!res.ok) throw new Error(data.error?.message || 'API Error');
                const reply = data.candidates?.[0]?.content?.parts?.[0]?.text || 'কোনো উত্তর পাওয়া যায়নি।';
                appendMessage('AI', reply, 'ai'); speakText(reply);
            } catch (err) { loadingDiv.remove(); appendMessage('Error', err.message, 'error'); }
        }
        function analyzeScreenWithVoice() {
            if (!screenStream) { appendMessage('System', 'প্রথমে "Share Screen" বাটনে ক্লিক করে আপনার চার্ট শেয়ার করুন।', 'error'); return; }
            askGemini('আমার বর্তমান স্ক্রিনের চার্টটি দেখে সংক্ষেপে ট্রেন্ড, সাপোর্ট/রেজিস্ট্যান্স, এবং আমার ডিসিপ্লিন রুলস অনুযায়ী এখন ট্রেড নেওয়া ঠিক হবে কি না বলো।');
        }
        function sendManualPrompt() {
            const input = document.getElementById('textPrompt'), text = input.value.trim();
            if (!text) return; input.value = ''; askGemini(text);
        }
        function toggleVoiceInput() {
            const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
            const btn = document.getElementById('micBtn');
            if (!SpeechRecognition) { appendMessage('System', 'আপনার ব্রাউজার ভয়েস ইনপুট সাপোর্ট করে না। অনুগ্রহ করে Chrome ব্যবহার করুন।', 'error'); return; }
            if (isListening && recognition) { recognition.stop(); return; }
            recognition = new SpeechRecognition(); recognition.lang = 'bn-BD'; recognition.interimResults = false;
            recognition.onstart = () => { isListening = true; btn.textContent = '🔴 Listening...'; btn.classList.add('bg-red-600', 'pulse-active'); btn.classList.remove('bg-sky-600'); };
            recognition.onresult = (e) => askGemini(e.results[0][0].transcript);
            recognition.onerror = (e) => appendMessage('System', `মাইক্রোফোন ত্রুটি: ${e.error}`, 'error');
            recognition.onend = () => { isListening = false; btn.textContent = '🎙️ Ask by Voice'; btn.classList.remove('bg-red-600', 'pulse-active'); btn.classList.add('bg-sky-600'); };
            recognition.start();
        }
    </script>
</body>
</html>"""
    return HTMLResponse(content=html)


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


@app.post("/change-password")
def change_password(payload: ChangePasswordRequest, x_admin_key: str | None = Header(default=None)):
    verify_admin(x_admin_key)
    if payload.old_password != STATE.get("admin_key", ADMIN_KEY):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    STATE["admin_key"] = payload.new_password
    return {"ok": True, "message": "Password updated successfully"}


@app.post("/emergency-unlock")
def emergency_unlock(payload: EmergencyUnlockRequest, x_admin_key: str | None = Header(default=None)):
    verify_admin(x_admin_key)
    c_date, dt = ensure_cycle_current()
    at_iso = dt.isoformat()
    STATE["locked_for_cycle"] = False
    STATE["override_logs"].append({"cycle_date": c_date, "reason": payload.reason, "at": at_iso})
    record_day_override(c_date, payload.reason, at_iso)
    return {"ok": True, "cycle_date": c_date, "unlocked_at": at_iso, "reason": payload.reason}
