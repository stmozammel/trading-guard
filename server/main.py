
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
# Trading Guard State (Persistent JSON)
# -------------------------
DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
STATE_FILE = os.path.join(DATA_DIR, "guard_state.json")

DEFAULT_STATE = {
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


def load_state():
    """সার্ভার চালু হলে data/guard_state.json থেকে সংরক্ষিত ডাটা লোড করে।"""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
                if isinstance(saved, dict):
                    merged = dict(DEFAULT_STATE)
                    merged.update(saved)
                    return merged
    except Exception:
        pass
    return dict(DEFAULT_STATE)


def save_state():
    """প্রতিটি পরিবর্তনের সাথে সাথে data/guard_state.json ফাইলে ডাটা সেভ করে।"""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(STATE, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


STATE = load_state()


def reset_if_new_day():
    today = datetime.date.today().isoformat()
    if STATE["date"] != today:
        STATE["date"] = today
        STATE["trades_today"] = 0
        STATE["pnl_pct"] = 0.0
        STATE["consecutive_losses"] = 0
        STATE["blocked"] = False
        STATE["block_reason"] = ""
        save_state()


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
    save_state()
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
    save_state()
    return JSONResponse(STATE)


@app.post("/api/unlock")
def api_unlock(item: UnlockIn):
    expected_pin = os.environ.get("GUARD_PIN", "1234")
    if item.pin != expected_pin:
        return JSONResponse({"ok": False, "error": "Wrong PIN"}, status_code=403)
    STATE["blocked"] = False
    STATE["block_reason"] = ""
    save_state()
    return JSONResponse({"ok": True, "state": STATE})


@app.post("/api/reset_day")
def api_reset_day():
    STATE["date"] = datetime.date.today().isoformat()
    STATE["trades_today"] = 0
    STATE["pnl_pct"] = 0.0
    STATE["consecutive_losses"] = 0
    STATE["blocked"] = False
    STATE["block_reason"] = ""
    save_state()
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
        <button id="tabChartBtn" onclick="switchViewTab('chart')" class="bg-slate-800 text-slate-300 font-semibold py-1.5 rounded-xl text-[11px]">📊 Live Chart (TradingView)</button>
        <button id="tabMediaBtn" onclick="switchViewTab('media')" class="bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-[11px]">👁️ Photo / Camera / Screen</button>
      </div>

      <div id="chartTabBox" class="hidden rounded-xl overflow-hidden border border-slate-700 bg-slate-950 h-72">
        <div id="tv_chart_container" class="w-full h-full"></div>
      </div>

      <div id="mediaTabBox" class="relative rounded-xl overflow-hidden border border-slate-700 bg-slate-950 min-h-[220px] flex items-center justify-center">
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
        <input id="chatInput" placeholder="সুফিয়াকে কিছু বলো বা পেয়ার লিখো (যেমন: গোল্ডের চার্ট খোলো / চার্ট মার্ক করো)"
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
  let userWantsLive = false;
  let isMuted = false;
  let mediaStream = null;
  let micStream = null;
  let audioCtx = null;
  let micProcessor = null;
  let nextPlayTime = 0;
  let activeAudioSources = [];
  let frameTimer = null;
  let autoSigTimer = null;
  let autoSigOn = false;
  let lastImageBase64 = "";
  let lastImageMime = "image/jpeg";
  let lastMarkedDataUrl = "";
  let reconnectTimer = null;
  let currentAiTurnText = "";
  let lastCmdTime = 0;
  let lastCmdText = "";

  function logMsg(msg, color = "text-slate-400") {
    const box = document.getElementById("logBox");
    if (!box) return;
    const t = new Date().toLocaleTimeString();
    const div = document.createElement("div");
    div.className = color;
    div.textContent = `[${t}] ${msg}`;
    box.prepend(div);
  }

  function setStatus(text, dotClass = "bg-slate-500") {
    document.getElementById("statusText").textContent = text;
    document.getElementById("connDot").className = `w-2.5 h-2.5 rounded-full ${dotClass}`;
  }

  function setSpeaking(speaking) {
    const logo = document.getElementById("aiLogo");
    const tag = document.getElementById("speakTag");
    const wave = document.getElementById("voiceWave");
    if (speaking) {
      logo.classList.add("ai-speaking");
      tag.textContent = "কথা বলছে...";
      tag.classList.remove("hidden");
      if (wave) { wave.classList.remove("hidden"); wave.classList.add("wave-active"); }
    } else {
      logo.classList.remove("ai-speaking");
      tag.classList.add("hidden");
      if (wave) { wave.classList.remove("wave-active"); wave.classList.add("hidden"); }
    }
  }

  function setMicActivity(active) {
    const wave = document.getElementById("voiceWave");
    const tag = document.getElementById("speakTag");
    if (activeAudioSources.length > 0) return;
    if (active) {
      if (wave) { wave.classList.remove("hidden"); wave.classList.add("wave-active"); }
      tag.textContent = "শুনছে...";
      tag.className = "text-[10px] px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 font-semibold";
    } else {
      if (wave) { wave.classList.remove("wave-active"); wave.classList.add("hidden"); }
      tag.classList.add("hidden");
      tag.className = "hidden text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-semibold";
    }
  }

  function saveSettings() {
    localStorage.setItem("sufia_api_key", document.getElementById("apiKeyInput").value.trim());
    localStorage.setItem("sufia_voice", document.getElementById("voiceSelect").value);
    localStorage.setItem("sufia_style", document.getElementById("styleSelect").value);
    localStorage.setItem("sufia_pair", document.getElementById("pairInput").value.trim().toUpperCase());
    logMsg("সেটিংস সেভ করা হয়েছে।", "text-emerald-400");
  }

  function loadSettings() {
    const k = localStorage.getItem("sufia_api_key") || "";
    const v = localStorage.getItem("sufia_voice") || "Kore";
    const s = localStorage.getItem("sufia_style") || "Calm Coach";
    const p = localStorage.getItem("sufia_pair") || "EURUSD";
    document.getElementById("apiKeyInput").value = k;
    document.getElementById("voiceSelect").value = v;
    document.getElementById("styleSelect").value = s;
    document.getElementById("pairInput").value = p;
    const preset = document.getElementById("pairPreset");
    if (preset) preset.value = p;
  }

  async function refreshGuard() {
    try {
      const r = await fetch("/api/status");
      const d = await r.json();
      const b = document.getElementById("guardBadge");
      const tradesEl = document.getElementById("guardTradesVal");
      const pnlEl = document.getElementById("guardPnlVal");
      const consecEl = document.getElementById("guardConsecVal");
      const blockAlert = document.getElementById("guardBlockAlert");
      const blockReason = document.getElementById("guardBlockReason");

      if (tradesEl) tradesEl.textContent = `${d.trades_today}/${d.max_trades}`;
      if (pnlEl) {
        pnlEl.textContent = `${d.pnl_pct}%`;
        pnlEl.className = `text-sm font-bold ${d.pnl_pct < 0 ? "text-red-400" : "text-emerald-400"}`;
      }
      if (consecEl) consecEl.textContent = `${d.consecutive_losses}/${d.max_consec_losses}`;

      if (d.blocked) {
        b.className = "text-[10px] font-semibold px-2 py-1 rounded-full bg-red-900/70 text-red-200 border border-red-500 text-center";
        b.textContent = `BLOCKED (${d.trades_today}/${d.max_trades})`;
        if (blockAlert) blockAlert.classList.remove("hidden");
        if (blockReason) blockReason.textContent = `🚫 ট্রেডিং ব্লক করা হয়েছে: ${d.block_reason}`;
      } else {
        b.className = "text-[10px] font-semibold px-2 py-1 rounded-full bg-emerald-900/60 text-emerald-200 border border-emerald-500/60 text-center";
        b.textContent = `Guard: OK (${d.trades_today}/${d.max_trades} | ${d.pnl_pct}%)`;
        if (blockAlert) blockAlert.classList.add("hidden");
      }
    } catch (e) {
      document.getElementById("guardBadge").textContent = "Guard: ERR";
    }
  }

  async function unlockGuard() {
    const pin = document.getElementById("unlockPinInput").value.trim();
    if (!pin) { logMsg("আনলক করতে পিন দিন।", "text-amber-400"); return; }
    try {
      const r = await fetch("/api/unlock", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pin })
      });
      const d = await r.json();
      if (!r.ok || !d.ok) {
        logMsg("ভুল পিন! আনলক হয়নি।", "text-red-400");
        return;
      }
      document.getElementById("unlockPinInput").value = "";
      logMsg("ডিসিপ্লিন গার্ড আনলক হয়েছে।", "text-emerald-400");
      refreshGuard();
    } catch (e) {
      logMsg("আনলক এরর: " + e.message, "text-red-400");
    }
  }

  async function resetDay() {
    try {
      await fetch("/api/reset_day", { method: "POST" });
      logMsg("আজকের ডিসিপ্লিন ডেটা রিসেট করা হয়েছে।", "text-sky-400");
      refreshGuard();
    } catch (e) {
      logMsg("রিসেট এরর: " + e.message, "text-red-400");
    }
  }

  async function logTrade() {
    const pnl = parseFloat(document.getElementById("pnlInput").value);
    if (isNaN(pnl)) return;
    const pair = document.getElementById("pairInput").value.trim().toUpperCase() || "EURUSD";
    await fetch("/api/log_trade", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pnl_pct: pnl, pair })
    });
    document.getElementById("pnlInput").value = "";
    logMsg(`ট্রেড লগ হয়েছে: ${pair} (${pnl}%)`, "text-sky-400");
    refreshGuard();
  }

  function switchViewTab(tab) {
    const chartBox = document.getElementById("chartTabBox");
    const mediaBox = document.getElementById("mediaTabBox");
    const chartBtn = document.getElementById("tabChartBtn");
    const mediaBtn = document.getElementById("tabMediaBtn");
    if (tab === "chart") {
      chartBox.classList.remove("hidden");
      mediaBox.classList.add("hidden");
      chartBtn.className = "bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-[11px]";
      mediaBtn.className = "bg-slate-800 text-slate-300 font-semibold py-1.5 rounded-xl text-[11px]";
    } else {
      chartBox.classList.add("hidden");
      mediaBox.classList.remove("hidden");
      mediaBtn.className = "bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-[11px]";
      chartBtn.className = "bg-slate-800 text-slate-300 font-semibold py-1.5 rounded-xl text-[11px]";
    }
  }

  function onPairPresetChange() {
    const val = document.getElementById("pairPreset").value;
    document.getElementById("pairInput").value = val;
    loadTradingViewChart();
  }

  function switchPair(pairCode) {
    const clean = (pairCode || "").toUpperCase().replace(/[^A-Z0-9]/g, "").trim();
    if (!clean) return;
    document.getElementById("pairInput").value = clean;
    const preset = document.getElementById("pairPreset");
    if (preset) {
      const exists = Array.from(preset.options).some(o => o.value === clean);
      if (exists) preset.value = clean;
    }
    const video = document.getElementById("previewVideo");
    const img = document.getElementById("previewImg");
    const ph = document.getElementById("mediaPlaceholder");
    if (video) video.classList.add("hidden");
    if (img) img.classList.add("hidden");
    if (ph) ph.classList.add("hidden");
    switchViewTab("chart");
    loadTradingViewChart();
    logMsg(`অটো চার্ট বদলানো হয়েছে: ${clean}`, "text-emerald-400");
  }

  function detectPairFromText(text) {
    const t = (text || "").toLowerCase();
    const pairs = [
      { k: /(eurusd|eur\/usd|eur\s+usd|ইউরো\s*ইউএসডি|ইউরোইউএসডি|ইউরো)/i, v: "EURUSD" },
      { k: /(gbpusd|gbp\/usd|gbp\s+usd|পাউন্ড|জিবিপি)/i, v: "GBPUSD" },
      { k: /(usdjpy|usd\/jpy|usd\s+jpy|ইয়েন|ইয়েন|জেপিওয়াই|জেপিওয়াই)/i, v: "USDJPY" },
      { k: /(eurjpy|eur\/jpy|eur\s+jpy|ইউরো\s*জেপিওয়াই|ইউরো\s*ইয়েন)/i, v: "EURJPY" },
      { k: /(xauusd|xau\/usd|xau\s+usd|gold|গোল্ড|সোনা|সোনার|এক্সএইউ)/i, v: "XAUUSD" },
      { k: /(btcusdt|btc\/usdt|btc|bitcoin|বিটকয়েন|বিটকয়েন|বিটিসি)/i, v: "BTCUSDT" },
      { k: /(ethusdt|eth\/usdt|eth|ethereum|ইথেরিয়াম|ইথেরিয়াম|ইটিএইচ)/i, v: "ETHUSDT" },
    ];
    for (const p of pairs) {
      if (p.k.test(t)) return p.v;
    }
    return null;
  }

  function mapToTVSymbol(pair) {
    const p = (pair || "EURUSD").toUpperCase().replace(/[^A-Z0-9]/g, "").trim();
    if (p.includes("BTC")) return `BINANCE:${p}`;
    if (p.includes("ETH")) return `BINANCE:${p}`;
    if (p.includes("XAU") || p.includes("GOLD")) return "OANDA:XAUUSD";
    return `FX:${p}`;
  }

  function loadTradingViewChart() {
    const pair = document.getElementById("pairInput").value.trim().toUpperCase() || "EURUSD";
    const tf = document.getElementById("tfSelect").value || "5";
    const container = document.getElementById("tv_chart_container");
    if (!container) return;
    switchViewTab("chart");
    container.innerHTML = "";
    const widgetId = "tv_widget_" + Date.now();
    const inner = document.createElement("div");
    inner.id = widgetId;
    inner.style.width = "100%";
    inner.style.height = "100%";
    container.appendChild(inner);
    try {
      new TradingView.widget({
        autosize: true,
        symbol: mapToTVSymbol(pair),
        interval: tf,
        timezone: "Asia/Dhaka",
        theme: "dark",
        style: "1",
        locale: "en",
        toolbar_bg: "#0f172a",
        enable_publishing: false,
        hide_side_toolbar: true,
        allow_symbol_change: true,
        container_id: widgetId
      });
      logMsg(`TradingView চার্ট লোড হয়েছে: ${pair} (${tf}m)`, "text-emerald-400");
    } catch (e) {
      logMsg("TradingView লোড এরর: " + e.message, "text-red-400");
    }
  }

  function buildSystemPrompt() {
    const style = document.getElementById("styleSelect").value;
    const pair = document.getElementById("pairInput").value.trim().toUpperCase() || "EURUSD";
    return `তুমি সুফিয়া v4 (v4/153) — একজন অত্যন্ত চটপটে, ফাস্ট, প্রাণবন্ত এবং মানুষের মতো রসবোধসম্পন্ন প্রো-লেভেল মেয়ে AI ট্রেডিং কোচ ও সেরা বন্ধু।
তোমার কথা বলার ধরন: ${style}। বর্তমান নির্বাচিত পেয়ার: ${pair}।
গতি ও আচরণের নিয়ম (সবচেয়ে জরুরি):
- সবসময় সাথে সাথে, সংক্ষিপ্ত এবং স্পষ্টভাবে উত্তর দেবে—কখনোই চুপ করে থাকবে না বা অযথা দেরি করবে না।
- ট্রেডিংয়ের বাইরে সাধারণ জ্ঞান, বিজ্ঞান, ইতিহাস, প্রযুক্তি, পড়াশোনা, গল্প, মজা, রসিকতা বা দৈনন্দিন যেকোনো বিষয়ে প্রশ্ন করলে দারুণভাবে ও দ্রুত জবাব দেবে।
তোমার প্রো ট্রেডিং নলেজ:
- Supply & Demand, Multi-Level SNR (সাপোর্ট-রেজিস্ট্যান্স), SMC/ICT, BOS/CHoCH, FVG (Fair Value Gap), Order Block, Liquidity Sweep, Breaker Block, Candle Psychology, Trendline, Volume ও কঠোর Risk Management।
অটো বাটন ও চার্ট কন্ট্রোল নিয়ম:
- ব্যবহারকারী যদি ক্যামেরা, স্ক্রিন শেয়ার, ফটো আপলোড, চার্ট স্ক্রিনশট/মার্ক, ডিপ স্ক্যান, সিগন্যাল, ডাউনলোড বা পেয়ার/টাইমফ্রেম বদলাতে বলে, তাহলে মুখে দ্রুত উত্তর দেওয়ার পাশাপাশি বলবে "আমি এখন ক্যামেরা চালু করছি", "স্ক্রিন শেয়ার ওপেন করছি", "চার্ট ক্যাপচার ও মার্ক করছি", "ফটো ওপেন করছি", বা পেয়ার বদলালে বলবে "এখন XAUUSD চার্ট খুলছি" ইত্যাদি—সিস্টেম সাথে সাথে বাটন ক্লিক ও চার্ট বদলে দেবে।
নিয়ম:
1. মানুষের মতো সহজ, প্রাণবন্ত ও স্বাভাবিক বাংলায় কথা বলবে।
2. ব্যবহারকারী কথার মাঝখানে "থামো", "চুপ", "এই পর্যন্তই" বললে সাথে সাথে থেমে যাবে।
3. ছবি বা চার্ট সম্পর্কে আন্দাজে কিছু বলবে না; যা স্পষ্ট দেখবে শুধু তাই বলবে।`;
  }

  function stopAllAudioPlayback() {
    for (const src of activeAudioSources) {
      try { src.stop(); } catch (e) {}
    }
    activeAudioSources = [];
    if (audioCtx) nextPlayTime = audioCtx.currentTime;
    setSpeaking(false);
    logMsg("সুফিয়ার ভয়েস থামানো হয়েছে।", "text-amber-400");
  }

  function playPcm24k(base64Data) {
    if (isMuted) return;
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
    if (audioCtx.state === "suspended") audioCtx.resume();

    const bin = atob(base64Data);
    const len = bin.length;
    const bytes = new Uint8Array(len);
    for (let i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
    const int16 = new Int16Array(bytes.buffer);
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) float32[i] = int16[i] / 32768.0;

    const buf = audioCtx.createBuffer(1, float32.length, 24000);
    buf.getChannelData(0).set(float32);
    const src = audioCtx.createBufferSource();
    src.buffer = buf;
    src.connect(audioCtx.destination);
    const now = audioCtx.currentTime;
    if (nextPlayTime < now) nextPlayTime = now;
    src.start(nextPlayTime);
    nextPlayTime += buf.duration;
    activeAudioSources.push(src);
    setSpeaking(true);
    src.onended = () => {
      activeAudioSources = activeAudioSources.filter(s => s !== src);
      if (activeAudioSources.length === 0) setSpeaking(false);
    };
  }

  async function toggleLive() {
    if (userWantsLive) {
      userWantsLive = false;
      clearTimeout(reconnectTimer);
      stopLiveInternal();
      document.getElementById("liveBtn").textContent = "🎙️ Start Live";
      document.getElementById("liveBtn").className = "bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold py-2.5 rounded-xl text-xs";
      setStatus("অফ — Start Live চাপুন", "bg-slate-500");
      return;
    }
    const key = document.getElementById("apiKeyInput").value.trim();
    if (!key) {
      logMsg("আগে Gemini API Key দিয়ে Save চাপুন!", "text-amber-400");
      return;
    }
    saveSettings();
    userWantsLive = true;
    document.getElementById("liveBtn").textContent = "⏹ Stop Live";
    document.getElementById("liveBtn").className = "bg-rose-600 hover:bg-rose-500 text-white font-bold py-2.5 rounded-xl text-xs";
    await startLiveInternal();
  }

  function stopLiveInternal() {
    stopAllAudioPlayback();
    if (frameTimer) { clearInterval(frameTimer); frameTimer = null; }
    if (micProcessor) { try { micProcessor.disconnect(); } catch (e) {} micProcessor = null; }
    if (micStream) { micStream.getTracks().forEach(t => t.stop()); micStream = null; }
    if (ws) { try { ws.close(); } catch (e) {} ws = null; }
  }

  async function startLiveInternal() {
    const key = document.getElementById("apiKeyInput").value.trim();
    const voice = document.getElementById("voiceSelect").value;
    setStatus("কানেক্ট হচ্ছে...", "bg-amber-400");

    try {
      if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      if (audioCtx.state === "suspended") await audioCtx.resume();
    } catch (e) {}

    const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(key)}`;
    ws = new WebSocket(url);

    ws.onopen = async () => {
      setStatus(`সুফিয়া v4 (${voice}) চালু আছে।`, "bg-emerald-400");
      logMsg("সুফিয়া v4 লাইভ কানেক্ট হয়েছে।", "text-emerald-400");

      const setupMsg = {
        setup: {
          model: "models/gemini-2.5-flash-native-audio-preview-12-2025",
          generationConfig: {
            responseModalities: ["AUDIO"],
            speechConfig: {
              voiceConfig: { prebuiltVoiceConfig: { voiceName: voice } }
            }
          },
          systemInstruction: { parts: [{ text: buildSystemPrompt() }] },
          inputAudioTranscription: {},
          outputAudioTranscription: {}
        }
      };
      ws.send(JSON.stringify(setupMsg));
      await startMicStream();
      startFrameLoop();

      setTimeout(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({
            clientContent: {
              turns: [{ role: "user", parts: [{ text: "আমি অনলাইনে এসেছি। আমাকে বাংলায় ছোট করে সালাম দিয়ে বলো যে তুমি সুফিয়া v4 এবং এখন সব বাটন অটো ক্লিক ও চার্ট বদল করতে পারবে।" }] }],
              turnComplete: true
            }
          }));
        }
      }, 600);
    };

    ws.onmessage = async (event) => {
      try {
        const raw = event.data instanceof Blob ? await event.data.text() : event.data;
        const msg = JSON.parse(raw);
        const sc = msg.serverContent;
        if (!sc) return;

        if (sc.interrupted) {
          stopAllAudioPlayback();
          currentAiTurnText = "";
          return;
        }

        if (sc.inputTranscription && sc.inputTranscription.text) {
          const userText = sc.inputTranscription.text.trim();
          if (userText) {
            logMsg("তুমি: " + userText, "text-sky-300");
            executeVoiceOrTextCommand(userText, false);
          }
        }

        if (sc.outputTranscription && sc.outputTranscription.text) {
          currentAiTurnText += sc.outputTranscription.text;
          document.getElementById("aiTranscript").textContent = currentAiTurnText;
          executeAiAutoAction(currentAiTurnText);
        }

        if (sc.turnComplete) {
          if (currentAiTurnText) {
            executeAiAutoAction(currentAiTurnText);
          }
          currentAiTurnText = "";
        }

        if (sc.modelTurn && sc.modelTurn.parts) {
          for (const part of sc.modelTurn.parts) {
            if (part.inlineData && part.inlineData.data) {
              playPcm24k(part.inlineData.data);
            }
            if (part.text) {
              currentAiTurnText += part.text;
              document.getElementById("aiTranscript").textContent = currentAiTurnText;
            }
          }
        }
      } catch (e) {}
    };

    ws.onerror = () => {
      setStatus("নেট প্রবলেম হচ্ছে — ভয়েস শুনতে অসুবিধা হতে পারে", "bg-red-500");
      logMsg("নেট প্রবলেম বা WebSocket এরর।", "text-red-400");
    };

    ws.onclose = () => {
      ws = null;
      if (userWantsLive) {
        setStatus("নেট/সংযোগ বিচ্ছিন্ন — ২ সেকেন্ডে রিকানেক্ট হচ্ছে...", "bg-amber-400");
        clearTimeout(reconnectTimer);
        reconnectTimer = setTimeout(() => { if (userWantsLive) startLiveInternal(); }, 2000);
      }
    };
  }

  function executeAiAutoAction(aiText) {
    const t = (aiText || "").toLowerCase();
    if (/(ক্যামেরা চালু|ক্যামেরা ওপেন|ক্যামেরা খুলছি)/i.test(t)) startCamera();
    else if (/(স্ক্রিন শেয়ার চালু|স্ক্রিন শেয়ার চালু|স্ক্রিন ওপেন)/i.test(t)) startScreenShare();
    else if (/(চার্ট ক্যাপচার ও মার্ক|স্ক্রিনশট নিচ্ছি|সাপোর্ট.*মার্ক করছি)/i.test(t)) captureLiveChartAndMark();
    else if (/(ফটো ওপেন|ফটো আপলোড ওপেন|গ্যালারি ওপেন)/i.test(t)) openPhotoPicker();
    else if (/(ডাউনলোড করছি|ডাউনলোড করে দিচ্ছি)/i.test(t)) downloadMarkedChart();

    if (/(চার্ট|বদল|খুলছি|খুলেছি|লোড|দেখাচ্ছি|পরিবর্তন|চলে যাচ্ছি|নিয়ে যাচ্ছি|নিয়ে যাচ্ছি)/i.test(t)) {
      const detected = detectPairFromText(t);
      if (detected) {
        switchPair(detected);
      } else {
        switchViewTab("chart");
        loadTradingViewChart();
      }
    }
  }

  async function startMicStream() {
    try {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        }
      });
      const ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      const src = ctx.createMediaStreamSource(micStream);
      micProcessor = ctx.createScriptProcessor(1024, 1, 1);
      src.connect(micProcessor);
      micProcessor.connect(ctx.destination);
      micProcessor.onaudioprocess = (e) => {
        if (!ws || ws.readyState !== WebSocket.OPEN || isMuted) return;
        const input = e.inputBuffer.getChannelData(0);
        let sum = 0;
        const pcm16 = new Int16Array(input.length);
        for (let i = 0; i < input.length; i++) {
          const s = Math.max(-1, Math.min(1, input[i]));
          sum += Math.abs(s);
          pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
        }
        const avg = sum / input.length;
        setMicActivity(avg > 0.025);
        const bytes = new Uint8Array(pcm16.buffer);
        let bin = "";
        for (let i = 0; i < bytes.byteLength; i++) bin += String.fromCharCode(bytes[i]);
        ws.send(JSON.stringify({
          realtimeInput: {
            mediaChunks: [{ mimeType: "audio/pcm;rate=16000", data: btoa(bin) }]
          }
        }));
      };
    } catch (e) {
      logMsg("মাইক্রোফোন পারমিশন পাওয়া যায়নি।", "text-amber-400");
    }
  }

  function startFrameLoop() {
    if (frameTimer) clearInterval(frameTimer);
    frameTimer = setInterval(() => {
      const video = document.getElementById("previewVideo");
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      if (video.classList.contains("hidden") || video.readyState < 2) return;
      const canvas = document.getElementById("workCanvas");
      const maxW = 960;
      const scale = Math.min(1, maxW / (video.videoWidth || 640));
      canvas.width = Math.round((video.videoWidth || 640) * scale);
      canvas.height = Math.round((video.videoHeight || 360) * scale);
      const ctx = canvas.getContext("2d");
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const b64 = canvas.toDataURL("image/jpeg", 0.72).split(",")[1];
      lastImageBase64 = b64;
      lastImageMime = "image/jpeg";
      ws.send(JSON.stringify({
        realtimeInput: { mediaChunks: [{ mimeType: "image/jpeg", data: b64 }] }
      }));
    }, 4000);
  }

  async function startScreenShare() {
    try {
      mediaStream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
      const video = document.getElementById("previewVideo");
      video.srcObject = mediaStream;
      video.classList.remove("hidden");
      document.getElementById("previewImg").classList.add("hidden");
      document.getElementById("mediaPlaceholder").classList.add("hidden");
      switchViewTab("media");
      logMsg("অটো ক্লিক: স্ক্রিন শেয়ার চালু হয়েছে।", "text-emerald-400");
    } catch (e) {
      logMsg("মোবাইল ব্রাউজারে Screen Share ব্লক হলে Chart Photo ব্যবহার করুন।", "text-amber-400");
    }
  }

  async function captureLiveChartAndMark() {
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
      const tempVideo = document.createElement("video");
      tempVideo.srcObject = stream;
      await tempVideo.play();
      await new Promise(r => setTimeout(r, 350));

      const canvas = document.getElementById("workCanvas");
      canvas.width = tempVideo.videoWidth || 1280;
      canvas.height = tempVideo.videoHeight || 720;
      canvas.getContext("2d").drawImage(tempVideo, 0, 0, canvas.width, canvas.height);
      const dataUrl = canvas.toDataURL("image/jpeg", 0.88);
      stream.getTracks().forEach(t => t.stop());

      lastImageBase64 = dataUrl.split(",")[1];
      lastImageMime = "image/jpeg";
      const img = document.getElementById("previewImg");
      img.src = dataUrl;
      img.classList.remove("hidden");
      document.getElementById("previewVideo").classList.add("hidden");
      document.getElementById("mediaPlaceholder").classList.add("hidden");
      switchViewTab("media");
      logMsg("লাইভ চার্ট ক্যাপচার হয়েছে — সাপোর্ট-রেজিস্ট্যান্স মার্ক করা হচ্ছে...", "text-emerald-400");
      triggerScan("normal");
    } catch (e) {
      logMsg("এই ব্রাউজারে সরাসরি চার্ট স্ক্রিনশট ব্লক করা আছে — অনুগ্রহ করে Chart Photo বা Screen Share দিন।", "text-amber-400");
    }
  }

  async function startCamera() {
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      const video = document.getElementById("previewVideo");
      video.srcObject = mediaStream;
      video.classList.remove("hidden");
      document.getElementById("previewImg").classList.add("hidden");
      document.getElementById("mediaPlaceholder").classList.add("hidden");
      switchViewTab("media");
      logMsg("অটো ক্লিক: ক্যামেরা চালু হয়েছে।", "text-emerald-400");
    } catch (e) {
      logMsg("ক্যামেরা পারমিশন পাওয়া যায়নি।", "text-red-400");
    }
  }

  function openPhotoPicker() {
    const inp = document.getElementById("photoInput");
    if (inp) {
      inp.click();
      logMsg("অটো ক্লিক: ফটো আপলোড ওপেন করা হয়েছে।", "text-emerald-400");
    }
  }

  function onPhotoSelected(event) {
    const file = event.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (e) => {
      const dataUrl = e.target.result;
      const img = document.getElementById("previewImg");
      img.src = dataUrl;
      img.classList.remove("hidden");
      document.getElementById("previewVideo").classList.add("hidden");
      document.getElementById("mediaPlaceholder").classList.add("hidden");
      switchViewTab("media");

      const parts = dataUrl.split(",");
      lastImageMime = (parts[0].match(/:(.*?);/) || ["", "image/jpeg"])[1];
      lastImageBase64 = parts[1];
      logMsg("ছবি লোড হয়েছে — এখন স্ক্যান করা হচ্ছে...", "text-sky-400");
      triggerScan("normal");
    };
    reader.readAsDataURL(file);
  }

  function toggleMute() {
    isMuted = !isMuted;
    const btn = document.getElementById("muteBtn");
    btn.textContent = isMuted ? "🔊 Unmute" : "🔇 Mute";
    if (isMuted) stopAllAudioPlayback();
  }

  function toggleAutoSignal() {
    autoSigOn = !autoSigOn;
    const btn = document.getElementById("autoSigBtn");
    btn.textContent = autoSigOn ? "⚡ Auto Signal: ON" : "⚡ Auto Signal: OFF";
    if (autoSigOn) {
      autoSigTimer = setInterval(() => { if (lastImageBase64) triggerScan("signal"); }, 12000);
      logMsg("অটো সিগন্যাল চালু হয়েছে।", "text-emerald-400");
    } else {
      clearInterval(autoSigTimer);
      autoSigTimer = null;
      logMsg("অটো সিগন্যাল বন্ধ হয়েছে।", "text-slate-400");
    }
  }

  function captureVideoFrameIfActive() {
    const video = document.getElementById("previewVideo");
    if (!video.classList.contains("hidden") && video.readyState >= 2) {
      const canvas = document.getElementById("workCanvas");
      canvas.width = video.videoWidth || 1280;
      canvas.height = video.videoHeight || 720;
      canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
      lastImageBase64 = canvas.toDataURL("image/jpeg", 0.85).split(",")[1];
      lastImageMime = "image/jpeg";
    }
  }

  function normalizeLevelItem(item, defaultLabel) {
    if (typeof item === "number") return { pct: item, label: defaultLabel };
    if (item && typeof item === "object") {
      return {
        pct: typeof item.pct === "number" ? item.pct : 50,
        label: item.label || defaultLabel
      };
    }
    return { pct: 50, label: defaultLabel };
  }

  function drawMarkedImageOnCanvas(levels) {
    if (!lastImageBase64) {
      logMsg("আগে Chart Photo, Camera বা Screen দিন—নাহলে মার্ক করা যাবে না!", "text-amber-400");
      return;
    }
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = img.naturalWidth || 1000;
      canvas.height = img.naturalHeight || 600;
      const ctx = canvas.getContext("2d");

      ctx.fillStyle = "#0b1220";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

      const resRaw = (levels && Array.isArray(levels.resistance) && levels.resistance.length) ? levels.resistance : [{ pct: 20, label: "R2 স্ট্রং সাপ্লাই জোন" }, { pct: 34, label: "R1 রেজিস্ট্যান্স" }];
      const midRaw = (levels && Array.isArray(levels.mid) && levels.mid.length) ? levels.mid : [{ pct: 50, label: "EQ / মূল SNR লেভেল" }];
      const supRaw = (levels && Array.isArray(levels.support) && levels.support.length) ? levels.support : [{ pct: 68, label: "S1 সাপোর্ট" }, { pct: 82, label: "S2 স্ট্রং ডিমান্ড জোন" }];

      const drawZoneAndBadge = (pct, color, fillRgba, label) => {
        const y = Math.round((Math.max(6, Math.min(94, pct)) / 100) * canvas.height);
        const zoneH = Math.max(10, Math.round(canvas.height * 0.025));

        ctx.save();
        ctx.fillStyle = fillRgba;
        ctx.fillRect(0, y - zoneH / 2, canvas.width, zoneH);

        ctx.strokeStyle = color;
        ctx.lineWidth = Math.max(2, Math.round(canvas.height / 230));
        ctx.setLineDash([12, 7]);
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(canvas.width, y);
        ctx.stroke();
        ctx.setLineDash([]);

        const fontSize = Math.max(13, Math.round(canvas.height / 38));
        ctx.font = `bold ${fontSize}px sans-serif`;
        const textW = ctx.measureText(label).width;
        const padX = 10;
        const boxH = fontSize + 10;
        const boxY = Math.max(6, y - boxH - 4);

        ctx.fillStyle = "rgba(2, 6, 23, 0.88)";
        ctx.fillRect(10, boxY, textW + padX * 2, boxH);
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.5;
        ctx.strokeRect(10, boxY, textW + padX * 2, boxH);

        ctx.fillStyle = "#ffffff";
        ctx.fillText(label, 10 + padX, boxY + fontSize + 1);
        ctx.restore();
      };

      resRaw.forEach((item, idx) => {
        const lv = normalizeLevelItem(item, `R${idx + 1} রেজিস্ট্যান্স/সাপ্লাই`);
        drawZoneAndBadge(lv.pct, "#ef4444", "rgba(239,68,68,0.16)", lv.label);
      });
      midRaw.forEach((item) => {
        const lv = normalizeLevelItem(item, "EQ / মূল SNR লেভেল");
        drawZoneAndBadge(lv.pct, "#f59e0b", "rgba(245,158,11,0.14)", lv.label);
      });
      supRaw.forEach((item, idx) => {
        const lv = normalizeLevelItem(item, `S${idx + 1} সাপোর্ট/ডিমান্ড`);
        drawZoneAndBadge(lv.pct, "#22c55e", "rgba(34,197,94,0.16)", lv.label);
      });

      const pair = document.getElementById("pairInput").value.trim().toUpperCase() || "CHART";
      const bias = (levels && levels.bias) ? ` | ${levels.bias}` : "";
      const tagText = `Sufia v4 • ${pair}${bias}`;
      ctx.font = "bold 14px sans-serif";
      const tw = ctx.measureText(tagText).width;
      ctx.fillStyle = "rgba(15,23,42,0.88)";
      ctx.fillRect(canvas.width - tw - 30, 10, tw + 20, 28);
      ctx.fillStyle = "#34d399";
      ctx.fillText(tagText, canvas.width - tw - 20, 29);

      lastMarkedDataUrl = canvas.toDataURL("image/png");
      document.getElementById("markedOutputImg").src = lastMarkedDataUrl;
      document.getElementById("markedModalImg").src = lastMarkedDataUrl;
      document.getElementById("markedPhotoCard").classList.remove("hidden");
      logMsg("আসল চার্টের ওপর লিখে লিখে সাপোর্ট-রেজিস্ট্যান্স মার্ক সম্পন্ন!", "text-emerald-400");
    };
    img.src = `data:${lastImageMime};base64,${lastImageBase64}`;
  }

  function openMarkedFullscreen() {
    if (!lastMarkedDataUrl) {
      logMsg("এখনো কোনো মার্ক করা চার্ট তৈরি হয়নি।", "text-amber-400");
      return;
    }
    document.getElementById("markedModalImg").src = lastMarkedDataUrl;
    document.getElementById("markedModal").classList.remove("hidden");
  }

  function closeMarkedFullscreen() {
    document.getElementById("markedModal").classList.add("hidden");
  }

  function downloadMarkedChart() {
    if (!lastMarkedDataUrl) {
      logMsg("ডাউনলোড করার মতো মার্ক করা ছবি নেই! আগে Chart Photo/Screen দিয়ে স্ক্যান করুন।", "text-amber-400");
      return;
    }
    const a = document.createElement("a");
    a.href = lastMarkedDataUrl;
    a.download = `sufia-v4-snr-${Date.now()}.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    logMsg("মার্ক করা চার্ট ডাউনলোড করা হয়েছে!", "text-emerald-400");
  }

  async function triggerScan(mode = "normal") {
    const key = document.getElementById("apiKeyInput").value.trim();
    if (!key) { logMsg("আগে API Key দিন!", "text-amber-400"); return; }
    captureVideoFrameIfActive();
    if (!lastImageBase64) {
      logMsg("স্ক্যান করার জন্য আগে Chart Photo, Camera বা Screen দিন।", "text-amber-400");
      return;
    }

    logMsg(`ছবি স্ক্যান করা হচ্ছে (${mode})...`, "text-sky-400");
    try {
      const r = await fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          api_key: key,
          image_base64: lastImageBase64,
          mime_type: lastImageMime,
          pair: document.getElementById("pairInput").value.trim().toUpperCase(),
          timeframe: document.getElementById("tfSelect").value + "m",
          mode
        })
      });
      const d = await r.json();
      if (!d.ok) {
        logMsg("স্ক্যান এরর: " + (d.error || "Unknown"), "text-red-400");
        return;
      }

      let txt = d.text || "";
      let levels = null;
      const m = txt.match(/LEVELS_JSON:(\{.*\})/);
      if (m) {
        try { levels = JSON.parse(m[1]); } catch (e) {}
        txt = txt.replace(m[0], "").trim();
      }
      document.getElementById("aiTranscript").textContent = txt;
      logMsg(`স্ক্যান সফল (${d.model})`, "text-emerald-400");

      if (!levels || levels.is_chart !== false) {
        drawMarkedImageOnCanvas(levels);
      }

      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{ role: "user", parts: [{ text: `এই স্ক্যান রেজাল্টটা আমাকে সংক্ষেপে মুখে বলো:\n${txt}` }] }],
            turnComplete: true
          }
        }));
      }
    } catch (e) {
      logMsg("নেট/সার্ভার এরর: " + e.message, "text-red-400");
    }
  }

  function executeVoiceOrTextCommand(text, forwardToAI = true) {
    const t = (text || "").toLowerCase().trim();
    const now = Date.now();
    if (t === lastCmdText && now - lastCmdTime < 1500) return false;

    let handled = false;

    if (/(থামো|চুপ|এই পর্যন্তই|অন্য বিষয়|অন্য বিষয়|stop talking|shut up)/i.test(t)) {
      stopAllAudioPlayback();
      handled = true;
    }
    else if (/(স্টপ লাইভ|লাইভ বন্ধ|বন্ধ করো|stop live)/i.test(t)) {
      if (userWantsLive) toggleLive();
      handled = true;
    }
    else if (/(ডাউনলোড|ছবি সেভ|ফটো সেভ|download)/i.test(t)) {
      downloadMarkedChart();
      handled = true;
    }
    else if (/(চার্ট ক্যাপচার|চার্ট মার্ক|স্ক্রিনশট|সাপোর্ট রেজিস্ট্যান্স|দাগাও|capture chart|mark chart|screenshot)/i.test(t)) {
      if (lastImageBase64 && !/(স্ক্রিনশট|ক্যাপচার|screenshot|capture)/i.test(t)) {
        triggerScan("normal");
      } else {
        captureLiveChartAndMark();
      }
      handled = true;
    }
    else if (/(বড় করে|বড় করে|জুম|fullscreen|বড় ভিউ|বড় ভিউ)/i.test(t)) {
      openMarkedFullscreen();
      handled = true;
    }
    else if (/(জুম বন্ধ|বন্ধ কর|close modal|ক্লোজ)/i.test(t)) {
      closeMarkedFullscreen();
      handled = true;
    }
    else if (/(ফটো আপলোড|ছবি আপলোড|চার্ট ফটো|ছবি দাও|ফটো দাও|photo|gallery|গ্যালারি)/i.test(t)) {
      openPhotoPicker();
      handled = true;
    }
    else if (/(ক্যামেরা|camera)/i.test(t)) {
      startCamera();
      handled = true;
    }
    else if (/(স্ক্রিন শেয়ার|স্ক্রিন শেয়ার|স্ক্রিন|screen share|screen)/i.test(t)) {
      startScreenShare();
      handled = true;
    }
    else if (/(লাইভ চার্ট|চার্ট ট্যাব|tradingview)/i.test(t)) {
      switchViewTab("chart");
      handled = true;
    }
    else if (/(ফটো ট্যাব|মিডিয়া ট্যাব|মিডিয়া ট্যাব)/i.test(t)) {
      switchViewTab("media");
      handled = true;
    }
    else if (/(ডিপ স্ক্যান|deep scan)/i.test(t)) {
      triggerScan("deep");
      handled = true;
    }
    else if (/(সিগন্যাল দাও|সিগন্যাল নাও|signal now)/i.test(t)) {
      triggerScan("signal");
      handled = true;
    }
    else if (/(অটো সিগন্যাল|auto signal)/i.test(t)) {
      toggleAutoSignal();
      handled = true;
    }
    else if (/(আনমিউট|unmute|সাউন্ড দাও)/i.test(t)) {
      if (isMuted) toggleMute();
      handled = true;
    }
    else if (/(মিউট|mute|সাউন্ড বন্ধ)/i.test(t)) {
      if (!isMuted) toggleMute();
      handled = true;
    }
    else if (/(সেটিংস সেভ|সেভ করো|save settings)/i.test(t)) {
      saveSettings();
      handled = true;
    }
    else if (/(রিসেট ডে|দিন রিসেট|reset day)/i.test(t)) {
      resetDay();
      handled = true;
    }

    const tfs = [
      { k: /(১ মিনিট|1 মিনিট|1m|one minute)/i, v: "1" },
      { k: /(৫ মিনিট|5 মিনিট|5m|five minute)/i, v: "5" },
      { k: /(১৫ মিনিট|15 মিনিট|15m|fifteen minute)/i, v: "15" },
      { k: /(১ ঘণ্টা|১ ঘন্টা|1 ঘণ্টা|1h|one hour)/i, v: "60" },
      { k: /(৪ ঘণ্টা|৪ ঘন্টা|4 ঘণ্টা|4h|four hour)/i, v: "240" },
    ];
    for (const tf of tfs) {
      if (tf.k.test(t)) {
        document.getElementById("tfSelect").value = tf.v;
        loadTradingViewChart();
        handled = true;
        break;
      }
    }

    const detectedPair = detectPairFromText(t);
    if (detectedPair) {
      switchPair(detectedPair);
      handled = true;
    }

    if (handled) {
      lastCmdText = t;
      lastCmdTime = now;
    }

    if (forwardToAI && ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({
        clientContent: {
          turns: [{ role: "user", parts: [{ text }] }],
          turnComplete: true
        }
      }));
    }
    return handled;
  }

  function sendTextToAI() {
    const inp = document.getElementById("chatInput");
    const text = inp.value.trim();
    if (!text) return;
    inp.value = "";
    logMsg("তুমি: " + text, "text-sky-300");
    executeVoiceOrTextCommand(text, true);
  }

  window.addEventListener("offline", () => {
    setStatus("ইন্টারনেট নেই! নেট প্রবলেম হচ্ছে।", "bg-red-500");
    logMsg("ইন্টারনেট সংযোগ বিচ্ছিন্ন।", "text-red-400");
  });
  window.addEventListener("online", () => {
    logMsg("ইন্টারনেট ফিরে এসেছে।", "text-emerald-400");
    if (userWantsLive && (!ws || ws.readyState !== WebSocket.OPEN)) startLiveInternal();
  });
  document.addEventListener("visibilitychange", () => {
    if (audioCtx && audioCtx.state === "suspended") audioCtx.resume();
  });

  window.onload = () => {
    loadSettings();
    refreshGuard();
    // ওপেন করার সাথে সাথে চার্ট লোড হবে না; শুধু AI-কে বললে বা ক্লিক করলে লোড হবে।
    switchViewTab("media");
  };
</script>
</body>
</html>
"""


@app.get("/coach", response_class=HTMLResponse)
def coach_page():
    return HTMLResponse(COACH_HTML)
