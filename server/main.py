
import os
from typing import Dict, Any
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="Trading Guard & Live AI Coach")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Trading Guard State (In-Memory) ---
state: Dict[str, Any] = {
    "trades_today": 0,
    "pnl_pct": 0.0,
    "consecutive_losses": 0,
    "max_trades": 5,
    "max_daily_loss_pct": -3.0,
    "max_consecutive_losses": 2,
    "blocked": False,
    "block_reason": "",
    "pin": "1234",
    "history": []
}

class TradeLog(BaseModel):
    pnl_pct: float

class UnlockReq(BaseModel):
    pin: str

@app.get("/api/status")
def get_status():
    return state

@app.post("/api/log_trade")
def log_trade(req: TradeLog):
    state["trades_today"] += 1
    state["pnl_pct"] = round(state["pnl_pct"] + req.pnl_pct, 2)
    state["history"].append({"pnl_pct": req.pnl_pct})

    if req.pnl_pct < 0:
        state["consecutive_losses"] += 1
    else:
        state["consecutive_losses"] = 0

    reasons = []
    if state["trades_today"] >= state["max_trades"]:
        reasons.append(f"Daily max trades ({state['max_trades']}) reached")
    if state["pnl_pct"] <= state["max_daily_loss_pct"]:
        reasons.append(f"Daily max loss ({state['max_daily_loss_pct']}%) reached")
    if state["consecutive_losses"] >= state["max_consecutive_losses"]:
        reasons.append(f"Max consecutive losses ({state['max_consecutive_losses']}) reached")

    if reasons:
        state["blocked"] = True
        state["block_reason"] = " | ".join(reasons)

    return state

@app.post("/api/unlock")
def unlock(req: UnlockReq):
    if req.pin == state["pin"]:
        state["blocked"] = False
        state["block_reason"] = ""
        return {"ok": True, "state": state}
    return JSONResponse({"ok": False, "error": "Wrong PIN"}, status_code=403)

@app.post("/api/reset_day")
def reset_day(req: UnlockReq):
    if req.pin == state["pin"]:
        state["trades_today"] = 0
        state["pnl_pct"] = 0.0
        state["consecutive_losses"] = 0
        state["blocked"] = False
        state["block_reason"] = ""
        state["history"] = []
        return {"ok": True, "state": state}
    return JSONResponse({"ok": False, "error": "Wrong PIN"}, status_code=403)

@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse('<meta http-equiv="refresh" content="0;url=/coach">')

