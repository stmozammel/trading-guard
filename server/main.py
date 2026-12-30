
import os
import json
import time
from typing import Dict, Any, List
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Trading Guard + Live AI Coach")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Simple in-memory guard state
GUARD_STATE: Dict[str, Any] = {
    "pin": "1234",
    "locked": False,
    "max_trades": 5,
    "max_loss_pct": -3.0,
    "max_consec_losses": 2,
    "trades_today": 0,
    "pnl_pct": 0.0,
    "consec_losses": 0,
    "history": [],
    "last_reset": time.strftime("%Y-%m-%d"),
}


def check_reset():
    today = time.strftime("%Y-%m-%d")
    if GUARD_STATE["last_reset"] != today:
        GUARD_STATE["trades_today"] = 0
        GUARD_STATE["pnl_pct"] = 0.0
        GUARD_STATE["consec_losses"] = 0
        GUARD_STATE["history"] = []
        GUARD_STATE["locked"] = False
        GUARD_STATE["last_reset"] = today


@app.get("/", response_class=HTMLResponse)
async def home():
    return HTMLResponse(
        content="""
        <!DOCTYPE html>
        <html lang="bn">
        <head>
          <meta charset="UTF-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1.0" />
          <title>Trading Guard</title>
          <script src="https://cdn.tailwindcss.com"></script>
        </head>
        <body class="bg-slate-950 text-slate-100 min-h-screen flex items-center justify-center p-4">
          <div class="max-w-md w-full bg-slate-900 border border-slate-800 rounded-2xl p-6 text-center space-y-4">
            <h1 class="text-2xl font-bold text-emerald-400">Trading Guard + সুফিয়া AI</h1>
            <p class="text-slate-300 text-sm">লাইভ চার্ট কোচ, স্ক্রিন শেয়ার এবং ডিসিপ্লিন গার্ড একসাথে।</p>
            <a href="/coach" class="inline-block w-full py-3 rounded-xl bg-emerald-500 hover:bg-emerald-600 text-slate-950 font-bold">
              Open Live AI Coach (/coach)
            </a>
          </div>
        </body>
        </html>
        """
    )


@app.get("/api/guard/status")
async def guard_status():
    check_reset()
    blocked = (
        GUARD_STATE["locked"]
        or GUARD_STATE["trades_today"] >= GUARD_STATE["max_trades"]
        or GUARD_STATE["pnl_pct"] <= GUARD_STATE["max_loss_pct"]
        or GUARD_STATE["consec_losses"] >= GUARD_STATE["max_consec_losses"]
    )
    return JSONResponse(
        {
            "ok": True,
            "blocked": blocked,
            "locked": GUARD_STATE["locked"],
            "trades_today": GUARD_STATE["trades_today"],
            "max_trades": GUARD_STATE["max_trades"],
            "pnl_pct": round(GUARD_STATE["pnl_pct"], 2),
            "max_loss_pct": GUARD_STATE["max_loss_pct"],
            "consec_losses": GUARD_STATE["consec_losses"],
            "max_consec_losses": GUARD_STATE["max_consec_losses"],
            "history": GUARD_STATE["history"][-10:],
        }
    )


@app.post("/api/guard/log")
async def guard_log(req: Request):
    check_reset()
    data = await req.json()
    try:
        pnl = float(data.get("pnl_pct", 0.0))
    except Exception:
        pnl = 0.0
    note = str(data.get("note", ""))

    GUARD_STATE["trades_today"] += 1
    GUARD_STATE["pnl_pct"] += pnl
    if pnl < 0:
        GUARD_STATE["consec_losses"] += 1
    else:
        GUARD_STATE["consec_losses"] = 0

    GUARD_STATE["history"].append(
        {
            "time": time.strftime("%H:%M:%S"),
            "pnl_pct": pnl,
            "note": note,
        }
    )
    return await guard_status()


@app.post("/api/guard/lock")
async def guard_lock(req: Request):
    data = await req.json()
    action = data.get("action", "lock")
    pin = str(data.get("pin", ""))
    if action == "unlock":
        if pin != GUARD_STATE["pin"]:
            return JSONResponse({"ok": False, "error": "ভুল PIN!"}, status_code=403)
        GUARD_STATE["locked"] = False
    else:
        GUARD_STATE["locked"] = True
    return await guard_status()


