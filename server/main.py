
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
                <button class="nav-btn" onclick="if (history.length > 1) {{ history.back(); }} else {{ window.location.href = '/'; }}">← Back</button>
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
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Live AI Assistant — Left Dock</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #070b14; color: #f8fafc; font-family: system-ui, -apple-system, sans-serif; overflow-x: hidden; }
    @keyframes pulseRing {
      0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.55); }
      70% { transform: scale(1.04); box-shadow: 0 0 0 14px rgba(16, 185, 129, 0); }
      100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
    }
    .live-glow { animation: pulseRing 1.8s infinite; }
    /* বাম পাশের ফ্লোটিং অ্যাসিস্ট্যান্ট বাবল */
    #leftDockBubble {
      position: fixed; left: 0; top: 42%; transform: translateY(-50%); z-index: 60;
      border-top-right-radius: 9999px; border-bottom-right-radius: 9999px;
    }
    /* বাম পাশের স্লাইড-আউট প্যানেল */
    #leftDockDrawer {
      position: fixed; left: 0; top: 0; bottom: 0; width: min(92vw, 390px); z-index: 70;
      transform: translateX(-102%); transition: transform 0.25s ease;
    }
    #leftDockDrawer.open { transform: translateX(0); }
  </style>
</head>
<body class="min-h-screen flex flex-col items-center p-4 pl-14 sm:pl-16">
  <!-- বাম পাশের সবসময় দৃশ্যমান শর্টকাট বাটন -->
  <button id="leftDockBubble" onclick="toggleDrawer(true)"
    class="px-3 py-3.5 bg-emerald-500 text-slate-950 font-bold shadow-xl border border-emerald-300/60 flex flex-col items-center gap-1"
    title="AI Assistant খুলুন">
    <span id="dockDot" class="w-2.5 h-2.5 rounded-full bg-slate-900"></span>
    <span class="text-[11px] leading-none">AI</span>
  </button>

  <!-- বাম পাশের স্লাইড-আউট লাইভ প্যানেল -->
  <aside id="leftDockDrawer" class="bg-slate-950/95 border-r border-slate-800 p-4 flex flex-col gap-3 shadow-2xl backdrop-blur">
    <div class="flex items-center justify-between border-b border-slate-800 pb-2.5">
      <div class="flex items-center gap-2">
        <span id="drawerDot" class="w-2.5 h-2.5 rounded-full bg-slate-500"></span>
        <span class="font-bold text-sm">Left AI Assistant</span>
      </div>
      <button onclick="toggleDrawer(false)" class="px-2.5 py-1 rounded-lg bg-slate-800 text-xs text-slate-200">✕ বন্ধ</button>
    </div>

    <div class="flex gap-2">
      <button id="drawerLiveBtn" onclick="toggleLive()"
        class="flex-1 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs">
        🎙️ Start Live
      </button>
      <button id="drawerMuteBtn" onclick="toggleMute()" disabled
        class="px-3 py-2.5 rounded-xl bg-slate-800 disabled:opacity-40 text-xs font-semibold">
        🔇 Mute
      </button>
    </div>

    <div class="flex gap-2">
      <button onclick="toggleVision('screen')" class="flex-1 py-2 rounded-xl bg-indigo-600 text-white text-xs font-semibold">🖥️ Screen</button>
      <button onclick="toggleVision('camera')" class="flex-1 py-2 rounded-xl bg-slate-800 text-white text-xs font-semibold border border-slate-700">📷 Camera</button>
    </div>

    <div id="drawerStatus" class="text-xs text-emerald-300 bg-slate-900 border border-slate-800 rounded-xl p-2.5">
      প্রস্তুত — বাম পাশের বাটন থেকে যেকোনো সময় অন করুন
    </div>
  </aside>

  <div class="w-full max-w-xl flex flex-col gap-4">
    <!-- Top Bar -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-4 flex items-center justify-between gap-2">
      <div>
        <div class="flex items-center gap-2">
          <span id="dot" class="w-3 h-3 rounded-full bg-slate-500"></span>
          <h1 class="font-bold text-lg">Live Assistant</h1>
        </div>
        <p id="stateText" class="text-xs text-slate-400 mt-0.5">অফ — চালু করতে Start Live চাপুন</p>
      </div>
      <div class="flex items-center gap-2">
        <a href="/" class="text-xs px-2.5 py-1 rounded-full bg-slate-800 text-slate-200 border border-slate-700">Guard</a>
        <span id="guardPill" class="text-xs px-2.5 py-1 rounded-full bg-slate-800 text-slate-300 border border-slate-700">Guard: ...</span>
      </div>
    </div>

    <!-- API Key + Server -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-4 flex flex-col gap-2.5">
      <div class="flex gap-2">
        <input id="apiKey" type="password" placeholder="Gemini API Key"
          class="flex-1 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-sm focus:outline-none focus:border-emerald-400" />
        <select id="voiceSelect" class="px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200 focus:outline-none focus:border-emerald-400">
          <option value="Kore" selected>Voice: Kore (Female)</option>
          <option value="Aoede">Voice: Aoede (Female)</option>
          <option value="Leda">Voice: Leda (Female)</option>
        </select>
        <button onclick="saveSettings()" class="px-4 py-2 rounded-xl bg-sky-500 text-slate-950 font-bold text-sm">Save</button>
      </div>
      <input id="serverUrl" type="text" value=""
        class="px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-300 focus:outline-none focus:border-sky-400" />
      <p id="notice" class="text-[11px] text-amber-300/90">
        নোট: ব্রাউজার নিরাপত্তার কারণে পুরো ফোনের সব অ্যাপের এক্সেস সম্ভব নয়; শুধু Screen/Camera ও Mic শেয়ার করলে AI দেখবে ও শুনবে। (HTTPS/Localhost ছাড়া Mic ব্লক হতে পারে।)
      </p>
    </div>

    <!-- Main Assistant Stage -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-4 flex flex-col items-center gap-4">
      <div class="w-full aspect-video bg-slate-950 rounded-xl border border-slate-800 overflow-hidden relative flex items-center justify-center">
        <video id="previewVideo" autoplay playsinline muted class="w-full h-full object-contain hidden"></video>
        <div id="placeholder" class="text-center px-4">
          <div id="waveLabel" class="text-emerald-400 font-semibold text-sm">Always-On Voice Ready</div>
          <p class="text-slate-500 text-xs mt-1">Start Live দিলে মাইক্রোফোন চালু থাকবে — কথা বললেই উত্তর পাবেন</p>
        </div>
      </div>
      <canvas id="snapCanvas" class="hidden"></canvas>

      <div class="flex flex-wrap justify-center gap-2.5 w-full">
        <button id="startBtn" onclick="toggleLive()"
          class="px-6 py-3 rounded-full bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm transition">
          🎙️ Start Live
        </button>
        <button id="screenBtn" onclick="toggleVision('screen')"
          class="px-4 py-3 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-sm transition">
          🖥️ Screen
        </button>
        <button id="camBtn" onclick="toggleVision('camera')"
          class="px-4 py-3 rounded-full bg-slate-800 hover:bg-slate-700 text-white font-semibold text-sm border border-slate-700 transition">
          📷 Camera
        </button>
        <button id="muteBtn" onclick="toggleMute()" disabled
          class="px-4 py-3 rounded-full bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-white font-semibold text-sm border border-slate-700 transition">
          🔇 Mute
        </button>
      </div>
    </div>

  </div>

  <script>
    const LIVE_MODEL = 'models/gemini-2.5-flash-native-audio-preview-12-2025';
    let ws = null, live = false, muted = false;
    let micCtx = null, micStream = null, micProc = null, micSrc = null;
    let outCtx = null, nextAudioTime = 0, sources = new Set();
    let visionStream = null, visionMode = null, frameTimer = null;
    let guardSummary = 'blocked=unknown';

    window.addEventListener('DOMContentLoaded', () => {
      const k = localStorage.getItem('gemini_api_key');
      const u = localStorage.getItem('dd_server_url') || window.location.origin;
      const v = localStorage.getItem('gemini_voice_name') || 'Kore';
      if (k) document.getElementById('apiKey').value = k;
      document.getElementById('voiceSelect').value = v;
      document.getElementById('serverUrl').value = u;
      checkGuard();
    });

    function toggleDrawer(open) {
      document.getElementById('leftDockDrawer').classList.toggle('open', open);
    }

    function clearLogs() {
      document.getElementById('logs').innerHTML = '';
      document.getElementById('drawerLogs').innerHTML = '';
    }

    function saveSettings() {
      localStorage.setItem('gemini_api_key', document.getElementById('apiKey').value.trim());
      localStorage.setItem('dd_server_url', (document.getElementById('serverUrl').value.trim() || window.location.origin).replace(/\/$/, ''));
    function clearLogs() {}

    function saveSettings() {
      localStorage.setItem('gemini_api_key', document.getElementById('apiKey').value.trim());
      localStorage.setItem('gemini_voice_name', document.getElementById('voiceSelect').value);
      localStorage.setItem('dd_server_url', (document.getElementById('serverUrl').value.trim() || window.location.origin).replace(/\/$/, ''));
      setStateText('সেটিংস সেভ হয়েছে।');
      checkGuard();
    }

    function log(who, msg, cls = 'text-slate-300') {
      if (who === 'Error' || who === 'Mic' || who === 'Vision') {
        setStateText(`${who}: ${msg}`);
      }
    }

    async function checkGuard() {
      const base = (document.getElementById('serverUrl').value.trim() || window.location.origin).replace(/\/$/, '');
      const pill = document.getElementById('guardPill');
      try {
        const res = await fetch(`${base}/status`);
        if (!res.ok) throw new Error();
        const d = await res.json();
        guardSummary = `blocked=${d.blocked}, trades=${d.metrics?.trades_today ?? 0}, pnl=${d.metrics?.pnl_pct_today ?? 0}%, max_loss=${d.rules?.max_daily_loss_pct ?? 2}%`;
        pill.textContent = d.blocked ? 'Guard: LOCKED' : `Guard: OK (${d.metrics?.pnl_pct_today ?? 0}%)`;
        pill.className = d.blocked
          ? 'text-xs px-2.5 py-1 rounded-full bg-red-500/20 text-red-300 border border-red-500/40'
          : 'text-xs px-2.5 py-1 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/40';
      } catch (_) {
        pill.textContent = 'Guard: Offline';
      }
    }

    function setStateText(txt) {
      document.getElementById('stateText').textContent = txt;
      document.getElementById('drawerStatus').textContent = txt;
    }

    function setLiveUI(on) {
      live = on;
      const btn = document.getElementById('startBtn');
      const dBtn = document.getElementById('drawerLiveBtn');
      const dot = document.getElementById('dot');
      const dDot = document.getElementById('drawerDot');
      const lDot = document.getElementById('dockDot');
      document.getElementById('muteBtn').disabled = !on;
      document.getElementById('drawerMuteBtn').disabled = !on;
      if (on) {
        btn.textContent = '⏹ Stop Live';
        btn.className = 'px-6 py-3 rounded-full bg-red-500 hover:bg-red-400 text-white font-bold text-sm transition live-glow';
        dBtn.textContent = '⏹ Stop Live';
        dBtn.className = 'flex-1 py-2.5 rounded-xl bg-red-500 text-white font-bold text-xs';
        dot.className = 'w-3 h-3 rounded-full bg-emerald-400';
        dDot.className = 'w-2.5 h-2.5 rounded-full bg-emerald-400';
        lDot.className = 'w-2.5 h-2.5 rounded-full bg-red-600';
      } else {
        btn.textContent = '🎙️ Start Live';
        btn.className = 'px-6 py-3 rounded-full bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm transition';
        dBtn.textContent = '🎙️ Start Live';
        dBtn.className = 'flex-1 py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-bold text-xs';
        dot.className = 'w-3 h-3 rounded-full bg-slate-500';
        dDot.className = 'w-2.5 h-2.5 rounded-full bg-slate-500';
        lDot.className = 'w-2.5 h-2.5 rounded-full bg-slate-900';
      }
    }

    function toggleMute() {
      muted = !muted;
      const label = muted ? '🎙️ Unmute' : '🔇 Mute';
      document.getElementById('muteBtn').textContent = label;
      document.getElementById('drawerMuteBtn').textContent = label;
    }

    function floatToPCM16(f32) {
      const out = new Int16Array(f32.length);
      for (let i = 0; i < f32.length; i++) {
        const s = Math.max(-1, Math.min(1, f32[i]));
        out[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
      }
      return out;
    }

    function toB64(bytes) {
      let bin = '';
      for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
      return btoa(bin);
    }

    function fromB64(b64) {
      const bin = atob(b64);
      const out = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
      return out;
    }

    function stopAudioOut() {
      for (const s of sources) { try { s.stop(); } catch (_) {} }
      sources.clear();
      nextAudioTime = outCtx ? outCtx.currentTime : 0;
    }

    function playPCM24k(b64) {
      if (!outCtx) outCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
      if (outCtx.state === 'suspended') outCtx.resume().catch(() => {});
      const bytes = fromB64(b64);
      const i16 = new Int16Array(bytes.buffer, bytes.byteOffset, Math.floor(bytes.byteLength / 2));
      const f32 = new Float32Array(i16.length);
      for (let i = 0; i < i16.length; i++) f32[i] = i16[i] / 32768;
      const buf = outCtx.createBuffer(1, f32.length, 24000);
      buf.getChannelData(0).set(f32);
      const src = outCtx.createBufferSource();
      src.buffer = buf;
      src.connect(outCtx.destination);
      const at = Math.max(outCtx.currentTime, nextAudioTime);
      src.start(at);
      nextAudioTime = at + buf.duration;
      sources.add(src);
      src.onended = () => sources.delete(src);
    }

    async function startMic() {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error('এই ব্রাউজারে মাইক্রোফোন API সাপোর্ট করছে না।');
      }
      micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      micCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      if (micCtx.state === 'suspended') await micCtx.resume();
      micSrc = micCtx.createMediaStreamSource(micStream);
      micProc = micCtx.createScriptProcessor(4096, 1, 1);
      micProc.onaudioprocess = (e) => {
        if (!live || muted || !ws || ws.readyState !== WebSocket.OPEN) return;
        const pcm = floatToPCM16(e.inputBuffer.getChannelData(0));
        ws.send(JSON.stringify({
          realtimeInput: { audio: { data: toB64(new Uint8Array(pcm.buffer)), mimeType: `audio/pcm;rate=${Math.round(micCtx.sampleRate)}` } }
        }));
      };
      micSrc.connect(micProc);
      micProc.connect(micCtx.destination);
    }

    function stopMic() {
      if (micProc) { try { micProc.disconnect(); } catch (_) {} micProc = null; }
      if (micSrc) { try { micSrc.disconnect(); } catch (_) {} micSrc = null; }
      if (micStream) { micStream.getTracks().forEach(t => t.stop()); micStream = null; }
      if (micCtx) { micCtx.close().catch(() => {}); micCtx = null; }
    }

    async function toggleVision(mode) {
      const video = document.getElementById('previewVideo');
      const ph = document.getElementById('placeholder');
      if (visionStream && visionMode === mode) {
        clearInterval(frameTimer); frameTimer = null;
        visionStream.getTracks().forEach(t => t.stop());
        visionStream = null; visionMode = null;
        video.classList.add('hidden'); ph.classList.remove('hidden');
        document.getElementById('screenBtn').textContent = '🖥️ Screen';
        document.getElementById('camBtn').textContent = '📷 Camera';
        return;
      }
      if (visionStream) await toggleVision(visionMode);
      try {
        visionStream = mode === 'screen'
          ? await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false })
          : await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false });
        visionMode = mode;
        video.srcObject = visionStream;
        video.classList.remove('hidden'); ph.classList.add('hidden');
        if (mode === 'screen') document.getElementById('screenBtn').textContent = '⏹ Stop Screen';
        else document.getElementById('camBtn').textContent = '⏹ Stop Cam';
        visionStream.getVideoTracks()[0].onended = () => { if (visionStream) toggleVision(mode); };

        const canvas = document.getElementById('snapCanvas');
        frameTimer = setInterval(() => {
          if (!live || !ws || ws.readyState !== WebSocket.OPEN || !video.videoWidth) return;
          canvas.width = Math.min(video.videoWidth, 800);
          canvas.height = Math.round((canvas.width / video.videoWidth) * video.videoHeight);
          canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
          const b64 = canvas.toDataURL('image/jpeg', 0.6).split(',')[1];
          ws.send(JSON.stringify({ realtimeInput: { video: { data: b64, mimeType: 'image/jpeg' } } }));
        }, 1800);
      } catch (err) {
        log('Vision', mode === 'screen' ? 'এই ফোনের ব্রাউজারে Screen Share সাপোর্ট করছে না (Camera ব্যবহার করুন)।' : 'ক্যামেরা চালু করা যায়নি।', 'text-amber-400');
      }
    }

    async function toggleLive() {
      if (live) { stopLive(); return; }
      const apiKey = document.getElementById('apiKey').value.trim();
      if (!apiKey) { log('System', 'আগে Gemini API Key দিন ও Save চাপুন।', 'text-amber-400'); return; }
      await checkGuard();
      setStateText('কানেক্ট হচ্ছে...');

      const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey)}`;
      ws = new WebSocket(url);

      const binaryDisciplineInstruction = [
        'You are an always-on Bengali Live AI Binary Trading Coach with deep market knowledge.',
        'Core Binary Trading Discipline (MUST enforce):',
        '1. Never encourage revenge trading, martingale/doubling down after losses, or over-trading.',
        '2. Respect daily loss cap, profit lock, cooldown timers, and session/expiry discipline.',
        '3. Require clear structure: trend/momentum, key S/R or liquidity zones, candle rejection, and expiry alignment.',
        '4. Warn against trading during high-impact news spikes or illiquid/choppy OTC conditions.',
        '5. Keep spoken answers concise, calm, and actionable in Bengali.',
        `Guard Status: ${guardSummary}. If blocked=true, firmly tell the user to STOP trading now.`
      ].join(' ');

      ws.onopen = async () => {
        setLiveUI(true);
        setStateText('লাইভ অন — সরাসরি কথা বলুন');
        log('System', 'Live WebSocket চালু হয়েছে।', 'text-emerald-400');
        const selectedVoice = document.getElementById('voiceSelect')?.value || 'Kore';
        ws.send(JSON.stringify({
          setup: {
            model: LIVE_MODEL,
            generationConfig: {
              responseModalities: ['AUDIO'],
              speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: selectedVoice } } }
            },
            systemInstruction: {
              parts: [{ text: binaryDisciplineInstruction }]
            }
          }
        }));
        try {
          await startMic();
          log('Mic', 'মাইক্রোফোন চালু হয়েছে — কথা বলুন।', 'text-emerald-300');
        } catch (e) {
          log('Mic', 'মাইক্রোফোন চালু করা যায়নি: ' + e.message, 'text-red-400');
        }
      };

      ws.onmessage = async (ev) => {
        let raw = ev.data instanceof Blob ? await ev.data.text() : ev.data;
        let msg; try { msg = JSON.parse(raw); } catch (_) { return; }
        const sc = msg.serverContent;
        if (!sc) return;
        if (sc.interrupted) { stopAudioOut(); setStateText('আপনার কথা শুনছে...'); }
        for (const p of (sc.modelTurn?.parts || [])) {
          if (p.inlineData?.mimeType?.startsWith('audio/pcm')) {
            setStateText('AI কথা বলছে...');
            playPCM24k(p.inlineData.data);
          }
          if (p.text) log('AI', p.text, 'text-emerald-300');
        }
        if (sc.turnComplete) setStateText('লাইভ অন — কথা বলুন');
      };

      ws.onerror = () => log('Error', 'WebSocket ত্রুটি হয়েছে (API Key/নেটওয়ার্ক চেক করুন)।', 'text-red-400');
      ws.onclose = (ev) => {
        log('System', `সংযোগ বন্ধ হয়েছে (code ${ev.code})`, 'text-slate-400');
        stopLive();
      };
    }

    function stopLive() {
      clearInterval(frameTimer); frameTimer = null;
      stopMic(); stopAudioOut();
      if (ws) { try { ws.close(); } catch (_) {} ws = null; }
      setLiveUI(false);
      setStateText('অফ — চালু করতে Start Live চাপুন');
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

