
import os
import json
import time
import base64
import datetime
import urllib.request
import urllib.error
from typing import Optional
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

app = FastAPI(title="Trading Guard + Sufia v4 Live AI")

# -------------------------
# Trading Guard State
# -------------------------
STATE = {
    "date": datetime.date.today().isoformat(),
    "trades_today": 0,
    "pnl_pct": 0.0,
    "consecutive_losses": 0,
    "max_trades": 5,
    "max_daily_loss_pct": -3.0,
    "max_consec_losses": 3,
    "blocked": False,
    "block_reason": "",
    "history": [],
}


def reset_if_new_day():
    today = datetime.date.today().isoformat()
    if STATE["date"] != today:
        STATE["date"] = today
        STATE["trades_today"] = 0
        STATE["pnl_pct"] = 0.0
        STATE["consecutive_losses"] = 0
        STATE["blocked"] = False
        STATE["block_reason"] = ""


def evaluate_guard():
    if STATE["trades_today"] >= STATE["max_trades"]:
        STATE["blocked"] = True
        STATE["block_reason"] = f"Max trades ({STATE['max_trades']}) reached."
    elif STATE["pnl_pct"] <= STATE["max_daily_loss_pct"]:
        STATE["blocked"] = True
        STATE["block_reason"] = f"Daily loss limit ({STATE['max_daily_loss_pct']}%) hit."
    elif STATE["consecutive_losses"] >= STATE["max_consec_losses"]:
        STATE["blocked"] = True
        STATE["block_reason"] = f"{STATE['max_consec_losses']} consecutive losses."


class TradeLogIn(BaseModel):
    pnl_pct: float
    pair: Optional[str] = "EURUSD"
    note: Optional[str] = ""


class UnlockIn(BaseModel):
    pin: Optional[str] = "1234"


class ScanIn(BaseModel):
    api_key: str
    image_base64: str
    mime_type: str = "image/jpeg"
    pair: str = "EURUSD"
    market: str = "TradingView/Forex"
    timeframe: str = "5m"
    mode: str = "normal"  # normal | deep | signal


@app.get("/", response_class=HTMLResponse)
def root():
    return HTMLResponse('<meta http-equiv="refresh" content="0; url=/coach" />')


@app.get("/api/status")
def api_status():
    reset_if_new_day()
    evaluate_guard()
    return JSONResponse(STATE)


@app.post("/api/log_trade")
def api_log_trade(item: TradeLogIn):
    reset_if_new_day()
    STATE["trades_today"] += 1
    STATE["pnl_pct"] = round(STATE["pnl_pct"] + float(item.pnl_pct), 2)
    if item.pnl_pct < 0:
        STATE["consecutive_losses"] += 1
    elif item.pnl_pct > 0:
        STATE["consecutive_losses"] = 0
    STATE["history"].append({
        "time": datetime.datetime.now().strftime("%H:%M:%S"),
        "pair": item.pair,
        "pnl_pct": item.pnl_pct,
        "note": item.note,
    })
    evaluate_guard()
    return JSONResponse(STATE)


@app.post("/api/unlock")
def api_unlock(item: UnlockIn):
    expected_pin = os.environ.get("GUARD_PIN", "1234")
    if item.pin != expected_pin:
        return JSONResponse({"ok": False, "error": "Wrong PIN"}, status_code=403)
    STATE["blocked"] = False
    STATE["block_reason"] = ""
    return JSONResponse({"ok": True, "state": STATE})


@app.post("/api/reset_day")
def api_reset_day():
    STATE["date"] = datetime.date.today().isoformat()
    STATE["trades_today"] = 0
    STATE["pnl_pct"] = 0.0
    STATE["consecutive_losses"] = 0
    STATE["blocked"] = False
    STATE["block_reason"] = ""
    return JSONResponse(STATE)


def _call_gemini_vision(api_key: str, model: str, prompt: str, image_b64: str, mime_type: str):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": prompt},
                {
                    "inline_data": {
                        "mime_type": mime_type,
                        "data": image_b64
                    }
                }
            ]
        }],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 900,
        }
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


