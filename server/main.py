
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
  <!-- বাম পাশের ফ্লোটিং AI বাটন -->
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
  <title>Live AI Assistant — Kore (All Markets)</title>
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
  <!-- বাম পাশের ফ্লোটিং AI ড্রয়ার টগল -->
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
    <button onclick="goBack(); toggleDrawer();" class="w-full py-2 rounded-xl bg-slate-800 text-sky-300 text-xs">← Back</button>
  </div>

  <div class="w-full max-w-xl flex flex-col gap-3">
    <!-- Top Bar + Back Button -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex items-center justify-between gap-2">
      <div class="flex items-center gap-2.5 min-w-0">
        <button onclick="goBack()" class="shrink-0 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold border border-slate-700">← Back</button>
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <span id="dot" class="w-2.5 h-2.5 rounded-full bg-slate-500 shrink-0"></span>
            <h1 class="font-bold text-sm sm:text-base truncate">Live AI — Kore</h1>
          </div>
          <p id="stateText" class="text-[11px] text-slate-400 truncate">অফ — Start Live চাপুন</p>
        </div>
      </div>
      <span id="guardPill" class="shrink-0 text-[11px] px-2.5 py-1 rounded-full bg-slate-800 text-slate-300 border border-slate-700">Guard: ...</span>
    </div>

    <!-- API Key + Voice -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex flex-col gap-2">
      <div class="flex gap-2">
        <input id="apiKey" type="password" placeholder="Gemini API Key"
          class="min-w-0 flex-1 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-sm focus:outline-none focus:border-emerald-400" />
        <select id="voiceSel" class="shrink-0 px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200">
          <option value="Kore" selected>Kore (মেয়ে)</option>
          <option value="Aoede">Aoede (মেয়ে)</option>
          <option value="Leda">Leda (মেয়ে)</option>
        </select>
        <button onclick="saveSettings()" class="shrink-0 px-3.5 py-2 rounded-xl bg-sky-500 text-slate-950 font-bold text-xs">Save</button>
      </div>

      <!-- Market Switcher -->
      <div class="flex gap-2">
        <select id="marketType" class="px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200">
          <option value="Binary">Binary</option>
          <option value="OTC Binary">OTC Binary</option>
          <option value="Forex">Forex</option>
          <option value="Gold/Commodities">Gold</option>
          <option value="Crypto">Crypto</option>
          <option value="Indices">Indices</option>
        </select>
        <input id="marketPair" type="text" value="EURUSD" placeholder="Pair / Asset (e.g. XAUUSD, BTC)"
          class="min-w-0 flex-1 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white focus:outline-none focus:border-emerald-400" />
        <button onclick="sendMarketUpdate()" class="shrink-0 px-3 py-2 rounded-xl bg-amber-400 text-slate-950 font-bold text-xs">⚡ Update</button>
      </div>
    </div>

    <!-- Stage -->
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex flex-col items-center gap-3">
      <div class="w-full aspect-video bg-slate-950 rounded-xl border border-slate-800 overflow-hidden relative flex items-center justify-center">
        <video id="previewVideo" autoplay playsinline muted class="w-full h-full object-contain hidden"></video>
        <img id="chartImg" class="w-full h-full object-contain hidden" alt="Chart" />
        <div id="placeholder" class="text-center px-4">
          <div class="text-emerald-400 font-semibold text-sm">Kore Live Voice Ready</div>
          <p class="text-slate-500 text-xs mt-1">বাইনারি, ফরেক্স, গোল্ড, ক্রিপ্টো ও ডিসিপ্লিন কোচিং</p>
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
      const v = localStorage.getItem('gemini_voice');
      if (k) document.getElementById('apiKey').value = k;
      if (v) document.getElementById('voiceSel').value = v;
      checkGuard();
    });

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
      setStatus('সেটিংস সেভ হয়েছে।', 'text-sky-400');
      checkGuard();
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

    function buildSystemPrompt() {
      const mType = document.getElementById('marketType').value;
      const mPair = (document.getElementById('marketPair').value || 'EURUSD').trim();
      return `You are Kore, a calm, sharp Bengali female Live AI Trading Coach & Market Analyst.
Speak briefly and naturally.
Active Market: ${mType} | Asset: ${mPair}.
Guard Status: ${guardSummary}.
CORE RULES:
1. Enforce strict BINARY TRADING DISCIPLINE: zero revenge trading, zero martingale/doubling after loss, respect expiry timing, avoid low-liquidity/choppy candles, and warn strongly if Guard blocked=true.
2. ALL-MARKET KNOWLEDGE: cover Binary (real & OTC differences, expiry, payout/risk), Forex (sessions, liquidity sweeps, structure), Gold/Commodities, Crypto, Indices, and offline/discipline habits.
3. Never fabricate live broker prices; analyze based on shared charts/photos, structure, sessions, and risk rules.`;
    }

    function sendMarketUpdate() {
      const mType = document.getElementById('marketType').value;
      const mPair = (document.getElementById('marketPair').value || 'EURUSD').trim();
      setStatus(`মার্কেট আপডেট: ${mType} — ${mPair}`, 'text-amber-300');
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{ role: 'user', parts: [{ text: `Switch active market to ${mType} (${mPair}). Give a very short discipline & setup check.` }] }],
            turnComplete: true
          }
        }));
      }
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
      micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      micCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      micSrc = micCtx.createMediaStreamSource(micStream);
      micProc = micCtx.createScriptProcessor(2048, 1, 1);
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
        setStatus('এই ডিভাইসে Screen Share কাজ না করলে Camera বা Chart Photo ব্যবহার করুন।', 'text-amber-400');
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
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({
            clientContent: {
              turns: [{
                role: 'user',
                parts: [
                  { inlineData: { mimeType: file.type || 'image/jpeg', data: base64 } },
                  { text: 'এই চার্টের ছবি দেখে সংক্ষেপে ট্রেন্ড, রিস্ক এবং ডিসিপ্লিন বলো।' }
                ]
              }],
              turnComplete: true
            }
          }));
          setStatus('চার্ট ছবি Kore-কে পাঠানো হয়েছে।', 'text-emerald-400');
        } else {
          setStatus('ছবি লোড হয়েছে—Start Live দিলে Kore দেখবে।', 'text-sky-400');
        }
      };
      reader.readAsDataURL(file);
    }

    async function toggleLive() {
      if (live) { stopLive(); return; }
      const apiKey = document.getElementById('apiKey').value.trim();
      if (!apiKey) { setStatus('আগে Gemini API Key দিন।', 'text-amber-400'); return; }
      if (!outCtx) outCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
      if (outCtx.state === 'suspended') outCtx.resume().catch(() => {});

      await checkGuard();
      const voiceName = document.getElementById('voiceSel').value || 'Kore';
      document.getElementById('stateText').textContent = 'কানেক্ট হচ্ছে...';

      const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey)}`;
      ws = new WebSocket(url);

      ws.onopen = async () => {
        setLiveUI(true);
        document.getElementById('stateText').textContent = 'লাইভ অন — কথা বলুন';
        setStatus(`Kore (${voiceName}) কানেক্ট হয়েছে।`, 'text-emerald-400');
        ws.send(JSON.stringify({
          setup: {
            model: LIVE_MODEL,
            generationConfig: {
              responseModalities: ['AUDIO'],
              speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName } } }
            },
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
        for (const p of (sc.modelTurn?.parts || [])) {
          if (p.inlineData?.mimeType?.startsWith('audio/pcm')) {
            document.getElementById('stateText').textContent = 'Kore কথা বলছে...';
            playPCM24k(p.inlineData.data);
          }
        }
        if (sc.turnComplete) document.getElementById('stateText').textContent = 'লাইভ অন — কথা বলুন';
      };

      ws.onerror = () => setStatus('WebSocket ত্রুটি হয়েছে।', 'text-red-400');
      ws.onclose = (ev) => { setStatus(`বন্ধ হয়েছে (${ev.code})`, 'text-slate-400'); stopLive(); };
    }

    function stopLive() {
      clearInterval(frameTimer); frameTimer = null;
      stopMic(); stopAudioOut();
      if (ws) { try { ws.close(); } catch (_) {} ws = null; }
      setLiveUI(false);
      document.getElementById('stateText').textContent = 'অফ — Start Live চাপুন';
    }
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)

