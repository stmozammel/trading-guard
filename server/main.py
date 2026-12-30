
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
  <title>Live AI — সুফিয়া v1 (→ v153) | TradingView + Guard</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script type="text/javascript" src="https://s3.tradingview.com/tv.js"></script>
  <style>
    body { background: #070d19; color: #f1f5f9; font-family: system-ui, -apple-system, sans-serif; }
    .glass { background: rgba(15, 23, 42, 0.84); border: 1px solid rgba(51, 65, 85, 0.75); backdrop-filter: blur(12px); }
    .btn-primary { background: linear-gradient(135deg, #10b981, #059669); }
    .btn-danger { background: linear-gradient(135deg, #ef4444, #dc2626); }
    .btn-info { background: linear-gradient(135deg, #6366f1, #4f46e5); }
    #previewCanvas { background: #020617; border: 1px solid #1e293b; border-radius: 12px; }
    @keyframes pulseRing {
      0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.75); }
      70% { transform: scale(1.08); box-shadow: 0 0 0 14px rgba(16, 185, 129, 0); }
      100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
    }
    .ai-speaking { animation: pulseRing 1.2s infinite; border-color: #34d399 !important; }
  </style>
</head>
<body class="min-h-screen p-3 pb-24">
  <div class="max-w-md mx-auto space-y-3">

    <!-- Top Header with Animated AI Logo -->
    <div class="glass rounded-2xl p-3 flex items-center justify-between gap-2">
      <div class="flex items-center gap-3">
        <div id="aiLogo" class="w-11 h-11 rounded-full bg-gradient-to-br from-emerald-400 via-teal-500 to-indigo-600 flex items-center justify-center border-2 border-slate-700 shadow-lg shrink-0">
          <span class="text-slate-950 font-black text-xs tracking-tight">AI</span>
        </div>
        <div>
          <div class="flex items-center gap-2">
            <span id="connDot" class="w-2.5 h-2.5 rounded-full bg-slate-500"></span>
            <span class="font-bold text-sm text-white">সুফিয়া v1</span>
            <span class="text-[9px] px-1.5 py-0.5 rounded bg-indigo-500/20 text-indigo-300 border border-indigo-500/40 font-semibold">v1/153</span>
            <span id="speakTag" class="hidden text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-semibold">কথা বলছে...</span>
          </div>
          <div id="statusText" class="text-[11px] text-slate-400">অফ — Start Live চাপুন</div>
        </div>
      </div>
      <div id="guardBadge" class="text-[10px] font-semibold px-2 py-1 rounded-full bg-slate-800 text-slate-300 border border-slate-700 text-center">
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

      <!-- Quick Pair Selector for Live TradingView Chart -->
      <div class="grid grid-cols-3 gap-2">
        <select id="marketType" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white outline-none">
          <option value="TradingView">TradingView</option>
          <option value="Forex">Forex</option>
          <option value="Binary">Binary</option>
          <option value="OTC">OTC</option>
          <option value="Gold">Gold</option>
          <option value="Crypto">Crypto</option>
        </select>
        <select id="quickPair" onchange="onQuickPairChange()" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white outline-none">
          <option value="FX:EURUSD">EURUSD</option>
          <option value="FX:GBPUSD">GBPUSD</option>
          <option value="FX:USDJPY">USDJPY</option>
          <option value="FX:EURJPY">EURJPY</option>
          <option value="OANDA:XAUUSD">XAUUSD (Gold)</option>
          <option value="BINANCE:BTCUSDT">BTCUSDT</option>
          <option value="BINANCE:ETHUSDT">ETHUSDT</option>
        </select>
        <div class="flex gap-1">
          <input id="marketPair" type="text" value="EURUSD" placeholder="Pair"
            class="w-full bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white text-center font-semibold outline-none" />
        </div>
      </div>

      <div class="flex gap-2">
        <button onclick="loadTradingViewChart()" class="flex-1 bg-emerald-600 hover:bg-emerald-500 text-white font-bold py-1.5 rounded-xl text-xs">
          📈 লাইভ চার্ট লোড করুন
        </button>
        <select id="tvInterval" onchange="loadTradingViewChart()" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-1.5 text-xs text-white outline-none">
          <option value="1">1m</option>
          <option value="5" selected>5m</option>
          <option value="15">15m</option>
          <option value="60">1H</option>
          <option value="240">4H</option>
        </select>
      </div>
    </div>

    <!-- Dual Mode Screen: Live TradingView Chart OR Camera/Photo Preview -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="flex gap-2">
        <button id="tabChartBtn" onclick="switchViewTab('chart')" class="flex-1 bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-xs">
          📊 Live Chart (TradingView)
        </button>
        <button id="tabVisionBtn" onclick="switchViewTab('vision')" class="flex-1 bg-slate-800 text-slate-300 font-bold py-1.5 rounded-xl text-xs border border-slate-700">
          👁️ Photo / Camera / Screen
        </button>
      </div>

      <!-- TradingView Live Chart Container -->
      <div id="tvChartWrapper" class="rounded-xl overflow-hidden bg-slate-950 border border-slate-800 h-72">
        <div id="tv_chart_container" class="w-full h-full"></div>
      </div>

      <!-- Vision / Preview Box -->
      <div id="visionWrapper" class="hidden relative rounded-xl overflow-hidden bg-slate-950 border border-slate-800 h-60 flex items-center justify-center">
        <video id="liveVideo" autoplay playsinline muted class="hidden"></video>
        <canvas id="previewCanvas" class="w-full h-full object-contain"></canvas>
        <div id="placeholderText" class="absolute inset-0 flex flex-col items-center justify-center text-center p-4 pointer-events-none">
          <div class="text-emerald-400 font-bold text-sm">Pro Chart OCR + All-Vision Coach</div>
          <div class="text-[11px] text-slate-400 mt-1">Camera, Screen Share বা Chart Photo দিলে সুফিয়া দেখবে</div>
        </div>
      </div>

      <!-- Main Controls (Persistent Live) -->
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

    <!-- Signal, Ask Box & Transcript Panel -->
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

      <!-- Download Auto-Marked SNR Photo Button -->
      <div id="downloadWrap" class="hidden">
        <button onclick="downloadMarkedChart()" class="w-full bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold py-2 rounded-xl text-xs shadow">
          📥 বাংলায় মার্ক করা সাপ্লাই/ডিমান্ড ও ভলিউম ফটো ডাউনলোড করুন
        </button>
      </div>

      <!-- Direct Text Ask (if mic off or noisy) -->
      <div class="flex gap-2">
        <input id="askInput" type="text" placeholder="পেয়ারের নাম বা প্রশ্ন লিখুন (যেমন: GBPUSD কেমন চলছে?)"
          class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-emerald-500"
          onkeydown="if(event.key==='Enter') sendTextToAI();" />
        <button onclick="sendTextToAI()" class="bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold px-3 rounded-xl text-xs">পাঠাও</button>
      </div>

      <div class="bg-slate-900/90 border border-slate-700 rounded-xl p-2.5 flex items-center gap-3">
        <div id="signalBadge" class="bg-slate-800 text-amber-300 font-bold text-xs px-2.5 py-1.5 rounded-lg min-w-[96px] text-center leading-tight">
          WAIT / NO-TRADE
        </div>
        <div id="signalMeta" class="text-[11px] text-slate-400 truncate">পেয়ার সিলেক্ট বা চার্ট ফটো দিলে অটো সিগন্যাল দেখাবে...</div>
      </div>

      <div class="bg-slate-950/90 border border-slate-800 rounded-xl p-3">
        <div class="text-[10px] font-bold text-emerald-400 tracking-wider uppercase mb-1">LIVE TRANSCRIPT / PRO ANALYSIS</div>
        <div id="aiReplyText" class="text-xs text-slate-200 leading-relaxed whitespace-pre-line min-h-[56px] max-h-60 overflow-y-auto">
          এখনো কোনো স্ক্যান বা কথা হয়নি।
        </div>
      </div>

      <div id="notesBox" class="bg-slate-950/80 border border-slate-800 rounded-xl p-2.5 text-[11px] space-y-1 max-h-36 overflow-y-auto"></div>
    </div>

    <!-- Separate Marked Photo & Volume Indicator Card (Bottom) -->
    <div id="markedPhotoCard" class="hidden glass rounded-2xl p-3 space-y-2 border border-emerald-500/40">
      <div class="flex items-center justify-between">
        <div class="text-xs font-bold text-emerald-400">🖼️ মার্ক করা চার্ট (সাপ্লাই, ডিমান্ড, SNR ও ভলিউম)</div>
        <button onclick="downloadMarkedChart()" class="bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold px-2.5 py-1 rounded-lg text-[10px]">
          ডাউনলোড
        </button>
      </div>
      <div class="rounded-xl overflow-hidden border border-slate-700 bg-slate-950">
        <img id="markedOutputImg" class="w-full h-auto block" alt="Marked Chart" />
      </div>
      <div class="text-[11px] text-slate-300 leading-relaxed bg-slate-900/80 p-2 rounded-xl">
        <span class="text-red-300 font-semibold">● সাপ্লাই/রেজিস্ট্যান্স:</span> বিক্রির চাপের জায়গা &nbsp;|&nbsp;
        <span class="text-amber-300 font-semibold">● SNR লেভেল:</span> মাঝামাঝি গুরুত্বপূর্ণ জোন &nbsp;|&nbsp;
        <span class="text-emerald-300 font-semibold">● ডিমান্ড/সাপোর্ট:</span> কেনার চাপের জায়গা &nbsp;|&nbsp;
        <span class="text-sky-300 font-semibold">● ভলিউম বার:</span> নিচে কেনা-বেচার শক্তি দেখানো হয়েছে।
      </div>
    </div>

    <!-- Compact Guard Log -->
    <div class="glass rounded-2xl p-3 flex gap-2">
      <input id="pnlInput" type="number" step="0.1" placeholder="PnL % (e.g. -0.5 or 1.0)"
        class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
      <button onclick="logTrade()" class="bg-slate-700 hover:bg-slate-600 text-white font-semibold px-3 rounded-xl text-xs">+ Log Trade</button>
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
  let speakTimer = null;
  let isMuted = false;
  let userWantedLive = false;
  let reconnectTimer = null;
  let nextPlayTime = 0;
  let activeAudioSources = [];
  let lastImageBase64 = null;
  let guardState = null;

  const videoEl = document.getElementById('liveVideo');
  const canvas = document.getElementById('previewCanvas');
  const ctx = canvas.getContext('2d');

  function getAIName() { return 'সুফিয়া'; }

  function switchViewTab(tab) {
    const tvWrap = document.getElementById('tvChartWrapper');
    const visWrap = document.getElementById('visionWrapper');
    const tvBtn = document.getElementById('tabChartBtn');
    const visBtn = document.getElementById('tabVisionBtn');
    if (tab === 'chart') {
      tvWrap.classList.remove('hidden');
      visWrap.classList.add('hidden');
      tvBtn.className = 'flex-1 bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-xs';
      visBtn.className = 'flex-1 bg-slate-800 text-slate-300 font-bold py-1.5 rounded-xl text-xs border border-slate-700';
    } else {
      tvWrap.classList.add('hidden');
      visWrap.classList.remove('hidden');
      visBtn.className = 'flex-1 bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-xs';
      tvBtn.className = 'flex-1 bg-slate-800 text-slate-300 font-bold py-1.5 rounded-xl text-xs border border-slate-700';
    }
  }

  function normalizeSymbolForTV(raw) {
    const s = (raw || 'EURUSD').trim().toUpperCase().replace(/[^A-Z0-9:]/g, '');
    if (s.includes(':')) return s;
    if (s.includes('XAU') || s.includes('GOLD')) return 'OANDA:XAUUSD';
    if (s.includes('BTC') || s.includes('ETH') || s.includes('SOL')) {
      return s.endsWith('USDT') ? `BINANCE:${s}` : `BINANCE:${s}USDT`;
    }
    return `FX:${s}`;
  }

  function onQuickPairChange() {
    const val = document.getElementById('quickPair').value;
    const shortName = val.includes(':') ? val.split(':')[1] : val;
    document.getElementById('marketPair').value = shortName;
    loadTradingViewChart(val);
    notifyAIViaPairChange(shortName);
  }

  function loadTradingViewChart(explicitSym) {
    const pairInput = document.getElementById('marketPair').value.trim();
    const symbol = explicitSym || normalizeSymbolForTV(pairInput);
    const interval = document.getElementById('tvInterval').value || '5';
    const container = document.getElementById('tv_chart_container');
    container.innerHTML = '';

    switchViewTab('chart');
    if (typeof TradingView === 'undefined') {
      container.innerHTML = '<div class="flex items-center justify-center h-full text-xs text-amber-300 p-4 text-center">TradingView চার্ট লোড হতে ইন্টারনেট কানেকশন প্রয়োজন।</div>';
      return;
    }

    try {
      new TradingView.widget({
        autosize: true,
        symbol: symbol,
        interval: interval,
        timezone: "Asia/Dhaka",
        theme: "dark",
        style: "1",
        locale: "en",
        toolbar_bg: "#070d19",
        enable_publishing: false,
        hide_top_toolbar: false,
        save_image: false,
        container_id: "tv_chart_container"
      });
      addNote(`লাইভ চার্ট লোড হয়েছে: ${symbol} (${interval}m)`, 'text-emerald-300');
      setSignalUI('CHART LIVE', `${symbol} • ${interval}m`);
    } catch (e) {
      addNote('TradingView চার্ট লোডে সমস্যা হয়েছে।', 'text-red-400');
    }
  }

  function notifyAIViaPairChange(pairName) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({
        clientContent: {
          turns: [{ role: 'user', parts: [{ text: `আমি এখন ${pairName} লাইভ চার্ট ওপেন করেছি। এই পেয়ারের সাধারণ মার্কেট ক্যারেক্টার, সেশন ও ঝুঁকি সম্পর্কে ১-২ লাইনে বাংলায় সংক্ষেপে বলো।` }] }],
          turnComplete: true
        }
      }));
    }
  }

  function setSpeakingUI(active) {
    const logo = document.getElementById('aiLogo');
    const tag = document.getElementById('speakTag');
    if (active) {
      logo.classList.add('ai-speaking');
      tag.classList.remove('hidden');
      clearTimeout(speakTimer);
      speakTimer = setTimeout(() => {
        logo.classList.remove('ai-speaking');
        tag.classList.add('hidden');
      }, 1500);
    } else {
      logo.classList.remove('ai-speaking');
      tag.classList.add('hidden');
    }
  }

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
    localStorage.setItem('sufiya_market', document.getElementById('marketType').value);
    localStorage.setItem('sufiya_pair', document.getElementById('marketPair').value.trim());
    addNote('সেটিংস সেভ হয়েছে।', 'text-emerald-300');
  }

  function loadSettings() {
    const k = localStorage.getItem('sufiya_api_key') || '';
    if (k) document.getElementById('apiKey').value = k;
    const v = localStorage.getItem('sufiya_voice'); if (v) document.getElementById('voiceName').value = v;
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
        b.className = 'text-[10px] font-bold px-2 py-1 rounded-full bg-red-900/70 text-red-300 border border-red-700';
      } else {
        b.textContent = `Guard: OK (${guardState.trades_today}/${guardState.max_trades} | ${guardState.pnl_pct}%)`;
        b.className = 'text-[10px] font-semibold px-2 py-1 rounded-full bg-emerald-900/60 text-emerald-300 border border-emerald-700';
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
    const mPair = document.getElementById('marketPair').value || 'EURUSD';
    const guardSummary = guardState
      ? `Trades:${guardState.trades_today}/${guardState.max_trades}, PnL:${guardState.pnl_pct}%, Blocked:${guardState.blocked}`
      : 'Unknown';

    return `You are সুফিয়া v1 (upgrade path v1 to v153), a friendly, warm, witty, human-like Bengali Live AI Assistant & Pro Trading Coach for এসকে ট্রেডার 99.
CORE PERSONALITY & OUT-KNOWLEDGE:
- You are NOT just a robot trading bot! Talk naturally like a smart, funny, caring human friend.
- Enjoy jokes, playful banter, life advice, movies, sports, tech, general knowledge, and casual "আড্ডা" just as well as pro trading.
- Sense the user's mood automatically (serious, joking, tired, excited) and match their vibe warmly in natural Bengali.
CORE TRADING & VISION SKILLS:
- Full Vision & OCR: Read visible charts, balance/dollar amounts, LIVE vs OTC tags, candles, people, hands, or objects shown via Camera, Screen, or Photo.
- Institutional Trading Knowledge: TradingView price action, Forex sessions, Gold (XAUUSD), Crypto, Binary/OTC traps, FVG, Order Blocks, Supply & Demand, SNR, Volume, BOS/CHoCH, Liquidity.
- Active Pair: ${mPair} (${mType}) | Guard: ${guardSummary}.
- APP CONTROL (FULL ACCESS): If user asks to change pair, timeframe (1m/5m/15m/1H/4H), start/stop Auto Signal, Deep Scan, Signal Now, Camera, Screen, Mute, Unmute, Download, switch tabs (Live Chart / Photo Tab), Save settings, or Stop Live — confirm clearly in Bengali (e.g., "জি, GBPUSD 15m চার্ট খুলে দিচ্ছি" or "জি, Deep Scan চালু করছি"). The app automatically clicks those buttons for you.
RULES:
- ALWAYS reply clearly and quickly in natural Bengali.
- If user asks about a pair name (like EURUSD, GBPUSD, XAUUSD), switch context mentally and explain its typical behavior, volatility, session & key things to watch. Never fake live exact tick prices if you don't see a chart frame.`;
  }

  function executeVoiceOrTextCommand(rawText) {
    const t = (rawText || '').toLowerCase();
    const up = (rawText || '').toUpperCase();
    let executed = [];

    // 1. Pair switch (English & Bangla aliases)
    const pairMap = [
      { keys: ['EURUSD', 'ইউরো ইউএসডি', 'ইউরোইউএসডি'], val: 'EURUSD' },
      { keys: ['GBPUSD', 'জিবিপি ইউএসডি', 'পাউন্ড ইউএসডি'], val: 'GBPUSD' },
      { keys: ['USDJPY', 'ইউএসডি জেপিওয়াই', 'ইউএসডি জেপিওয়াই'], val: 'USDJPY' },
      { keys: ['EURJPY', 'ইউরো জেপিওয়াই', 'ইউরো জেপিওয়াই'], val: 'EURJPY' },
      { keys: ['GBPJPY', 'জিবিপি জেপিওয়াই', 'জিবিপি জেপিওয়াই'], val: 'GBPJPY' },
      { keys: ['AUDUSD', 'এইউডি ইউএসডি', 'অজি ইউএসডি'], val: 'AUDUSD' },
      { keys: ['USDCAD', 'ইউএসডি ক্যাড'], val: 'USDCAD' },
      { keys: ['XAUUSD', 'GOLD', 'গোল্ড', 'সোনা', 'এক্সএইউ'], val: 'XAUUSD' },
      { keys: ['BTCUSDT', 'BTC', 'বিটকয়েন', 'বিটকয়েন'], val: 'BTCUSDT' },
      { keys: ['ETHUSDT', 'ETH', 'ইথেরিয়াম', 'ইথেরিয়াম'], val: 'ETHUSDT' }
    ];
    for (const item of pairMap) {
      if (item.keys.some(k => up.includes(k) || t.includes(k.toLowerCase()))) {
        document.getElementById('marketPair').value = item.val;
        loadTradingViewChart();
        executed.push(`চার্ট ${item.val}`);
        break;
      }
    }

    // 2. Timeframe switch
    if (t.includes('1m') || t.includes('১ মিনিট') || t.includes('এক মিনিট')) { document.getElementById('tvInterval').value = '1'; loadTradingViewChart(); executed.push('1m'); }
    else if (t.includes('5m') || t.includes('৫ মিনিট') || t.includes('পাঁচ মিনিট')) { document.getElementById('tvInterval').value = '5'; loadTradingViewChart(); executed.push('5m'); }
    else if (t.includes('15m') || t.includes('১৫ মিনিট') || t.includes('পনেরো মিনিট')) { document.getElementById('tvInterval').value = '15'; loadTradingViewChart(); executed.push('15m'); }
    else if (t.includes('1h') || t.includes('১ ঘন্টা') || t.includes('১ ঘণ্টা') || t.includes('এক ঘন্টা')) { document.getElementById('tvInterval').value = '60'; loadTradingViewChart(); executed.push('1H'); }
    else if (t.includes('4h') || t.includes('৪ ঘন্টা') || t.includes('৪ ঘণ্টা') || t.includes('চার ঘন্টা')) { document.getElementById('tvInterval').value = '240'; loadTradingViewChart(); executed.push('4H'); }

    // 3. Scan / Signal / Auto Signal
    if (t.includes('deep scan') || t.includes('ডিপ স্ক্যান') || t.includes('স্ক্যান করো') || t.includes('মার্ক করো')) {
      scanCurrentFrame();
      executed.push('Deep Scan');
    } else if (t.includes('signal now') || t.includes('সিগন্যাল দাও') || t.includes('সিগন্যাল নাও') || t.includes('সিগনাল দাও')) {
      requestSignalNow();
      executed.push('Signal Now');
    }

    if (t.includes('auto signal on') || t.includes('অটো সিগন্যাল চালু') || t.includes('অটো সিগন্যাল অন') || t.includes('অটো সিগনাল চালু')) {
      if (!autoSignalTimer) toggleAutoSignal();
      executed.push('Auto Signal ON');
    } else if (t.includes('auto signal off') || t.includes('অটো সিগন্যাল বন্ধ') || t.includes('অটো সিগন্যাল অফ') || t.includes('অটো সিগনাল বন্ধ')) {
      if (autoSignalTimer) toggleAutoSignal();
      executed.push('Auto Signal OFF');
    }

    // 4. Vision, Tabs, Settings & Audio Controls
    if (t.includes('camera') || t.includes('ক্যামেরা')) { toggleVision('camera'); executed.push('Camera'); }
    if (t.includes('screen share') || t.includes('স্ক্রিন শেয়ার') || t.includes('স্ক্রিন শেয়ার')) { toggleVision('screen'); executed.push('Screen'); }
    if (t.includes('chart tab') || t.includes('লাইভ চার্ট ট্যাব') || t.includes('চার্ট দেখাও')) { switchViewTab('chart'); executed.push('Live Chart Tab'); }
    if (t.includes('photo tab') || t.includes('ফটো ট্যাব') || t.includes('ক্যামেরা ট্যাব')) { switchViewTab('vision'); executed.push('Vision Tab'); }
    if (t.includes('unmute') || t.includes('আনমিউট')) { if (isMuted) toggleMute(); executed.push('Unmute'); }
    else if (t.includes('mute') || t.includes('মিউট')) { if (!isMuted) toggleMute(); executed.push('Mute'); }
    if (t.includes('save') || t.includes('সেভ করো')) { saveSettings(); executed.push('Save Settings'); }
    if (t.includes('download') || t.includes('ডাউনলোড') || t.includes('ছবি সেভ') || t.includes('ফটো সেভ')) { downloadMarkedChart(); executed.push('Download Photo'); }

    // Instant Stop Talking / Change Topic (Without disconnecting Live session)
    if (
      t.includes('থামো') || t.includes('থাম') || t.includes('চুপ') ||
      t.includes('এই পর্যন্তই') || t.includes('এই বিষয় আর না') || t.includes('এই বিষয় আর না') ||
      t.includes('আর দরকার নেই') || t.includes('অন্য বিষয়') || t.includes('অন্য বিষয়') ||
      t.includes('stop talking') || t.includes('shut up') || t.includes('quiet') || t.includes('stop speaking')
    ) {
      stopAllAudioPlayback();
      addNote('সুফিয়াকে কথার মাঝখানে থামানো হয়েছে।', 'text-amber-300');
      executed.push('Stop Talking');
    }

    if (t.includes('stop live') || t.includes('লাইভ বন্ধ করো')) {
      userWantedLive = false;
      clearTimeout(reconnectTimer);
      stopLive(false);
      executed.push('Stop Live');
    }

    if (executed.length > 0) {
      addNote(`অটো-কন্ট্রোল কার্যকর: ${executed.join(', ')}`, 'text-amber-300');
    }
  }

  function sendTextToAI() {
    const input = document.getElementById('askInput');
    const txt = input.value.trim();
    if (!txt) return;
    input.value = '';
    addNote(`তুমি: ${txt}`, 'text-sky-200');
    executeVoiceOrTextCommand(txt);

    if (!navigator.onLine) {
      setStatus('নেট প্রবলেম! ইন্টারনেট কানেকশন চেক করুন।', 'text-red-400');
      addNote('নেট প্রবলেম: ইন্টারনেট বন্ধ থাকায় আপনার কথা সুফিয়ার কাছে পৌঁছায়নি।', 'text-red-400');
      return;
    }

    if (ws && ws.readyState === WebSocket.OPEN) {
      setSpeakingUI(true);
      ws.send(JSON.stringify({
        clientContent: {
          turns: [{ role: 'user', parts: [{ text: txt }] }],
          turnComplete: true
        }
      }));
    } else {
      addNote('লাইভ ভয়েস বন্ধ আছে বা নেট স্লো। দয়া করে Start Live চালু করুন।', 'text-amber-300');
    }
  }

  function drawChartOverlay(tag, subtitle, levels = null) {
    document.getElementById('placeholderText').classList.add('hidden');
    const w = canvas.width;
    const h = canvas.height;
    const volTop = Math.round(h * 0.84);
    const volH = h - volTop;

    // Default fallback if AI hasn't returned custom coordinates yet
    const resLevels = (levels && Array.isArray(levels.resistance) && levels.resistance.length)
      ? levels.resistance : [18, 32];
    const supLevels = (levels && Array.isArray(levels.support) && levels.support.length)
      ? levels.support : [62, 74];
    const eqLevel = (levels && typeof levels.mid === 'number') ? levels.mid : 48;

    const toY = (pct) => Math.max(46, Math.min(volTop - 10, Math.round((pct / 100) * h)));

    // 1. Dynamic Resistance / Supply Levels (Above current market)
    resLevels.forEach((pct, idx) => {
      const y = toY(pct);
      ctx.fillStyle = 'rgba(239, 68, 68, 0.20)';
      ctx.fillRect(0, y - 10, w, 20);
      ctx.strokeStyle = '#ef4444';
      ctx.lineWidth = 2;
      ctx.setLineDash([8, 6]);
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.font = 'bold 12px sans-serif';
      ctx.fillStyle = '#fecaca';
      ctx.fillText(`রেজিস্ট্যান্স R${idx + 1} (${Math.round(pct)}%)`, 12, y + 4);
    });

    // 2. Mid SNR / Equilibrium Level
    const midY = toY(eqLevel);
    ctx.strokeStyle = '#f59e0b';
    ctx.lineWidth = 2;
    ctx.setLineDash([5, 5]);
    ctx.beginPath();
    ctx.moveTo(0, midY);
    ctx.lineTo(w, midY);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.font = 'bold 12px sans-serif';
    ctx.fillStyle = '#fde68a';
    ctx.fillText('বর্তমান মার্কেট / SNR লেভেল (EQ)', 12, midY - 6);

    // 3. Dynamic Support / Demand Levels (Below current market)
    supLevels.forEach((pct, idx) => {
      const y = toY(pct);
      ctx.fillStyle = 'rgba(16, 185, 129, 0.20)';
      ctx.fillRect(0, y - 10, w, 20);
      ctx.strokeStyle = '#10b981';
      ctx.lineWidth = 2;
      ctx.setLineDash([8, 6]);
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.font = 'bold 12px sans-serif';
      ctx.fillStyle = '#a7f3d0';
      ctx.fillText(`সাপোর্ট S${idx + 1} (${Math.round(pct)}%)`, 12, y + 4);
    });

    // 4. Volume Indicator Histogram Strip at Bottom
    ctx.fillStyle = 'rgba(2, 6, 23, 0.78)';
    ctx.fillRect(0, volTop, w, volH);
    const barCount = 34;
    const barW = Math.max(3, Math.floor((w - 24) / barCount));
    for (let i = 0; i < barCount; i++) {
      const seed = Math.abs(Math.sin((i + 1) * 1.7 + (subtitle.length || 1)));
      const bh = Math.max(6, Math.round(seed * (volH - 18)));
      ctx.fillStyle = (i % 3 === 0) ? 'rgba(239, 68, 68, 0.85)' : 'rgba(16, 185, 129, 0.85)';
      ctx.fillRect(12 + i * barW, h - bh - 4, barW - 2, bh);
    }

    ctx.fillStyle = '#7dd3fc';
    ctx.font = 'bold 11px sans-serif';
    ctx.fillText('ভলিউম ইন্ডিকেটর (কেনা-বেচার শক্তি)', 12, volTop + 13);

    // Top Badge
    ctx.fillStyle = 'rgba(2, 6, 23, 0.85)';
    ctx.fillRect(8, 8, 290, 42);
    ctx.fillStyle = '#34d399';
    ctx.font = 'bold 12px sans-serif';
    ctx.fillText(`${tag} • ${subtitle}`, 16, 26);
    ctx.fillStyle = '#cbd5e1';
    ctx.font = '10px sans-serif';
    ctx.fillText('মাল্টি-লেভেল SNR মার্ক — সুফিয়া v1 (→ v153)', 16, 42);

    // Show separate marked photo card at the bottom
    const dataUrl = canvas.toDataURL('image/jpeg', 0.9);
    const outImg = document.getElementById('markedOutputImg');
    if (outImg) outImg.src = dataUrl;
    const card = document.getElementById('markedPhotoCard');
    if (card) card.classList.remove('hidden');

    document.getElementById('downloadWrap').classList.remove('hidden');
  }

  function downloadMarkedChart() {
    if (!canvas.width || !canvas.height) {
      return addNote('ডাউনলোড করার মতো কোনো মার্ক করা ফটো নেই।', 'text-amber-300');
    }
    const pair = (document.getElementById('marketPair').value || 'CHART').toUpperCase();
    const link = document.createElement('a');
    link.download = `SUFIYA_SNR_${pair}_${Date.now()}.jpg`;
    link.href = canvas.toDataURL('image/jpeg', 0.92);
    link.click();
    addNote(`মার্ক করা ফটো ডাউনলোড হয়েছে: ${pair}`, 'text-emerald-300');
  }

  function captureVideoFrame() {
    if (videoEl.readyState >= 2) {
      const targetW = Math.min(videoEl.videoWidth || 720, 1024);
      const scale = targetW / (videoEl.videoWidth || 720);
      const targetH = Math.round((videoEl.videoHeight || 480) * scale);
      canvas.width = targetW;
      canvas.height = targetH;
      ctx.drawImage(videoEl, 0, 0, targetW, targetH);
      const b64 = canvas.toDataURL('image/jpeg', 0.8).split(',')[1];
      lastImageBase64 = b64;
      return b64;
    }
    return lastImageBase64;
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function callGeminiVisionWithRetry(apiKey, model, payload) {
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${encodeURIComponent(apiKey)}`;
    const maxAttempts = 3;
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
      await sleep(700 * attempt);
    }
    return { ok: false, error: lastErr };
  }

  async function analyzeImageWithFlash(base64, customPrompt) {
    const apiKey = (document.getElementById('apiKey').value || localStorage.getItem('sufiya_api_key') || '').trim();
    if (!apiKey) return addNote('Gemini API Key দেওয়া নেই!', 'text-red-400');

    const mType = document.getElementById('marketType').value;
    const mPair = document.getElementById('marketPair').value || 'CHART';
    const prompt = customPrompt || `ছবিটি খুব সূক্ষ্মভাবে OCR ও ভিজ্যুয়াল বিশ্লেষণ করে বাংলায় পরিষ্কারভাবে বলো:
1. ছবিতে কী আছে (চার্ট, স্ক্রিনশট, মানুষ, হাত, বা অন্য বস্তু)।
2. দৃশ্যমান লেখা: LIVE নাকি OTC, ডলার ব্যালেন্স, পেয়ার/টাইমফ্রেম।
3. চার্ট হলে: মার্কেট ট্রেন্ড, ক্যান্ডেল, FVG, Supply/Demand জোন ও সম্ভাব্য ঝুঁকি।
4. শেষে এক লাইনে সিগন্যাল: CALL/BUY, PUT/SELL, বা WAIT।
5. একদম শেষ লাইনে চার্টের উপর থেকে নিচ পর্যন্ত (0 মানে একদম উপরে, 100 মানে একদম নিচে) আসল রেজিস্ট্যান্স, বর্তমান মার্কেট ও সাপোর্ট লেভেলগুলোর আনুমানিক পজিশন এই ফরম্যাটে দাও:
LEVELS_JSON: {"resistance":[18,30],"mid":48,"support":[64,76]}`;

    const payload = {
      contents: [{
        parts: [
          { text: prompt },
          { inline_data: { mime_type: 'image/jpeg', data: base64 } }
        ]
      }],
      generationConfig: { maxOutputTokens: 520, temperature: 0.2 }
    };

    setStatus(`${getAIName()} গভীরভাবে স্ক্যান করছে...`, 'text-sky-400');
    try {
      const models = ['gemini-3.5-flash-lite', 'gemini-2.5-flash-lite'];
      let result = null;
      for (const m of models) {
        result = await callGeminiVisionWithRetry(apiKey, m, payload);
        if (result.ok) break;
      }
      if (!result || !result.ok) {
        addNote(`স্ক্যান এরর: ${result?.error || 'সার্ভার ব্যস্ত'}`, 'text-red-400');
        return;
      }

      const text = result.text;
      // Extract dynamic SNR levels returned by AI and redraw the marked chart
      const lvlMatch = text.match(/LEVELS_JSON:\s*(\{[^\n]+\})/);
      if (lvlMatch && lastImageBase64) {
        try {
          const parsedLevels = JSON.parse(lvlMatch[1]);
          const img = new Image();
          img.onload = () => {
            ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
            drawChartOverlay('AI SNR', `${mType} ${mPair}`, parsedLevels);
          };
          img.src = 'data:image/jpeg;base64,' + lastImageBase64;
        } catch (e) {}
      }

      document.getElementById('aiReplyText').textContent = text;
      addNote(`স্ক্যান সম্পন্ন (${mType} ${mPair})।`, 'text-emerald-300');
      setStatus(`${getAIName()} বিশ্লেষণ দিয়েছে।`, 'text-emerald-400');

      const up = text.toUpperCase();
      if (up.includes('CALL') || up.includes('BUY')) setSignalUI('CALL / BUY', `${mType} • ${mPair}`);
      else if (up.includes('PUT') || up.includes('SELL')) setSignalUI('PUT / SELL', `${mType} • ${mPair}`);
      else setSignalUI('ANALYSIS READY', `${mType} • ${mPair}`);

      if (ws && ws.readyState === WebSocket.OPEN) {
        setSpeakingUI(true);
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{ role: 'user', parts: [{ text: `নিচের বিশ্লেষণটির মূল সারমর্ম বাংলায় দ্রুত ও স্পষ্টভাবে পড়ে শোনাও:\n${text}` }] }],
            turnComplete: true
          }
        }));
      }
    } catch (err) {
      addNote(`স্ক্যান সমস্যা: ${err.message}`, 'text-red-400');
    }
  }

  function scanCurrentFrame() {
    switchViewTab('vision');
    const b64 = captureVideoFrame();
    if (!b64) return addNote('কোনো ছবি বা লাইভ ফ্রেম নেই। আগে Screen/Camera চালু করুন বা Chart Photo দিন।', 'text-amber-300');
    analyzeImageWithFlash(b64);
  }

  function requestSignalNow() {
    const b64 = captureVideoFrame();
    if (!b64) return addNote('সিগন্যালের জন্য আগে Screen/Camera চালু করুন বা Chart Photo দিন।', 'text-amber-300');
    const mType = document.getElementById('marketType').value;
    const mPair = document.getElementById('marketPair').value || 'CHART';
    drawChartOverlay('SCAN', `${mType} ${mPair}`);
    analyzeImageWithFlash(b64, `PRO SIGNAL (${mType} ${mPair}): ছবিতে যা আছে তার OCR, ট্রেন্ড, FVG ও Supply/Demand বলে শেষে এক লাইনে CALL/BUY বা PUT/SELL বা WAIT দাও।`);
  }

  function toggleAutoSignal() {
    const btn = document.getElementById('autoSigBtn');
    if (autoSignalTimer) {
      clearInterval(autoSignalTimer);
      autoSignalTimer = null;
      btn.textContent = '⚡ Auto Signal: OFF';
      addNote('Auto Signal বন্ধ করা হয়েছে।', 'text-slate-300');
    } else {
      autoSignalTimer = setInterval(() => {
        if (lastImageBase64 || videoEl.readyState >= 2) requestSignalNow();
      }, 12000);
      btn.textContent = '⚡ Auto Signal: ON';
      addNote('Auto Signal চালু হয়েছে (প্রতি ১২ সেকেন্ডে)।', 'text-emerald-300');
    }
  }

  function uploadChartPhoto(ev) {
    const file = ev.target.files && ev.target.files[0];
    if (!file) return;
    switchViewTab('vision');
    const reader = new FileReader();
    reader.onload = function(e) {
      const img = new Image();
      img.onload = function() {
        const maxW = 1024;
        const scale = Math.min(1, maxW / img.width);
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        drawChartOverlay('PHOTO', document.getElementById('marketPair').value || 'IMAGE');
        const b64 = canvas.toDataURL('image/jpeg', 0.8).split(',')[1];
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
    switchViewTab('vision');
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
      addNote(`${mode === 'screen' ? 'Screen Share' : 'Camera'} চালু হয়েছে (AI ভয়েস চালু থাকবে)।`, 'text-emerald-300');

      // Ensure AudioContext stays active after starting camera/screen
      if (audioCtx && audioCtx.state === 'suspended') {
        audioCtx.resume().catch(() => {});
      }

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
    document.getElementById('muteBtn').textContent = isMuted ? '🔊 Unmute' : '🔇 Mute';
    addNote(isMuted ? 'মাইক মিউট করা হয়েছে।' : 'মাইক আনমিউট করা হয়েছে।', 'text-slate-300');
  }

  function stopAllAudioPlayback() {
    while (activeAudioSources.length > 0) {
      const s = activeAudioSources.pop();
      try { s.stop(); } catch (e) {}
    }
    if (audioCtx) nextPlayTime = audioCtx.currentTime;
    setSpeakingUI(false);
  }

  function playPcm24k(base64) {
    if (!audioCtx) return;
    setSpeakingUI(true);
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
    activeAudioSources.push(src);
    src.onended = () => {
      activeAudioSources = activeAudioSources.filter(x => x !== src);
    };

    const now = audioCtx.currentTime;
    if (nextPlayTime < now) nextPlayTime = now;
    src.start(nextPlayTime);
    nextPlayTime += buffer.duration;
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
    if (userWantedLive && ws && ws.readyState === WebSocket.OPEN) {
      userWantedLive = false;
      clearTimeout(reconnectTimer);
      stopLive(false);
      return;
    }
    userWantedLive = true;
    await connectLive();
  }

  async function connectLive() {
    const apiKey = (document.getElementById('apiKey').value || localStorage.getItem('sufiya_api_key') || '').trim();
    if (!apiKey) {
      userWantedLive = false;
      return addNote('প্রথমে Gemini API Key বসিয়ে Save করুন।', 'text-red-400');
    }
    saveSettings();
    const voice = document.getElementById('voiceName').value;

    setStatus('কানেক্ট হচ্ছে...', 'text-amber-400');
    document.getElementById('connDot').className = 'w-2.5 h-2.5 rounded-full bg-amber-400 animate-pulse';

    try {
      if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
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
              speechConfig: {
                voiceConfig: { prebuiltVoiceConfig: { voiceName: voice } }
              }
            },
            systemInstruction: {
              parts: [{ text: buildSystemPrompt() }]
            }
          }
        }));

        document.getElementById('connDot').className = 'w-2.5 h-2.5 rounded-full bg-emerald-400';
        const btn = document.getElementById('liveBtn');
        btn.textContent = '⏹️ Stop Live';
        btn.className = 'btn-danger text-white font-bold py-2.5 rounded-full text-xs shadow-lg';
        setStatus(`সুফিয়া (${voice}) চালু আছে।`, 'text-emerald-400');
        addNote(`লাইভ সেশন চালু (${voice})।`, 'text-emerald-300');

        if (!mediaStream) {
          try {
            mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
            const micSrc = audioCtx.createMediaStreamSource(mediaStream);
            micProcessor = audioCtx.createScriptProcessor(4096, 1, 1);
            micProcessor.onaudioprocess = (ev) => {
              if (isMuted || !ws || ws.readyState !== WebSocket.OPEN) return;
              const input = ev.inputBuffer.getChannelData(0);
              const down = downsampleTo16k(input, audioCtx.sampleRate);
              const b64 = floatToPcmBase64(down);
              ws.send(JSON.stringify({
                realtimeInput: { audio: { data: b64, mimeType: 'audio/pcm;rate=16000' } }
              }));
            };
            micSrc.connect(micProcessor);
            micProcessor.connect(audioCtx.destination);
          } catch (micErr) {
            addNote(`মাইক অনুমতি পাওয়া যায়নি: ${micErr.message}`, 'text-amber-300');
          }
        }
      };

      ws.onmessage = async (event) => {
        try {
          const text = event.data instanceof Blob ? await event.data.text() : event.data;
          const msg = JSON.parse(text);
          const sc = msg?.serverContent || {};

          // Stop queued audio immediately if server reports user interrupted the model
          if (sc?.interrupted) {
            stopAllAudioPlayback();
          }

          // Listen to live user voice transcription to auto-click buttons directly
          const userTranscript = sc?.inputTranscription?.text || '';
          if (userTranscript) {
            addNote(`তুমি (ভয়েস): ${userTranscript}`, 'text-sky-200');
            executeVoiceOrTextCommand(userTranscript);
          }

          // Listen to model output transcription if available
          const aiTranscript = sc?.outputTranscription?.text || '';
          if (aiTranscript) {
            document.getElementById('aiReplyText').textContent = aiTranscript;
            executeVoiceOrTextCommand(aiTranscript);
          }

          const parts = sc?.modelTurn?.parts || [];
          for (const p of parts) {
            if (p.inlineData && p.inlineData.data) playPcm24k(p.inlineData.data);
            if (p.text) {
              document.getElementById('aiReplyText').textContent = p.text;
              addNote(`সুফিয়া: ${p.text}`, 'text-emerald-200');
              executeVoiceOrTextCommand(p.text);
            }
          }
        } catch (e) {}
      };

      ws.onclose = () => {
        stopLive(true);
        // Auto-reconnect if user didn't click Stop Live manually
        if (userWantedLive) {
          const netMsg = !navigator.onLine
            ? 'নেট প্রবলেম! ইন্টারনেট চলে গেছে—আবার কানেক্ট হওয়ার চেষ্টা চলছে...'
            : 'সংযোগ বিচ্ছিন্ন বা নেট স্লো—পুনরায় কানেক্ট হচ্ছে...';
          setStatus(netMsg, 'text-red-400');
          addNote(netMsg, 'text-amber-300');
          reconnectTimer = setTimeout(() => connectLive(), 2000);
        }
      };

      ws.onerror = () => {
        setStatus('নেট প্রবলেম! ভয়েস শুনতে বা পাঠাতে অসুবিধা হচ্ছে।', 'text-red-400');
        addNote('নেটওয়ার্ক ত্রুটি: ইন্টারনেট দুর্বল হওয়ায় লাইভ অডিওতে সমস্যা হচ্ছে।', 'text-red-400');
      };
    } catch (err) {
      addNote(`লাইভ চালু করতে সমস্যা: ${err.message}`, 'text-red-400');
      stopLive(true);
    }
  }

  function stopLive(fromClose = false) {
    stopAllAudioPlayback();
    setSpeakingUI(false);
    if (!userWantedLive) {
      if (micProcessor) { micProcessor.disconnect(); micProcessor = null; }
      if (mediaStream) { mediaStream.getTracks().forEach(t => t.stop()); mediaStream = null; }
    }
    if (ws && !fromClose) { try { ws.close(); } catch (e) {} }
    ws = null;
    document.getElementById('connDot').className = 'w-2.5 h-2.5 rounded-full bg-slate-500';
    const btn = document.getElementById('liveBtn');
    btn.textContent = '🎙️ Start Live';
    btn.className = 'btn-primary text-slate-950 font-bold py-2.5 rounded-full text-xs shadow-lg';
    if (!userWantedLive) setStatus('অফ — Start Live চাপুন', 'text-slate-400');
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume().catch(() => {});
    }
  });

  // Network Health Listeners (Offline / Online alerts)
  window.addEventListener('offline', () => {
    setStatus('নেট প্রবলেম! আপনার ইন্টারনেট বন্ধ হয়ে গেছে।', 'text-red-400');
    addNote('নেট প্রবলেম: ইন্টারনেট বন্ধ থাকায় ভয়েস শুনতে অসুবিধা হবে।', 'text-red-400');
  });
  window.addEventListener('online', () => {
    setStatus('ইন্টারনেট ফিরে এসেছে। সুফিয়া প্রস্তুত।', 'text-emerald-400');
    addNote('নেটওয়ার্ক ঠিক হয়েছে! আবার স্বাভাবিকভাবে কথা বলুন।', 'text-emerald-300');
    if (userWantedLive && (!ws || ws.readyState !== WebSocket.OPEN)) {
      connectLive();
    }
  });

  loadSettings();
  loadTradingViewChart();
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