COACH_HTML = r"""<!DOCTYPE html>
<html lang="bn">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <title>Live AI — সুফিয়া v3</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #070b14; color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; }
    .glass { background: rgba(15, 23, 42, 0.85); border: 1px solid rgba(51, 65, 85, 0.65); }
    .btn-press:active { transform: scale(0.97); }
  </style>
</head>
<body class="min-h-screen p-3 pb-10">
  <div class="max-w-lg mx-auto space-y-3">

    <!-- Top Header -->
    <div class="glass rounded-2xl p-3 flex items-center justify-between">
      <a href="/" class="px-3 py-1.5 rounded-xl bg-slate-800 text-xs font-semibold text-slate-200">← Back</a>
      <div class="text-center">
        <div class="flex items-center justify-center gap-1.5 font-bold text-sm">
          <span id="connDot" class="w-2.5 h-2.5 rounded-full bg-slate-500"></span>
          <span>Live AI — সুফিয়া v3</span>
        </div>
        <div id="statusText" class="text-[11px] text-slate-400">অফ — Start Live চাপুন</div>
      </div>
      <div id="guardBadge" class="px-2.5 py-1 rounded-xl bg-slate-800 text-[11px] font-bold text-emerald-400">Guard: ...</div>
    </div>

    <!-- API Key + Voice + Market Config -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="flex gap-2">
        <input id="apiKeyInput" type="password" placeholder="Gemini API Key দিন..." class="flex-1 min-w-0 bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-100" />
        <select id="voiceSelect" class="bg-slate-950 border border-slate-700 rounded-xl px-2 py-2 text-xs text-slate-100">
          <option value="Kore">Kore</option>
          <option value="Aoede">Aoede</option>
          <option value="Puck">Puck</option>
          <option value="Charon">Charon</option>
          <option value="Fenrir">Fenrir</option>
        </select>
        <button onclick="saveSettings()" class="px-3 py-2 rounded-xl bg-sky-500 hover:bg-sky-600 text-slate-950 font-bold text-xs btn-press">Save</button>
      </div>
      <div class="flex gap-2">
        <select id="personaSelect" class="flex-1 min-w-0 bg-slate-950 border border-slate-700 rounded-xl px-2 py-2 text-xs">
          <option value="coach">🎯 Calm Coach</option>
          <option value="strict">🔥 Strict Mentor</option>
          <option value="pro">⚡ Fast Pro Scalper</option>
        </select>
        <select id="marketType" class="flex-1 min-w-0 bg-slate-950 border border-slate-700 rounded-xl px-2 py-2 text-xs">
          <option value="Binary">Binary</option>
          <option value="OTC">OTC</option>
          <option value="Forex">Forex</option>
          <option value="Gold">Gold</option>
          <option value="Crypto">Crypto</option>
        </select>
        <input id="marketPair" value="EURUSD" class="w-24 bg-slate-950 border border-slate-700 rounded-xl px-2 py-2 text-xs uppercase text-center" />
      </div>
      <div class="flex gap-2">
        <input id="pnlInput" type="number" step="0.1" placeholder="PnL % (e.g. -0.5 or 1.0)" class="flex-1 bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs" />
        <button onclick="logTrade()" class="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold btn-press">+ Log Trade</button>
      </div>
    </div>

    <!-- Video / Chart Preview -->
    <div class="glass rounded-2xl p-3 space-y-3">
      <div class="relative w-full aspect-video bg-slate-950 rounded-xl overflow-hidden border border-slate-800 flex items-center justify-center">
        <video id="previewVideo" autoplay playsinline muted class="w-full h-full object-contain hidden"></video>
        <canvas id="overlayCanvas" class="w-full h-full object-contain hidden"></canvas>
        <div id="previewPlaceholder" class="text-center p-4 space-y-1">
          <div class="text-emerald-400 font-bold text-sm">Binary Pro + All-Market Live Coach</div>
          <div class="text-[11px] text-slate-400">মোবাইল ব্রাউজারে Screen Share ব্লক হলে 📸 Chart Photo ব্যবহার করুন</div>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-center gap-2">
        <button id="liveBtn" onclick="toggleLive()" class="px-5 py-2.5 rounded-full bg-emerald-500 hover:bg-emerald-600 text-slate-950 font-bold text-sm btn-press">🎙️ Start Live</button>
        <button onclick="toggleVision('screen')" class="px-4 py-2.5 rounded-full bg-indigo-500 hover:bg-indigo-600 text-white font-semibold text-xs btn-press">🖥️ Screen</button>
        <button onclick="toggleVision('camera')" class="px-4 py-2.5 rounded-full bg-slate-700 hover:bg-slate-600 text-white font-semibold text-xs btn-press">📷 Camera</button>
        <label class="px-4 py-2.5 rounded-full bg-slate-800 hover:bg-slate-700 text-slate-100 font-semibold text-xs cursor-pointer btn-press">
          📸 Chart Photo
          <input type="file" accept="image/*" class="hidden" onchange="uploadChartPhoto(event)" />
        </label>
        <button id="muteBtn" onclick="toggleMute()" class="px-4 py-2.5 rounded-full bg-slate-800 text-slate-300 font-semibold text-xs btn-press">🔇 Mute</button>
      </div>
      <div id="miniStatus" class="text-center text-xs text-emerald-400 font-medium">প্রস্তুত</div>
    </div>

    <!-- Signal Controls -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="flex flex-wrap gap-2">
        <button onclick="quickAsk('Binary 1m এক্সপায়ারির জন্য বেস্ট এন্ট্রি রুল বলো।')" class="px-3 py-1.5 rounded-full bg-slate-800 text-[11px] text-emerald-300">Binary Expiry</button>
        <button onclick="quickAsk('OTC মার্কেটের প্রধান ট্র্যাপগুলো সংক্ষেপে বলো।')" class="px-3 py-1.5 rounded-full bg-slate-800 text-[11px] text-amber-300">OTC Trap</button>
        <button id="autoSigBtn" onclick="toggleAutoSignal()" class="px-3 py-1.5 rounded-full bg-indigo-600 text-[11px] font-semibold">⚡ Auto Signal: OFF</button>
        <button onclick="requestSignalNow()" class="px-3 py-1.5 rounded-full bg-emerald-600 text-[11px] font-bold">📡 Signal Now</button>
      </div>

      <div class="flex items-center gap-3 bg-slate-950 border border-slate-800 rounded-xl p-2.5">
        <div id="sigBadge" class="px-3 py-1.5 rounded-lg bg-slate-800 text-amber-300 font-bold text-xs shrink-0">WAIT / NO-TRADE</div>
        <div id="sigSub" class="text-xs text-slate-400 truncate">চার্ট ছবি বা লাইভ ফ্রেম দিলে অটো সিগন্যাল...</div>
      </div>

      <div class="bg-slate-950 border border-slate-800 rounded-xl p-3 space-y-1">
        <div class="text-[10px] font-bold text-emerald-400 tracking-wider uppercase">Live Transcript / Signal</div>
        <div id="aiReplyText" class="text-xs text-slate-200 leading-relaxed min-h-[42px]">এখনো কোনো সিগন্যাল বা উত্তর আসেনি।</div>
      </div>

      <div id="notesBox" class="bg-slate-950 border border-slate-800 rounded-xl p-2.5 max-h-40 overflow-y-auto space-y-1 text-[11px] text-slate-400"></div>
    </div>

  </div>

  <script>
    let ws = null;
    let isLive = false;
    let isMuted = false;
    let autoSignalOn = false;
    let visionStream = null;
    let visionMode = null;
    let frameTimer = null;
    let audioCtx = null;
    let micStream = null;
    let micProcessor = null;
    let playTime = 0;
    let guardData = { blocked: false, trades_today: 0, pnl_pct: 0, consec_losses: 0 };

    const getAIName = () => 'সুফিয়া';

    function loadSettings() {
      const k = localStorage.getItem('gemini_api_key') || '';
      const v = localStorage.getItem('gemini_voice') || 'Kore';
      document.getElementById('apiKeyInput').value = k;
      document.getElementById('voiceSelect').value = v;
    }

    function saveSettings() {
      const k = document.getElementById('apiKeyInput').value.trim();
      const v = document.getElementById('voiceSelect').value;
      localStorage.setItem('gemini_api_key', k);
      localStorage.setItem('gemini_voice', v);
      setStatus('সেটিংস সেভ হয়েছে!', 'text-emerald-400');
      addNote('API Key ও Voice সেভ করা হয়েছে।', 'text-emerald-300');
    }

    function setStatus(txt, cls = 'text-slate-400') {
      document.getElementById('statusText').textContent = txt;
      const ms = document.getElementById('miniStatus');
      ms.textContent = txt;
      ms.className = `text-center text-xs font-medium ${cls}`;
    }

    function addNote(txt, cls = 'text-slate-400') {
      const box = document.getElementById('notesBox');
      const div = document.createElement('div');
      div.className = cls;
      const t = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
      div.textContent = `[${t}] ${txt}`;
      box.prepend(div);
    }

    async function refreshGuard() {
      try {
        const res = await fetch('/api/guard/status');
        guardData = await res.json();
        const badge = document.getElementById('guardBadge');
        if (guardData.blocked) {
          badge.textContent = 'Guard: LOCKED';
          badge.className = 'px-2.5 py-1 rounded-xl bg-rose-950 text-[11px] font-bold text-rose-400';
        } else {
          badge.textContent = `Guard: OK (${guardData.trades_today}/${guardData.max_trades})`;
          badge.className = 'px-2.5 py-1 rounded-xl bg-slate-800 text-[11px] font-bold text-emerald-400';
        }
      } catch (e) {
        document.getElementById('guardBadge').textContent = 'Guard: ERR';
      }
    }

    async function logTrade() {
      const val = parseFloat(document.getElementById('pnlInput').value);
      if (isNaN(val)) return;
      try {
        await fetch('/api/guard/log', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ pnl_pct: val, note: document.getElementById('marketPair').value })
        });
        document.getElementById('pnlInput').value = '';
        await refreshGuard();
        addNote(`ট্রেড লগ হয়েছে: ${val}%`, val >= 0 ? 'text-emerald-300' : 'text-rose-300');
      } catch (e) {
        addNote('ট্রেড লগ করতে সমস্যা হয়েছে।', 'text-rose-400');
      }
    }

    function buildSystemPrompt() {
      const mType = document.getElementById('marketType').value;
      const mPair = document.getElementById('marketPair').value || 'EURUSD';
      const guardSummary = `blocked=${guardData.blocked}, trades=${guardData.trades_today}, pnl=${guardData.pnl_pct}%, consecLoss=${guardData.consec_losses}`;
      return `You are ${getAIName()}, an elite Bengali live trading coach and general visual assistant for SK Trader 99.
Speak natural, crisp, fast Bengali.
Pro Trading Knowledge:
- Binary Options, OTC traps, Forex, Gold (XAUUSD), Crypto.
- Smart Money Concepts: Fair Value Gap (FVG), Order Block (OB), Liquidity Sweep, Break of Structure (BOS), CHoCH.
- Price Action: Candlestick rejections, pin bars, engulfing, Supply & Demand zones, Support/Resistance.
- Market Trend: Uptrend (HH/HL), Downtrend (LH/LL), Ranging/Consolidation.
- Indicators: EMA 9/21/50, RSI divergence, Bollinger Bands, MACD.
- General Vision: If the user shows a hand, person, or everyday object instead of a chart, describe clearly what you see!

CRITICAL SPEED & ACCURACY RULES:
- Reply INSTANTLY and SHORT (1-2 crisp sentences max, zero filler).
- ANTI-HALLUCINATION RULE: NEVER guess or invent a pair name, trend, or CALL/PUT signal if you did NOT receive a clear image or scan result!
- Active Market: ${mType} | Asset: ${mPair} | Guard Status: ${guardSummary}.`;
    }

    function setSignalUI(badgeTxt, subTxt) {
      document.getElementById('sigBadge').textContent = badgeTxt;
      document.getElementById('sigSub').textContent = subTxt;
    }

    function drawChartOverlay(tag, label) {
      const canvas = document.getElementById('overlayCanvas');
      if (!canvas || canvas.classList.contains('hidden')) return;
      const ctx = canvas.getContext('2d');
      ctx.save();
      ctx.fillStyle = 'rgba(0,0,0,0.6)';
      ctx.fillRect(8, 8, 170, 26);
      ctx.fillStyle = '#34d399';
      ctx.font = 'bold 12px sans-serif';
      ctx.fillText(`${tag} • ${label}`, 16, 25);
      ctx.restore();
    }

    function captureCurrentFrame(maxW = 960, quality = 0.72) {
      const video = document.getElementById('previewVideo');
      const canvas = document.getElementById('overlayCanvas');
      let src = null, w = 0, h = 0;

      if (video && !video.classList.contains('hidden') && video.videoWidth > 0) {
        src = video; w = video.videoWidth; h = video.videoHeight;
      } else if (canvas && !canvas.classList.contains('hidden') && canvas.width > 0) {
        src = canvas; w = canvas.width; h = canvas.height;
      }
      if (!src) return null;

      const scale = Math.min(1, maxW / w);
      const cw = Math.round(w * scale);
      const ch = Math.round(h * scale);
      const tmp = document.createElement('canvas');
      tmp.width = cw; tmp.height = ch;
      const ctx = tmp.getContext('2d');
      ctx.drawImage(src, 0, 0, cw, ch);
      return tmp.toDataURL('image/jpeg', quality).split(',')[1];
    }

    async function analyzeImageWithFlash(base64, customPrompt = '') {
      const apiKey = document.getElementById('apiKeyInput').value.trim();
      if (!apiKey) {
        setStatus('আগে Gemini API Key দিয়ে Save করুন!', 'text-rose-400');
        return;
      }
      const mType = document.getElementById('marketType').value;
      const mPair = document.getElementById('marketPair').value || 'EURUSD';
      const prompt = customPrompt || `ছবিটি ভালোভাবে দেখে বাংলায় ১-২ লাইনে স্পষ্ট বলো কী আছে। যদি এটি ট্রেডিং চার্ট (${mType} ${mPair}) হয়, তবে মার্কেট ট্রেন্ড, প্রাইস অ্যাকশন, Fair Value Gap (FVG), সাপ্লাই-ডিমান্ড জোন এবং সংক্ষেপে CALL/PUT/BUY/SELL/WAIT বলো। আর যদি মানুষ, হাত বা অন্য কোনো বস্তু হয়, তবে সরাসরি সেটা বর্ণনা করো।`;

      setStatus(`${getAIName()} স্ক্রিনশট/ছবি স্ক্যান করছে...`, 'text-sky-400');
      addNote('ছবি স্ক্যান করা হচ্ছে...', 'text-sky-300');

      try {
        const res = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key=${encodeURIComponent(apiKey)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            contents: [{
              parts: [
                { text: prompt },
                { inline_data: { mime_type: 'image/jpeg', data: base64 } }
              ]
            }]
          })
        });
        const data = await res.json();
        if (data.error) {
          addNote(`স্ক্যান এরর: ${data.error.message}`, 'text-rose-400');
          setStatus('স্ক্যান এরর হয়েছে!', 'text-rose-400');
          return;
        }
        const text = data?.candidates?.[0]?.content?.parts?.[0]?.text || 'কিছু বোঝা যায়নি।';
        document.getElementById('aiReplyText').textContent = text;
        addNote(`স্ক্যান রেজাল্ট: ${text}`, 'text-emerald-300');
        setStatus(`${getAIName()} স্ক্যান শেষ করেছে।`, 'text-emerald-400');

        const upper = text.toUpperCase();
        if (upper.includes('CALL') || upper.includes('BUY')) {
          setSignalUI('CALL / BUY', text.slice(0, 70));
        } else if (upper.includes('PUT') || upper.includes('SELL')) {
          setSignalUI('PUT / SELL', text.slice(0, 70));
        } else {
          setSignalUI('SCAN DONE', text.slice(0, 70));
        }

        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({
            clientContent: {
              turns: [{ role: 'user', parts: [{ text: `এসকে ট্রেডার 99-কে শুধু নিচের বিশ্লেষণটি সরাসরি বাংলায় পড়ে শোনাও। কোনো বাড়তি কথা বলবে না:\n${text}` }] }],
              turnComplete: true
            }
          }));
        } else {
          setStatus('স্ক্যান শেষ! ভয়েসে শুনতে চাইলে Start Live চালু রাখুন।', 'text-emerald-400');
        }
      } catch (err) {
        addNote(`নেটওয়ার্ক এরর: ${err.message}`, 'text-rose-400');
        setStatus('নেটওয়ার্ক এরর!', 'text-rose-400');
      }
    }

    async function uploadChartPhoto(ev) {
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const img = new Image();
        img.onload = async () => {
          const maxW = 960;
          const scale = Math.min(1, maxW / img.width);
          const cw = Math.round(img.width * scale);
          const ch = Math.round(img.height * scale);

          const canvas = document.getElementById('overlayCanvas');
          canvas.width = cw;
          canvas.height = ch;
          const ctx = canvas.getContext('2d');
          ctx.drawImage(img, 0, 0, cw, ch);

          document.getElementById('previewPlaceholder').classList.add('hidden');
          document.getElementById('previewVideo').classList.add('hidden');
          canvas.classList.remove('hidden');

          const base64 = canvas.toDataURL('image/jpeg', 0.72).split(',')[1];
          drawChartOverlay('PHOTO', document.getElementById('marketPair').value || 'IMAGE');
          await analyzeImageWithFlash(base64);
        };
        img.src = reader.result;
      };
      reader.readAsDataURL(file);
    }

    async function requestSignalNow() {
      const frame = captureCurrentFrame(960, 0.72);
      if (!frame) {
        setStatus('আগে Chart Photo দিন বা Screen/Camera চালু করুন!', 'text-amber-400');
        return;
      }
      await analyzeImageWithFlash(frame);
    }

    function toggleAutoSignal() {
      autoSignalOn = !autoSignalOn;
      document.getElementById('autoSigBtn').textContent = `⚡ Auto Signal: ${autoSignalOn ? 'ON' : 'OFF'}`;
      addNote(`Auto Signal ${autoSignalOn ? 'চালু' : 'বন্ধ'} করা হয়েছে।`, 'text-indigo-300');
    }

    function quickAsk(txt) {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{ role: 'user', parts: [{ text: txt }] }],
            turnComplete: true
          }
        }));
      } else {
        setStatus('আগে Start Live চালু করুন!', 'text-amber-400');
      }
    }

    function stopVision() {
      if (frameTimer) { clearInterval(frameTimer); frameTimer = null; }
      if (visionStream) {
        visionStream.getTracks().forEach(t => t.stop());
        visionStream = null;
      }
      visionMode = null;
    }

    async function toggleVision(mode) {
      if (visionMode === mode) {
        stopVision();
        document.getElementById('previewVideo').classList.add('hidden');
        document.getElementById('previewPlaceholder').classList.remove('hidden');
        setStatus('ভিডিও বন্ধ করা হয়েছে।');
        return;
      }
      stopVision();
      try {
        if (mode === 'screen') {
          if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
            setStatus('এই মোবাইল ব্রাউজারে Screen Share সাপোর্ট নেই—Chart Photo ব্যবহার করুন।', 'text-amber-400');
            return;
          }
          visionStream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
        } else {
          visionStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false });
        }
        visionMode = mode;
        const video = document.getElementById('previewVideo');
        video.srcObject = visionStream;
        document.getElementById('previewPlaceholder').classList.add('hidden');
        document.getElementById('overlayCanvas').classList.add('hidden');
        video.classList.remove('hidden');
        setStatus(`${mode === 'screen' ? 'Screen Share' : 'Camera'} চালু হয়েছে।`, 'text-emerald-400');

        frameTimer = setInterval(() => {
          if (!ws || ws.readyState !== WebSocket.OPEN) return;
          const b64 = captureCurrentFrame(960, 0.72);
          if (b64) {
            ws.send(JSON.stringify({ realtimeInput: { video: { data: b64, mimeType: 'image/jpeg' } } }));
          }
        }, 4000);
      } catch (e) {
        setStatus('Screen/Camera পারমিশন পাওয়া যায়নি।', 'text-rose-400');
        addNote(`Vision Error: ${e.message}`, 'text-rose-400');
      }
    }

    function toggleMute() {
      isMuted = !isMuted;
      document.getElementById('muteBtn').textContent = isMuted ? '🔇 Muted' : '🔊 Mic ON';
    }

    function pcmToBase64(float32Arr) {
      const len = float32Arr.length;
      const int16 = new Int16Array(len);
      for (let i = 0; i < len; i++) {
        const s = Math.max(-1, Math.min(1, float32Arr[i]));
        int16[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
      }
      const bytes = new Uint8Array(int16.buffer);
      let bin = '';
      for (let i = 0; i < bytes.byteLength; i++) bin += String.fromCharCode(bytes[i]);
      return btoa(bin);
    }

    function playPcm24k(base64) {
      if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
      if (audioCtx.state === 'suspended') audioCtx.resume();
      const bin = atob(base64);
      const len = bin.length;
      const bytes = new Uint8Array(len);
      for (let i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
      const int16 = new Int16Array(bytes.buffer);
      const float32 = new Float32Array(int16.length);
      for (let i = 0; i < int16.length; i++) float32[i] = int16[i] / 32768;
      const buf = audioCtx.createBuffer(1, float32.length, 24000);
      buf.getChannelData(0).set(float32);
      const src = audioCtx.createBufferSource();
      src.buffer = buf;
      src.connect(audioCtx.destination);
      const now = audioCtx.currentTime;
      if (playTime < now) playTime = now;
      src.start(playTime);
      playTime += buf.duration;
    }

    async function toggleLive() {
      if (isLive) {
        stopLive();
        return;
      }
      const apiKey = document.getElementById('apiKeyInput').value.trim();
      if (!apiKey) {
        setStatus('আগে Gemini API Key দিন!', 'text-rose-400');
        return;
      }
      const voice = document.getElementById('voiceSelect').value;
      const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey)}`;

      setStatus('কানেক্ট হচ্ছে...', 'text-sky-400');
      ws = new WebSocket(url);

      ws.onopen = async () => {
        isLive = true;
        document.getElementById('liveBtn').textContent = '⏹️ Stop Live';
        document.getElementById('liveBtn').className = 'px-5 py-2.5 rounded-full bg-rose-500 hover:bg-rose-600 text-white font-bold text-sm btn-press';
        document.getElementById('connDot').className = 'w-2.5 h-2.5 rounded-full bg-emerald-400';
        setStatus(`${getAIName()} (${voice}) কানেক্ট হয়েছে।`, 'text-emerald-400');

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

        try {
          if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
          micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
          const src = audioCtx.createMediaStreamSource(micStream);
          micProcessor = audioCtx.createScriptProcessor(4096, 1, 1);
          micProcessor.onaudioprocess = (e) => {
            if (!isLive || isMuted || !ws || ws.readyState !== WebSocket.OPEN) return;
            const input = e.inputBuffer.getChannelData(0);
            ws.send(JSON.stringify({ realtimeInput: { audio: { data: pcmToBase64(input), mimeType: 'audio/pcm;rate=16000' } } }));
          };
          src.connect(micProcessor);
          micProcessor.connect(audioCtx.destination);
        } catch (err) {
          addNote('মাইক্রোফোন পারমিশন পাওয়া যায়নি।', 'text-amber-400');
        }
      };

      ws.onmessage = async (ev) => {
        let txt = ev.data;
        if (txt instanceof Blob) txt = await txt.text();
        try {
          const msg = JSON.parse(txt);
          const parts = msg?.serverContent?.modelTurn?.parts || [];
          for (const p of parts) {
            if (p.inlineData && p.inlineData.data) playPcm24k(p.inlineData.data);
            if (p.text) {
              document.getElementById('aiReplyText').textContent = p.text;
              addNote(`${getAIName()}: ${p.text}`, 'text-slate-200');
            }
          }
        } catch (e) {}
      };

      ws.onclose = () => stopLive();
      ws.onerror = () => setStatus('WebSocket এরর হয়েছে।', 'text-rose-400');
    }

    function stopLive() {
      isLive = false;
      if (ws) { try { ws.close(); } catch (e) {} ws = null; }
      if (micProcessor) { try { micProcessor.disconnect(); } catch (e) {} micProcessor = null; }
      if (micStream) { micStream.getTracks().forEach(t => t.stop()); micStream = null; }
      document.getElementById('liveBtn').textContent = '🎙️ Start Live';
      document.getElementById('liveBtn').className = 'px-5 py-2.5 rounded-full bg-emerald-500 hover:bg-emerald-600 text-slate-950 font-bold text-sm btn-press';
      document.getElementById('connDot').className = 'w-2.5 h-2.5 rounded-full bg-slate-500';
      setStatus('অফ — Start Live চাপুন', 'text-slate-400');
    }

    loadSettings();
    refreshGuard();
    setInterval(refreshGuard, 15000);
  </script>
</body>
</html>
"""


@app.get("/coach", response_class=HTMLResponse)
async def coach():
    return HTMLResponse(content=COACH_HTML)
