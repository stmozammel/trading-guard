
import os
import json
import time
import asyncio
import datetime
from typing import Optional
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
import httpx

app = FastAPI(title="Trading Guard + সুফিয়া v2")

# =========================================================
# ১. Trading Guard স্টেট ও সেটিংস
# =========================================================
GUARD_FILE = "guard_state.json"

def load_guard_state():
    today = datetime.date.today().isoformat()
    default_state = {
        "date": today,
        "trades_today": 0,
        "max_trades": 5,
        "pnl_pct": 0.0,
        "max_loss_pct": -3.0,
        "consecutive_losses": 0,
        "max_consecutive_losses": 3,
        "blocked": False,
        "block_reason": "",
        "history": [],
        "pin": "1234"
    }
    if os.path.exists(GUARD_FILE):
        try:
            with open(GUARD_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if data.get("date") != today:
                    data["date"] = today
                    data["trades_today"] = 0
                    data["pnl_pct"] = 0.0
                    data["consecutive_losses"] = 0
                    data["blocked"] = False
                    data["block_reason"] = ""
                    data["history"] = []
                return {**default_state, **data}
        except Exception:
            pass
    return default_state

def save_guard_state(state):
    try:
        with open(GUARD_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

guard_state = load_guard_state()

@app.get("/api/status")
async def api_status():
    global guard_state
    guard_state = load_guard_state()
    return JSONResponse({
        "ok": True,
        "date": guard_state["date"],
        "trades_today": guard_state["trades_today"],
        "max_trades": guard_state["max_trades"],
        "pnl_pct": round(guard_state["pnl_pct"], 2),
        "consecutive_losses": guard_state["consecutive_losses"],
        "blocked": guard_state["blocked"],
        "block_reason": guard_state["block_reason"],
        "history": guard_state["history"][-10:]
    })

@app.post("/api/log_trade")
async def api_log_trade(request: Request):
    global guard_state
    guard_state = load_guard_state()
    body = await request.json()
    try:
        pnl = float(body.get("pnl_pct", 0.0))
    except Exception:
        return JSONResponse({"ok": False, "error": "সঠিক PnL সংখ্যা দিন"}, status_code=400)

    pair = str(body.get("pair", "EURUSD")).upper()
    guard_state["trades_today"] += 1
    guard_state["pnl_pct"] += pnl
    if pnl < 0:
        guard_state["consecutive_losses"] += 1
    else:
        guard_state["consecutive_losses"] = 0

    guard_state["history"].append({
        "time": datetime.datetime.now().strftime("%H:%M:%S"),
        "pair": pair,
        "pnl_pct": pnl
    })

    if guard_state["trades_today"] >= guard_state["max_trades"]:
        guard_state["blocked"] = True
        guard_state["block_reason"] = f"আজকের সর্বোচ্চ {guard_state['max_trades']}টি ট্রেড পূর্ণ হয়েছে।"
    elif guard_state["pnl_pct"] <= guard_state["max_loss_pct"]:
        guard_state["blocked"] = True
        guard_state["block_reason"] = f"দৈনিক লস লিমিট ({guard_state['max_loss_pct']}%) অতিক্রম করেছে।"
    elif guard_state["consecutive_losses"] >= guard_state["max_consecutive_losses"]:
        guard_state["blocked"] = True
        guard_state["block_reason"] = f"টানা {guard_state['max_consecutive_losses']}টি লস হয়েছে—বিরতি নিন।"

    save_guard_state(guard_state)
    return JSONResponse({"ok": True, "state": guard_state})

@app.post("/api/unlock")
async def api_unlock(request: Request):
    global guard_state
    body = await request.json()
    pin = str(body.get("pin", ""))
    if pin == guard_state.get("pin", "1234"):
        guard_state["blocked"] = False
        guard_state["block_reason"] = ""
        save_guard_state(guard_state)
        return JSONResponse({"ok": True, "message": "গার্ড আনলক হয়েছে"})
    return JSONResponse({"ok": False, "error": "ভুল পিন"}, status_code=403)

@app.post("/api/reset_day")
async def api_reset_day():
    global guard_state
    today = datetime.date.today().isoformat()
    guard_state["date"] = today
    guard_state["trades_today"] = 0
    guard_state["pnl_pct"] = 0.0
    guard_state["consecutive_losses"] = 0
    guard_state["blocked"] = False
    guard_state["block_reason"] = ""
    guard_state["history"] = []
    save_guard_state(guard_state)
    return JSONResponse({"ok": True, "message": "নতুন দিনের হিসাব রিসেট হয়েছে"})

# =========================================================
# ২. ছবি/চার্ট বিশ্লেষণ API (ব্যাকআপ মডেল ও রিট্রাইসহ)
# =========================================================
@app.post("/api/analyze_image")
async def api_analyze_image(request: Request):
    body = await request.json()
    api_key = body.get("api_key", "").strip()
    image_b64 = body.get("image", "").strip()
    prompt_text = body.get("prompt", "").strip()
    pair = body.get("pair", "EURUSD")

    if not api_key:
        return JSONResponse({"ok": False, "error": "Gemini API Key সেভ করুন!"}, status_code=400)
    if not image_b64:
        return JSONResponse({"ok": False, "error": "কোনো ছবি পাওয়া যায়নি!"}, status_code=400)

    if "," in image_b64:
        image_b64 = image_b64.split(",", 1)[1]

    system_instruction = (
        "তুমি সুফিয়া v2 (v2/153) — একজন দক্ষ, বন্ধুসুলভ বাংলায় কথা বলা AI ট্রেডিং কোচ ও অল-ভিশন অ্যাসিস্ট্যান্ট। "
        "ANTI-HALLUCINATION RULE: ছবিতে যা স্পষ্টভাবে দেখবে শুধু তাই বলবে। "
        "১) ছবিতে যদি মানুষ, হাত, মুখ বা অন্য কোনো বস্তু থাকে তবে সরাসরি সেটি বর্ণনা করো। "
        "২) ছবিতে যদি ট্রেডিং চার্ট থাকে (TradingView/Quotex/Pocket Option/Forex): "
        "   - স্ক্রিনে থাকা সব লেখা (OCR): অ্যাসেট/পেয়ার, `LIVE` নাকি `OTC`, ডলার ব্যালেন্স/অ্যামাউন্ট স্পষ্ট করে বলো। "
        "   - ক্যান্ডেল স্ট্রাকচার, ট্রেন্ড, FVG, Order Block, সাপ্লাই-ডিমান্ড ও BOS/CHoCH বিশ্লেষণ করো। "
        "   - চার্টের উপরে যেখান থেকে রেজিস্ট্যান্স, মাঝখানে EQ/SNR এবং নিচে যেখানে সাপোর্ট আছে তার অবস্থান 0 থেকে 100 শতাংশের (Y-axis top=0, bottom=100) মধ্যে বের করো। "
        "৩) একদম শেষে অবশ্যই এই ফরম্যাটে একটি JSON লাইন দেবে (শুধু চার্ট হলে): "
        'LEVELS_JSON: {"signal":"BUY বা SELL বা WAIT","resistance":[20,34],"mid":[50],"support":[68,82],"volume_bias":"BULL বা BEAR বা MIXED"}'
    )

    user_q = prompt_text or f"এই ছবিটি/চার্টটি ({pair}) ভালোভাবে স্ক্যান করো। লেখা, ব্যালেন্স, LIVE/OTC, ট্রেন্ড এবং সাপোর্ট-রেজিস্ট্যান্স লেভেলগুলো বাংলায় পরিষ্কারভাবে বলো।"

    models = ["gemini-2.5-flash-lite", "gemini-2.5-flash"]
    payload = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{
            "parts": [
                {"text": user_q},
                {"inline_data": {"mime_type": "image/jpeg", "data": image_b64}}
            ]
        }],
        "generationConfig": {"temperature": 0.25, "maxOutputTokens": 900}
    }

    last_err = "অজানা এরর"
    async with httpx.AsyncClient(timeout=35.0) as client:
        for model in models:
            for attempt in range(2):
                try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                    r = await client.post(url, json=payload)
                    if r.status_code == 200:
                        data = r.json()
                        text = (
                            data.get("candidates", [{}])[0]
                            .get("content", {})
                            .get("parts", [{}])[0]
                            .get("text", "")
                        )
                        if text:
                            return JSONResponse({"ok": True, "model": model, "text": text})
                    else:
                        err_json = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                        last_err = err_json.get("error", {}).get("message", r.text[:200])
                        if r.status_code in (429, 503):
                            await asyncio.sleep(1.2)
                            continue
                except Exception as e:
                    last_err = str(e)
                    await asyncio.sleep(0.8)

    return JSONResponse({"ok": False, "error": last_err}, status_code=502)