@app.post("/api/scan")
def api_scan(item: ScanIn):
    if not item.api_key:
        return JSONResponse({"ok": False, "error": "API Key দেওয়া হয়নি"}, status_code=400)

    mode_extra = ""
    if item.mode == "deep":
        mode_extra = "Deep SMC/ICT, BOS/CHoCH, FVG, Order Block, Supply/Demand, Liquidity ও multi-level SNR বিশ্লেষণ করো।"
    elif item.mode == "signal":
        mode_extra = "স্পষ্টভাবে CALL / PUT / WAIT-NO-TRADE বলো এবং ১–৩ লাইনে কারণ বলো।"

    prompt = f"""তুমি সুফিয়া v4 (v4/153) — একজন দক্ষ প্রো ট্রেডিং কোচ ও অল-ভিশন AI।
সব উত্তর বাংলায় পরিষ্কার, সংক্ষিপ্ত ও বাস্তবসম্মতভাবে দাও।

ANTI-HALLUCINATION RULE:
1. ছবিতে যা স্পষ্ট দেখা যায় শুধু তাই বলবে। আন্দাজে কিছু বানাবে না।
2. ছবিতে যদি ট্রেডিং চার্ট না থেকে মানুষ, হাত, মুখ, ঘর বা অন্য কোনো বস্তু থাকে, তাহলে স্পষ্টভাবে বলবে ছবিতে কী আছে (যেমন হাতের ইশারা, ব্যক্তি বা বস্তু)। চার্ট খোঁজার ভান করবে না।
3. ছবিতে যদি ট্রেডিং চার্ট থাকে, তাহলে প্রথমে OCR দিয়ে পড়ো:
   - অ্যাসেট/পেয়ার নাম
   - LIVE নাকি OTC লেখা আছে
   - ব্যালেন্স/ডলার কত দেখা যাচ্ছে (যদি দেখা যায়)
   - টাইমফ্রেম ও বর্তমান ক্যান্ডেল স্ট্রাকচার
   - {mode_extra}
4. ছবিতে চার্ট থাকলে একদম শেষে অবশ্যই এক লাইনে নিচের ফরম্যাটে ডাইনামিক লেভেল JSON দেবে (ছবির ওপর থেকে 0% এবং নিচ থেকে 100% ধরে আসল সাপোর্ট-রেজিস্ট্যান্সের জায়গাগুলো এবং সংক্ষিপ্ত কারণ/নোট):
LEVELS_JSON:{{"is_chart":true,"bias":"BULLISH/BEARISH/SIDEWAYS","resistance":[{{"pct":18,"label":"R2 স্ট্রং সাপ্লাই জোন (বিক্রির চাপ)"}},{{"pct":32,"label":"R1 রেজিস্ট্যান্স লেভেল"}}],"mid":[{{"pct":50,"label":"EQ / মূল SNR (ব্রেকআউট পয়েন্ট)"}}],"support":[{{"pct":70,"label":"S1 সাপোর্ট লেভেল"}},{{"pct":84,"label":"S2 স্ট্রং ডিমান্ড জোন (কেনার চাপ)"}}]}}
যদি চার্ট না হয় তাহলে দেবে:
LEVELS_JSON:{{"is_chart":false,"resistance":[],"mid":[],"support":[]}}
"""

    models = [
        "gemini-3.5-flash-lite",
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
    ]
    last_err = ""
    for model in models:
        for attempt in range(2):
            try:
                res = _call_gemini_vision(item.api_key, model, prompt, item.image_base64, item.mime_type)
                text = ""
                cands = res.get("candidates") or []
                if cands:
                    parts = (cands[0].get("content") or {}).get("parts") or []
                    text = "".join(p.get("text", "") for p in parts).strip()
                if text:
                    return JSONResponse({"ok": True, "model": model, "text": text})
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="ignore")
                last_err = f"{model} HTTP {e.code}: {body[:200]}"
                if e.code in (429, 500, 503):
                    time.sleep(0.8)
                    continue
                break
            except Exception as e:
                last_err = f"{model}: {str(e)}"
                time.sleep(0.5)

    return JSONResponse({"ok": False, "error": last_err or "স্ক্যান করা যায়নি"}, status_code=502)


