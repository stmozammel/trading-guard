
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
# Pydantic Models
# -------------------------
class TradeLogIn(BaseModel):
    pair: str = "EURUSD"
    pnl_pct: float = 0.0
    note: Optional[str] = ""


class UnlockIn(BaseModel):
    pin: str


class ScanIn(BaseModel):
    api_key: str
    image_base64: str
    mime_type: str = "image/jpeg"
    pair: Optional[str] = "EURUSD"
    timeframe: Optional[str] = "5m"
    mode: Optional[str] = "normal"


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


# -------------------------
# API Endpoints
# -------------------------
@app.get("/api/status")
def api_status():
    reset_if_new_day()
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
    <!-- Top Header -->
    <div class="glass rounded-2xl p-3 flex items-center justify-between gap-2">
      <div class="flex items-center gap-3">
        <div id="aiLogo" class="w-12 h-12 rounded-full bg-gradient-to-br from-emerald-400 via-teal-500 to-indigo-600 flex items-center justify-center border-2 border-emerald-400/70 shadow-lg shrink-0 overflow-hidden p-0.5">
          <svg viewBox="0 0 64 64" class="w-full h-full rounded-full bg-slate-900" xmlns="http://www.w3.org/2000/svg">
            <rect width="64" height="64" rx="32" fill="#0f172a"/>
            <ellipse cx="32" cy="31" rx="11.5" ry="13.5" fill="#ffe8d6"/>
            <path d="M19 26 C21 14, 43 14, 45 26 C40 20, 34 19, 32 23 C28 19, 23 20, 19 26 Z" fill="#a855f7"/>
            <ellipse cx="27.2" cy="31.5" rx="2" ry="2.4" fill="#1e1b4b"/>
            <ellipse cx="36.8" cy="31.5" rx="2" ry="2.4" fill="#1e1b4b"/>
            <path d="M28 38 Q32 41.5 36 38" fill="none" stroke="#e11d48" stroke-width="1.7" stroke-linecap="round"/>
          </svg>
        </div>
        <div>
          <div class="flex items-center gap-2">
            <span id="connDot" class="w-2.5 h-2.5 rounded-full bg-slate-500"></span>
            <span class="font-bold text-sm text-white">সুফিয়া v4</span>
            <span class="text-[9px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold">v4/153</span>
            <span id="speakTag" class="hidden text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-semibold">কথা বলছে...</span>
            <div id="voiceWave" class="hidden flex items-center gap-0.5 h-4 px-1.5 rounded bg-emerald-950/80 border border-emerald-500/40">
              <div class="wave-bar"></div><div class="wave-bar"></div><div class="wave-bar"></div><div class="wave-bar"></div>
            </div>
          </div>
          <div id="statusText" class="text-[11px] text-slate-400">অফ — Start Live চাপুন</div>
        </div>
      </div>
      <div id="guardBadge" class="text-[10px] font-semibold px-2 py-1 rounded-full bg-slate-800 text-slate-300 border border-slate-700 text-center">Guard: ...</div>
    </div>

    <!-- Settings & Pair Selector -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="flex gap-2">
        <input id="apiKeyInput" type="password" placeholder="Gemini API Key" class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
        <select id="voiceSelect" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white">
          <option value="Kore">Kore</option><option value="Aoede">Aoede</option><option value="Puck">Puck</option><option value="Charon">Charon</option>
        </select>
        <button onclick="saveSettings()" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-bold px-3 rounded-xl text-xs">Save</button>
      </div>
      <div class="grid grid-cols-3 gap-2">
        <select id="styleSelect" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-[11px] text-white">
          <option value="Calm Coach">🎯 Calm Coach</option><option value="Strict Guard">🛡️ Strict Guard</option><option value="Friendly">😊 Friendly</option>
        </select>
        <select id="pairPreset" onchange="onPairPresetChange()" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-[11px] text-white">
          <option value="EURUSD">EURUSD</option><option value="GBPUSD">GBPUSD</option><option value="USDJPY">USDJPY</option><option value="EURJPY">EURJPY</option><option value="XAUUSD">XAUUSD (Gold)</option><option value="BTCUSDT">BTCUSDT</option><option value="ETHUSDT">ETHUSDT</option>
        </select>
        <input id="pairInput" value="EURUSD" class="bg-slate-900 border border-slate-700 rounded-xl px-2 py-2 text-[11px] text-white uppercase font-semibold text-center" />
      </div>
      <div class="flex gap-2">
        <button onclick="loadTradingViewChart()" class="flex-1 bg-emerald-600 hover:bg-emerald-500 text-white font-bold py-2 rounded-xl text-xs">📈 লাইভ চার্ট লোড করুন</button>
        <select id="tfSelect" onchange="loadTradingViewChart()" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white font-semibold">
          <option value="1">1m</option><option value="5" selected>5m</option><option value="15">15m</option><option value="60">1H</option><option value="240">4H</option>
        </select>
      </div>
    </div>

    <!-- Dual View -->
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
      <div class="grid grid-cols-3 gap-2">
        <button id="liveBtn" onclick="toggleLive()" class="bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold py-2.5 rounded-xl text-xs">🎙️ Start Live</button>
        <button id="screenBtn" onclick="startScreenShare()" class="bg-indigo-600 hover:bg-indigo-500 text-white font-bold py-2.5 rounded-xl text-xs">🖥️ Screen</button>
        <button id="cameraBtn" onclick="startCamera()" class="bg-slate-700 hover:bg-slate-600 text-white font-bold py-2.5 rounded-xl text-xs">📷 Camera</button>
      </div>
      <div class="grid grid-cols-3 gap-2">
        <label class="bg-slate-800 hover:bg-slate-700 border border-slate-600 text-white font-bold py-2 rounded-xl text-[11px] text-center cursor-pointer flex items-center justify-center">
          📸 Chart Photo <input id="photoInput" type="file" accept="image/*" onchange="onPhotoSelected(event)" class="hidden" />
        </label>
        <button id="captureBtn" onclick="captureLiveChartAndMark()" class="bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold py-2 rounded-xl text-[11px]">📸 চার্ট ক্যাপচার ও মার্ক</button>
        <button id="muteBtn" onclick="toggleMute()" class="bg-slate-800 hover:bg-slate-700 border border-slate-600 text-white font-bold py-2 rounded-xl text-[11px]">🔇 Mute</button>
      </div>
    </div>

    <!-- Action Bar & Transcript -->
    <div class="glass rounded-2xl p-3 space-y-2.5">
      <div class="flex flex-wrap gap-2">
        <button id="signalBtn" onclick="triggerScan('signal')" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">📡 Signal Now</button>
        <button id="autoSigBtn" onclick="toggleAutoSignal()" class="bg-indigo-600 hover:bg-indigo-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">⚡ Auto Signal: OFF</button>
        <button id="deepScanBtn" onclick="triggerScan('deep')" class="bg-sky-600 hover:bg-sky-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">🔍 Deep Scan</button>
        <button id="stopBtn" onclick="stopAllAudioPlayback()" class="bg-rose-600 hover:bg-rose-500 text-white font-bold px-3 py-1.5 rounded-xl text-xs">✋ থামো</button>
      </div>
      <div class="flex gap-2">
        <input id="chatInput" placeholder="সুফিয়াকে কিছু বলো বা পেয়ার লিখো" onkeydown="if(event.key==='Enter') sendTextToAI();" class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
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
        <div class="text-xs font-bold text-emerald-400">🖼️ মার্ক করা চার্ট</div>
        <div class="flex gap-1.5">
          <button onclick="openMarkedFullscreen()" class="bg-sky-500 text-slate-950 font-bold px-2.5 py-1 rounded-lg text-[10px]">🔍 বড় করে দেখুন</button>
          <button onclick="downloadMarkedChart()" class="bg-amber-500 text-slate-950 font-bold px-2.5 py-1 rounded-lg text-[10px]">ডাউনলোড</button>
        </div>
      </div>
      <img id="markedOutputImg" onclick="openMarkedFullscreen()" class="w-full h-auto block cursor-zoom-in rounded-xl border border-slate-700" alt="Marked Chart" />
    </div>

    <!-- Discipline Panel -->
    <div class="glass rounded-2xl p-3 space-y-2.5 border border-sky-500/30">
      <div class="flex items-center justify-between">
        <div class="text-xs font-bold text-sky-400">🛡️ ট্রেডিং ডিসিপ্লিন ও গার্ড প্যানেল</div>
        <button onclick="resetDay()" class="bg-slate-800 hover:bg-slate-700 border border-slate-600 text-slate-200 px-2.5 py-1 rounded-lg text-[10px] font-semibold">Reset Day</button>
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
          <input id="unlockPinInput" type="password" placeholder="Unlock PIN (ডিফল্ট: 1234)" class="flex-1 bg-slate-900 border border-red-500/50 rounded-lg px-2.5 py-1.5 text-xs text-white outline-none" />
          <button onclick="unlockGuard()" class="bg-red-600 hover:bg-red-500 text-white font-bold px-3 rounded-lg text-xs">Unlock</button>
        </div>
      </div>
      <div class="flex gap-2">
        <input id="pnlInput" type="number" step="0.1" placeholder="PnL % (e.g. -0.5 or 1.0)" class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none" />
        <button onclick="logTrade()" class="bg-slate-700 hover:bg-slate-600 text-white font-semibold px-3 rounded-xl text-xs">+ Log Trade</button>
      </div>
    </div>

    <!-- Fullscreen Modal -->
    <div id="markedModal" class="hidden fixed inset-0 z-50 bg-slate-950/95 p-3 flex flex-col justify-center items-center">
      <div class="w-full max-w-4xl flex justify-between items-center mb-2">
        <div class="text-emerald-400 font-bold text-sm">📊 বড় ভিউ</div>
        <button onclick="closeMarkedFullscreen()" class="bg-red-600 text-white font-bold px-3 py-1.5 rounded-lg text-xs">✕ বন্ধ করুন</button>
      </div>
      <img id="markedModalImg" class="w-full max-w-4xl h-auto block rounded-xl border border-slate-700" alt="Fullscreen Marked Chart" />
    </div>
  </div>
  <canvas id="workCanvas" class="hidden"></canvas>