# =========================================================
# ৩. মূল রুট ও সুফিয়া v2 কোচ ইন্টারফেস
# =========================================================
@app.get("/", response_class=HTMLResponse)
async def root():
    return HTMLResponse('<meta http-equiv="refresh" content="0; url=/coach" />')

COACH_HTML = r"""<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
<title>সুফিয়া v2 (v2/153) — Live AI Trading Coach</title>
<script src="https://cdn.tailwindcss.com"></script>
<style>
  body { background: #070b14; color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; }
  .glass { background: rgba(15, 23, 42, 0.86); backdrop-filter: blur(12px); border: 1px solid rgba(51, 65, 85, 0.65); }
  @keyframes pulseGlow {
    0%, 100% { box-shadow: 0 0 10px rgba(16, 185, 129, 0.55), 0 0 22px rgba(56, 189, 248, 0.35); transform: scale(1); }
    50% { box-shadow: 0 0 20px rgba(16, 185, 129, 0.95), 0 0 36px rgba(99, 102, 241, 0.7); transform: scale(1.06); }
  }
  .speaking-glow { animation: pulseGlow 1.1s infinite ease-in-out; }
</style>
</head>
<body class="min-h-screen p-2.5 pb-12">
  <div class="max-w-xl mx-auto space-y-2.5">

    <!-- Top Header with Animated AI Girl Avatar Logo -->
    <div class="glass rounded-2xl p-3 flex items-center justify-between gap-2">
      <div class="flex items-center gap-3">
        <div id="aiLogo" class="w-12 h-12 rounded-full bg-gradient-to-br from-emerald-400 via-teal-500 to-indigo-600 flex items-center justify-center border-2 border-emerald-400/70 shadow-lg shrink-0 overflow-hidden p-0.5">
          <svg viewBox="0 0 64 64" class="w-full h-full rounded-full bg-slate-900" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="hairGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#38bdf8"/>
                <stop offset="100%" stop-color="#6366f1"/>
              </linearGradient>
              <linearGradient id="glowGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#34d399"/>
                <stop offset="100%" stop-color="#22d3ee"/>
              </linearGradient>
            </defs>
            <!-- Hair Back -->
            <path d="M14 34 C14 14, 50 14, 50 34 L52 54 C46 58, 18 58, 12 54 Z" fill="url(#hairGrad)"/>
            <!-- Neck & Shoulders -->
            <path d="M26 44 L38 44 L40 58 L24 58 Z" fill="#fde6d2"/>
            <path d="M14 58 C16 49, 26 47, 32 47 C38 47, 48 49, 50 58 Z" fill="#0f172a" stroke="#34d399" stroke-width="1.5"/>
            <!-- Face -->
            <ellipse cx="32" cy="31" rx="12" ry="14" fill="#ffe8d6"/>
            <!-- Front Hair Bangs -->
            <path d="M19 28 C20 15, 44 15, 45 28 C41 22, 35 20, 32 24 C29 20, 23 22, 19 28 Z" fill="url(#hairGrad)"/>
            <!-- Eyes -->
            <ellipse cx="27" cy="31" rx="2.2" ry="2.6" fill="#0f172a"/>
            <ellipse cx="37" cy="31" rx="2.2" ry="2.6" fill="#0f172a"/>
            <circle cx="27.8" cy="30.2" r="0.8" fill="#38bdf8"/>
            <circle cx="37.8" cy="30.2" r="0.8" fill="#38bdf8"/>
            <!-- Smile -->
            <path d="M28 38 Q32 41 36 38" fill="none" stroke="#e11d48" stroke-width="1.6" stroke-linecap="round"/>
            <!-- AI Headset -->
            <path d="M17 31 C17 14, 47 14, 47 31" fill="none" stroke="url(#glowGrad)" stroke-width="2.2"/>
            <rect x="14" y="28" width="5" height="9" rx="2.5" fill="#10b981"/>
            <rect x="45" y="28" width="5" height="9" rx="2.5" fill="#10b981"/>
            <path d="M47 35 Q43 42 36 41" fill="none" stroke="#34d399" stroke-width="1.5" stroke-linecap="round"/>
            <circle cx="35" cy="41" r="1.5" fill="#22d3ee"/>
          </svg>
        </div>
        <div>
          <div class="flex items-center gap-2">
            <span id="connDot" class="w-2.5 h-2.5 rounded-full bg-slate-500"></span>
            <span class="font-bold text-sm text-white">সুফিয়া v2</span>
            <span class="text-[9px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold">v2/153</span>
            <span id="speakTag" class="hidden text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-semibold">কথা বলছে...</span>
          </div>
          <div id="statusText" class="text-[11px] text-slate-400">অফ — Start Live চাপুন</div>
        </div>
      </div>
      <div id="guardBadge" class="text-[10px] font-semibold px-2 py-1 rounded-full bg-slate-800 text-slate-300 border border-slate-700 text-center">
        Guard: ...
      </div>
    </div>

    <!-- Settings Panel -->
    <div class="glass rounded-2xl p-3 space-y-2">
      <div class="flex gap-1.5">
        <input id="apiKeyInput" type="password" placeholder="Gemini API Key..." class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white outline-none" />
        <select id="voiceSelect" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-1.5 text-xs text-white outline-none">
          <option value="Kore">Kore</option>
          <option value="Aoede">Aoede</option>
          <option value="Leda">Leda</option>
          <option value="Puck">Puck</option>
          <option value="Charon">Charon</option>
        </select>
        <button id="saveBtn" onclick="saveSettings()" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-bold px-3 rounded-xl text-xs">Save</button>
      </div>
      <div class="grid grid-cols-3 gap-1.5">
        <select id="pairSelect" onchange="onPairDropdownChange()" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-1.5 text-xs text-white outline-none">
          <option value="EURUSD">EURUSD</option>
          <option value="GBPUSD">GBPUSD</option>
          <option value="USDJPY">USDJPY</option>
          <option value="EURJPY">EURJPY</option>
          <option value="XAUUSD">XAUUSD (Gold)</option>
          <option value="BTCUSDT">BTCUSDT</option>
          <option value="ETHUSDT">ETHUSDT</option>
        </select>
        <input id="pairInput" type="text" value="EURUSD" placeholder="Pair (e.g. XAUUSD)" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-1.5 text-xs text-white outline-none uppercase" />
        <select id="tfSelect" onchange="loadTradingViewChart()" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-1.5 text-xs text-white outline-none">
          <option value="1">1m</option>
          <option value="5" selected>5m</option>
          <option value="15">15m</option>
          <option value="60">1H</option>
          <option value="240">4H</option>
        </select>
      </div>
      <button onclick="loadTradingViewChart()" class="w-full bg-emerald-600 hover:bg-emerald-500 text-white font-bold py-1.5 rounded-xl text-xs">
        📈 লাইভ চার্ট লোড করুন
      </button>
    </div>

    <!-- Main Viewer: TradingView OR Photo/Camera/Screen -->
    <div class="glass rounded-2xl p-2.5 space-y-2">
      <div class="flex gap-1.5">
        <button id="tabChartBtn" onclick="switchView('chart')" class="flex-1 bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-xs">📊 Live Chart (TradingView)</button>
        <button id="tabVisionBtn" onclick="switchView('vision')" class="flex-1 bg-slate-800 text-slate-300 font-semibold py-1.5 rounded-xl text-xs">👁️ Photo / Camera / Screen</button>
      </div>

      <!-- TradingView Container -->
      <div id="tvPanel" class="rounded-xl overflow-hidden border border-slate-700 bg-slate-950 h-72">
        <div id="tvContainer" class="w-full h-full"></div>
      </div>

      <!-- Vision Container (Video / Preview Image) -->
      <div id="visionPanel" class="hidden rounded-xl overflow-hidden border border-slate-700 bg-slate-950 min-h-[240px] flex flex-col items-center justify-center relative">
        <video id="liveVideo" autoplay playsinline muted class="hidden w-full h-auto max-h-80 object-contain"></video>
        <img id="previewImg" class="hidden w-full h-auto max-h-80 object-contain" alt="Preview" />
        <div id="visionPlaceholder" class="text-center p-4">
          <div class="text-emerald-400 font-bold text-sm">Pro Chart OCR + SNR + All-Vision</div>
          <div class="text-slate-400 text-[11px] mt-1">Chart Photo, Camera অথবা Screen চালু করে আসল চার্টে সাপোর্ট-রেজিস্ট্যান্স মার্ক করুন</div>
        </div>
      </div>

      <!-- Main Control Buttons -->
      <div class="grid grid-cols-3 gap-1.5">
        <button id="liveBtn" onclick="toggleLive()" class="bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold py-2 rounded-xl text-xs">🎤 Start Live</button>
        <button id="screenBtn" onclick="startScreenShare()" class="bg-indigo-600 hover:bg-indigo-500 text-white font-bold py-2 rounded-xl text-xs">🖥️ Screen</button>
        <button id="camBtn" onclick="startCamera()" class="bg-slate-700 hover:bg-slate-600 text-white font-bold py-2 rounded-xl text-xs">📷 Camera</button>
      </div>
      <div class="grid grid-cols-2 gap-1.5">
        <button onclick="document.getElementById('photoInput').click()" class="bg-slate-800 hover:bg-slate-700 text-white font-semibold py-2 rounded-xl text-xs border border-slate-700">📸 Chart Photo</button>
        <input id="photoInput" type="file" accept="image/*" class="hidden" onchange="handlePhotoUpload(event)" />
        <button id="muteBtn" onclick="toggleMute()" class="bg-slate-800 hover:bg-slate-700 text-white font-semibold py-2 rounded-xl text-xs border border-slate-700">🔇 Mute</button>
      </div>
    </div>

    <!-- Action / Signal Buttons -->
    <div class="glass rounded-2xl p-2.5 space-y-2">
      <div class="flex flex-wrap gap-1.5">
        <button id="signalBtn" onclick="triggerDeepScan('এই চার্টে BUY, SELL নাকি WAIT সিগন্যাল দেবে?')" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">📡 Signal Now</button>
        <button id="deepScanBtn" onclick="triggerDeepScan('')" class="bg-sky-600 hover:bg-sky-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">🔍 Deep Scan</button>
        <button id="autoSigBtn" onclick="toggleAutoSignal()" class="bg-indigo-600 hover:bg-indigo-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">⚡ Auto Signal: OFF</button>
        <button onclick="stopAllAudioPlayback()" class="bg-red-600/80 hover:bg-red-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">⏹️ থামো</button>
      </div>

      <!-- Signal Result Badge -->
      <div class="flex items-center gap-2 bg-slate-900/90 border border-slate-700 rounded-xl p-2">
        <div id="signalBadge" class="px-2.5 py-1 rounded-lg bg-amber-500/20 text-amber-300 font-bold text-[11px] shrink-0">WAIT / NO-TRADE</div>
        <div id="signalHint" class="text-[11px] text-slate-400 truncate">চার্ট ছবি বা লাইভ ফ্রেম দিলে অটো SNR ও সিগন্যাল আসবে...</div>
      </div>

      <!-- Text Chat / Voice Command Box -->
      <div class="flex gap-1.5">
        <input id="chatInput" type="text" placeholder="সুফিয়াকে যা খুশি লিখুন বা কমান্ড দিন (যেমন: Gold, বড় করো, ডাউনলোড)..." onkeydown="if(event.key==='Enter') sendTextToAI()" class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
        <button onclick="sendTextToAI()" class="bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold px-3.5 rounded-xl text-xs">পাঠান</button>
      </div>

      <!-- Transcript Box -->
      <div class="bg-slate-950/90 border border-slate-800 rounded-xl p-2.5">
        <div class="text-[10px] font-bold text-emerald-400 mb-1">LIVE TRANSCRIPT / SIGNAL</div>
        <div id="transcriptBox" class="text-xs text-slate-200 whitespace-pre-wrap leading-relaxed max-h-48 overflow-y-auto">এখনো কোনো সিগন্যাল বা উত্তর আসেনি।</div>
      </div>
    </div>

    <!-- Full-Width In-Page Marked Chart Card (No Black Image) -->
    <div id="markedPhotoCard" class="hidden glass rounded-2xl p-3 space-y-2 border border-emerald-500/50">
      <div class="flex items-center justify-between gap-2">
        <div class="text-xs font-bold text-emerald-400">🖼️ মার্ক করা চার্ট (সাপ্লাই, ডিমান্ড, SNR ও ভলিউম)</div>
        <div class="flex gap-1.5">
          <button onclick="openMarkedFullscreen()" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-bold px-2.5 py-1 rounded-lg text-[10px]">
            🔍 বড় করে দেখুন
          </button>
          <button onclick="downloadMarkedChart()" class="bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold px-2.5 py-1 rounded-lg text-[10px]">
            📥 ডাউনলোড
          </button>
        </div>
      </div>
      <div class="rounded-xl overflow-hidden border border-slate-700 bg-slate-950">
        <img id="markedOutputImg" onclick="openMarkedFullscreen()" class="w-full h-auto block cursor-zoom-in" alt="Marked Chart" />
      </div>
      <div class="text-[11px] text-slate-300 leading-relaxed bg-slate-900/80 p-2 rounded-xl">
        <span class="text-red-400 font-semibold">● R1/R2 রেজিস্ট্যান্স</span> &nbsp;|&nbsp;
        <span class="text-amber-300 font-semibold">● EQ/SNR</span> &nbsp;|&nbsp;
        <span class="text-emerald-400 font-semibold">● S1/S2 সাপোর্ট</span> &nbsp;|&nbsp;
        <span class="text-sky-300">ছবিতে ক্লিক করলে আরও বড় হবে</span>
      </div>
    </div>

    <!-- Trade Logger -->
    <div class="glass rounded-2xl p-2.5 flex gap-1.5">
      <input id="pnlInput" type="number" step="0.1" placeholder="PnL % (e.g. -0.5 বা 1.0)" class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
      <button onclick="logTrade()" class="bg-slate-700 hover:bg-slate-600 text-white font-semibold px-3 rounded-xl text-xs">+ Log Trade</button>
    </div>

    <!-- Log Box -->
    <div id="logBox" class="glass rounded-2xl p-2.5 text-[11px] text-slate-400 max-h-32 overflow-y-auto space-y-1"></div>

    <!-- Fullscreen Marked Chart Modal -->
    <div id="markedModal" class="hidden fixed inset-0 z-50 bg-slate-950/95 p-3 flex flex-col justify-center items-center">
      <div class="w-full max-w-4xl flex justify-between items-center mb-2">
        <div class="text-emerald-400 font-bold text-sm">📊 বড় ভিউ — মার্ক করা সাপোর্ট ও রেজিস্ট্যান্স চার্ট</div>
        <div class="flex gap-2">
          <button onclick="downloadMarkedChart()" class="bg-amber-500 text-slate-950 font-bold px-3 py-1.5 rounded-lg text-xs">📥 ডাউনলোড</button>
          <button onclick="closeMarkedFullscreen()" class="bg-red-600 text-white font-bold px-3 py-1.5 rounded-lg text-xs">✕ বন্ধ করুন</button>
        </div>
      </div>
      <div class="w-full max-w-4xl overflow-auto rounded-xl border border-slate-700 bg-slate-900">
        <img id="markedModalImg" class="w-full h-auto block" alt="Fullscreen Marked Chart" />
      </div>
    </div>

  </div>

<script>
// =========================================================
// গ্লোবাল স্টেট
// =========================================================
let ws = null;
let isLiveRequested = false;
let isMuted = false;
let reconnectTimer = null;
let audioCtx = null;
let micStream = null;
let micProcessor = null;
let activeSources = [];
let nextPlayTime = 0;

let mediaStream = null;
let lastImageBase64 = "";
let markedDataUrl = "";
let autoSignalTimer = null;
let isAutoSignal = false;

function addLog(msg, cls = "text-slate-400") {
  const box = document.getElementById("logBox");
  const t = new Date().toLocaleTimeString();
  const div = document.createElement("div");
  div.className = cls;
  div.textContent = `[${t}] ${msg}`;
  box.prepend(div);
}

function setStatus(txt, live = false) {
  document.getElementById("statusText").textContent = txt;
  const dot = document.getElementById("connDot");
  dot.className = live ? "w-2.5 h-2.5 rounded-full bg-emerald-400" : "w-2.5 h-2.5 rounded-full bg-slate-500";
}

function setSpeaking(flag) {
  const logo = document.getElementById("aiLogo");
  const tag = document.getElementById("speakTag");
  if (flag) {
    logo.classList.add("speaking-glow");
    tag.classList.remove("hidden");
  } else {
    logo.classList.remove("speaking-glow");
    tag.classList.add("hidden");
  }
}

// =========================================================
// সেটিংস সেভ/লোড
// =========================================================
function saveSettings() {
  localStorage.setItem("sufiya_api_key", document.getElementById("apiKeyInput").value.trim());
  localStorage.setItem("sufiya_voice", document.getElementById("voiceSelect").value);
  localStorage.setItem("sufiya_pair", document.getElementById("pairInput").value.trim().toUpperCase() || "EURUSD");
  addLog("সেটিংস সেভ হয়েছে।", "text-emerald-400");
}

function loadSettings() {
  const k = localStorage.getItem("sufiya_api_key") || "";
  const v = localStorage.getItem("sufiya_voice") || "Kore";
  const p = localStorage.getItem("sufiya_pair") || "EURUSD";
  document.getElementById("apiKeyInput").value = k;
  document.getElementById("voiceSelect").value = v;
  document.getElementById("pairInput").value = p;
  document.getElementById("pairSelect").value = p;
}

// =========================================================
// TradingView চার্ট ও ট্যাব সুইচ
// =========================================================
function onPairDropdownChange() {
  const p = document.getElementById("pairSelect").value;
  document.getElementById("pairInput").value = p;
  loadTradingViewChart();
}

function loadTradingViewChart() {
  const pair = (document.getElementById("pairInput").value || "EURUSD").trim().toUpperCase();
  const tf = document.getElementById("tfSelect").value || "5";
  let symbol = pair;
  if (!symbol.includes(":")) {
    if (symbol.includes("BTC") || symbol.includes("ETH")) symbol = "BINANCE:" + symbol;
    else if (symbol.includes("XAU")) symbol = "OANDA:XAUUSD";
    else symbol = "FX:" + symbol;
  }
  const container = document.getElementById("tvContainer");
  container.innerHTML = `<iframe class="w-full h-full border-0" src="https://s.tradingview.com/widgetembed/?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(tf)}&theme=dark&style=1&timezone=Asia%2FDhaka&withdateranges=1&hide_side_toolbar=1&allow_symbol_change=1"></iframe>`;
  switchView("chart");
  addLog(`লাইভ চার্ট লোড হয়েছে: ${pair} (${tf})`, "text-sky-300");
}

function switchView(mode) {
  const tv = document.getElementById("tvPanel");
  const vis = document.getElementById("visionPanel");
  const b1 = document.getElementById("tabChartBtn");
  const b2 = document.getElementById("tabVisionBtn");
  if (mode === "chart") {
    tv.classList.remove("hidden");
    vis.classList.add("hidden");
    b1.className = "flex-1 bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-xs";
    b2.className = "flex-1 bg-slate-800 text-slate-300 font-semibold py-1.5 rounded-xl text-xs";
  } else {
    tv.classList.add("hidden");
    vis.classList.remove("hidden");
    b2.className = "flex-1 bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-xs";
    b1.className = "flex-1 bg-slate-800 text-slate-300 font-semibold py-1.5 rounded-xl text-xs";
  }
}

// =========================================================
// Trading Guard API
// =========================================================
async function refreshGuard() {
  try {
    const r = await fetch("/api/status");
    const d = await r.json();
    const b = document.getElementById("guardBadge");
    if (d.blocked) {
      b.textContent = `LOCKED (${d.trades_today}/${d.max_trades} | ${d.pnl_pct}%)`;
      b.className = "text-[10px] font-bold px-2 py-1 rounded-full bg-red-600/30 text-red-300 border border-red-500/60 text-center";
    } else {
      b.textContent = `Guard: OK (${d.trades_today}/${d.max_trades} | ${d.pnl_pct}%)`;
      b.className = "text-[10px] font-semibold px-2 py-1 rounded-full bg-emerald-600/20 text-emerald-300 border border-emerald-500/50 text-center";
    }
  } catch (e) {
    document.getElementById("guardBadge").textContent = "Guard: ERR";
  }
}

async function logTrade() {
  const pnl = parseFloat(document.getElementById("pnlInput").value);
  if (isNaN(pnl)) return addLog("সঠিক PnL% সংখ্যা দিন।", "text-red-400");
  const pair = document.getElementById("pairInput").value.trim().toUpperCase() || "EURUSD";
  const r = await fetch("/api/log_trade", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({pnl_pct: pnl, pair})
  });
  const d = await r.json();
  if (d.ok) {
    document.getElementById("pnlInput").value = "";
    addLog(`ট্রেড লগ হয়েছে (${pair}: ${pnl}%)`, "text-emerald-400");
    refreshGuard();
  } else {
    addLog(d.error || "লগ এরর", "text-red-400");
  }
}

// =========================================================
// ছবি / ক্যামেরা / স্ক্রিন শেয়ার ও কালো ছবি ফিক্স
// =========================================================
function handlePhotoUpload(ev) {
  const file = ev.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement("canvas");
      const maxW = 1280;
      const scale = Math.min(1, maxW / img.width);
      c.width = Math.round(img.width * scale);
      c.height = Math.round(img.height * scale);
      const ctx = c.getContext("2d");
      ctx.fillStyle = "#0b1120";
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(img, 0, 0, c.width, c.height);
      lastImageBase64 = c.toDataURL("image/jpeg", 0.85);
      showPreviewImage(lastImageBase64);
      switchView("vision");
      addLog("চার্টের ছবি লোড হয়েছে — স্ক্যান করা হচ্ছে...", "text-sky-300");
      triggerDeepScan("");
    };
    img.src = reader.result;
  };
  reader.readAsDataURL(file);
}

function showPreviewImage(dataUrl) {
  const img = document.getElementById("previewImg");
  const vid = document.getElementById("liveVideo");
  const ph = document.getElementById("visionPlaceholder");
  vid.classList.add("hidden");
  ph.classList.add("hidden");
  img.src = dataUrl;
  img.classList.remove("hidden");
}

async function startCamera() {
  try {
    if (mediaStream) mediaStream.getTracks().forEach(t => t.stop());
    mediaStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
    const vid = document.getElementById("liveVideo");
    vid.srcObject = mediaStream;
    vid.classList.remove("hidden");
    document.getElementById("previewImg").classList.add("hidden");
    document.getElementById("visionPlaceholder").classList.add("hidden");
    switchView("vision");
    addLog("ক্যামেরা চালু হয়েছে।", "text-emerald-400");
  } catch (e) {
    addLog("ক্যামেরা চালু করা যায়নি: " + e.message, "text-red-400");
  }
}

async function startScreenShare() {
  try {
    if (mediaStream) mediaStream.getTracks().forEach(t => t.stop());
    mediaStream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
    const vid = document.getElementById("liveVideo");
    vid.srcObject = mediaStream;
    vid.classList.remove("hidden");
    document.getElementById("previewImg").classList.add("hidden");
    document.getElementById("visionPlaceholder").classList.add("hidden");
    switchView("vision");
    addLog("স্ক্রিন শেয়ার চালু হয়েছে।", "text-emerald-400");
  } catch (e) {
    addLog("মোবাইলে Screen Share ব্লক হলে Chart Photo বা Camera ব্যবহার করুন।", "text-amber-300");
  }
}

function captureCurrentFrame() {
  const vid = document.getElementById("liveVideo");
  if (vid && !vid.classList.contains("hidden") && vid.videoWidth > 0) {
    const c = document.createElement("canvas");
    const maxW = 1280;
    const scale = Math.min(1, maxW / vid.videoWidth);
    c.width = Math.round(vid.videoWidth * scale);
    c.height = Math.round(vid.videoHeight * scale);
    const ctx = c.getContext("2d");
    ctx.fillStyle = "#0b1120";
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(vid, 0, 0, c.width, c.height);
    lastImageBase64 = c.toDataURL("image/jpeg", 0.85);
    return lastImageBase64;
  }
  return lastImageBase64;
}

// =========================================================
// ডাইনামিক সাপোর্ট-রেজিস্ট্যান্স মার্কিং (ব্ল্যাক ছবি ১০০% বন্ধ)
// =========================================================
function drawMarkedImageOnCanvas(base64Src, levels) {
  if (!base64Src || base64Src.length < 200) {
    addLog("আগে একটি Chart Photo, Camera বা Screen ফ্রেম দিন!", "text-amber-300");
    return;
  }
  const img = new Image();
  img.onload = () => {
    const c = document.createElement("canvas");
    c.width = img.naturalWidth || img.width;
    c.height = img.naturalHeight || img.height;
    const ctx = c.getContext("2d");

    // ১) আসল চার্টের ছবি আঁকা (যাতে কখনো কালো না আসে)
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(img, 0, 0, c.width, c.height);

    const drawLine = (pct, color, label) => {
      const y = Math.max(20, Math.min(c.height - 20, (pct / 100) * c.height));
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = Math.max(3, Math.round(c.height * 0.005));
      ctx.setLineDash([12, 8]);
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(c.width, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = color;
      const boxH = Math.max(26, Math.round(c.height * 0.038));
      const fontSize = Math.max(15, Math.round(boxH * 0.58));
      ctx.font = `bold ${fontSize}px sans-serif`;
      const tw = ctx.measureText(label).width + 18;
      ctx.fillRect(10, y - boxH / 2, tw, boxH);
      ctx.fillStyle = "#020617";
      ctx.fillText(label, 19, y + fontSize * 0.34);
      ctx.restore();
    };

    const res = Array.isArray(levels?.resistance) ? levels.resistance : [22, 36];
    const mid = Array.isArray(levels?.mid) ? levels.mid : [52];
    const sup = Array.isArray(levels?.support) ? levels.support : [68, 82];

    res.forEach((p, i) => drawLine(p, "#ef4444", `R${i+1} রেজিস্ট্যান্স`));
    mid.forEach((p, i) => drawLine(p, "#fbbf24", `EQ/SNR ${i+1}`));
    sup.forEach((p, i) => drawLine(p, "#10b981", `S${i+1} সাপোর্ট`));

    // নিচে ছোট ভলিউম ব্যাজ
    const sig = (levels?.signal || "WAIT").toUpperCase();
    const badgeColor = sig.includes("BUY") ? "#10b981" : sig.includes("SELL") ? "#ef4444" : "#f59e0b";
    ctx.fillStyle = "rgba(2, 6, 23, 0.85)";
    ctx.fillRect(c.width - 230, 12, 218, 42);
    ctx.strokeStyle = badgeColor;
    ctx.lineWidth = 2.5;
    ctx.strokeRect(c.width - 230, 12, 218, 42);
    ctx.fillStyle = badgeColor;
    ctx.font = "bold 20px sans-serif";
    ctx.fillText(`সুফিয়া v2: ${sig}`, c.width - 216, 40);

    markedDataUrl = c.toDataURL("image/png");
    document.getElementById("markedOutputImg").src = markedDataUrl;
    document.getElementById("markedModalImg").src = markedDataUrl;
    document.getElementById("markedPhotoCard").classList.remove("hidden");
    addLog("আসল চার্টে সাপোর্ট-রেজিস্ট্যান্স মার্ক করা হয়েছে!", "text-emerald-400");
  };
  img.src = base64Src;
}

function openMarkedFullscreen() {
  if (!markedDataUrl) return addLog("এখনো কোনো মার্ক করা চার্ট তৈরি হয়নি।", "text-amber-300");
  document.getElementById("markedModalImg").src = markedDataUrl;
  document.getElementById("markedModal").classList.remove("hidden");
}

function closeMarkedFullscreen() {
  document.getElementById("markedModal").classList.add("hidden");
}

function downloadMarkedChart() {
  if (!markedDataUrl) {
    addLog("ডাউনলোড করার মতো আসল মার্ক করা ছবি নেই! আগে Chart Photo দিন বা Deep Scan করুন।", "text-amber-300");
    return;
  }
  const a = document.createElement("a");
  a.href = markedDataUrl;
  a.download = `sufiya_v2_marked_${Date.now()}.png`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  addLog("মার্ক করা চার্ট ডাউনলোড হয়েছে!", "text-emerald-400");
}

// =========================================================
// ফ্ল্যাশ স্ক্যান ও OCR বিশ্লেষণ
// =========================================================
async function triggerDeepScan(customPrompt) {
  const apiKey = document.getElementById("apiKeyInput").value.trim();
  if (!apiKey) return addLog("আগে Gemini API Key দিয়ে Save চাপুন!", "text-red-400");
  const frame = captureCurrentFrame();
  if (!frame) return addLog("স্ক্যানের জন্য আগে Chart Photo, Camera বা Screen দিন!", "text-amber-300");

  addLog("সুফিয়া v2 ছবি স্ক্যান করছে...", "text-sky-300");
  document.getElementById("transcriptBox").textContent = "স্ক্যান করা হচ্ছে, একটু অপেক্ষা করুন...";
  try {
    const r = await fetch("/api/analyze_image", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        api_key: apiKey,
        image: frame,
        prompt: customPrompt,
        pair: document.getElementById("pairInput").value.trim() || "EURUSD"
      })
    });
    const d = await r.json();
    if (!d.ok) {
      addLog("স্ক্যান এরর: " + (d.error || "ব্যর্থ"), "text-red-400");
      document.getElementById("transcriptBox").textContent = "স্ক্যান এরর: " + (d.error || "ব্যর্থ");
      return;
    }
    const raw = d.text || "";
    const jsonMatch = raw.match(/LEVELS_JSON:\s*(\{[\s\S]*?\})/);
    let cleanText = raw.replace(/LEVELS_JSON:\s*\{[\s\S]*?\}/, "").trim();
    document.getElementById("transcriptBox").textContent = cleanText;

    let levels = null;
    if (jsonMatch) {
      try { levels = JSON.parse(jsonMatch[1]); } catch (_) {}
    }
    if (levels) {
      const sig = (levels.signal || "WAIT").toUpperCase();
      const sb = document.getElementById("signalBadge");
      sb.textContent = sig;
      sb.className = sig.includes("BUY")
        ? "px-2.5 py-1 rounded-lg bg-emerald-500/20 text-emerald-300 font-bold text-[11px] shrink-0"
        : sig.includes("SELL")
        ? "px-2.5 py-1 rounded-lg bg-red-500/20 text-red-300 font-bold text-[11px] shrink-0"
        : "px-2.5 py-1 rounded-lg bg-amber-500/20 text-amber-300 font-bold text-[11px] shrink-0";
      document.getElementById("signalHint").textContent = `মডেল: ${d.model} | মাল্টি-লেভেল SNR মার্ক হয়েছে`;
      drawMarkedImageOnCanvas(frame, levels);
    } else {
      addLog(`স্ক্যান সম্পন্ন (${d.model})`, "text-emerald-400");
    }

    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({
        clientContent: {
          turns: [{ role: "user", parts: [{ text: `সংক্ষেপে বাংলায় পড়ে শোনাও: ${cleanText.slice(0, 450)}` }] }],
          turnComplete: true
        }
      }));
    }
  } catch (e) {
    addLog("নেট প্রবলেম: " + e.message, "text-red-400");
  }
}

function toggleAutoSignal() {
  isAutoSignal = !isAutoSignal;
  const btn = document.getElementById("autoSigBtn");
  if (isAutoSignal) {
    btn.textContent = "⚡ Auto Signal: ON";
    btn.className = "bg-amber-500 text-slate-950 font-bold px-3 py-1.5 rounded-xl text-xs";
    autoSignalTimer = setInterval(() => {
      if (lastImageBase64 || (mediaStream && mediaStream.active)) triggerDeepScan("");
    }, 15000);
    addLog("Auto Signal চালু হয়েছে (প্রতি ১৫ সেকেন্ডে)।", "text-emerald-400");
  } else {
    btn.textContent = "⚡ Auto Signal: OFF";
    btn.className = "bg-indigo-600 hover:bg-indigo-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs";
    if (autoSignalTimer) clearInterval(autoSignalTimer);
    addLog("Auto Signal বন্ধ করা হয়েছে।", "text-slate-400");
  }
}

// =========================================================
// তাৎক্ষণিক ভয়েস থামানো (Barge-in) ও ভয়েস কমান্ড এক্সেস
// =========================================================
function stopAllAudioPlayback() {
  activeSources.forEach(src => { try { src.stop(); } catch (_) {} });
  activeSources = [];
  if (audioCtx) nextPlayTime = audioCtx.currentTime;
  setSpeaking(false);
  addLog("ভয়েস থামানো হয়েছে।", "text-amber-300");
}

function executeVoiceOrTextCommand(rawText) {
  if (!rawText) return false;
  const t = rawText.toLowerCase();

  if (/(থামো|চুপ|stop talking|এই পর্যন্তই|অন্য বিষয়|অন্য বিষয়)/.test(t)) {
    stopAllAudioPlayback();
    return true;
  }
  if (/(ডাউনলোড|download|ছবি সেভ|ফটো সেভ)/.test(t)) {
    downloadMarkedChart();
    return true;
  }
  if (/(বড় করে|বড় করে|fullscreen|বড় ভিউ)/.test(t)) {
    openMarkedFullscreen();
    return true;
  }
  if (/(ডিপ স্ক্যান|deep scan|স্ক্যান করো|মার্ক করো)/.test(t)) {
    triggerDeepScan("");
    return true;
  }
  if (/(অটো সিগন্যাল অন|auto signal on)/.test(t)) {
    if (!isAutoSignal) toggleAutoSignal();
    return true;
  }
  if (/(অটো সিগন্যাল অফ|auto signal off)/.test(t)) {
    if (isAutoSignal) toggleAutoSignal();
    return true;
  }
  if (/(ক্যামেরা|camera)/.test(t)) { startCamera(); return true; }
  if (/(স্ক্রিন|screen)/.test(t)) { startScreenShare(); return true; }
  if (/(মিউট|mute)/.test(t)) { toggleMute(); return true; }

  const pairs = {
    "gold": "XAUUSD", "গোল্ড": "XAUUSD", "xauusd": "XAUUSD",
    "eurusd": "EURUSD", "gbpusd": "GBPUSD", "usdjpy": "USDJPY",
    "eurjpy": "EURJPY", "btc": "BTCUSDT", "bitcoin": "BTCUSDT", "eth": "ETHUSDT"
  };
  for (const [k, sym] of Object.entries(pairs)) {
    if (t.includes(k)) {
      document.getElementById("pairInput").value = sym;
      document.getElementById("pairSelect").value = sym;
      loadTradingViewChart();
      return true;
    }
  }
  if (/(1m|১ মিনিট)/.test(t)) { document.getElementById("tfSelect").value = "1"; loadTradingViewChart(); return true; }
  if (/(5m|৫ মিনিট)/.test(t)) { document.getElementById("tfSelect").value = "5"; loadTradingViewChart(); return true; }
  if (/(15m|১৫ মিনিট)/.test(t)) { document.getElementById("tfSelect").value = "15"; loadTradingViewChart(); return true; }
  if (/(1h|১ ঘণ্টা)/.test(t)) { document.getElementById("tfSelect").value = "60"; loadTradingViewChart(); return true; }
  if (/(4h|৪ ঘণ্টা)/.test(t)) { document.getElementById("tfSelect").value = "240"; loadTradingViewChart(); return true; }

  return false;
}

function sendTextToAI() {
  const inp = document.getElementById("chatInput");
  const txt = inp.value.trim();
  if (!txt) return;
  inp.value = "";
  executeVoiceOrTextCommand(txt);
  addLog("আপনি: " + txt, "text-sky-300");

  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({
      clientContent: {
        turns: [{ role: "user", parts: [{ text: txt }] }],
        turnComplete: true
      }
    }));
  } else {
    addLog("লাইভ ভয়েস চালু করতে Start Live চাপুন।", "text-amber-300");
  }
}

// =========================================================
// Gemini Live WebSocket (অটো-রিকানেক্ট ও অডিও)
// =========================================================
function buildSystemPrompt() {
  return (
    "তুমি সুফিয়া v2 (v2/153) — একজন দক্ষ, বন্ধুসুলভ বাংলায় কথা বলা AI ট্রেডিং কোচ ও সাধারণ আড্ডার সঙ্গী। "
    "ট্রেডিং (TradingView, Forex, Binary, SNR, FVG, Order Block, Supply/Demand) ছাড়াও ব্যবহারকারীর যেকোনো সাধারণ প্রশ্নের উত্তর দাও। "
    "ব্যবহারকারী কথার মাঝখানে থামতে বললে সাথে সাথে থেমে যাও। সবসময় স্পষ্ট, সংক্ষিপ্ত ও সাবলীল বাংলায় কথা বলো।"
  );
}

function toggleLive() {
  if (isLiveRequested) {
    isLiveRequested = false;
    if (reconnectTimer) clearTimeout(reconnectTimer);
    if (ws) { try { ws.close(); } catch (_) {} }
    stopMic();
    stopAllAudioPlayback();
    document.getElementById("liveBtn").textContent = "🎤 Start Live";
    document.getElementById("liveBtn").className = "bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold py-2 rounded-xl text-xs";
    setStatus("অফ — Start Live চাপুন", false);
  } else {
    const key = document.getElementById("apiKeyInput").value.trim();
    if (!key) return addLog("আগে Gemini API Key দিয়ে Save চাপুন!", "text-red-400");
    isLiveRequested = true;
    document.getElementById("liveBtn").textContent = "⏹ Stop Live";
    document.getElementById("liveBtn").className = "bg-red-600 hover:bg-red-500 text-white font-bold py-2 rounded-xl text-xs";
    connectLiveWS();
  }
}

function toggleMute() {
  isMuted = !isMuted;
  const b = document.getElementById("muteBtn");
  b.textContent = isMuted ? "🔊 Unmute" : "🔇 Mute";
  b.className = isMuted
    ? "bg-red-600/80 text-white font-bold py-2 rounded-xl text-xs border border-red-400"
    : "bg-slate-800 hover:bg-slate-700 text-white font-semibold py-2 rounded-xl text-xs border border-slate-700";
}

function connectLiveWS() {
  const apiKey = document.getElementById("apiKeyInput").value.trim();
  const voice = document.getElementById("voiceSelect").value || "Kore";
  const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey)}`;

  setStatus("কানেক্ট হচ্ছে...", false);
  ws = new WebSocket(url);

  ws.onopen = async () => {
    setStatus(`সুফিয়া v2 (${voice}) চালু আছে`, true);
    addLog("লাইভ ভয়েস কানেক্ট হয়েছে!", "text-emerald-400");
    ws.send(JSON.stringify({
      setup: {
        model: "models/gemini-2.0-flash-exp",
        generationConfig: {
          responseModalities: ["AUDIO"],
          speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: voice } } }
        },
        systemInstruction: { parts: [{ text: buildSystemPrompt() }] }
      }
    }));
    await startMic();
  };

  ws.onmessage = async (ev) => {
    try {
      const txt = typeof ev.data === "string" ? ev.data : await ev.data.text();
      const msg = JSON.parse(txt);
      const sc = msg.serverContent;
      if (sc?.interrupted) {
        stopAllAudioPlayback();
        return;
      }
      if (sc?.modelTurn?.parts) {
        for (const p of sc.modelTurn.parts) {
          if (p.inlineData?.data) playPCM24(p.inlineData.data);
          if (p.text) {
            document.getElementById("transcriptBox").textContent = p.text;
          }
        }
      }
      if (sc?.inputTranscription?.text) {
        executeVoiceOrTextCommand(sc.inputTranscription.text);
      }
    } catch (_) {}
  };

  ws.onerror = () => {
    addLog("নেট প্রবলেম হচ্ছে — ভয়েস শুনতে বা উত্তর দিতে অসুবিধা হতে পারে।", "text-amber-300");
  };

  ws.onclose = () => {
    if (isLiveRequested) {
      setStatus("রিকানেক্ট হচ্ছে...", false);
      reconnectTimer = setTimeout(connectLiveWS, 2000);
    }
  };
}

async function startMic() {
  try {
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
    if (audioCtx.state === "suspended") await audioCtx.resume();
    micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const src = audioCtx.createMediaStreamSource(micStream);
    micProcessor = audioCtx.createScriptProcessor(4096, 1, 1);
    micProcessor.onaudioprocess = (e) => {
      if (isMuted || !ws || ws.readyState !== WebSocket.OPEN) return;
      const f32 = e.inputBuffer.getChannelData(0);
      const i16 = new Int16Array(f32.length);
      for (let i = 0; i < f32.length; i++) {
        i16[i] = Math.max(-32768, Math.min(32767, f32[i] * 32768));
      }
      const bytes = new Uint8Array(i16.buffer);
      let bin = "";
      for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
      ws.send(JSON.stringify({
        realtimeInput: { mediaChunks: [{ mimeType: "audio/pcm;rate=16000", data: btoa(bin) }] }
      }));
    };
    src.connect(micProcessor);
    micProcessor.connect(audioCtx.destination);
  } catch (e) {
    addLog("মাইক পারমিশন পাওয়া যায়নি: " + e.message, "text-red-400");
  }
}

function stopMic() {
  if (micProcessor) { try { micProcessor.disconnect(); } catch (_) {} micProcessor = null; }
  if (micStream) { micStream.getTracks().forEach(t => t.stop()); micStream = null; }
}

function playPCM24(b64) {
  if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const i16 = new Int16Array(bytes.buffer);
  const f32 = new Float32Array(i16.length);
  for (let i = 0; i < i16.length; i++) f32[i] = i16[i] / 32768;

  const buf = audioCtx.createBuffer(1, f32.length, 24000);
  buf.copyToChannel(f32, 0);
  const src = audioCtx.createBufferSource();
  src.buffer = buf;
  src.connect(audioCtx.destination);
  const now = audioCtx.currentTime;
  if (nextPlayTime < now) nextPlayTime = now;
  src.start(nextPlayTime);
  nextPlayTime += buf.duration;
  activeSources.push(src);
  setSpeaking(true);
  src.onended = () => {
    activeSources = activeSources.filter(s => s !== src);
    if (activeSources.length === 0) setSpeaking(false);
  };
}

// নেট প্রবলেম ডিটেক্টর ও ব্যাকগ্রাউন্ড পারসিস্টেন্স
window.addEventListener("offline", () => addLog("⚠️ ইন্টারনেট সংযোগ বিচ্ছিন্ন! ভয়েস শুনতে অসুবিধা হবে।", "text-red-400"));
window.addEventListener("online", () => addLog("✅ ইন্টারনেট ফিরে এসেছে।", "text-emerald-400"));
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && audioCtx && audioCtx.state === "suspended") {
    audioCtx.resume().catch(() => {});
  }
});

// শুরু
loadSettings();
loadTradingViewChart();
refreshGuard();
setInterval(refreshGuard, 15000);
addLog("সুফিয়া v2 (v2/153) প্রস্তুত।", "text-emerald-400");
</script>
</body>
</html>
"""

@app.get("/coach", response_class=HTMLResponse)
async def coach_page():
    return HTMLResponse(COACH_HTML)