COACH_HTML = r"""<!DOCTYPE html>
<html lang="bn">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <title>সুফিয়া v4 — Live AI Trading Coach</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script type="text/javascript" src="https://s3.tradingview.com/tv.js"></script>
  <style>
    body { background: #060b16; color: #f8fafc; font-family: system-ui, -apple-system, sans-serif; }
    .glass { background: rgba(15, 23, 42, 0.85); backdrop-filter: blur(12px); border: 1px solid rgba(51, 65, 85, 0.65); }
    @keyframes sufiaPulse {
      0%, 100% { box-shadow: 0 0 0 0 rgba(52, 211, 153, 0.7), 0 0 18px rgba(34, 211, 238, 0.5); transform: scale(1); }
      50% { box-shadow: 0 0 0 10px rgba(52, 211, 153, 0), 0 0 28px rgba(99, 102, 241, 0.85); transform: scale(1.05); }
    }
    @keyframes waveBounce {
      0%, 100% { height: 4px; }
      50% { height: 14px; }
    }
    .ai-speaking { animation: sufiaPulse 1.1s infinite ease-in-out; }
    .wave-bar { width: 3px; height: 4px; border-radius: 999px; background: #34d399; transition: height 0.1s; }
    .wave-active .wave-bar:nth-child(1) { animation: waveBounce 0.6s infinite 0.0s; }
    .wave-active .wave-bar:nth-child(2) { animation: waveBounce 0.6s infinite 0.15s; }
    .wave-active .wave-bar:nth-child(3) { animation: waveBounce 0.6s infinite 0.3s; }
    .wave-active .wave-bar:nth-child(4) { animation: waveBounce 0.6s infinite 0.45s; }
  </style>
</head>
<body class="min-h-screen p-2.5 pb-12">
  <div class="max-w-2xl mx-auto space-y-3">

    <!-- Top Header with New Animated AI Girl Avatar Logo -->
    <div class="glass rounded-2xl p-3 flex items-center justify-between gap-2">
      <div class="flex items-center gap-3">
        <div id="aiLogo" class="w-12 h-12 rounded-full bg-gradient-to-br from-emerald-400 via-teal-500 to-indigo-600 flex items-center justify-center border-2 border-emerald-400/70 shadow-lg shrink-0 overflow-hidden p-0.5">
          <svg viewBox="0 0 64 64" class="w-full h-full rounded-full bg-slate-900" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="bgGradNew" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#0f172a"/>
                <stop offset="100%" stop-color="#1e1b4b"/>
              </linearGradient>
              <linearGradient id="hairGradNew" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#f472b6"/>
                <stop offset="50%" stop-color="#a855f7"/>
                <stop offset="100%" stop-color="#38bdf8"/>
              </linearGradient>
              <linearGradient id="ringGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#34d399"/>
                <stop offset="100%" stop-color="#22d3ee"/>
              </linearGradient>
            </defs>
            <rect width="64" height="64" rx="32" fill="url(#bgGradNew)"/>
            <path d="M12 36 C11 12, 53 12, 52 36 L55 58 C46 62, 18 62, 9 58 Z" fill="url(#hairGradNew)"/>
            <path d="M26 45 L38 45 L41 60 L23 60 Z" fill="#f9d8c5"/>
            <path d="M15 62 C18 50, 26 48, 32 48 C38 48, 46 50, 49 62 Z" fill="#1e293b" stroke="url(#ringGrad)" stroke-width="1.5"/>
            <ellipse cx="32" cy="31" rx="11.5" ry="13.5" fill="#ffe8d6"/>
            <path d="M19 26 C21 14, 43 14, 45 26 C40 20, 34 19, 32 23 C28 19, 23 20, 19 26 Z" fill="url(#hairGradNew)"/>
            <ellipse cx="27.2" cy="31.5" rx="2" ry="2.4" fill="#1e1b4b"/>
            <ellipse cx="36.8" cy="31.5" rx="2" ry="2.4" fill="#1e1b4b"/>
            <circle cx="28" cy="30.6" r="0.8" fill="#ffffff"/>
            <circle cx="37.6" cy="30.6" r="0.8" fill="#ffffff"/>
            <path d="M28 38 Q32 41.5 36 38" fill="none" stroke="#e11d48" stroke-width="1.7" stroke-linecap="round"/>
            <circle cx="22.5" cy="35" r="2.2" fill="#fb7185" opacity="0.35"/>
            <circle cx="41.5" cy="35" r="2.2" fill="#fb7185" opacity="0.35"/>
            <path d="M18 30 C18 14, 46 14, 46 30" fill="none" stroke="url(#ringGrad)" stroke-width="2"/>
            <circle cx="16.5" cy="31" r="3" fill="#34d399"/>
            <circle cx="47.5" cy="31" r="3" fill="#22d3ee"/>
          </svg>
        </div>
        <div>
          <div class="flex items-center gap-2">
            <span id="connDot" class="w-2.5 h-2.5 rounded-full bg-slate-500"></span>
            <span class="font-bold text-sm text-white">সুফিয়া v4</span>
            <span class="text-[9px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold">v4/153</span>
            <span id="speakTag" class="hidden text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-semibold">কথা বলছে...</span>
            <div id="voiceWave" class="hidden flex items-center gap-0.5 h-4 px-1.5 rounded bg-emerald-950/80 border border-emerald-500/40">
              <div class="wave-bar"></div>
              <div class="wave-bar"></div>
              <div class="wave-bar"></div>
              <div class="wave-bar"></div>
            </div>
          </div>
          <div id="statusText" class="text-[11px] text-slate-400">অফ — Start Live চাপুন</div>
        </div>
      </div>
      <div id="guardBadge" class="text-[10px] font-semibold px-2 py-1 rounded-full bg-slate-800 text-slate-300 border border-slate-700 text-center">
        Guard: ...
      </div>
    </div>

    <!-- Settings & Pair Selector -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="flex gap-2">
        <input id="apiKeyInput" type="password" placeholder="Gemini API Key"
          class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
        <select id="voiceSelect" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white">
          <option value="Kore">Kore</option>
          <option value="Aoede">Aoede</option>
          <option value="Puck">Puck</option>
          <option value="Charon">Charon</option>
        </select>
        <button onclick="saveSettings()" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-bold px-3 rounded-xl text-xs">Save</button>
      </div>

      <div class="grid grid-cols-3 gap-2">
        <select id="styleSelect" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-[11px] text-white">
          <option value="Calm Coach">🎯 Calm Coach</option>
          <option value="Strict Guard">🛡️ Strict Guard</option>
          <option value="Friendly">😊 Friendly</option>
        </select>
        <select id="pairPreset" onchange="onPairPresetChange()" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-[11px] text-white">
          <option value="EURUSD">EURUSD</option>
          <option value="GBPUSD">GBPUSD</option>
          <option value="USDJPY">USDJPY</option>
          <option value="EURJPY">EURJPY</option>
          <option value="XAUUSD">XAUUSD (Gold)</option>
          <option value="BTCUSDT">BTCUSDT</option>
          <option value="ETHUSDT">ETHUSDT</option>
        </select>
        <input id="pairInput" value="EURUSD" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-[11px] text-white uppercase font-semibold text-center" />
      </div>

      <div class="flex gap-2">
        <button onclick="loadTradingViewChart()" class="flex-1 bg-emerald-600 hover:bg-emerald-500 text-white font-bold py-2 rounded-xl text-xs">
          📈 লাইভ চার্ট লোড করুন
        </button>
        <select id="tfSelect" onchange="loadTradingViewChart()" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white font-semibold">
          <option value="1">1m</option>
          <option value="5" selected>5m</option>
          <option value="15">15m</option>
          <option value="60">1H</option>
          <option value="240">4H</option>
        </select>
      </div>
    </div>

    <!-- Dual View: TradingView Live Chart & Photo/Camera/Screen -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="grid grid-cols-2 gap-2">
        <button id="tabChartBtn" onclick="switchViewTab('chart')" class="bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-[11px]">📊 Live Chart (TradingView)</button>
        <button id="tabMediaBtn" onclick="switchViewTab('media')" class="bg-slate-800 text-slate-300 font-semibold py-1.5 rounded-xl text-[11px]">👁️ Photo / Camera / Screen</button>
      </div>

      <div id="chartTabBox" class="rounded-xl overflow-hidden border border-slate-700 bg-slate-950 h-72">
        <div id="tv_chart_container" class="w-full h-full"></div>
      </div>

      <div id="mediaTabBox" class="hidden relative rounded-xl overflow-hidden border border-slate-700 bg-slate-950 min-h-[220px] flex items-center justify-center">
        <video id="previewVideo" autoplay playsinline muted class="hidden w-full max-h-72 object-contain bg-black"></video>
        <img id="previewImg" class="hidden w-full max-h-72 object-contain bg-black" alt="Chart Preview" />
        <div id="mediaPlaceholder" class="text-center p-4 space-y-1">
          <div class="text-emerald-400 font-bold text-sm">Pro Chart OCR + SMC + All-Vision Coach</div>
          <div class="text-[11px] text-slate-400">ব্যালেন্স, LIVE/OTC, ক্যান্ডেল, FVG, সাপ্লাই-ডিমান্ড ও যেকোনো ছবি বিশ্লেষণ</div>
        </div>
      </div>

      <!-- Main Control Buttons -->
      <div class="grid grid-cols-3 gap-2">
        <button id="liveBtn" onclick="toggleLive()" class="bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold py-2.5 rounded-xl text-xs">🎙️ Start Live</button>
        <button id="screenBtn" onclick="startScreenShare()" class="bg-indigo-600 hover:bg-indigo-500 text-white font-bold py-2.5 rounded-xl text-xs">🖥️ Screen</button>
        <button id="cameraBtn" onclick="startCamera()" class="bg-slate-700 hover:bg-slate-600 text-white font-bold py-2.5 rounded-xl text-xs">📷 Camera</button>
      </div>

      <div class="grid grid-cols-3 gap-2">
        <label class="bg-slate-800 hover:bg-slate-700 border border-slate-600 text-white font-bold py-2 rounded-xl text-[11px] text-center cursor-pointer flex items-center justify-center">
          📸 Chart Photo
          <input id="photoInput" type="file" accept="image/*" onchange="onPhotoSelected(event)" class="hidden" />
        </label>
        <button id="captureBtn" onclick="captureLiveChartAndMark()" class="bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold py-2 rounded-xl text-[11px]">
          📸 চার্ট ক্যাপচার ও মার্ক
        </button>
        <button id="muteBtn" onclick="toggleMute()" class="bg-slate-800 hover:bg-slate-700 border border-slate-600 text-white font-bold py-2 rounded-xl text-[11px]">🔇 Mute</button>
      </div>
    </div>

    <!-- Action Bar & AI Output -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="flex flex-wrap gap-2">
        <button id="signalBtn" onclick="triggerScan('signal')" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">📡 Signal Now</button>
        <button id="autoSigBtn" onclick="toggleAutoSignal()" class="bg-indigo-600 hover:bg-indigo-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">⚡ Auto Signal: OFF</button>
        <button id="deepScanBtn" onclick="triggerScan('deep')" class="bg-sky-600 hover:bg-sky-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">🔍 Deep Scan</button>
        <button id="stopBtn" onclick="stopAllAudioPlayback()" class="bg-rose-600 hover:bg-rose-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">✋ থামো</button>
      </div>

      <div class="flex gap-2">
        <input id="chatInput" placeholder="সুফিয়াকে কিছু বলো বা পেয়ার লিখো (যেমন: ক্যামেরা খোলো / চার্ট মার্ক করো)"
          onkeydown="if(event.key==='Enter') sendTextToAI();"
          class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
        <button onclick="sendTextToAI()" class="bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold px-4 rounded-xl text-xs">পাঠাও</button>
      </div>

      <div class="bg-slate-950/90 border border-slate-800 rounded-xl p-2.5">
        <div class="text-[10px] font-bold text-slate-400 mb-1">LIVE TRANSCRIPT / SIGNAL</div>
        <div id="aiTranscript" class="text-xs text-emerald-200 leading-relaxed min-h-[36px] whitespace-pre-wrap">Start Live চাপলে সুফিয়া বাংলায় কথা বলবে...</div>
      </div>

      <div id="logBox" class="bg-slate-950/70 border border-slate-800 rounded-xl p-2 max-h-32 overflow-y-auto text-[11px] font-mono space-y-1"></div>
    </div>

    <!-- Marked Chart Card -->
    <div id="markedPhotoCard" class="hidden glass rounded-2xl p-3 space-y-2 border border-emerald-500/40">
      <div class="flex items-center justify-between">
        <div class="text-xs font-bold text-emerald-400">🖼️ মার্ক করা চার্ট (সাপ্লাই, ডিমান্ড, SNR ও ভলিউম)</div>
        <div class="flex gap-1.5">
          <button onclick="openMarkedFullscreen()" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-bold px-2.5 py-1 rounded-lg text-[10px]">
            🔍 বড় করে দেখুন
          </button>
          <button onclick="downloadMarkedChart()" class="bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold px-2.5 py-1 rounded-lg text-[10px]">
            ডাউনলোড
          </button>
        </div>
      </div>
      <div class="rounded-xl overflow-hidden border border-slate-700 bg-slate-950">
        <img id="markedOutputImg" onclick="openMarkedFullscreen()" class="w-full h-auto block cursor-zoom-in" alt="Marked Chart" />
      </div>
      <div class="text-[11px] text-slate-300 leading-relaxed bg-slate-900/80 p-2 rounded-xl">
        <span class="text-red-300 font-semibold">● সাপ্লাই/রেজিস্ট্যান্স:</span> বিক্রির চাপের জায়গা &nbsp;|&nbsp;
        <span class="text-amber-300 font-semibold">● EQ/SNR:</span> মূল ব্রেকআউট লেভেল &nbsp;|&nbsp;
        <span class="text-emerald-300 font-semibold">● ডিমান্ড/সাপোর্ট:</span> কেনার চাপের জায়গা
      </div>
    </div>

    <!-- Full Discipline & Guard Panel (Inside /coach) -->
    <div class="glass rounded-2xl p-3 space-y-2.5 border border-sky-500/30">
      <div class="flex items-center justify-between">
        <div class="text-xs font-bold text-sky-400">🛡️ ট্রেডিং ডিসিপ্লিন ও গার্ড প্যানেল</div>
        <button onclick="resetDay()" class="bg-slate-800 hover:bg-slate-700 border border-slate-600 text-slate-200 px-2.5 py-1 rounded-lg text-[10px] font-semibold">
          Reset Day
        </button>
      </div>

      <div class="grid grid-cols-3 gap-2 text-center">
        <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-2">
          <div class="text-[10px] text-slate-400">আজকের ট্রেড</div>
          <div id="guardTradesVal" class="text-sm font-bold text-white">0/5</div>
        </div>
        <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-2">
          <div class="text-[10px] text-slate-400">আজকের PnL</div>
          <div id="guardPnlVal" class="text-sm font-bold text-emerald-400">0%</div>
        </div>
        <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-2">
          <div class="text-[10px] text-slate-400">টানা লস</div>
          <div id="guardConsecVal" class="text-sm font-bold text-amber-400">0/3</div>
        </div>
      </div>

      <div id="guardBlockAlert" class="hidden bg-red-950/80 border border-red-500/60 rounded-xl p-2.5 space-y-2">
        <div id="guardBlockReason" class="text-[11px] text-red-200 font-semibold"></div>
        <div class="flex gap-2">
          <input id="unlockPinInput" type="password" placeholder="Unlock PIN (ডিফল্ট: 1234)"
            class="flex-1 bg-slate-900 border border-red-500/50 rounded-lg px-2.5 py-1.5 text-xs text-white outline-none" />
          <button onclick="unlockGuard()" class="bg-red-600 hover:bg-red-500 text-white font-bold px-3 rounded-lg text-xs">
            Unlock
          </button>
        </div>
      </div>

      <div class="flex gap-2">
        <input id="pnlInput" type="number" step="0.1" placeholder="PnL % (e.g. -0.5 or 1.0)"
          class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
        <button onclick="logTrade()" class="bg-slate-700 hover:bg-slate-600 text-white font-semibold px-3 rounded-xl text-xs">+ Log Trade</button>
      </div>
    </div>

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

  <canvas id="workCanvas" class="hidden"></canvas>

<script>
  let ws = null;
  let
