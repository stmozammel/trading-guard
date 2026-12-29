
import os
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

app = FastAPI(title="Daily Discipline")

TZ = ZoneInfo("Asia/Dhaka")
ADMIN_PIN = os.getenv("DISCIPLINE_ADMIN_PIN", "1234")

# ইন-মেমরি স্টেট (সার্ভার রিস্টার্ট হলে রিসেট হবে)
STATE = {
    "date": None,
    "trades_today": 0,
    "pnl_pct_today": 0.0,
    "last_trade_ts": None,
    "consecutive_losses": 0,
    "locked_until": None,
    "manual_lock": False,
    "rules": {
        "max_trades_per_day": 5,
        "max_daily_loss_pct": 2.0,
        "max_daily_profit_pct": 4.0,
        "cooldown_minutes": 10,
        "max_consecutive_losses": 2,
        "sessions": [
            {"start": "09:00", "end": "12:00"},
            {"start": "14:00", "end": "22:00"},
        ],
    },
}


class TradeReport(BaseModel):
    pnl_pct: float = Field(..., description="Trade PnL percentage, e.g. -0.5 or +1.2")
    pair: str = Field(default="XAUUSD")
    note: str = Field(default="")


class RulesUpdate(BaseModel):
    max_trades_per_day: int | None = None
    max_daily_loss_pct: float | None = None
    max_daily_profit_pct: float | None = None
    cooldown_minutes: int | None = None
    max_consecutive_losses: int | None = None


class LockRequest(BaseModel):
    minutes: int = Field(default=60, ge=1, le=1440)
    reason: str = Field(default="Manual discipline lock")


def _now() -> datetime:
    return datetime.now(TZ)


def _rollover_if_needed() -> None:
    today = _now().date().isoformat()
    if STATE["date"] != today:
        STATE["date"] = today
        STATE["trades_today"] = 0
        STATE["pnl_pct_today"] = 0.0
        STATE["last_trade_ts"] = None
        STATE["consecutive_losses"] = 0
        STATE["locked_until"] = None
        STATE["manual_lock"] = False


def _in_allowed_session(now: datetime) -> bool:
    sessions = STATE["rules"].get("sessions") or []
    if not sessions:
        return True
    cur = now.time()
    for s in sessions:
        try:
            sh, sm = map(int, s["start"].split(":"))
            eh, em = map(int, s["end"].split(":"))
            if time(sh, sm) <= cur <= time(eh, em):
                return True
        except Exception:
            continue
    return False