COACH_HTML = r"""<!DOCTYPE html>
<html lang="bn">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <title>Live AI — সুফিয়া v4 Pro | Trading Guard</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #060b16; color: #f1f5f9; font-family: system-ui, -apple-system, sans-serif; }
    .glass { background: rgba(15, 23, 42, 0.82); border: 1px solid rgba(51, 65, 85, 0.75); backdrop-filter: blur(12px); }
    .btn-primary { background: linear-gradient(135deg, #10b981, #059669); }
    .btn-danger { background: linear-gradient(135deg, #ef4444, #dc2626); }
    .btn-info { background: linear-gradient(135deg, #6366f1, #4f46e5); }
    #previewCanvas { background: #020617; border: 1px solid #1e293b; border-radius: 12px; }
    @keyframes logoPulse {
      0%, 100% { transform: scale(1); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.65); }
      50% { transform: scale(1.08); box-shadow: 0 0 24px 6px rgba(56, 189, 248, 0.45); }
    }
    .ai-speaking { animation: logoPulse 1.1s infinite ease-in-out; border-color: #34d399 !important; }
    .ai-scanning { animation: logoPulse 0.8s infinite ease-in-out; border-color: #38bdf8 !important; }
  </style>
</head>
<body class="min-h-screen p-3 pb-20">
  <div class="max-w-lg mx-auto space-y-3">

    <!-- Top Header with Animated AI Logo -->
    <div class="glass rounded-2xl p-3 flex items-center justify-between gap-2">
      <div class="flex items-center gap-3">
        <div id="aiLogo" class="w-11 h-11 rounded-full bg-gradient-to-br from-emerald-500 via-teal-500 to-sky-500 border-2 border-emerald-300/60 flex items-center justify-center font-black text-slate-950 text-sm shrink-0 select-none">
          AI
        </div>
        <div>
          <div class="flex items-center gap-2">
            <span id="connDot" class="w-2.5 h-2.5 rounded-full bg-slate-500"></span>
            <span class="font-bold text-sm text-white">সুফিয়া v4 Pro</span>
            <span id="aiStateBadge" class="text-[10px] px-2 py-0.5 rounded-full bg-slate-800 text-slate-300">IDLE</span>
          </div>
          <div id="statusText" class="text-[11px] text-slate-400">অফ — Start Live চাপুন (ব্যাকগ্রাউন্ডে অফ হবে না)</div>
        </div>
      </div>
      <div id="guardBadge" class="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-slate-800 text-slate-300 border border-slate-700 shrink-0">
        Guard: ...
      </div>
    </div>

    <!-- Settings & Key Card -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="flex gap-2">
        <input id="apiKey" type="password" placeholder="Gemini API Key বসান"
          class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-sky-500" />
        <select id="voiceName" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white outline-none">
          <option value="Kore">Kore</option>
          <option value="Aoede">Aoede</option>
          <option value="Puck">Puck</option>
          <option value="Charon">Charon</option>
          <option value="Fenrir">Fenrir</option>
        </select>
        <button onclick="saveSettings()" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-bold px-3 rounded-xl text-xs">Save</button>
      </div>

      <div class="grid grid-cols-3 gap-2">
        <select id="aiPersona" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white outline-none">
          <option value="calm">🎯 Calm Coach</option>
          <option value="strict">🛡️ Strict Guard</option>
          <option value="fast">⚡ Fast Scalper</option>
        </select>
        <select id="marketType" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white outline-none">
          <option value="TradingView/Forex">TradingView/Forex</option>
          <option value="Binary">Binary</option>
          <option value="OTC">OTC</option>
          <option value="Gold">Gold (XAUUSD)</option>
          <option value="Crypto">Crypto</option>
        </select>
        <input id="marketPair" type="text" value="EURUSD" placeholder="Pair"
          class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white text-center font-semibold outline-none" />
      </div>

      <div class="flex gap-2">
        <input id="pnlInput" type="number" step="0.1" placeholder="PnL % (e.g. -0.5 or 1.0)"
          class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
        <button onclick="logTrade()" class="bg-slate-700 hover:bg-slate-600 text-white font-semibold px-3 rounded-xl text-xs">+ Log Trade</button>
      </div>
    </div>

    <!-- Vision / Preview Box -->
    <div class="glass rounded-2xl p-3 space-y-3">
      <div class="relative rounded-xl overflow-hidden bg-slate-950 border border-slate-800 h-60 flex items-center justify-center">
        <video id="liveVideo" autoplay playsinline muted class="hidden"></video>
        <canvas id="previewCanvas" class="w-full h-full object-contain"></canvas>
        <div id="placeholderText" class="absolute inset-0 flex flex-col items-center justify-center text-center p-4 pointer-events-none">
          <div class="text-emerald-400 font-bold text-sm">Pro Chart OCR + SMC + All-Vision Coach</div>
          <div class="text-[11px] text-slate-400 mt-1">ব্যালেন্স, LIVE/OTC, ক্যান্ডেল, FVG, সাপ্লাই-ডিমান্ড ও যেকোনো ছবি বিশ্লেষণ</div>
        </div>
      </div>

      <div class="grid grid-cols-3 gap-2">
        <button id="liveBtn" onclick="toggleLive()" class="btn-primary text-slate-950 font-bold py-2.5 rounded-full text-xs shadow-lg">
          🎙️ Start Live
        </button>
        <button onclick="toggleVision('screen')" class="btn-info text-white font-bold py-2.5 rounded-full text-xs shadow-lg">
          🖥️ Screen
        </button>
        <button onclick="toggleVision('camera')" class="bg-slate-800 hover:bg-slate-700 border border-slate-600 text-white font-bold py-2.5 rounded-full text-xs">
          📷 Camera
        </button>
      </div>

      <div class="grid grid-cols-2 gap-2">
        <label class="bg-slate-800 hover:bg-slate-700 border border-slate-600 text-white font-bold py-2 rounded-full text-xs text-center cursor-pointer">
          📸 Chart Photo
          <input type="file" accept="image/*" class="hidden" onchange="uploadChartPhoto(event)" />
        </label>
        <button id="muteBtn" onclick="toggleMute()" class="bg-slate-800 hover:bg-slate-700 border border-slate-600 text-slate-200 font-bold py-2 rounded-full text-xs">
          🔇 Mute
        </button>
      </div>
    </div>

    <!-- Signal & Transcript Panel -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="flex flex-wrap gap-2 items-center justify-between">
        <div class="flex gap-1.5">
          <button onclick="requestSignalNow()" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-3 py-1.5 rounded-full text-xs">
            📡 Signal Now
          </button>
          <button id="autoSigBtn" onclick="toggleAutoSignal()" class="bg-indigo-600 hover:bg-indigo-500 text-white font-bold px-3 py-1.5 rounded-full text-xs">
            ⚡ Auto Signal: OFF
          </button>
        </div>
        <button onclick="scanCurrentFrame()" class="bg-sky-600 hover:bg-sky-500 text-white font-bold px-3 py-1.5 rounded-full text-xs">
          🔍 Deep Scan
        </button>
      </div>

      <div class="bg-slate-900/90 border border-slate-700 rounded-xl p-2.5 flex items-center gap-3">
        <div id="signalBadge" class="bg-slate-800 text-amber-300 font-bold text-xs px-2.5 py-1.5 rounded-lg min-w-[96px] text-center leading-tight">
          WAIT / NO-TRADE
        </div>
        <div id="signalMeta" class="text-[11px] text-slate-400 truncate">চার্ট ছবি বা লাইভ ফ্রেম দিলে বিস্তারিত স্ক্যান ও সিগন্যাল দেখাবে...</div>
      </div>

      <div class="bg-slate-950/90 border border-slate-800 rounded-xl p-3">
        <div class="text-[10px] font-bold text-emerald-400 tracking-wider uppercase mb-1">LIVE TRANSCRIPT / FULL ANALYSIS</div>
        <div id="aiReplyText" class="text-xs text-slate-200 leading-relaxed min-h-[56px] max-h-56 overflow-y-auto whitespace-pre-line">
          এখনো কোনো স্ক্যান বা কথা হয়নি।
        </div>
      </div>

      <div id="notesBox" class="bg-slate-950/80 border border-slate-800 rounded-xl p-2.5 text-[11px] space-y-1 max-h-40 overflow-y-auto"></div>
    </div>

  </div>

<script>
  let ws = null;
  let audioCtx = null;
  let mediaStream = null;
  let micProcessor = null;
  let visionStream = null;
  let visionMode = null;
  let visionTimer = null;
  let autoSignalTimer = null;
  let isMuted = false;
  let nextPlayTime = 0;
  let lastImageBase64 = null;
  let guardState = null;
  let speakingTimeout = null;

  const videoEl = document.getElementById('liveVideo');
  const canvas = document.getElementById('previewCanvas');
  const ctx = canvas.getContext('2d');

  function setAILogoState(mode) {
    const logo = document.getElementById('aiLogo');
    const badge = document.getElementById('aiStateBadge');
    logo.classList.remove('ai-speaking', 'ai-scanning');
    if (mode === 'speaking') {
      logo.classList.add('ai-speaking');
      badge.textContent = 'SPEAKING';
      badge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-emerald-900 text-emerald-300 font-bold';
    } else if (mode === 'scanning') {
      logo.classList.add('ai-scanning');
      badge.textContent = 'SCANNING';
      badge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-sky-900 text-sky-300 font-bold';
    } else {
      badge.textContent = 'IDLE';
      badge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-slate-800 text-slate-300';
    }
  }

  function triggerSpeakingPulse(durationMs = 1800) {
    setAILogoState('speaking');
    clearTimeout(speakingTimeout);
    speakingTimeout = setTimeout(() => {
      if (ws && ws.readyState === WebSocket.OPEN) setAILogoState('idle');
    }, durationMs);
  }

  function getAIName() { return 'সুফিয়া'; }

  function setStatus(msg, cls = 'text-slate-400') {
    const el = document.getElementById('statusText');
    el.textContent = msg;
    el.className = 'text-[11px] ' + cls;
  }

  function addNote(msg, cls = 'text-slate-300') {
    const box = document.getElementById('notesBox');
    const div = document.createElement('div');
    div.className = cls;
    const t = new Date().toLocaleTimeString('en-US', { hour12: false });
    div.textContent = `[${t}] ${msg}`;
    box.prepend(div);
  }

  function setSignalUI(badge, meta) {
    document.getElementById('signalBadge').textContent = badge;
    document.getElementById('signalMeta').textContent = meta;
  }

  function saveSettings() {
    localStorage.setItem('sufiya_api_key', document.getElementById('apiKey').value.trim());
    localStorage.setItem('sufiya_voice', document.getElementById('voiceName').value);
    localStorage.setItem('sufiya_persona', document.getElementById('aiPersona').value);
    localStorage.setItem('sufiya_market', document.getElementById('marketType').value);
    localStorage.setItem('sufiya_pair', document.getElementById('marketPair').value.trim());
    addNote('সেটিংস সেভ হয়েছে।', 'text-emerald-300');
  }

  function loadSettings() {
    const k = localStorage.getItem('sufiya_api_key') || '';
    if (k) document.getElementById('apiKey').value = k;
    const v = localStorage.getItem('sufiya_voice'); if (v) document.getElementById('voiceName').value = v;
    const p = localStorage.getItem('sufiya_persona'); if (p) document.getElementById('aiPersona').value = p;
    const m = localStorage.getItem('sufiya_market'); if (m) document.getElementById('marketType').value = m;
    const pair = localStorage.getItem('sufiya_pair'); if (pair) document.getElementById('marketPair').value = pair;
  }

  async function refreshGuard() {
    try {
      const res = await fetch('/api/status');
      guardState = await res.json();
      const b = document.getElementById('guardBadge');
      if (guardState.blocked) {
        b.textContent = `LOCKED (${guardState.trades_today}/${guardState.max_trades})`;
        b.className = 'text-[11px] font-bold px-2.5 py-1 rounded-full bg-red-900/70 text-red-300 border border-red-700';
      } else {
        b.textContent = `Guard: OK (${guardState.trades_today}/${guardState.max_trades} | ${guardState.pnl_pct}%)`;
        b.className = 'text-[11px] font-semibold px-2.5 py-1 rounded-full bg-emerald-900/60 text-emerald-300 border border-emerald-700';
      }
    } catch (e) {
      document.getElementById('guardBadge').textContent = 'Guard: Offline';
    }
  }

  async function logTrade() {
    const val = parseFloat(document.getElementById('pnlInput').value);
    if (isNaN(val)) return addNote('সঠিক PnL % সংখ্যা দিন।', 'text-amber-300');
    try {
      const res = await fetch('/api/log_trade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pnl_pct: val })
      });
      await res.json();
      document.getElementById('pnlInput').value = '';
      await refreshGuard();
      addNote(`ট্রেড লগ হয়েছে: ${val}%`, 'text-sky-300');
    } catch (e) {
      addNote('ট্রেড লগ করতে এরর হয়েছে।', 'text-red-400');
    }
  }

  function buildSystemPrompt() {
    const mType = document.getElementById('marketType').value;
    const mPair = document.getElementById('marketPair').value || 'UNKNOWN';
    const guardSummary = guardState
      ? `Trades:${guardState.trades_today}/${guardState.max_trades}, PnL:${guardState.pnl_pct}%, Blocked:${guardState.blocked}`
      : 'Unknown';

    return `You are সুফিয়া (Sufiya), an elite Bengali Live AI Trading Coach, OCR Reader & Visual Assistant for এসকে ট্রেডার 99.
EXPERT TRADING & MARKET KNOWLEDGE:
- TradingView / Forex / Gold (XAUUSD) / Crypto / Binary & OTC: Multi-timeframe bias, BOS, CHoCH, Order Blocks (OB), Fair Value Gap (FVG), Liquidity Sweeps, Supply & Demand zones, Candlestick psychology, EMA 9/21/50/200, RSI, MACD, Bollinger Bands, Risk/Reward.
- OCR & Screen Reading: Read exact visible text, balances ($), LIVE vs OTC tags, asset names, timeframes, and timers.
- General Vision: Describe any photo, hand, gesture, person, document, or object accurately in natural Bengali.
CRITICAL RULES:
- Stay persistent and concise in natural Bengali.
- NEVER invent numbers, balances, or pairs not visible in the scan.
- Active Market: ${mType} | Asset: ${mPair} | Guard Status: ${guardSummary}.`;
  }

  function drawChartOverlay(tag, subtitle) {
    document.getElementById('placeholderText').classList.add('hidden');
    const w = canvas.width;
    const h = canvas.height;
    ctx.fillStyle = 'rgba(2, 6, 23, 0.75)';
    ctx.fillRect(8, 8, 250, 42);
    ctx.fillStyle = '#34d399';
    ctx.font = 'bold 12px sans-serif';
    ctx.fillText(`${tag} • ${subtitle}`, 16, 26);
    ctx.fillStyle = '#94a3b8';
    ctx.font = '10px sans-serif';
    ctx.fillText('SMC / FVG / Supply-Demand Overlay', 16, 42);
  }

  function captureVideoFrame() {
    if (videoEl.readyState >= 2) {
      const targetW = Math.min(videoEl.videoWidth || 960, 1280);
      const scale = targetW / (videoEl.videoWidth || 960);
      const targetH = Math.round((videoEl.videoHeight || 720) * scale);
      canvas.width = targetW;
      canvas.height = targetH;
      ctx.drawImage(videoEl, 0, 0, targetW, targetH);
      const b64 = canvas.toDataURL('image/jpeg', 0.82).split(',')[1];
      lastImageBase64 = b64;
      return b64;
    }
    return lastImageBase64;
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function callGeminiVisionWithRetry(apiKey, model, payload) {
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${encodeURIComponent(apiKey)}`;
    const maxAttempts = 2;
    let lastErr = '';

    for (let attempt = 1; attempt <= maxAttempts; attempt++) {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (res.ok) {
        const text = (data?.candidates?.[0]?.content?.parts || []).map(p => p.text || '').join('').trim();
        if (text) return { ok: true, text };
        lastErr = 'মডেল থেকে খালি উত্তর এসেছে।';
      } else {
        lastErr = data?.error?.message || `HTTP ${res.status}`;
        const retryable = res.status === 429 || res.status === 503 || /high demand|overloaded|try again/i.test(lastErr);
        if (!retryable || attempt === maxAttempts) break;
      }
      await sleep(500 * attempt);
    }
    return { ok: false, error: lastErr };
  }

  async function analyzeImageWithFlash(base64, customPrompt) {
    const apiKey = (document.getElementById('apiKey').value || localStorage.getItem('sufiya_api_key') || '').trim();
    if (!apiKey) {
      addNote('Gemini API Key দেওয়া নেই!', 'text-red-400');
      return;
    }
    const mType = document.getElementById('marketType').value;
    const mPair = document.getElementById('marketPair').value || 'CHART';
    const prompt = customPrompt || `ছবিটি খুঁটিয়ে দেখো এবং স্পষ্ট বাংলায় সব তথ্য দাও:
1) দৃশ্যমান লেখা (OCR): কোনো ব্যালেন্স/ডলার, অ্যাসেট নাম, টাইমফ্রেম, LIVE নাকি OTC লেখা থাকলে হুবহু বলো।
2) চার্ট হলে: ট্রেন্ড (Uptrend/Downtrend/Range), ক্যান্ডেল স্ট্রাকচার, Fair Value Gap (FVG), Order Block/BOS, Supply & Demand জোন ও শেষে CALL/BUY বা PUT/SELL বা WAIT।
3) চার্ট না হলে (মানুষ, হাত, বস্তু, স্ক্রিন): ভেতরে কী আছে স্পষ্টভাবে বলো।`;

    const payload = {
      contents: [{
        parts: [
          { text: prompt },
          { inline_data: { mime_type: 'image/jpeg', data: base64 } }
        ]
      }],
      generationConfig: { maxOutputTokens: 450, temperature: 0.2 }
    };

    setAILogoState('scanning');
    setStatus(`${getAIName()} ডিপ স্ক্যান করছে...`, 'text-sky-400');
    addNote('ডিপ স্ক্যান শুরু হয়েছে...', 'text-sky-300');

    try {
      const models = ['gemini-2.5-flash-lite', 'gemini-3.5-flash-lite'];
      let result = null;
      for (const m of models) {
        result = await callGeminiVisionWithRetry(apiKey, m, payload);
        if (result.ok) break;
      }

      if (!result || !result.ok) {
        setAILogoState('idle');
        addNote(`স্ক্যান এরর: ${result?.error || 'অজানা এরর'}`, 'text-red-400');
        setStatus('সার্ভার ব্যস্ত—আবার চাপুন।', 'text-amber-400');
        return;
      }

      const text = result.text;
      document.getElementById('aiReplyText').textContent = text;
      addNote(`স্ক্যান রেজাল্ট: ${text}`, 'text-emerald-300');
      setStatus(`${getAIName()} স্ক্যান শেষ করেছে।`, 'text-emerald-400');

      const up = text.toUpperCase();
      if (up.includes('CALL') || up.includes('BUY')) setSignalUI('CALL / BUY', `${mType} • ${mPair}`);
      else if (up.includes('PUT') || up.includes('SELL')) setSignalUI('PUT / SELL', `${mType} • ${mPair}`);
      else setSignalUI('READ DONE', `${mType} • ${mPair}`);

      if (ws && ws.readyState === WebSocket.OPEN) {
        triggerSpeakingPulse(3200);
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{ role: 'user', parts: [{ text: `এসকে ট্রেডার 99-কে নিচের স্ক্যানের মূল বিষয়গুলো সংক্ষেপে বাংলায় পড়ে শোনাও:\n${text}` }] }],
            turnComplete: true
          }
        }));
      } else {
        setAILogoState('idle');
      }
    } catch (err) {
      setAILogoState('idle');
      addNote(`স্ক্যান সমস্যা: ${err.message}`, 'text-red-400');
    }
  }

  function scanCurrentFrame() {
    const b64 = captureVideoFrame();
    if (!b64) return addNote('কোনো ছবি বা লাইভ ফ্রেম নেই।', 'text-amber-300');
    analyzeImageWithFlash(b64);
  }

  function requestSignalNow() {
    const b64 = captureVideoFrame();
    if (!b64) return addNote('আগে Screen/Camera চালু করুন বা Chart Photo দিন।', 'text-amber-300');
    const mType = document.getElementById('marketType').value;
    const mPair = document.getElementById('marketPair').value || 'CHART';
    drawChartOverlay('PRO SCAN', `${mType} ${mPair}`);
    analyzeImageWithFlash(b64, `PRO SIGNAL (${mType} ${mPair}): প্রথমে দৃশ্যমান ব্যালেন্স/LIVE-OTC/পেয়ার বলো, তারপর ট্রেন্ড, FVG, Supply-Demand ও এক লাইনে CALL/BUY বা PUT/SELL বা WAIT দাও।`);
  }

  function toggleAutoSignal() {
    const btn = document.getElementById('autoSigBtn');
    if (autoSignalTimer) {
      clearInterval(autoSignalTimer);
      autoSignalTimer = null;
      btn.textContent = '⚡ Auto Signal: OFF';
      addNote('Auto Signal বন্ধ হয়েছে।', 'text-slate-300');
    } else {
      autoSignalTimer = setInterval(() => {
        if (lastImageBase64 || videoEl.readyState >= 2) requestSignalNow();
      }, 12000);
      btn.textContent = '⚡ Auto Signal: ON';
      addNote('Auto Signal চালু হয়েছে।', 'text-emerald-300');
    }
  }

  function uploadChartPhoto(ev) {
    const file = ev.target.files && ev.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = function(e) {
      const img = new Image();
      img.onload = function() {
        const maxW = 1280;
        const scale = Math.min(1, maxW / img.width);
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        drawChartOverlay('PHOTO', document.getElementById('marketPair').value || 'IMAGE');
        const b64 = canvas.toDataURL('image/jpeg', 0.82).split(',')[1];
        lastImageBase64 = b64;
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ realtimeInput: { video: { data: b64, mimeType: 'image/jpeg' } } }));
        }
        analyzeImageWithFlash(b64);
      };
      img.src = e.target.result;
    };
    reader.readAsDataURL(file);
    ev.target.value = '';
  }

  function stopVision() {
    if (visionTimer) { clearInterval(visionTimer); visionTimer = null; }
    if (visionStream) {
      visionStream.getTracks().forEach(t => t.stop());
      visionStream = null;
    }
    videoEl.srcObject = null;
    visionMode = null;
  }

  async function toggleVision(mode) {
    if (visionMode === mode) {
      stopVision();
      addNote(`${mode === 'screen' ? 'Screen Share' : 'Camera'} বন্ধ হয়েছে।`, 'text-slate-300');
      return;
    }
    stopVision();
    try {
      if (mode === 'screen') {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
          addNote('এই ব্রাউজারে Screen Share সাপোর্ট করে না। 📸 Chart Photo ব্যবহার করুন।', 'text-amber-300');
          return;
        }
        visionStream = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 2 }, audio: false });
      } else {
        visionStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false });
      }
      visionMode = mode;
      videoEl.srcObject = visionStream;
      await videoEl.play();
      document.getElementById('placeholderText').classList.add('hidden');
      addNote(`${mode === 'screen' ? 'Screen Share' : 'Camera'} চালু হয়েছে।`, 'text-emerald-300');

      visionStream.getVideoTracks()[0].onended = () => stopVision();

      visionTimer = setInterval(() => {
        const b64 = captureVideoFrame();
        if (b64 && ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ realtimeInput: { video: { data: b64, mimeType: 'image/jpeg' } } }));
        }
      }, 3000);
    } catch (err) {
      addNote(`${mode === 'screen' ? 'Screen Share' : 'Camera'} চালু হয়নি: ${err.message}`, 'text-red-400');
    }
  }

  function toggleMute() {
    isMuted = !isMuted;
    const btn = document.getElementById('muteBtn');
    btn.textContent = isMuted ? '🔊 Unmute' : '🔇 Mute';
    addNote(isMuted ? 'মাইক মিউট করা হয়েছে।' : 'মাইক আনমিউট করা হয়েছে।', 'text-slate-300');
  }

  function playPcm24k(base64) {
    if (!audioCtx) return;
    if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
    const binary = atob(base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    const int16 = new Int16Array(bytes.buffer);
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) float32[i] = int16[i] / 32768.0;

    const buffer = audioCtx.createBuffer(1, float32.length, 24000);
    buffer.getChannelData(0).set(float32);
    const src = audioCtx.createBufferSource();
    src.buffer = buffer;
    src.connect(audioCtx.destination);

    const now = audioCtx.currentTime;
    if (nextPlayTime < now) nextPlayTime = now;
    src.start(nextPlayTime);
    nextPlayTime += buffer.duration;
    triggerSpeakingPulse(Math.max(900, buffer.duration * 1000));
  }

  function downsampleTo16k(float32, inputRate) {
    if (inputRate === 16000) return float32;
    const ratio = inputRate / 16000;
    const outLen = Math.round(float32.length / ratio);
    const out = new Float32Array(outLen);
    for (let i = 0; i < outLen; i++) out[i] = float32[Math.round(i * ratio)] || 0;
    return out;
  }

  function floatToPcmBase64(float32) {
    const int16 = new Int16Array(float32.length);
    for (let i = 0; i < float32.length; i++) {
      let s = Math.max(-1, Math.min(1, float32[i]));
      int16[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
    }
    const bytes = new Uint8Array(int16.buffer);
    let bin = '';
    for (let i = 0; i < bytes.byteLength; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  }

  async function toggleLive() {
    if (ws && ws.readyState === WebSocket.OPEN) {
      stopLive();
      return;
    }
    const apiKey = (document.getElementById('apiKey').value || localStorage.getItem('sufiya_api_key') || '').trim();
    if (!apiKey) {
      addNote('প্রথমে Gemini API Key বসিয়ে Save করুন।', 'text-red-400');
      return;
    }
    saveSettings();
    const voice = document.getElementById('voiceName').value;

    setStatus('কানেক্ট হচ্ছে...', 'text-amber-400');
    document.getElementById('connDot').className = 'w-2.5 h-2.5 rounded-full bg-amber-400 animate-pulse';

    try {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      if (audioCtx.state === 'suspended') await audioCtx.resume();
      nextPlayTime = audioCtx.currentTime;

      const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey)}`;
      ws = new WebSocket(url);

      ws.onopen = async () => {
        ws.send(JSON.stringify({
          setup: {
            model: 'models/gemini-2.5-flash-native-audio-preview-12-2025',
            generationConfig: {
              responseModalities: ['AUDIO'],
              speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: voice } } }
            },
            systemInstruction: { parts: [{ text: buildSystemPrompt() }] }
          }
        }));

        document.getElementById('connDot').className = 'w-2.5 h-2.5 rounded-full bg-emerald-400';
        const btn = document.getElementById('liveBtn');
        btn.textContent = '⏹️ Stop Live';
        btn.className = 'btn-danger text-white font-bold py-2.5 rounded-full text-xs shadow-lg';
        setStatus(`সুফিয়া (${voice}) লাইভ আছে।`, 'text-emerald-400');
        addNote(`লাইভ সেশন চালু (${voice})।`, 'text-emerald-300');

        try {
          mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
          const micSrc = audioCtx.createMediaStreamSource(mediaStream);
          micProcessor = audioCtx.createScriptProcessor(4096, 1, 1);
          micProcessor.onaudioprocess = (ev) => {
            if (isMuted || !ws || ws.readyState !== WebSocket.OPEN) return;
            const input = ev.inputBuffer.getChannelData(0);
            const down = downsampleTo16k(input, audioCtx.sampleRate);
            const b64 = floatToPcmBase64(down);
            ws.send(JSON.stringify({ realtimeInput: { audio: { data: b64, mimeType: 'audio/pcm;rate=16000' } } }));
          };
          micSrc.connect(micProcessor);
          micProcessor.connect(audioCtx.destination);
        } catch (micErr) {
          addNote(`মাইক অনুমতি পাওয়া যায়নি: ${micErr.message}`, 'text-amber-300');
        }
      };

      ws.onmessage = async (event) => {
        try {
          const text = event.data instanceof Blob ? await event.data.text() : event.data;
          const msg = JSON.parse(text);
          const parts = msg?.serverContent?.modelTurn?.parts || [];
          for (const p of parts) {
            if (p.inlineData && p.inlineData.data) playPcm24k(p.inlineData.data);
            if (p.text) {
              document.getElementById('aiReplyText').textContent = p.text;
              addNote(`সুফিয়া: ${p.text}`, 'text-emerald-200');
              triggerSpeakingPulse(2000);
            }
          }
        } catch (e) {}
      };

      ws.onerror = () => addNote('WebSocket এরর হয়েছে। API Key চেক করুন।', 'text-red-400');
      ws.onclose = () => stopLive(true);
    } catch (err) {
      addNote(`লাইভ চালু করতে সমস্যা: ${err.message}`, 'text-red-400');
      stopLive(true);
    }
  }

  function stopLive(fromClose = false) {
    if (micProcessor) { micProcessor.disconnect(); micProcessor = null; }
    if (mediaStream) { mediaStream.getTracks().forEach(t => t.stop()); mediaStream = null; }
    if (ws && !fromClose) { try { ws.close(); } catch (e) {} }
    ws = null;
    setAILogoState('idle');
    document.getElementById('connDot').className = 'w-2.5 h-2.5 rounded-full bg-slate-500';
    const btn = document.getElementById('liveBtn');
    btn.textContent = '🎙️ Start Live';
    btn.className = 'btn-primary text-slate-950 font-bold py-2.5 rounded-full text-xs shadow-lg';
    setStatus('অফ — Start Live চাপুন', 'text-slate-400');
  }

  // ট্যাব/অ্যাপ বদলালে বা ছবি ডিলিট করতে গেলে লাইভ সেশন যেন বন্ধ না হয়
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume().catch(() => {});
    }
  });

  loadSettings();
  refreshGuard();
  setInterval(refreshGuard, 15000);
</script>
</body>
</html>
"""

@app.get("/coach", response_class=HTMLResponse)
def coach_page():
    return HTMLResponse(COACH_HTML)

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("server.main:app", host="0.0.0.0", port=port)