<script>
  let ws = null, userWantsLive = false, isMuted = false, mediaStream = null, micStream = null, audioCtx = null, micProcessor = null, nextPlayTime = 0, activeAudioSources = [], frameTimer = null, autoSigTimer = null, autoSigOn = false, lastImageBase64 = "", lastImageMime = "image/jpeg", lastMarkedDataUrl = "", reconnectTimer = null, currentAiTurnText = "", lastCmdTime = 0, lastCmdText = "";
  function logMsg(msg, color = "text-slate-400") { const box = document.getElementById("logBox"); if (!box) return; const div = document.createElement("div"); div.className = color; div.textContent = `[${new Date().toLocaleTimeString()}] ${msg}`; box.prepend(div); }
  function setStatus(text, dotClass = "bg-slate-500") { document.getElementById("statusText").textContent = text; document.getElementById("connDot").className = `w-2.5 h-2.5 rounded-full ${dotClass}`; }
  function setSpeaking(speaking) { const logo = document.getElementById("aiLogo"), tag = document.getElementById("speakTag"), wave = document.getElementById("voiceWave"); if (speaking) { logo.classList.add("ai-speaking"); tag.textContent = "কথা বলছে..."; tag.classList.remove("hidden"); if (wave) { wave.classList.remove("hidden"); wave.classList.add("wave-active"); } } else { logo.classList.remove("ai-speaking"); tag.classList.add("hidden"); if (wave) { wave.classList.remove("wave-active"); wave.classList.add("hidden"); } } }
  function saveSettings() { localStorage.setItem("sufia_api_key", document.getElementById("apiKeyInput").value.trim()); localStorage.setItem("sufia_voice", document.getElementById("voiceSelect").value); localStorage.setItem("sufia_style", document.getElementById("styleSelect").value); localStorage.setItem("sufia_pair", document.getElementById("pairInput").value.trim().toUpperCase()); logMsg("সেটিংস সেভ হয়েছে।", "text-emerald-400"); }
  function loadSettings() { document.getElementById("apiKeyInput").value = localStorage.getItem("sufia_api_key") || ""; document.getElementById("voiceSelect").value = localStorage.getItem("sufia_voice") || "Kore"; document.getElementById("styleSelect").value = localStorage.getItem("sufia_style") || "Calm Coach"; const p = localStorage.getItem("sufia_pair") || "EURUSD"; document.getElementById("pairInput").value = p; const pr = document.getElementById("pairPreset"); if (pr) pr.value = p; }
  async function refreshGuard() { try { const r = await fetch("/api/status"); const d = await r.json(); document.getElementById("guardTradesVal").textContent = `${d.trades_today}/${d.max_trades}`; const pnlEl = document.getElementById("guardPnlVal"); pnlEl.textContent = `${d.pnl_pct}%`; pnlEl.className = `text-sm font-bold ${d.pnl_pct < 0 ? "text-red-400" : "text-emerald-400"}`; document.getElementById("guardConsecVal").textContent = `${d.consecutive_losses}/${d.max_consec_losses}`; const b = document.getElementById("guardBadge"), alertEl = document.getElementById("guardBlockAlert"); if (d.blocked) { b.textContent = `BLOCKED (${d.trades_today}/${d.max_trades})`; b.className = "text-[10px] font-semibold px-2 py-1 rounded-full bg-red-900/70 text-red-200 border border-red-500 text-center"; alertEl.classList.remove("hidden"); document.getElementById("guardBlockReason").textContent = `🚫 ব্লক করা হয়েছে: ${d.block_reason}`; } else { b.textContent = `Guard: OK (${d.trades_today}/${d.max_trades} | ${d.pnl_pct}%)`; b.className = "text-[10px] font-semibold px-2 py-1 rounded-full bg-emerald-900/60 text-emerald-200 border border-emerald-500/60 text-center"; alertEl.classList.add("hidden"); } } catch (e) { document.getElementById("guardBadge").textContent = "Guard: ERR"; } }
  async function unlockGuard() { const pin = document.getElementById("unlockPinInput").value.trim(); if (!pin) return; const r = await fetch("/api/unlock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin }) }); const d = await r.json(); if (!r.ok || !d.ok) { logMsg("ভুল পিন!", "text-red-400"); return; } document.getElementById("unlockPinInput").value = ""; refreshGuard(); }
  async function resetDay() { await fetch("/api/reset_day", { method: "POST" }); logMsg("ডিসিপ্লিন রিসেট হয়েছে।", "text-sky-400"); refreshGuard(); }
  async function logTrade() { const pnl = parseFloat(document.getElementById("pnlInput").value); if (isNaN(pnl)) return; const pair = document.getElementById("pairInput").value.trim().toUpperCase() || "EURUSD"; await fetch("/api/log_trade", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pnl_pct: pnl, pair }) }); document.getElementById("pnlInput").value = ""; refreshGuard(); }
  function switchViewTab(tab) { const c = document.getElementById("chartTabBox"), m = document.getElementById("mediaTabBox"), cb = document.getElementById("tabChartBtn"), mb = document.getElementById("tabMediaBtn"); if (tab === "chart") { c.classList.remove("hidden"); m.classList.add("hidden"); cb.className = "bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-[11px]"; mb.className = "bg-slate-800 text-slate-300 font-semibold py-1.5 rounded-xl text-[11px]"; } else { c.classList.add("hidden"); m.classList.remove("hidden"); mb.className = "bg-emerald-600 text-white font-bold py-1.5 rounded-xl text-[11px]"; cb.className = "bg-slate-800 text-slate-300 font-semibold py-1.5 rounded-xl text-[11px]"; } }
  function onPairPresetChange() { document.getElementById("pairInput").value = document.getElementById("pairPreset").value; loadTradingViewChart(); }
  function switchPair(pairCode) { const clean = (pairCode || "").toUpperCase().replace(/[^A-Z0-9]/g, "").trim(); if (!clean) return; document.getElementById("pairInput").value = clean; const v = document.getElementById("previewVideo"), i = document.getElementById("previewImg"), ph = document.getElementById("mediaPlaceholder"); if (v) v.classList.add("hidden"); if (i) i.classList.add("hidden"); if (ph) ph.classList.add("hidden"); switchViewTab("chart"); loadTradingViewChart(); }
  function mapToTVSymbol(pair) { const p = (pair || "EURUSD").toUpperCase().replace(/[^A-Z0-9]/g, "").trim(); if (p.includes("BTC") || p.includes("ETH")) return `BINANCE:${p}`; if (p.includes("XAU") || p.includes("GOLD")) return "OANDA:XAUUSD"; return `FX:${p}`; }
  function loadTradingViewChart() { const pair = document.getElementById("pairInput").value.trim().toUpperCase() || "EURUSD", tf = document.getElementById("tfSelect").value || "5", container = document.getElementById("tv_chart_container"); if (!container) return; switchViewTab("chart"); container.innerHTML = ""; const wid = "tv_" + Date.now(); const d = document.createElement("div"); d.id = wid; d.style.width = "100%"; d.style.height = "100%"; container.appendChild(d); try { new TradingView.widget({ autosize: true, symbol: mapToTVSymbol(pair), interval: tf, timezone: "Asia/Dhaka", theme: "dark", style: "1", locale: "en", hide_side_toolbar: true, allow_symbol_change: true, container_id: wid }); } catch (e) {} }
  function stopAllAudioPlayback() { activeAudioSources.forEach(s => { try { s.stop(); } catch (e) {} }); activeAudioSources = []; if (audioCtx) nextPlayTime = audioCtx.currentTime; setSpeaking(false); }
  function toggleMute() { isMuted = !isMuted; document.getElementById("muteBtn").textContent = isMuted ? "🔊 Unmute" : "🔇 Mute"; if (isMuted) stopAllAudioPlayback(); }
  function openMarkedFullscreen() { if (!lastMarkedDataUrl) return; document.getElementById("markedModalImg").src = lastMarkedDataUrl; document.getElementById("markedModal").classList.remove("hidden"); }
  function closeMarkedFullscreen() { document.getElementById("markedModal").classList.add("hidden"); }
  function downloadMarkedChart() { if (!lastMarkedDataUrl) return; const a = document.createElement("a"); a.href = lastMarkedDataUrl; a.download = `sufia-v4-snr-${Date.now()}.png`; a.click(); }
  function toggleAutoSignal() { autoSigOn = !autoSigOn; document.getElementById("autoSigBtn").textContent = autoSigOn ? "⚡ Auto Signal: ON" : "⚡ Auto Signal: OFF"; }
  async function startCamera() { try { mediaStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false }); const v = document.getElementById("previewVideo"); v.srcObject = mediaStream; v.classList.remove("hidden"); document.getElementById("previewImg").classList.add("hidden"); document.getElementById("mediaPlaceholder").classList.add("hidden"); switchViewTab("media"); } catch (e) {} }
  async function startScreenShare() { try { mediaStream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false }); const v = document.getElementById("previewVideo"); v.srcObject = mediaStream; v.classList.remove("hidden"); document.getElementById("previewImg").classList.add("hidden"); document.getElementById("mediaPlaceholder").classList.add("hidden"); switchViewTab("media"); } catch (e) {} }
  function onPhotoSelected(event) { const f = event.target.files[0]; if (!f) return; const r = new FileReader(); r.onload = (e) => { const url = e.target.result; const i = document.getElementById("previewImg"); i.src = url; i.classList.remove("hidden"); document.getElementById("previewVideo").classList.add("hidden"); document.getElementById("mediaPlaceholder").classList.add("hidden"); switchViewTab("media"); lastImageBase64 = url.split(",")[1]; triggerScan("normal"); }; r.readAsDataURL(f); }
  async function captureLiveChartAndMark() { startScreenShare(); }
  async function triggerScan(mode = "normal") { const key = document.getElementById("apiKeyInput").value.trim(); if (!key || !lastImageBase64) return; try { const r = await fetch("/api/scan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ api_key: key, image_base64: lastImageBase64, mime_type: lastImageMime, pair: document.getElementById("pairInput").value, timeframe: document.getElementById("tfSelect").value + "m", mode }) }); const d = await r.json(); if (d.ok) document.getElementById("aiTranscript").textContent = d.text; } catch (e) {} }
  function buildSystemPrompt() {
    const style = document.getElementById("styleSelect").value || "Calm Coach";
    const pair = document.getElementById("pairInput").value.trim().toUpperCase() || "EURUSD";
    const tf = document.getElementById("tfSelect").value || "5";
    return `তুমি সুফিয়া v4 (v4/153) — একজন ফাস্ট, প্রাণবন্ত ও বন্ধুত্বপূর্ণ বাংলা লাইভ AI ট্রেডিং কোচ।
স্টাইল: ${style} | পেয়ার: ${pair} | টাইমফ্রেম: ${tf}m।
১. সবসময় সংক্ষিপ্ত, স্পষ্ট ও দ্রুত বাংলায় উত্তর দেবে—কখনোই চুপ থাকবে না।
২. ট্রেডিংয়ের বাইরেও যেকোনো সাধারণ প্রশ্ন, আড্ডা বা রসিকতার উত্তর স্বাভাবিকভাবে দেবে।
৩. ব্যবহারকারী কোনো পেয়ারের নাম বললে (যেমন গোল্ড, EURUSD, GBPUSD, BTC) বলবে চার্ট বদলে দিয়েছি।`;
  }
  function base64ToArrayBuffer(b64) {
    const bin = atob(b64);
    const len = bin.length;
    const bytes = new Uint8Array(len);
    for (let i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
    return bytes.buffer;
  }
  function arrayBufferToBase64(buf) {
    const bytes = new Uint8Array(buf);
    let bin = "";
    for (let i = 0; i < bytes.byteLength; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  }
  function playPcmAudioChunk(b64Pcm, sampleRate = 24000) {
    if (isMuted) return;
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state === "suspended") audioCtx.resume();
    const buf = base64ToArrayBuffer(b64Pcm);
    const int16 = new Int16Array(buf);
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) float32[i] = int16[i] / 32768.0;
    const audioBuffer = audioCtx.createBuffer(1, float32.length, sampleRate);
    audioBuffer.copyToChannel(float32, 0);
    const src = audioCtx.createBufferSource();
    src.buffer = audioBuffer;
    src.connect(audioCtx.destination);
    const now = audioCtx.currentTime;
    if (nextPlayTime < now) nextPlayTime = now;
    src.start(nextPlayTime);
    nextPlayTime += audioBuffer.duration;
    activeAudioSources.push(src);
    setSpeaking(true);
    src.onended = () => {
      activeAudioSources = activeAudioSources.filter(s => s !== src);
      if (activeAudioSources.length === 0) setSpeaking(false);
    };
  }
  function detectAndSwitchPair(text) {
    const t = (text || "").toLowerCase();
    if (/gold|গোল্ড|সোনা|xau/.test(t)) return switchPair("XAUUSD");
    if (/gbp\s*usd|জিবিপি|পাউন্ড/.test(t)) return switchPair("GBPUSD");
    if (/eur\s*usd|ইউরো\s*ইউএসডি/.test(t)) return switchPair("EURUSD");
    if (/usd\s*jpy|ইয়েন|ইয়েন/.test(t)) return switchPair("USDJPY");
    if (/eur\s*jpy/.test(t)) return switchPair("EURJPY");
    if (/btc|বিটকয়েন|বিটকয়েন/.test(t)) return switchPair("BTCUSDT");
    if (/eth|ইথেরিয়াম|ইথেরিয়াম/.test(t)) return switchPair("ETHUSDT");
  }
  async function startMicStream() {
    micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state === "suspended") await audioCtx.resume();
    const source = audioCtx.createMediaStreamSource(micStream);
    micProcessor = audioCtx.createScriptProcessor(4096, 1, 1);
    micProcessor.onaudioprocess = (e) => {
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      const input = e.inputBuffer.getChannelData(0);
      const ratio = audioCtx.sampleRate / 16000;
      const outLen = Math.floor(input.length / ratio);
      const pcm = new Int16Array(outLen);
      for (let i = 0; i < outLen; i++) {
        const s = Math.max(-1, Math.min(1, input[Math.floor(i * ratio)]));
        pcm[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
      }
      ws.send(JSON.stringify({ realtimeInput: { mediaChunks: [{ mimeType: "audio/pcm;rate=16000", data: arrayBufferToBase64(pcm.buffer) }] } }));
    };
    source.connect(micProcessor);
    micProcessor.connect(audioCtx.destination);
  }
  function stopLiveSession() {
    userWantsLive = false;
    if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
    if (ws) { try { ws.close(); } catch (e) {} ws = null; }
    if (micProcessor) { try { micProcessor.disconnect(); } catch (e) {} micProcessor = null; }
    if (micStream) { micStream.getTracks().forEach(t => t.stop()); micStream = null; }
    stopAllAudioPlayback();
    document.getElementById("liveBtn").textContent = "🎙️ Start Live";
    document.getElementById("liveBtn").className = "bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold py-2.5 rounded-xl text-xs";
    setStatus("অফ — Start Live চাপুন", "bg-slate-500");
  }
  async function connectLiveWS() {
    const apiKey = document.getElementById("apiKeyInput").value.trim();
    if (!apiKey) {
      logMsg("প্রথমে Gemini API Key দিয়ে Save চাপুন!", "text-red-400");
      setStatus("API Key নেই", "bg-red-500");
      return;
    }
    const voice = document.getElementById("voiceSelect").value || "Kore";
    const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey)}`;
    setStatus("কানেক্ট হচ্ছে...", "bg-amber-400");
    ws = new WebSocket(url);
    ws.onopen = async () => {
      ws.send(JSON.stringify({
        setup: {
          model: "models/gemini-2.5-flash-native-audio-preview-12-2025",
          generationConfig: {
            responseModalities: ["AUDIO"],
            speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: voice } } }
          },
          systemInstruction: { parts: [{ text: buildSystemPrompt() }] }
        }
      }));
      setStatus("লাইভ চালু — কথা বলুন!", "bg-emerald-400");
      logMsg("সুফিয়া v4 লাইভ চালু হয়েছে।", "text-emerald-400");
      try { await startMicStream(); } catch (e) { logMsg("মাইক্রোফোন চালু হয়নি: " + e.message, "text-amber-400"); }
    };
    ws.onmessage = async (ev) => {
      try {
        const raw = ev.data instanceof Blob ? await ev.data.text() : ev.data;
        const msg = JSON.parse(raw);
        if (msg.serverContent?.interrupted) { stopAllAudioPlayback(); return; }
        const parts = msg.serverContent?.modelTurn?.parts || [];
        for (const p of parts) {
          if (p.inlineData?.data && (p.inlineData.mimeType || "").startsWith("audio/pcm")) {
            playPcmAudioChunk(p.inlineData.data, 24000);
          }
          if (p.text) {
            currentAiTurnText += p.text;
            document.getElementById("aiTranscript").textContent = currentAiTurnText;
            detectAndSwitchPair(p.text);
          }
        }
        if (msg.serverContent?.turnComplete) {
          currentAiTurnText = "";
        }
      } catch (e) {}
    };
    ws.onerror = () => {
      logMsg("নেট বা API Key সমস্যা — কানেকশন এরর।", "text-red-400");
    };
    ws.onclose = () => {
      if (userWantsLive) {
        setStatus("রিকানেক্ট হচ্ছে...", "bg-amber-400");
        reconnectTimer = setTimeout(() => { if (userWantsLive) connectLiveWS(); }, 2000);
      }
    };
  }
  async function toggleLive() {
    if (userWantsLive) {
      stopLiveSession();
      return;
    }
    const apiKey = document.getElementById("apiKeyInput").value.trim();
    if (!apiKey) {
      logMsg("আগে Gemini API Key বসিয়ে Save করুন।", "text-red-400");
      return;
    }
    userWantsLive = true;
    document.getElementById("liveBtn").textContent = "⏹ Stop Live";
    document.getElementById("liveBtn").className = "bg-rose-600 hover:bg-rose-500 text-white font-bold py-2.5 rounded-xl text-xs";
    await connectLiveWS();
  }
  function sendTextToAI() {
    const inp = document.getElementById("chatInput");
    const t = inp.value.trim();
    if (!t) return;
    inp.value = "";
    logMsg("তুমি: " + t, "text-sky-300");
    detectAndSwitchPair(t);
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({
        clientContent: { turns: [{ role: "user", parts: [{ text: t }] }], turnComplete: true }
      }));
    } else {
      logMsg("সুফিয়াকে টেক্সটে পাঠাতে আগে Start Live চাপুন।", "text-amber-400");
    }
  }
  window.onload = () => { loadSettings(); refreshGuard(); switchViewTab("media"); };
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def root_page():
    return HTMLResponse(COACH_HTML)


@app.get("/coach", response_class=HTMLResponse)
def coach_page():
    return HTMLResponse(COACH_HTML)