def _compute_status() -> dict:
    _rollover_if_needed()
    now = _now()
    rules = STATE["rules"]
    reasons = []

    if STATE["manual_lock"]:
        reasons.append("Manual discipline lock active.")

    if STATE["locked_until"]:
        try:
            until = datetime.fromisoformat(STATE["locked_until"])
            if now < until:
                reasons.append(f"Locked until {until.strftime('%H:%M:%S')}.")
            else:
                STATE["locked_until"] = None
        except Exception:
            STATE["locked_until"] = None

    if STATE["trades_today"] >= rules["max_trades_per_day"]:
        reasons.append("Daily max trades limit reached.")

    if STATE["pnl_pct_today"] <= -abs(rules["max_daily_loss_pct"]):
        reasons.append("Max daily loss limit hit.")

    if STATE["pnl_pct_today"] >= abs(rules["max_daily_profit_pct"]):
        reasons.append("Daily profit target reached.")

    if STATE["consecutive_losses"] >= rules["max_consecutive_losses"]:
        reasons.append("Consecutive loss limit reached.")

    if STATE["last_trade_ts"]:
        try:
            last_dt = datetime.fromisoformat(STATE["last_trade_ts"])
            cd = timedelta(minutes=rules["cooldown_minutes"])
            if now < last_dt + cd:
                rem = int((last_dt + cd - now).total_seconds() // 60) + 1
                reasons.append(f"Cooldown active ({rem} min left).")
        except Exception:
            pass

    if not _in_allowed_session(now):
        reasons.append("Outside allowed trading session.")

    return {
        "date": STATE["date"],
        "server_time": now.isoformat(),
        "blocked": len(reasons) > 0,
        "reasons": reasons,
        "metrics": {
            "trades_today": STATE["trades_today"],
            "pnl_pct_today": round(STATE["pnl_pct_today"], 3),
            "consecutive_losses": STATE["consecutive_losses"],
        },
        "rules": rules,
    }


def _check_pin(x_pin: str | None) -> None:
    if x_pin != ADMIN_PIN:
        raise HTTPException(status_code=401, detail="Invalid PIN")


@app.get("/health")
def health():
    return {"ok": True, "time": _now().isoformat()}


@app.get("/status")
def status():
    return _compute_status()


@app.post("/trade")
def report_trade(req: TradeReport):
    _rollover_if_needed()
    now = _now()
    STATE["trades_today"] += 1
    STATE["pnl_pct_today"] += float(req.pnl_pct)
    STATE["last_trade_ts"] = now.isoformat()
    if req.pnl_pct < 0:
        STATE["consecutive_losses"] += 1
    else:
        STATE["consecutive_losses"] = 0
    return _compute_status()


@app.post("/lock")
def lock_now(req: LockRequest, x_pin: str | None = Header(default=None)):
    _check_pin(x_pin)
    _rollover_if_needed()
    STATE["locked_until"] = (_now() + timedelta(minutes=req.minutes)).isoformat()
    return _compute_status()


@app.post("/unlock")
def unlock_now(x_pin: str | None = Header(default=None)):
    _check_pin(x_pin)
    _rollover_if_needed()
    STATE["manual_lock"] = False
    STATE["locked_until"] = None
    STATE["consecutive_losses"] = 0
    return _compute_status()


@app.post("/rules")
def update_rules(req: RulesUpdate, x_pin: str | None = Header(default=None)):
    _check_pin(x_pin)
    for k, v in req.model_dump(exclude_none=True).items():
        STATE["rules"][k] = v
    return _compute_status()


@app.get("/calendar")
def calendar_view(days: int = Query(default=7, ge=1, le=31)):
    st = _compute_status()
    return {
        "days": days,
        "today": {
            "date": st["date"],
            "trades": st["metrics"]["trades_today"],
            "pnl_pct": st["metrics"]["pnl_pct_today"],
            "blocked": st["blocked"],
        },
    }


@app.get("/", response_class=HTMLResponse)
def guard_home():
    html = r"""<!DOCTYPE html>
<html lang="bn">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Trading Guard</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>body{background:#070b14;color:#f8fafc;font-family:system-ui,-apple-system,sans-serif;overflow-x:hidden;}</style>
</head>
<body class="min-h-screen p-4 flex flex-col items-center">
  <a href="/coach" class="fixed left-0 top-1/2 -translate-y-1/2 z-50 bg-emerald-500 text-slate-950 font-extrabold text-xs px-2.5 py-4 rounded-r-2xl shadow-lg">
    AI
  </a>
  <div class="w-full max-w-xl flex flex-col gap-4">
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-4 flex items-center justify-between">
      <div>
        <h1 class="font-bold text-lg">Trading Guard</h1>
        <p id="sub" class="text-xs text-slate-400">স্ট্যাটাস লোড হচ্ছে...</p>
      </div>
      <a href="/coach" class="px-3 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-xs">Open AI Coach</a>
    </div>
    <div id="card" class="bg-slate-900 border border-slate-800 rounded-2xl p-4 text-sm space-y-2"></div>
  </div>
  <script>
    async function loadStatus(){
      try{
        const r = await fetch('/status');
        const d = await r.json();
        document.getElementById('sub').textContent = d.blocked ? 'LOCKED — ট্রেড বন্ধ' : 'ALLOWED — শৃঙ্খলা ঠিক আছে';
        document.getElementById('card').innerHTML = `
          <div>Trades Today: <b>${d.metrics.trades_today}</b> / ${d.rules.max_trades_per_day}</div>
          <div>PnL Today: <b>${d.metrics.pnl_pct_today}%</b></div>
          <div>Consecutive Losses: <b>${d.metrics.consecutive_losses}</b></div>
          <div>Reasons: <b>${d.reasons.length ? d.reasons.join(', ') : 'None'}</b></div>
        `;
      }catch(e){
        document.getElementById('sub').textContent = 'সার্ভার অফলাইন';
      }
    }
    loadStatus();
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)


@app.get("/coach", response_class=HTMLResponse)
def live_ai_coach():
    html = r"""<!DOCTYPE html>
<html lang="bn">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Live AI Assistant v3 — Custom Memory & Binary Pro</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #070b14; color: #f8fafc; font-family: system-ui, -apple-system, sans-serif; overflow-x: hidden; }
    @keyframes pulseRing {
      0% { transform: scale(0.96); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.55); }
      70% { transform: scale(1.03); box-shadow: 0 0 0 14px rgba(16, 185, 129, 0); }
      100% { transform: scale(0.96); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
    }
    .live-glow { animation: pulseRing 1.8s infinite; }
  </style>
</head>
<body class="min-h-screen flex flex-col items-center p-3 sm:p-4">
  <!-- বাম পাশের ফ্লোটিং AI ড্রয়ার -->
  <button onclick="toggleDrawer()" class="fixed left-0 top-1/2 -translate-y-1/2 z-50 bg-emerald-500 text-slate-950 font-extrabold text-xs px-2.5 py-4 rounded-r-2xl shadow-lg">
    AI
  </button>

  <div id="drawer" class="fixed left-9 top-1/2 -translate-y-1/2 z-50 hidden w-64 bg-slate-900 border border-slate-700 rounded-2xl p-3 shadow-2xl space-y-2">
    <div class="flex items-center justify-between text-xs font-bold text-emerald-400">
      <span>Quick AI Dock</span>
      <button onclick="toggleDrawer()" class="text-slate-400">✕</button>
    </div>
    <button onclick="toggleLive(); toggleDrawer();" class="w-full py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-xs">🎙️ Start / Stop Live</button>
    <button onclick="toggleMute(); toggleDrawer();" class="w-full py-2 rounded-xl bg-slate-800 text-white text-xs">🔇 Mute / Unmute</button>
    <button onclick="quickPrompt('বাইনারি ও OTC চার্টের জন্য এখনকার ডিসিপ্লিন চেকলিস্ট বলো'); toggleDrawer();" class="w-full py-2 rounded-xl bg-slate-800 text-amber-300 text-xs">🛡️ Binary Check</button>
    <button onclick="goBack(); toggleDrawer();" class="w-full py-2 rounded-xl bg-slate-800 text-sky-300 text-xs">← Back</button>
  </div>

  <div class="w-full max-w-xl flex flex-col gap-3">
    <!-- Top Bar -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex items-center justify-between gap-2">
      <div class="flex items-center gap-2.5 min-w-0">
        <button onclick="goBack()" class="shrink-0 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold border border-slate-700">← Back</button>
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <span id="dot" class="w-2.5 h-2.5 rounded-full bg-slate-500 shrink-0"></span>
            <h1 id="aiTitle" class="font-bold text-sm sm:text-base truncate">Live AI — Kore v3</h1>
          </div>
          <p id="stateText" class="text-[11px] text-slate-400 truncate">অফ — Start Live চাপুন</p>
        </div>
      </div>
      <span id="guardPill" class="shrink-0 text-[11px] px-2.5 py-1 rounded-full bg-slate-800 text-slate-300 border border-slate-700">Guard: ...</span>
    </div>

    <!-- API Key + AI Name + Voice -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex flex-col gap-2">
      <div class="flex gap-2">
        <input id="apiKey" type="password" placeholder="Gemini API Key"
          class="min-w-0 flex-1 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-sm focus:outline-none focus:border-emerald-400" />
        <select id="aiNamePreset" onchange="applyAINamePreset()"
          class="w-24 px-2 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-emerald-300">
          <option value="সুফিয়া" selected>সুফিয়া</option>
          <option value="নূর">নূর</option>
          <option value="আয়েশা">আয়েশা</option>
          <option value="মাহি">মাহি</option>
          <option value="রাইসা">রাইসা</option>
          <option value="তানহা">তানহা</option>
          <option value="custom">কাস্টম</option>
        </select>
        <input id="aiName" type="text" value="সুফিয়া" placeholder="AI-এর নাম"
          class="w-24 px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-emerald-300 focus:outline-none focus:border-emerald-400" />
        <select id="voiceSel" class="shrink-0 px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200">
          <option value="Kore" selected>Kore</option>
          <option value="Aoede">Aoede</option>
          <option value="Leda">Leda</option>
        </select>
        <button onclick="saveSettings()" class="shrink-0 px-3.5 py-2 rounded-xl bg-sky-500 text-slate-950 font-bold text-xs">Save</button>
      </div>

      <!-- Vibe / Fun Mode + Market Switcher -->
      <div class="flex gap-2">
        <select id="vibeSel" onchange="sendVibeUpdate()" class="px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-pink-300">
          <option value="Coach">🎯 Calm Coach</option>
          <option value="Fun">😄 Fun Friend</option>
          <option value="Roast">🔥 Friendly Roast</option>
          <option value="Hype">🚀 Hype Buddy</option>
        </select>
        <select id="marketType" class="px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200">
          <option value="Binary">Binary</option>
          <option value="OTC Binary">OTC Binary</option>
          <option value="Forex">Forex</option>
          <option value="Gold/Commodities">Gold</option>
          <option value="Crypto">Crypto</option>
          <option value="Indices">Indices</option>
          <option value="Offline Discipline">Offline</option>
        </select>
        <input id="marketPair" type="text" value="EURUSD" placeholder="Pair / Asset"
          class="min-w-[84px] flex-1 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white focus:outline-none focus:border-emerald-400" />
        <button onclick="sendMarketUpdate()" class="shrink-0 px-3 py-2 rounded-xl bg-amber-400 text-slate-950 font-bold text-xs">⚡ Update</button>
      </div>

      <!-- Quick Trade Log to Guard -->
      <div class="flex gap-2 pt-1">
        <input id="tradePnl" type="number" step="0.1" placeholder="PnL % (e.g. -0.5 or 1.0)"
          class="min-w-0 flex-1 px-3 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-white focus:outline-none focus:border-sky-400" />
        <button onclick="logTradeToGuard()" class="shrink-0 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-emerald-300 font-semibold text-xs border border-slate-700">
          + Log Trade
        </button>
      </div>
    </div>

    <!-- Teach / Memory Box -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex flex-col gap-2">
      <div class="flex items-center justify-between">
        <span class="text-xs font-bold text-amber-300">🧠 AI Training Memory (যা শেখাবেন মনে রাখবে)</span>
        <div class="flex items-center gap-1.5">
          <button id="voiceTeachBtn" onclick="toggleVoiceTeach()" class="px-2.5 py-1 rounded-lg bg-slate-800 text-sky-300 font-bold text-[11px] border border-slate-700">🎙️ Teach Voice</button>
          <button onclick="clearMemory()" class="px-2 py-1 rounded-lg bg-slate-800 text-rose-300 font-bold text-[11px] border border-slate-700">Clear</button>
          <button onclick="saveMemory()" class="px-2.5 py-1 rounded-lg bg-emerald-500 text-slate-950 font-bold text-[11px]">Save Memory</button>
        </div>
      </div>
      <textarea id="memoryBox" rows="3" maxlength="1200" placeholder="যেমন: ২টা লস করলে সাথে সাথে ট্রেড বন্ধ। OTC-তে ওভার-ট্রেডিং না।..."
        class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200 focus:outline-none focus:border-amber-400"></textarea>
      <div class="flex gap-2">
        <input id="teachLine" type="text" placeholder="দ্রুত নতুন নিয়ম/নোট যোগ করুন..."
          onkeydown="if(event.key==='Enter') addTeachNote()"
          class="min-w-0 flex-1 px-3 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-white focus:outline-none focus:border-emerald-400" />
        <button onclick="addTeachNote()" class="shrink-0 px-3 py-1.5 rounded-xl bg-slate-800 text-amber-300 font-semibold text-xs border border-slate-700">+ Teach</button>
      </div>
    </div>

    <!-- Stage -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex flex-col items-center gap-3">
      <div class="w-full aspect-video bg-slate-950 rounded-xl border border-slate-800 overflow-hidden relative flex items-center justify-center">
        <video id="previewVideo" autoplay playsinline muted class="w-full h-full object-contain hidden"></video>
        <img id="chartImg" class="w-full h-full object-contain hidden" alt="Chart" />
        <canvas id="overlayCanvas" class="w-full h-full object-contain hidden absolute inset-0 pointer-events-none"></canvas>
        <div id="placeholder" class="text-center px-4">
          <div class="text-emerald-400 font-semibold text-sm">Binary Pro + All-Market Live Coach</div>
          <p class="text-slate-500 text-xs mt-1">মোবাইল ব্রাউজারে Screen Share ব্লক হলে 📸 Chart Photo ব্যবহার করুন</p>
        </div>
      </div>
      <canvas id="snapCanvas" class="hidden"></canvas>

      <div class="flex flex-wrap justify-center gap-2 w-full">
        <button id="startBtn" onclick="toggleLive()"
          class="px-5 py-2.5 rounded-full bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm transition">
          🎙️ Start Live
        </button>
        <button id="screenBtn" onclick="toggleVision('screen')"
          class="px-4 py-2.5 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-xs transition">
          🖥️ Screen
        </button>
        <button id="camBtn" onclick="toggleVision('camera')"
          class="px-4 py-2.5 rounded-full bg-slate-800 hover:bg-slate-700 text-white font-semibold text-xs border border-slate-700 transition">
          📷 Camera
        </button>
        <label class="px-4 py-2.5 rounded-full bg-slate-800 hover:bg-slate-700 text-sky-300 font-semibold text-xs border border-slate-700 cursor-pointer transition">
          📸 Chart Photo
          <input type="file" accept="image/*" class="hidden" onchange="uploadChartPhoto(event)" />
        </label>
        <button id="muteBtn" onclick="toggleMute()" disabled
          class="px-4 py-2.5 rounded-full bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-white font-semibold text-xs border border-slate-700 transition">
          🔇 Mute
        </button>
      </div>
      <p id="statusLine" class="text-xs text-slate-400 text-center min-h-[16px]"></p>
    </div>

    <!-- Quick Binary & Market Prompts + Notes -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex flex-col gap-2.5">
      <div class="flex flex-wrap gap-1.5">
        <button onclick="quickPrompt('বাইনারি ট্রেডিংয়ে ১ মিনিট ও ৫ মিনিট এক্সপায়ারি, রিজেকশন ক্যান্ডেল এবং ফেক ব্রেকআউট চেনার নিয়ম বলো')" class="px-2.5 py-1 rounded-lg bg-slate-800 text-[11px] text-emerald-300">Binary Expiry</button>
        <button onclick="quickPrompt('OTC মার্কেটে ম্যানিপুলেশন, গ্যাপ ও হাই-স্প্রেড এড়িয়ে কীভাবে সেফ ট্রেড করবো?')" class="px-2.5 py-1 rounded-lg bg-slate-800 text-[11px] text-amber-300">OTC Trap</button>
        <button id="autoSigBtn" onclick="toggleAutoSignal()" class="px-2.5 py-1 rounded-lg bg-indigo-600 text-[11px] text-white font-semibold">⚡ Auto Signal: OFF</button>
        <button onclick="requestSignalNow()" class="px-2.5 py-1 rounded-lg bg-emerald-600 text-[11px] text-white font-semibold">📡 Signal Now</button>
      </div>
      <div id="signalCard" class="bg-slate-950 border border-slate-800 rounded-xl p-2.5 text-xs flex items-center justify-between gap-2">
        <span id="signalBadge" class="px-2 py-0.5 rounded-md bg-slate-800 text-amber-300 font-bold">WAIT / NO-TRADE</span>
        <span id="signalMeta" class="text-[11px] text-slate-400 truncate">চার্ট ছবি বা লাইভ ফ্রেম দিলে অটো সিগন্যাল চেক হবে</span>
      </div>
      <div id="aiReplyBox" class="bg-slate-950 border border-emerald-900/50 rounded-xl p-2.5 text-xs text-emerald-200 min-h-[42px]">
        <span class="text-[10px] uppercase tracking-wider text-emerald-400 font-bold block mb-0.5">Live Transcript / Signal</span>
        <span id="aiReplyText" class="text-slate-300">কথা বলুন বা Signal Now চাপুন — উত্তর এখানেও দেখাবে।</span>
      </div>
      <div id="notesBox" class="bg-slate-950 border border-slate-800 rounded-xl p-2.5 h-32 overflow-y-auto text-xs space-y-1.5 text-slate-300">
        <div class="text-slate-500">এখানে আপনার শেখানো রুলস, সিগন্যাল ও সিস্টেম নোট দেখা যাবে।</div>
      </div>
    </div>
  </div>

  <script>
    const LIVE_MODEL = 'models/gemini-2.5-flash-native-audio-preview-12-2025';
    const MAX_MEMORY_CHARS = 1200;
    const MAX_MEMORY_LINES = 15;
    let ws = null, live = false, muted = false;
    let micCtx = null, micStream = null, micProc = null, micSrc = null;
    let outCtx = null, nextAudioTime = 0, sources = new Set();
    let visionStream = null, visionMode = null, frameTimer = null;
    let guardSummary = 'blocked=unknown';
    let reconnectTimer = null, manualStop = false;
    let autoSignalOn = false, autoSignalTimer = null, lastChartBase64 = null;
    let voiceTeachRec = null, voiceTeachActive = false;
    let micHpFilter = null, micGateGain = null;

    window.addEventListener('DOMContentLoaded', () => {
      const k = localStorage.getItem('gemini_api_key');
      const v = localStorage.getItem('gemini_voice');
      const n = localStorage.getItem('ai_custom_name');
      const m = localStorage.getItem('ai_training_memory');
      if (k) document.getElementById('apiKey').value = k;
      if (v) document.getElementById('voiceSel').value = v;
      if (n) document.getElementById('aiName').value = n;
      else document.getElementById('aiName').value = 'সুফিয়া';
      syncAINamePreset();
      if (m) document.getElementById('memoryBox').value = m;
      updateTitle();
      checkGuard();
    });

    function syncAINamePreset() {
      const sel = document.getElementById('aiNamePreset');
      const cur = getAIName();
      const match = Array.from(sel.options).some(o => o.value === cur);
      sel.value = match ? cur : 'custom';
    }

    function applyAINamePreset() {
      const sel = document.getElementById('aiNamePreset');
      if (sel.value !== 'custom') {
        document.getElementById('aiName').value = sel.value;
        saveSettings();
      }
    }

    function getAIName() {
      return (document.getElementById('aiName').value || 'সুফিয়া').trim();
    }

    function updateTitle() {
      document.getElementById('aiTitle').textContent = `Live AI — ${getAIName()} v3`;
    }

    function addNote(txt, cls = 'text-slate-300') {
      const box = document.getElementById('notesBox');
      const d = document.createElement('div');
      d.className = cls;
      d.textContent = txt;
      box.appendChild(d);
      box.scrollTop = box.scrollHeight;
    }

    function goBack() {
      if (window.history.length > 1) window.history.back();
      else window.location.href = '/';
    }

    function toggleDrawer() {
      document.getElementById('drawer').classList.toggle('hidden');
    }

    function setStatus(msg, cls = 'text-slate-400') {
      const el = document.getElementById('statusLine');
      el.className = `text-xs text-center min-h-[16px] ${cls}`;
      el.textContent = msg;
    }

    function saveSettings() {
      localStorage.setItem('gemini_api_key', document.getElementById('apiKey').value.trim());
      localStorage.setItem('gemini_voice', document.getElementById('voiceSel').value);
      localStorage.setItem('ai_custom_name', getAIName());
      syncAINamePreset();
      updateTitle();
      setStatus(`সেটিংস সেভ হয়েছে (নাম: ${getAIName()})।`, 'text-sky-400');
      addNote(`সেটিংস সেভ হয়েছে — AI নাম: ${getAIName()}`, 'text-sky-400');
      checkGuard();
    }

    function saveMemory() {
      const box = document.getElementById('memoryBox');
      let lines = (box.value || '')
        .split('\n')
        .map(l => l.trim())
        .filter(Boolean);
      // Deduplicate & keep only the most recent rules so storage never bloats
      lines = Array.from(new Set(lines)).slice(-MAX_MEMORY_LINES);
      let mem = lines.join('\n');
      if (mem.length > MAX_MEMORY_CHARS) {
        mem = mem.slice(mem.length - MAX_MEMORY_CHARS);
      }
      box.value = mem;
      localStorage.setItem('ai_training_memory', mem);
      setStatus(`Memory সেভ হয়েছে (${mem.length}/${MAX_MEMORY_CHARS} chars)।`, 'text-emerald-400');
      addNote('Memory আপডেট হয়েছে (পুরনো/অতিরিক্ত অংশ ছেঁটে ফেলা হয়েছে)।', 'text-emerald-300');
      if (ws && ws.readyState === WebSocket.OPEN && mem) {
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{ role: 'user', parts: [{ text: `Remember these updated user training rules strictly: ${mem}` }] }],
            turnComplete: true
          }
        }));
      }
    }

    function clearMemory() {
      document.getElementById('memoryBox').value = '';
      localStorage.removeItem('ai_training_memory');
      setStatus('Memory ক্লিয়ার করা হয়েছে।', 'text-amber-300');
      addNote('Training Memory মুছে ফেলা হয়েছে।', 'text-amber-300');
    }

    function extractRuleFromSpeech(rawText) {
      let txt = (rawText || '').replace(/\s+/g, ' ').trim();
      if (!txt) return '';
      // Strip common trigger words so only the actual rule is stored
      txt = txt
        .replace(/^(মনে রাখো|সেভ করো|remember this|এই নিয়মটা মনে রাখো|নোট করো)[:\s-]*/i, '')
        .trim();
      // Ignore long AI replies or filler noise
      if (txt.length < 4 || txt.length > 140) return '';
      return `- ${txt}`;
    }

    function saveVoiceMemoryLine(line) {
      const rule = extractRuleFromSpeech(line);
      if (!rule) return;
      const box = document.getElementById('memoryBox');
      const existing = box.value.trim();
      const existingLower = existing.toLowerCase();
      if (existingLower.includes(rule.slice(2).toLowerCase())) return;
      box.value = existing ? `${existing}\n${rule}` : rule;
      saveMemory();
      addNote(`শুধু নিয়ম সেভ হয়েছে: ${rule}`, 'text-amber-300');
    }

    function addTeachNote() {
      const inp = document.getElementById('teachLine');
      const line = inp.value.trim();
      if (!line) return;
      const box = document.getElementById('memoryBox');
      box.value = box.value.trim() ? `${box.value.trim()}\n- ${line}` : `- ${line}`;
      inp.value = '';
      saveMemory();
    }

    function toggleVoiceTeach() {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      const btn = document.getElementById('voiceTeachBtn');
      if (!SR) {
        setStatus('এই ব্রাউজারে Voice Teach নেই — নিচের বক্সে লিখে সেভ করুন।', 'text-amber-400');
        return;
      }
      if (voiceTeachActive && voiceTeachRec) {
        voiceTeachActive = false;
        try { voiceTeachRec.stop(); } catch (_) {}
        btn.textContent = '🎙️ Teach Voice';
        btn.className = 'px-2.5 py-1 rounded-lg bg-slate-800 text-sky-300 font-bold text-[11px] border border-slate-700';
        return;
      }
      voiceTeachRec = new SR();
      voiceTeachRec.lang = 'bn-BD';
      voiceTeachRec.interimResults = false;
      voiceTeachActive = true;
      btn.textContent = '🔴 Saving...';
      btn.className = 'px-2.5 py-1 rounded-lg bg-rose-600 text-white font-bold text-[11px]';
      voiceTeachRec.onresult = (ev) => {
        const transcript = ev.results?.[0]?.[0]?.transcript || '';
        saveVoiceMemoryLine(transcript);
      };
      voiceTeachRec.onerror = () => {
        setStatus('ভয়েস মেমোরি শোনা যায়নি, আবার চেষ্টা করুন।', 'text-amber-400');
      };
      voiceTeachRec.onend = () => {
        voiceTeachActive = false;
        btn.textContent = '🎙️ Teach Voice';
        btn.className = 'px-2.5 py-1 rounded-lg bg-slate-800 text-sky-300 font-bold text-[11px] border border-slate-700';
      };
      voiceTeachRec.start();
    }

    async function checkGuard() {
      const pill = document.getElementById('guardPill');
      try {
        const res = await fetch('/status');
        if (!res.ok) throw new Error();
        const d = await res.json();
        guardSummary = `blocked=${d.blocked}, trades=${d.metrics?.trades_today ?? 0}, pnl=${d.metrics?.pnl_pct_today ?? 0}%, max_loss=${d.rules?.max_daily_loss_pct ?? 2}%`;
        pill.textContent = d.blocked ? 'Guard: LOCKED' : `Guard: OK (${d.metrics?.pnl_pct_today ?? 0}%)`;
        pill.className = d.blocked
          ? 'shrink-0 text-[11px] px-2.5 py-1 rounded-full bg-red-500/20 text-red-300 border border-red-500/40'
          : 'shrink-0 text-[11px] px-2.5 py-1 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/40';
      } catch (_) {
        pill.textContent = 'Guard: Offline';
      }
    }

    async function logTradeToGuard() {
      const val = parseFloat(document.getElementById('tradePnl').value);
      if (Number.isNaN(val)) { setStatus('সঠিক PnL % দিন।', 'text-amber-400'); return; }
      const pair = (document.getElementById('marketPair').value || 'EURUSD').trim();
      try {
        const res = await fetch('/trade', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ pnl_pct: val, pair, note: 'Logged from /coach' })
        });
        if (!res.ok) throw new Error();
        document.getElementById('tradePnl').value = '';
        await checkGuard();
        addNote(`Trade logged: ${pair} (${val}%) | ${guardSummary}`, 'text-emerald-300');
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({
            clientContent: {
              turns: [{ role: 'user', parts: [{ text: `New trade logged: ${pair}, PnL ${val}%. Guard now: ${guardSummary}. Give 1-line discipline reaction.` }] }],
              turnComplete: true
            }
          }));
        }
      } catch (_) {
        setStatus('Guard-এ ট্রেড লগ করা যায়নি।', 'text-red-400');
      }
    }

    function buildSystemPrompt() {
      const name = getAIName();
      const userName = 'এসকে ট্রেডার 99 (SK Trader 99)';
      const vibe = document.getElementById('vibeSel')?.value || 'Coach';
      const mType = document.getElementById('marketType').value;
      const mPair = (document.getElementById('marketPair').value || 'EURUSD').trim();
      const memory = (document.getElementById('memoryBox').value || '').trim();
      const vibeGuide = {
        Coach: 'Calm, sharp trading coach.',
        Fun: 'Playful, witty Bengali friend who jokes lightly while keeping risk safe.',
        Roast: 'Playful friendly roaster for bad habits (like martingale/overtrading), never abusive.',
        Hype: 'Energetic hype buddy celebrating discipline and patience.'
      }[vibe] || 'Calm, sharp trading coach.';
      return `Your name is ${name} (Sufia). The user's name/handle is ${userName}. Whenever appropriate, address the user naturally as এসকে ট্রেডার 99. Current Vibe: ${vibe} (${vibeGuide}).
You are a high-IQ Bengali Live AI Trading Companion, Chart Vision Analyst & Binary/All-Market Strategist.
CRITICAL SPEED, ACCURACY & INTELLIGENCE RULES:
- Reply ULTRA FAST and SHORT (1-2 crisp sentences max, zero fluff, no rambling).
- Answer EVERY question directly and accurately based on what the user actually said—never give off-topic or random answers.
- AUTOMATIC TONE & HUMOR DETECTION (No buttons needed): Automatically sense from the user's voice/words whether they are being serious about trading, joking around (ফাইজলামি/মজা), or playfully roasting. If they joke or tease, laugh lightly and reply wittily in natural Bengali; if they are serious about charts/trades, stay sharp, disciplined, and focused.
- Whenever a chart frame or photo is visible, automatically detect candles, wicks, trend, support/resistance, RSI/MACD/Bollinger/EMA indicators if shown, and state exact zone levels (e.g. Upper Resistance Rejection / Lower Support Bounce / Breakout Zone) so the user can mark or draw them immediately.
- Whenever the user asks for a trading signal (by voice or button), output a clear structured signal: CALL/PUT (Binary) or BUY/SELL (Forex/Gold/Crypto) or WAIT, expiry/SL, key zone, confidence %.
Active Market: ${mType} | Asset: ${mPair}.
Guard Status: ${guardSummary}.
USER TRAINED MEMORY (MUST FOLLOW):
${memory || 'None yet.'}

DEEP BINARY & ALL-MARKET KNOWLEDGE:
- Binary Options: expiry selection (60s/3m/5m), candle rejection wicks, exhaustion candles, round-number psychological levels, false breakouts, payout vs breakeven win-rate math, OTC manipulation/gaps/spreads, NO martingale/doubling after losses, NO revenge trading.
- Forex & Multi-Market: London/NY overlap, liquidity sweeps, BOS/CHoCH, Gold/XAUUSD volatility, Crypto funding/wick risks, Indices session opens, offline discipline.
- Never fabricate live broker prices; analyze based on shared chart photos, structure, sessions, memory rules, and Guard status.`;
    }

    function sendVibeUpdate() {
      const vibe = document.getElementById('vibeSel').value;
      setStatus(`Vibe বদলে হয়েছে: ${vibe}`, 'text-pink-300');
      sendTextToLive(`Switch vibe to ${vibe}. 1 short line only.`);
    }

    function sendTextToLive(customText = null) {
      const txt = (customText ?? '').trim();
      if (!txt) return;
      addNote(`কমান্ড: ${txt}`, 'text-sky-300');
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{ role: 'user', parts: [{ text: txt }] }],
            turnComplete: true
          }
        }));
      } else {
        setStatus(`Start Live দিলে ${getAIName()} ভয়েসে উত্তর দেবে।`, 'text-amber-400');
      }
    }

    function quickPrompt(txt) {
      sendTextToLive(txt);
    }

    function setSignalUI(label, meta = '') {
      const badge = document.getElementById('signalBadge');
      const m = document.getElementById('signalMeta');
      badge.textContent = label;
      if (label.includes('CALL') || label.includes('BUY')) {
        badge.className = 'px-2 py-0.5 rounded-md bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-bold';
      } else if (label.includes('PUT') || label.includes('SELL')) {
        badge.className = 'px-2 py-0.5 rounded-md bg-rose-500/20 text-rose-300 border border-rose-500/40 font-bold';
      } else {
        badge.className = 'px-2 py-0.5 rounded-md bg-amber-500/20 text-amber-300 border border-amber-500/40 font-bold';
      }
      if (meta) m.textContent = meta;
    }

    function captureCurrentFrameB64() {
      const video = document.getElementById('previewVideo');
      const canvas = document.getElementById('snapCanvas');
      if (video && !video.classList.contains('hidden') && video.videoWidth) {
        canvas.width = Math.min(video.videoWidth, 800);
        canvas.height = Math.round((canvas.width / video.videoWidth) * video.videoHeight);
        canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
        lastChartBase64 = canvas.toDataURL('image/jpeg', 0.65).split(',')[1];
      }
      return lastChartBase64;
    }

    async function requestSignalNow() {
      await checkGuard();
      const mType = document.getElementById('marketType').value;
      const mPair = (document.getElementById('marketPair').value || 'EURUSD').trim();
      const frame = captureCurrentFrameB64();
      const nowTxt = new Date().toLocaleTimeString('bn-BD', { hour: '2-digit', minute: '2-digit', second: '2-digit' });

      if (guardSummary.includes('blocked=true')) {
        setSignalUI('LOCKED — NO-TRADE', `${mType} ${mPair} • Guard লকড (${nowTxt})`);
        addNote(`Auto Signal: Guard লকড, তাই ${mPair}-এ NO-TRADE।`, 'text-rose-300');
        return;
      }

      if (!ws || ws.readyState !== WebSocket.OPEN) {
        setSignalUI('WAIT (LIVE OFF)', `${mType} ${mPair} • Start Live দিন`);
        setStatus('অটো সিগন্যালের জন্য Start Live চালু করুন।', 'text-amber-400');
        return;
      }

      const prompt = `INSTANT SIGNAL REQUEST for ${mType} (${mPair}). Guard: ${guardSummary}. Reply in 1 fast line: CALL/PUT (Binary) or BUY/SELL (Forex/Crypto/Gold) or WAIT, expiry/SL, key zone, confidence %.`;

      if (frame) {
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{
              role: 'user',
              parts: [
                { inlineData: { mimeType: 'image/jpeg', data: frame } },
                { text: prompt }
              ]
            }],
            turnComplete: true
          }
        }));
      } else {
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{ role: 'user', parts: [{ text: prompt }] }],
            turnComplete: true
          }
        }));
      }
      drawChartOverlay('SCAN', `${mType} ${mPair}`);
      setSignalUI('SIGNAL GENERATED', `${mType} ${mPair} • ${nowTxt}`);
      addNote(`Instant Signal পাঠানো হয়েছে (${mType} ${mPair})।`, 'text-emerald-300');
    }

    function toggleAutoSignal() {
      autoSignalOn = !autoSignalOn;
      const btn = document.getElementById('autoSigBtn');
      clearInterval(autoSignalTimer);
      autoSignalTimer = null;
      if (autoSignalOn) {
        btn.textContent = '⚡ Auto Signal: ON (15s)';
        btn.className = 'px-2.5 py-1 rounded-lg bg-emerald-500 text-[11px] text-slate-950 font-bold';
        requestSignalNow();
        autoSignalTimer = setInterval(requestSignalNow, 15000);
      } else {
        btn.textContent = '⚡ Auto Signal: OFF';
        btn.className = 'px-2.5 py-1 rounded-lg bg-indigo-600 text-[11px] text-white font-semibold';
        setSignalUI('WAIT / NO-TRADE', 'Auto Signal বন্ধ আছে');
      }
    }

    function sendMarketUpdate() {
      const mType = document.getElementById('marketType').value;
      const mPair = (document.getElementById('marketPair').value || 'EURUSD').trim();
      setStatus(`মার্কেট আপডেট: ${mType} — ${mPair}`, 'text-amber-300');
      sendTextToLive(`Switch active market to ${mType} (${mPair}). Give a very short binary/market discipline & setup check.`);
    }

    function setLiveUI(on) {
      live = on;
      const btn = document.getElementById('startBtn');
      const dot = document.getElementById('dot');
      document.getElementById('muteBtn').disabled = !on;
      if (on) {
        btn.textContent = '⏹ Stop Live';
        btn.className = 'px-5 py-2.5 rounded-full bg-red-500 hover:bg-red-400 text-white font-bold text-sm transition live-glow';
        dot.className = 'w-2.5 h-2.5 rounded-full bg-emerald-400';
      } else {
        btn.textContent = '🎙️ Start Live';
        btn.className = 'px-5 py-2.5 rounded-full bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm transition';
        dot.className = 'w-2.5 h-2.5 rounded-full bg-slate-500';
      }
    }

    function toggleMute() {
      muted = !muted;
      document.getElementById('muteBtn').textContent = muted ? '🎙️ Unmute' : '🔇 Mute';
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

    function drawChartOverlay(tag, subtitle) {
      const canvas = document.getElementById('overlayCanvas');
      const img = document.getElementById('chartImg');
      const vid = document.getElementById('previewVideo');
      const activeEl = (!img.classList.contains('hidden')) ? img : ((!vid.classList.contains('hidden')) ? vid : null);
      if (!activeEl) { canvas.classList.add('hidden'); return; }
      canvas.classList.remove('hidden');
      canvas.width = 640;
      canvas.height = 360;
      const ctx = canvas.getContext('2d');
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      // Auto-suggested S/R & Mid-zone guide lines for quick user marking
      ctx.setLineDash([6, 6]);
      ctx.lineWidth = 2;
      ctx.strokeStyle = 'rgba(251, 113, 133, 0.75)';
      ctx.beginPath(); ctx.moveTo(0, 85); ctx.lineTo(640, 85); ctx.stroke();
      ctx.strokeStyle = 'rgba(52, 211, 153, 0.75)';
      ctx.beginPath(); ctx.moveTo(0, 275); ctx.lineTo(640, 275); ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = 'rgba(15, 23, 42, 0.82)';
      ctx.fillRect(14, 14, 240, 44);
      ctx.fillStyle = '#34d399';
      ctx.font = 'bold 13px system-ui, sans-serif';
      ctx.fillText(`${tag} • ${subtitle}`, 24, 34);
      ctx.fillStyle = '#cbd5e1';
      ctx.font = '11px system-ui, sans-serif';
      ctx.fillText('Res Zone (Top) / Sup Zone (Bottom)', 24, 50);
    }

    async function startMic() {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: { ideal: true },
          noiseSuppression: { ideal: true },
          autoGainControl: { ideal: true }
        }
      });
      micCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      micSrc = micCtx.createMediaStreamSource(micStream);

      // High-pass filter cuts low rumble/fan/traffic noise outside human voice
      micHpFilter = micCtx.createBiquadFilter();
      micHpFilter.type = 'highpass';
      micHpFilter.frequency.value = 160;
      micHpFilter.Q.value = 0.8;

      // Soft noise gate gain to mute background hiss when not speaking
      micGateGain = micCtx.createGain();
      micGateGain.gain.value = 0.0;

      micProc = micCtx.createScriptProcessor(512, 1, 1);
      let speechFrames = 0, hangFrames = 0;
      micProc.onaudioprocess = (e) => {
        if (!live || muted || !ws || ws.readyState !== WebSocket.OPEN) return;
        const ch = e.inputBuffer.getChannelData(0);
        let rms = 0;
        for (let i = 0; i < ch.length; i++) rms += ch[i] * ch[i];
        rms = Math.sqrt(rms / ch.length);

        const isVoice = rms > 0.032;
        if (isVoice) {
          hangFrames = 14;
          micGateGain.gain.setTargetAtTime(1.0, micCtx.currentTime, 0.015);
          speechFrames++;
          if (speechFrames % 5 === 1) document.getElementById('stateText').textContent = 'ভয়েস ক্লিয়ার — কথা শুনছি...';
        } else if (hangFrames > 0) {
          hangFrames--;
        } else {
          micGateGain.gain.setTargetAtTime(0.0, micCtx.currentTime, 0.03);
          return;
        }

        const gated = new Float32Array(ch.length);
        const g = micGateGain.gain.value;
        for (let i = 0; i < ch.length; i++) gated[i] = ch[i] * g;

        const pcm = floatToPCM16(gated);
        ws.send(JSON.stringify({
          realtimeInput: { audio: { data: toB64(new Uint8Array(pcm.buffer)), mimeType: `audio/pcm;rate=${Math.round(micCtx.sampleRate)}` } }
        }));
      };
      micSrc.connect(micHpFilter);
      micHpFilter.connect(micGateGain);
      micGateGain.connect(micProc);
      micProc.connect(micCtx.destination);
    }

    function stopMic() {
      if (micProc) { try { micProc.disconnect(); } catch (_) {} micProc = null; }
      if (micGateGain) { try { micGateGain.disconnect(); } catch (_) {} micGateGain = null; }
      if (micHpFilter) { try { micHpFilter.disconnect(); } catch (_) {} micHpFilter = null; }
      if (micSrc) { try { micSrc.disconnect(); } catch (_) {} micSrc = null; }
      if (micStream) { micStream.getTracks().forEach(t => t.stop()); micStream = null; }
      if (micCtx) { micCtx.close().catch(() => {}); micCtx = null; }
    }

    async function toggleVision(mode) {
      const video = document.getElementById('previewVideo');
      const img = document.getElementById('chartImg');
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
        img.classList.add('hidden');
        video.srcObject = visionStream;
        video.classList.remove('hidden'); ph.classList.add('hidden');
        document.getElementById('screenBtn').textContent = mode === 'screen' ? '⏹ Stop Screen' : '🖥️ Screen';
        document.getElementById('camBtn').textContent = mode === 'camera' ? '⏹ Stop Cam' : '📷 Camera';
        visionStream.getVideoTracks()[0].onended = () => { if (visionStream) toggleVision(mode); };

        const canvas = document.getElementById('snapCanvas');
        frameTimer = setInterval(() => {
          if (!live || !ws || ws.readyState !== WebSocket.OPEN || !video.videoWidth) return;
          canvas.width = Math.min(video.videoWidth, 800);
          canvas.height = Math.round((canvas.width / video.videoWidth) * video.videoHeight);
          canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
          const b64 = canvas.toDataURL('image/jpeg', 0.65).split(',')[1];
          ws.send(JSON.stringify({ realtimeInput: { video: { data: b64, mimeType: 'image/jpeg' } } }));
        }, 1400);
      } catch (_) {
        setStatus('মোবাইল ব্রাউজারে Screen Share ব্লক থাকে — 📸 Chart Photo বা Camera ব্যবহার করুন।', 'text-amber-400');
      }
    }

    function uploadChartPhoto(ev) {
      const file = ev.target.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const dataUrl = reader.result;
        const img = document.getElementById('chartImg');
        const video = document.getElementById('previewVideo');
        const ph = document.getElementById('placeholder');
        video.classList.add('hidden'); ph.classList.add('hidden');
        img.src = dataUrl; img.classList.remove('hidden');

        const base64 = String(dataUrl).split(',')[1];
        lastChartBase64 = base64;
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({
            clientContent: {
              turns: [{
                role: 'user',
                parts: [
                  { inlineData: { mimeType: file.type || 'image/jpeg', data: base64 } },
                  { text: 'এই চার্টের ছবি দেখে বাইনারি/মার্কেট স্ট্রাকচার, রিজেকশন, রিস্ক এবং আমার শেখানো রুলস অনুযায়ী সংক্ষেপে বলো।' }
                ]
              }],
              turnComplete: true
            }
          }));
          setStatus(`চার্ট ছবি ${getAIName()}-কে পাঠানো হয়েছে।`, 'text-emerald-400');
          addNote('চার্ট ছবি পাঠানো হয়েছে।', 'text-emerald-300');
        } else {
          setStatus(`ছবি লোড হয়েছে — Start Live দিলে ${getAIName()} দেখবে।`, 'text-sky-400');
        }
      };
      reader.readAsDataURL(file);
    }

    async function toggleLive() {
      if (live) { manualStop = true; clearTimeout(reconnectTimer); stopLive(); return; }
      manualStop = false;
      const apiKey = document.getElementById('apiKey').value.trim();
      if (!apiKey) { setStatus('আগে Gemini API Key দিন।', 'text-amber-400'); return; }
      if (!outCtx) outCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
      if (outCtx.state === 'suspended') outCtx.resume().catch(() => {});

      await checkGuard();
      const voiceName = document.getElementById('voiceSel').value || 'Kore';
      const name = getAIName();
      document.getElementById('stateText').textContent = 'কানেক্ট হচ্ছে...';

      const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey)}`;
      ws = new WebSocket(url);

      ws.onopen = async () => {
        setLiveUI(true);
        document.getElementById('stateText').textContent = 'লাইভ অন — কথা বলুন';
        setStatus(`${name} (${voiceName}) কানেক্ট হয়েছে।`, 'text-emerald-400');
        ws.send(JSON.stringify({
          setup: {
            model: LIVE_MODEL,
            generationConfig: {
              responseModalities: ['AUDIO'],
              speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName } } }
            },
            outputAudioTranscription: {},
            systemInstruction: { parts: [{ text: buildSystemPrompt() }] }
          }
        }));
        try { await startMic(); } catch (e) { setStatus(`Mic error: ${e.message}`, 'text-red-400'); }
      };

      ws.onmessage = async (ev) => {
        let raw = ev.data instanceof Blob ? await ev.data.text() : ev.data;
        let msg; try { msg = JSON.parse(raw); } catch (_) { return; }
        const sc = msg.serverContent;
        if (!sc) return;
        if (sc.interrupted) { stopAudioOut(); document.getElementById('stateText').textContent = 'শুনছে...'; }
        const outTxt = sc.outputTranscription?.text;
        if (outTxt) {
          const replyEl = document.getElementById('aiReplyText');
          replyEl.textContent = `${replyEl.textContent === 'কথা বলুন বা Signal Now চাপুন — উত্তর এখানেও দেখাবে।' ? '' : replyEl.textContent}${outTxt}`;
          if (outTxt.includes('CALL') || outTxt.includes('BUY')) setSignalUI('CALL / BUY', outTxt.trim());
          else if (outTxt.includes('PUT') || outTxt.includes('SELL')) setSignalUI('PUT / SELL', outTxt.trim());
        }
        for (const p of (sc.modelTurn?.parts || [])) {
          if (p.inlineData?.mimeType?.startsWith('audio/pcm')) {
            document.getElementById('stateText').textContent = `${getAIName()} কথা বলছে...`;
            playPCM24k(p.inlineData.data);
          }
          if (p.text) {
            document.getElementById('aiReplyText').textContent = p.text;
            addNote(`${getAIName()}: ${p.text}`, 'text-emerald-300');
          }
        }
        if (sc.turnComplete) {
          document.getElementById('stateText').textContent = 'লাইভ অন — কথা বলুন';
          const curTxt = document.getElementById('aiReplyText').textContent;
          if (curTxt && curTxt.length > 2) addNote(`${getAIName()}: ${curTxt}`, 'text-emerald-300');
          // Only save explicit short user memory commands, never full AI replies
          const lower = (curTxt || '').toLowerCase();
          if ((lower.startsWith('মনে রাখো') || lower.startsWith('সেভ করো') || lower.startsWith('remember this')) && curTxt.length <= 140) {
            saveVoiceMemoryLine(curTxt);
          }
        }
      };
    }

    function stopLive() {
      clearInterval(frameTimer); frameTimer = null;
      clearInterval(autoSignalTimer); autoSignalTimer = null;
      autoSignalOn = false;
      const sigBtn = document.getElementById('autoSigBtn');
      if (sigBtn) {
        sigBtn.textContent = '⚡ Auto Signal: OFF';
        sigBtn.className = 'px-2.5 py-1 rounded-lg bg-indigo-600 text-[11px] text-white font-semibold';
      }
      stopMic(); stopAudioOut();
      if (ws) { try { ws.close(); } catch (_) {} ws = null; }
      setLiveUI(false);
      document.getElementById('stateText').textContent = 'অফ — Start Live চাপুন';
    }
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)

