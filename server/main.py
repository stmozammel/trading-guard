import os
import json
import datetime
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

app = FastAPI(title="Trading Guard & Sufia v5")

# ============================================================
# Persistent State (data/guard_state.json)
# ============================================================
DATA_DIR = Path("data")
DATA_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = DATA_DIR / "guard_state.json"

DEFAULT_STATE = {
    "date": str(datetime.date.today()),
    "trades": 0,
    "pnl_pct": 0.0,
    "consec_losses": 0,
    "max_trades": 5,
    "max_daily_loss_pct": 3.0,
    "max_consec_losses": 3,
    "unlocked_until": None,
    "history": [],
    "pin": "1234",
}


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                merged = dict(DEFAULT_STATE)
                merged.update(data)
                return merged
        except Exception:
            pass
    return dict(DEFAULT_STATE)


def save_state() -> None:
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(STATE, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


STATE = load_state()


def reset_if_new_day() -> None:
    today = str(datetime.date.today())
    if STATE.get("date") != today:
        STATE["date"] = today
        STATE["trades"] = 0
        STATE["pnl_pct"] = 0.0
        STATE["consec_losses"] = 0
        STATE["unlocked_until"] = None
        STATE["history"] = []
        save_state()


def evaluate_guard() -> dict:
    reset_if_new_day()
    blocked_reasons = []
    if STATE["trades"] >= STATE["max_trades"]:
        blocked_reasons.append(f"Daily trade limit reached ({STATE['trades']}/{STATE['max_trades']})")
    if STATE["pnl_pct"] <= -abs(STATE["max_daily_loss_pct"]):
        blocked_reasons.append(f"Max daily loss hit ({STATE['pnl_pct']}%)")
    if STATE["consec_losses"] >= STATE["max_consec_losses"]:
        blocked_reasons.append(f"Max consecutive losses ({STATE['consec_losses']})")

    unlocked = False
    if STATE.get("unlocked_until"):
        try:
            until = datetime.datetime.fromisoformat(STATE["unlocked_until"])
            if datetime.datetime.now() < until:
                unlocked = True
        except Exception:
            pass

    allowed = (len(blocked_reasons) == 0) or unlocked
    return {
        "allowed": allowed,
        "unlocked": unlocked,
        "reasons": blocked_reasons,
        "date": STATE["date"],
        "trades": STATE["trades"],
        "max_trades": STATE["max_trades"],
        "pnl_pct": round(STATE["pnl_pct"], 2),
        "max_daily_loss_pct": STATE["max_daily_loss_pct"],
        "consec_losses": STATE["consec_losses"],
        "max_consec_losses": STATE["max_consec_losses"],
        "history": STATE["history"][-20:],
    }


# ============================================================
# Pydantic Models
# ============================================================
class TradeLogIn(BaseModel):
    pnl_pct: float
    pair: Optional[str] = "EURUSD"
    note: Optional[str] = ""


class UnlockIn(BaseModel):
    pin: str
    minutes: int = 30


class ScanIn(BaseModel):
    api_key: str
    image_base64: str
    mime_type: str = "image/jpeg"
    mode: str = "deep_all_snr"
    pair: str = "EURUSD"
    timeframe: str = "5m"


# ============================================================
# Gemini Vision Scan with Fallback
# ============================================================
def _call_gemini_vision(api_key: str, image_b64: str, mime_type: str, prompt: str) -> str:
    models = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": image_b64}},
                ]
            }
        ],
        "generationConfig": {"temperature": 0.2},
    }
    data = json.dumps(payload).encode("utf-8")
    last_err = ""
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                return body["candidates"][0]["content"]["parts"][0]["text"]
        except urllib.error.HTTPError as e:
            last_err = f"{model}: HTTP {e.code}"
        except Exception as e:
            last_err = f"{model}: {str(e)}"
    raise RuntimeError(last_err or "Vision model failed")


# ============================================================
# API Endpoints
# ============================================================
@app.get("/api/status")
def api_status():
    return evaluate_guard()


@app.post("/api/log_trade")
def api_log_trade(item: TradeLogIn):
    reset_if_new_day()
    STATE["trades"] += 1
    STATE["pnl_pct"] = round(STATE["pnl_pct"] + item.pnl_pct, 2)
    if item.pnl_pct < 0:
        STATE["consec_losses"] += 1
    else:
        STATE["consec_losses"] = 0
    STATE["history"].append(
        {
            "time": datetime.datetime.now().strftime("%H:%M:%S"),
            "pair": item.pair,
            "pnl_pct": item.pnl_pct,
            "note": item.note,
        }
    )
    save_state()
    return evaluate_guard()


@app.post("/api/unlock")
def api_unlock(item: UnlockIn):
    if item.pin != STATE.get("pin", "1234"):
        return JSONResponse(status_code=403, content={"ok": False, "error": "Wrong PIN"})
    until = datetime.datetime.now() + datetime.timedelta(minutes=max(1, item.minutes))
    STATE["unlocked_until"] = until.isoformat()
    save_state()
    return {"ok": True, "status": evaluate_guard()}


@app.post("/api/reset_day")
def api_reset_day():
    STATE["date"] = str(datetime.date.today())
    STATE["trades"] = 0
    STATE["pnl_pct"] = 0.0
    STATE["consec_losses"] = 0
    STATE["unlocked_until"] = None
    STATE["history"] = []
    save_state()
    return evaluate_guard()


@app.post("/api/scan")
def api_scan(item: ScanIn):
    prompt = (
        f"You are Sufia v5, an expert trading chart analyst (Pair: {item.pair}, TF: {item.timeframe}). "
        "Analyze this image in crisp, natural, friendly Bengali (বাংলা). Also identify OCR text (LIVE/OTC, balance, price) "
        "and detect ALL key horizontal Support, Resistance, and SNR/EQ levels from top (5%) to bottom (95%) of the chart height.\n"
        "At the very end, output a single line strictly in this format:\n"
        'LEVELS_JSON: {"resistance":[{"pct":18,"label":"R2"},{"pct":28,"label":"R1"}],'
        '"mid":[{"pct":48,"label":"SNR1"},{"pct":58,"label":"EQ"}],'
        '"support":[{"pct":72,"label":"S1"},{"pct":84,"label":"S2"}]}'
    )
    try:
        text = _call_gemini_vision(item.api_key, item.image_base64, item.mime_type, prompt)
        levels = {"resistance": [], "mid": [], "support": []}
        if "LEVELS_JSON:" in text:
            json_part = text.split("LEVELS_JSON:", 1)[1].strip()
            start = json_part.find("{")
            end = json_part.rfind("}")
            if start != -1 and end != -1:
                levels = json.loads(json_part[start : end + 1])
        return {"ok": True, "analysis": text, "levels": levels}
    except Exception as e:
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})


# ============================================================
# Unified Frontend UI (সুফিয়া v5)
# ============================================================
COACH_HTML = r"""<!DOCTYPE html>
<html lang="bn">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0, user-scalable=yes" />
  <title>সুফিয়া v5 — AI Trading & Discipline Guard</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://s3.tradingview.com/tv.js"></script>
  <style>
    body { background: #070b14; color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; }
    .card { background: rgba(15, 23, 42, 0.92); border: 1px solid rgba(51, 65, 85, 0.7); }
    @keyframes pulseRing {
      0%, 100% { box-shadow: 0 0 0 0 rgba(52, 211, 153, 0.6); }
      50% { box-shadow: 0 0 0 10px rgba(52, 211, 153, 0); }
    }
    .speaking-ring { animation: pulseRing 1.1s infinite ease-in-out; }
    #tvChartContainer.chart-zoomed { height: 640px !important; }
  </style>
</head>
<body class="min-h-screen p-3 sm:p-4 max-w-3xl mx-auto space-y-3">

  <!-- Header -->
  <header class="card rounded-2xl p-3 flex items-center justify-between gap-2">
    <div class="flex items-center gap-2.5">
      <div id="aiAvatar" class="w-11 h-11 rounded-full bg-gradient-to-tr from-emerald-400 to-cyan-500 p-[2px]">
        <div class="w-full h-full rounded-full bg-slate-950 flex items-center justify-center text-xl">🤖</div>
      </div>
      <div>
        <div class="flex items-center gap-1.5">
          <span class="font-bold text-white text-sm sm:text-base">সুফিয়া v5</span>
          <span class="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 font-bold">v5</span>
        </div>
        <div class="flex items-center gap-1.5 text-[11px] text-slate-400">
          <span id="statusDot" class="w-2 h-2 rounded-full bg-slate-500"></span>
          <span id="statusText">অফ — Start Live চাপুন</span>
        </div>
      </div>
    </div>
    <span id="guardBadge" class="text-[11px] px-2.5 py-1 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 font-bold">Guard: OK</span>
  </header>

  <!-- Settings Card -->
  <section class="card rounded-2xl p-3 space-y-2">
    <div class="flex gap-2">
      <input id="apiKeyInput" type="password" placeholder="Gemini API Key (AIza...)"
        class="flex-1 bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-emerald-400" />
      <select id="voiceSelect" class="bg-slate-950 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white">
        <option value="Kore">Kore</option>
        <option value="Aoede">Aoede</option>
        <option value="Puck">Puck</option>
        <option value="Charon">Charon</option>
      </select>
      <button type="button" onclick="saveSettings()" class="px-3.5 py-2 rounded-xl bg-sky-500 hover:bg-sky-400 text-slate-950 font-bold text-xs">Save</button>
    </div>

    <div class="grid grid-cols-3 gap-2">
      <select id="pairPreset" onchange="document.getElementById('pairInput').value=this.value" class="bg-slate-950 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white">
        <option value="EURUSD">EURUSD</option>
        <option value="GBPUSD">GBPUSD</option>
        <option value="USDJPY">USDJPY</option>
        <option value="EURJPY">EURJPY</option>
        <option value="XAUUSD">XAUUSD</option>
        <option value="BTCUSDT">BTCUSDT</option>
        <option value="ETHUSDT">ETHUSDT</option>
      </select>
      <input id="pairInput" value="EURUSD" class="bg-slate-950 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white text-center font-bold uppercase" />
      <select id="tfSelect" class="bg-slate-950 border border-slate-700 rounded-xl px-2 py-2 text-xs text-white">
        <option value="1">1m</option>
        <option value="5" selected>5m</option>
        <option value="15">15m</option>
        <option value="1H">1H</option>
        <option value="4H">4H</option>
      </select>
    </div>

    <div class="grid grid-cols-3 gap-2">
      <button type="button" onclick="switchPair(document.getElementById('pairInput').value, document.getElementById('tfSelect').value)"
        class="col-span-2 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-xs">
        📈 লাইভ চার্ট লোড করুন
      </button>
      <button type="button" onclick="toggleChartZoom()"
        class="py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 font-bold text-xs border border-slate-700">
        🔍 জুম/সাইজ
      </button>
    </div>
  </section>

  <!-- Main Display (Chart / Photo / Camera / Screen) -->
  <section class="card rounded-2xl p-3 space-y-2.5">
    <div class="grid grid-cols-2 gap-2">
      <button id="tabChartBtn" type="button" onclick="switchViewTab('chart')" class="py-2 rounded-xl text-xs font-bold bg-slate-800 text-slate-300 border border-slate-700">
        📊 Live Chart (TradingView)
      </button>
      <button id="tabMediaBtn" type="button" onclick="switchViewTab('media')" class="py-2 rounded-xl text-xs font-bold bg-emerald-600 text-white">
        👁️ Photo / Camera / Screen
      </button>
    </div>

    <div id="tvChartContainer" class="hidden w-full rounded-xl overflow-hidden bg-slate-950 border border-slate-800" style="height: 480px; touch-action: manipulation;"></div>

    <div id="mediaContainer" class="w-full rounded-xl overflow-hidden bg-slate-950 border border-slate-800 flex items-center justify-center relative" style="min-height: 260px;">
      <div id="mediaPlaceholder" class="text-center p-6 space-y-1.5">
        <div class="text-emerald-400 font-bold text-sm">Pro Chart OCR + SMC + All-Vision Coach</div>
        <div class="text-xs text-slate-400">Screen, Camera বা Photo দিন — AI-কে বললে চার্ট সুইচ হবে</div>
      </div>
      <video id="previewVideo" autoplay playsinline muted class="hidden w-full max-h-[380px] object-contain"></video>
      <img id="previewImg" class="hidden w-full max-h-[380px] object-contain" />
    </div>

    <div class="grid grid-cols-3 gap-2">
      <button id="liveBtn" type="button" onclick="toggleLive()" class="py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs">🎙️ Start Live</button>
      <button id="screenBtn" type="button" onclick="startScreenShare()" class="py-2.5 rounded-xl bg-indigo-500 hover:bg-indigo-400 text-white font-bold text-xs">🖥️ Screen</button>
      <button id="cameraBtn" type="button" onclick="startCamera()" class="py-2.5 rounded-xl bg-slate-700 hover:bg-slate-600 text-white font-bold text-xs">📷 Camera</button>
      <button id="photoBtn" type="button" onclick="document.getElementById('photoInput').click()" class="py-2.5 rounded-xl bg-slate-700 hover:bg-slate-600 text-white font-bold text-xs">🖼️ Chart Photo</button>
      <button id="markBtn" type="button" onclick="captureLiveChartAndMark()" class="py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-xs">📸 চার্ট ক্যাপচার ও মার্ক</button>
      <button id="muteBtn" type="button" onclick="toggleMute()" class="py-2.5 rounded-xl bg-slate-700 hover:bg-slate-600 text-white font-bold text-xs">🔇 Mute</button>
    </div>
    <input id="photoInput" type="file" accept="image/*" class="hidden" onchange="handlePhotoUpload(event)" />

    <div class="grid grid-cols-3 gap-2">
      <button type="button" onclick="triggerScan('signal')" class="py-2 rounded-xl bg-emerald-700 hover:bg-emerald-600 text-white font-bold text-xs">📡 Signal Now</button>
      <button type="button" onclick="triggerScan('deep_all_snr')" class="py-2 rounded-xl bg-sky-600 hover:bg-sky-500 text-white font-bold text-xs">🔍 Deep Scan</button>
      <button type="button" onclick="stopAllAudioPlayback()" class="py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-white font-bold text-xs">✋ থামো</button>
    </div>
  </section>

  <!-- Marked Photo Card -->
  <section id="markedPhotoCard" class="hidden card rounded-2xl p-3 space-y-2 border border-amber-400/40">
    <div class="flex items-center justify-between">
      <span class="text-xs font-bold text-amber-300">📌 মার্ক করা চার্ট (R / SNR / S লেভেল)</span>
      <button type="button" onclick="downloadMarkedChart()" class="px-3 py-1 rounded-lg bg-amber-400 text-slate-950 font-bold text-xs">⬇️ Download</button>
    </div>
    <img id="markedOutputImg" class="w-full rounded-xl border border-slate-700" />
  </section>

  <!-- Chat / Command Box -->
  <section class="card rounded-2xl p-3 space-y-2">
    <div class="flex gap-2">
      <input id="textCmdInput" type="text" placeholder="সুফিয়াকে লিখো (যেমন: গোল্ডের চার্ট খোলো / ক্যামেরা চালু করো)"
        onkeydown="if(event.key==='Enter') sendTextToAI();"
        class="flex-1 bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-emerald-400" />
      <button type="button" onclick="sendTextToAI()" class="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs">পাঠাও</button>
    </div>
    <div id="logBox" class="bg-slate-950 border border-slate-800 rounded-xl p-2.5 max-h-40 overflow-y-auto text-[11px] font-mono space-y-1 text-slate-300"></div>
  </section>

  <!-- Discipline Guard Panel -->
  <section class="card rounded-2xl p-3 space-y-2.5">
    <div class="flex items-center justify-between">
      <span class="text-xs font-bold text-amber-300">🛡️ Trading Discipline Guard</span>
      <button type="button" onclick="resetDay()" class="text-[11px] px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 font-bold">Reset Day</button>
    </div>
    <div class="grid grid-cols-3 gap-2 text-center text-xs">
      <div class="bg-slate-950 border border-slate-800 rounded-xl p-2">
        <div class="text-slate-400 text-[10px]">Trades</div>
        <div id="gTrades" class="font-bold text-white">0/5</div>
      </div>
      <div class="bg-slate-950 border border-slate-800 rounded-xl p-2">
        <div class="text-slate-400 text-[10px]">PnL %</div>
        <div id="gPnl" class="font-bold text-emerald-400">0%</div>
      </div>
      <div class="bg-slate-950 border border-slate-800 rounded-xl p-2">
        <div class="text-slate-400 text-[10px]">Loss Streak</div>
        <div id="gStreak" class="font-bold text-amber-300">0/3</div>
      </div>
    </div>
    <div class="flex gap-2">
      <input id="tradePnlInput" type="number" step="0.1" placeholder="PnL % (যেমন: -1.0 বা 1.5)"
        class="flex-1 bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
      <button type="button" onclick="logTrade()" class="px-4 py-2 rounded-xl bg-amber-400 hover:bg-amber-300 text-slate-950 font-bold text-xs">+ Log Trade</button>
    </div>
  </section>

  <canvas id="workCanvas" class="hidden"></canvas>

  <script>
    let ws = null;
    let isLive = false;
    let manualStop = false;
    let isMuted = false;
    let audioCtx = null;
    let micStream = null;
    let micProcessor = null;
    let playHeadTime = 0;
    let activeSources = [];
    let currentStream = null;
    let cameraFrameTimer = null;
    let lastImageBase64 = null;
    let lastImageMime = "image/jpeg";
    let lastMarkedDataUrl = null;
    let lastAutoCmdAt = 0;

    function logMsg(txt, cls = "text-slate-300") {
      const box = document.getElementById("logBox");
      if (!box) return;
      const d = document.createElement("div");
      d.className = cls;
      d.textContent = `[${new Date().toLocaleTimeString()}] ${txt}`;
      box.prepend(d);
    }

    function setStatus(txt, dotCls = "bg-slate-500") {
      document.getElementById("statusText").textContent = txt;
      document.getElementById("statusDot").className = `w-2 h-2 rounded-full ${dotCls}`;
    }

    function saveSettings() {
      const k = document.getElementById("apiKeyInput").value.trim();
      const v = document.getElementById("voiceSelect").value;
      if (k) localStorage.setItem("sufia_api_key", k);
      localStorage.setItem("sufia_voice", v);
      logMsg("সেটিংস সেভ করা হয়েছে!", "text-emerald-400");
    }

    function loadSavedSettings() {
      const k = localStorage.getItem("sufia_api_key") || "";
      const v = localStorage.getItem("sufia_voice") || "Kore";
      if (k) document.getElementById("apiKeyInput").value = k;
      document.getElementById("voiceSelect").value = v;
    }

    function switchViewTab(tab) {
      const tv = document.getElementById("tvChartContainer");
      const mc = document.getElementById("mediaContainer");
      const bChart = document.getElementById("tabChartBtn");
      const bMedia = document.getElementById("tabMediaBtn");
      if (tab === "chart") {
        tv.classList.remove("hidden");
        mc.classList.add("hidden");
        bChart.className = "py-2 rounded-xl text-xs font-bold bg-emerald-600 text-white";
        bMedia.className = "py-2 rounded-xl text-xs font-bold bg-slate-800 text-slate-300 border border-slate-700";
      } else {
        tv.classList.add("hidden");
        mc.classList.remove("hidden");
        bMedia.className = "py-2 rounded-xl text-xs font-bold bg-emerald-600 text-white";
        bChart.className = "py-2 rounded-xl text-xs font-bold bg-slate-800 text-slate-300 border border-slate-700";
      }
    }

    function toggleChartZoom() {
      const tv = document.getElementById("tvChartContainer");
      if (!tv) return;
      switchViewTab("chart");
      tv.classList.toggle("chart-zoomed");
      logMsg(tv.classList.contains("chart-zoomed") ? "চার্ট বড় করা হয়েছে।" : "চার্ট স্বাভাবিক সাইজে আনা হয়েছে।", "text-sky-300");
    }

    function detectPairFromText(text) {
      const t = (text || "").toLowerCase();
      if (/gold|xau|গোল্ড|সোনা/.test(t)) return "XAUUSD";
      if (/btc|bitcoin|বিটিসি|বিটকয়েন/.test(t)) return "BTCUSDT";
      if (/eth|ethereum|ইথেরিয়াম/.test(t)) return "ETHUSDT";
      if (/gbp\s*usd|পাউন্ড|জিবিপি/.test(t)) return "GBPUSD";
      if (/usd\s*jpy|ইয়েন|জেপিওয়াই|জেপিওয়াই/.test(t)) return "USDJPY";
      if (/eur\s*jpy/.test(t)) return "EURJPY";
      if (/eur\s*usd|ইউরো/.test(t)) return "EURUSD";
      return null;
    }

    function switchPair(pair, tf = null) {
      const p = (pair || "EURUSD").toUpperCase().replace(/[^A-Z0-9]/g, "");
      document.getElementById("pairInput").value = p;
      const preset = document.getElementById("pairPreset");
      if (preset && [...preset.options].some(o => o.value === p)) preset.value = p;
      if (tf) document.getElementById("tfSelect").value = tf;
      switchViewTab("chart");
      loadTradingViewChart(p, tf || document.getElementById("tfSelect").value);
    }

    function loadTradingViewChart(pair = null, tf = null) {
      const p = (pair || document.getElementById("pairInput").value || "EURUSD").toUpperCase().replace(/[^A-Z0-9]/g, "");
      const t = tf || document.getElementById("tfSelect").value || "5";
      const symbolMap = {
        EURUSD: "FX:EURUSD",
        GBPUSD: "FX:GBPUSD",
        USDJPY: "FX:USDJPY",
        EURJPY: "FX:EURJPY",
        XAUUSD: "OANDA:XAUUSD",
        GOLD: "OANDA:XAUUSD",
        BTCUSDT: "BINANCE:BTCUSDT",
        ETHUSDT: "BINANCE:ETHUSDT"
      };
      const tvSymbol = symbolMap[p] || (p.endsWith("USDT") ? `BINANCE:${p}` : `FX:${p}`);
      const tvInterval = t === "1H" ? "60" : (t === "4H" ? "240" : t);

      const container = document.getElementById("tvChartContainer");
      if (!container) return;
      const h = container.classList.contains("chart-zoomed") ? 640 : 480;
      container.innerHTML = `<div id="tv_live_widget" style="width:100%;height:${h}px;"></div>`;

      const initWidget = () => {
        if (typeof TradingView === "undefined") {
          setTimeout(initWidget, 250);
          return;
        }
        new TradingView.widget({
          autosize: true,
          symbol: tvSymbol,
          interval: tvInterval,
          timezone: "Asia/Dhaka",
          theme: "dark",
          style: "1",
          locale: "en",
          enable_publishing: false,
          withdateranges: true,
          hide_side_toolbar: false,
          allow_symbol_change: true,
          save_image: false,
          container_id: "tv_live_widget"
        });
      };
      initWidget();
      logMsg(`লাইভ চার্ট চালু: ${tvSymbol} (${t})`, "text-emerald-400");
    }

    function executeVoiceOrTextCommand(text, allowCooldown = true) {
      const t = (text || "").toLowerCase();
      if (!t.trim()) return;
      const now = Date.now();
      if (allowCooldown && now - lastAutoCmdAt < 900) return;

      if (/থামো|চুপ|stop talking|এই পর্যন্তই/.test(t)) {
        lastAutoCmdAt = now;
        stopAllAudioPlayback();
        return;
      }
      const detected = detectPairFromText(t);
      if (detected && /চার্ট|খোল|বদল|দেখা|সুইচ|load|chart/.test(t)) {
        lastAutoCmdAt = now;
        switchPair(detected);
        return;
      }
      if (/১\s*মিনিট|1\s*মিনিট|1m/.test(t)) {
        lastAutoCmdAt = now;
        switchPair(document.getElementById("pairInput").value, "1");
      } else if (/৫\s*মিনিট|5\s*মিনিট|5m/.test(t)) {
        lastAutoCmdAt = now;
        switchPair(document.getElementById("pairInput").value, "5");
      } else if (/১৫\s*মিনিট|15\s*মিনিট|15m/.test(t)) {
        lastAutoCmdAt = now;
        switchPair(document.getElementById("pairInput").value, "15");
      } else if (/১\s*ঘন্টা|1\s*ঘন্টা|1h/.test(t)) {
        lastAutoCmdAt = now;
        switchPair(document.getElementById("pairInput").value, "1H");
      } else if (/৪\s*ঘন্টা|4\s*ঘন্টা|4h/.test(t)) {
        lastAutoCmdAt = now;
        switchPair(document.getElementById("pairInput").value, "4H");
      } else if (/মার্ক|ক্যাপচার|স্ক্রিনশট/.test(t)) {
        lastAutoCmdAt = now;
        captureLiveChartAndMark();
      } else if (/ডিপ স্ক্যান|deep scan/.test(t)) {
        lastAutoCmdAt = now;
        triggerScan("deep_all_snr");
      } else if (/সিগন্যাল|signal/.test(t)) {
        lastAutoCmdAt = now;
        triggerScan("signal");
      } else if (/ডাউনলোড|download/.test(t)) {
        lastAutoCmdAt = now;
        downloadMarkedChart();
      } else if (/ক্যামেরা|camera/.test(t)) {
        lastAutoCmdAt = now;
        startCamera();
      } else if (/স্ক্রিন|screen/.test(t)) {
        lastAutoCmdAt = now;
        startScreenShare();
      } else if (/জুম|zoom|বড় করো|বড় করো/.test(t)) {
        lastAutoCmdAt = now;
        toggleChartZoom();
      } else if (/মিউট|mute/.test(t)) {
        if (!isMuted) { lastAutoCmdAt = now; toggleMute(); }
      } else if (/আনমিউট|unmute/.test(t)) {
        if (isMuted) { lastAutoCmdAt = now; toggleMute(); }
      } else if (/লাইভ চার্ট|চার্ট ট্যাব/.test(t)) {
        lastAutoCmdAt = now;
        switchViewTab("chart");
      } else if (/ফটো ট্যাব|ছবি ট্যাব/.test(t)) {
        lastAutoCmdAt = now;
        switchViewTab("media");
      } else if (/সেভ|save/.test(t)) {
        lastAutoCmdAt = now;
        saveSettings();
      } else if (/রিসেট|reset/.test(t)) {
        lastAutoCmdAt = now;
        resetDay();
      } else if (/স্টপ লাইভ|বন্ধ করো|stop live/.test(t)) {
        if (isLive) { lastAutoCmdAt = now; toggleLive(); }
      }
    }

    function buildSystemPrompt() {
      const pair = document.getElementById("pairInput").value || "EURUSD";
      const tf = document.getElementById("tfSelect").value || "5";
      return (
        `তুমি সুফিয়া v5 — ব্যবহারকারীর সবচেয়ে প্রাণবন্ত, বুদ্ধিমান, আন্তরিক এবং বন্ধুত্বপূর্ণ বাংলা AI ট্রেডিং কোচ ও সহকারী।\n` +
        `বর্তমান পেয়ার: ${pair}, টাইমফ্রেম: ${tf}।\n\n` +
        `মূল নিয়মাবলি:\n` +
        `১. কথা বলার ধরন: একজন আসল মানুষের মতো আন্তরিকভাবে, প্রাণবন্ত ও স্বাভাবিক বাংলায় কথা বলবে। কখনোই রোবটের মতো "আমি রেডি" বলে চুপ করে থাকবে না।\n` +
        `২. প্রো ট্রেডিং নলেজ: SMC (Smart Money Concept), SNR (Support & Resistance), FVG, Order Block, Supply/Demand, BOS/CHoCH, Liquidity Sweep এবং Risk/Discipline Management সম্পর্কে তোমার গভীর ও বাস্তব অভিজ্ঞতাসম্পন্ন জ্ঞান রয়েছে।\n` +
        `৩. ভিশন ও বস্তু চেনা: ক্যামেরা বা স্ক্রিন শেয়ার থেকে যে ফ্রেমগুলো আসছে, তা দেখে সামনে কী বস্তু, লেখা বা চার্ট আছে তা পরিষ্কার বাংলায় বলবে।\n` +
        `৪. বাটন ও চার্ট কন্ট্রোল: ব্যবহারকারী যদি চার্ট বদলাতে, ক্যামেরা/স্ক্রিন চালু করতে, মার্ক করতে, জুম করতে বা ডাউনলোড করতে বলে, সাথে সাথেই আত্মবিশ্বাসের সাথে বাংলায় উত্তর দিয়ে তা নিশ্চিত করবে।`
      );
    }

    function ensureAudioContext() {
      if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      if (audioCtx.state === "suspended") audioCtx.resume();
    }

    function stopAllAudioPlayback() {
      activeSources.forEach(s => { try { s.stop(); } catch (e) {} });
      activeSources = [];
      playHeadTime = audioCtx ? audioCtx.currentTime : 0;
      document.getElementById("aiAvatar").classList.remove("speaking-ring");
    }

    function playPcm24k(base64Data) {
      ensureAudioContext();
      const raw = atob(base64Data);
      const buf = new ArrayBuffer(raw.length);
      const view = new Uint8Array(buf);
      for (let i = 0; i < raw.length; i++) view[i] = raw.charCodeAt(i);
      const pcm16 = new Int16Array(buf);
      const audioBuf = audioCtx.createBuffer(1, pcm16.length, 24000);
      const ch = audioBuf.getChannelData(0);
      for (let i = 0; i < pcm16.length; i++) ch[i] = pcm16[i] / 32768;

      const src = audioCtx.createBufferSource();
      src.buffer = audioBuf;
      src.connect(audioCtx.destination);
      const now = audioCtx.currentTime;
      if (playHeadTime < now) playHeadTime = now + 0.06;
      src.start(playHeadTime);
      playHeadTime += audioBuf.duration;
      activeSources.push(src);
      document.getElementById("aiAvatar").classList.add("speaking-ring");
      src.onended = () => {
        activeSources = activeSources.filter(x => x !== src);
        if (activeSources.length === 0) document.getElementById("aiAvatar").classList.remove("speaking-ring");
      };
    }

    function floatTo16BitPCMBase64(float32) {
      const buffer = new ArrayBuffer(float32.length * 2);
      const view = new DataView(buffer);
      let offset = 0;
      for (let i = 0; i < float32.length; i++, offset += 2) {
        const s = Math.max(-1, Math.min(1, float32[i]));
        view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
      }
      let binary = "";
      const bytes = new Uint8Array(buffer);
      for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i]);
      return btoa(binary);
    }

    async function startMicStream() {
      ensureAudioContext();
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const source = audioCtx.createMediaStreamSource(micStream);
      micProcessor = audioCtx.createScriptProcessor(1024, 1, 1);
      micProcessor.onaudioprocess = (e) => {
        if (!ws || ws.readyState !== WebSocket.OPEN || isMuted) return;
        const b64 = floatTo16BitPCMBase64(e.inputBuffer.getChannelData(0));
        ws.send(JSON.stringify({
          realtimeInput: { mediaChunks: [{ mimeType: "audio/pcm;rate=16000", data: b64 }] }
        }));
      };
      source.connect(micProcessor);
      micProcessor.connect(audioCtx.destination);
    }

    function toggleMute() {
      isMuted = !isMuted;
      document.getElementById("muteBtn").textContent = isMuted ? "🔊 Unmute" : "🔇 Mute";
    }

    function stopCameraVisionLoop() {
      if (cameraFrameTimer) {
        clearInterval(cameraFrameTimer);
        cameraFrameTimer = null;
      }
    }

    function startCameraVisionLoop() {
      stopCameraVisionLoop();
      cameraFrameTimer = setInterval(() => {
        const v = document.getElementById("previewVideo");
        const canvas = document.getElementById("workCanvas");
        if (!v || !canvas || v.classList.contains("hidden") || v.videoWidth <= 0) return;

        canvas.width = 640;
        canvas.height = Math.round((v.videoHeight / v.videoWidth) * 640) || 360;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(v, 0, 0, canvas.width, canvas.height);

        const frameB64 = canvas.toDataURL("image/jpeg", 0.72).split(",")[1];
        lastImageBase64 = frameB64;
        lastImageMime = "image/jpeg";

        if (ws && ws.readyState === WebSocket.OPEN && isLive) {
          ws.send(JSON.stringify({
            realtimeInput: {
              mediaChunks: [{ mimeType: "image/jpeg", data: frameB64 }]
            }
          }));
        }
      }, 4000);
    }

    async function toggleLive() {
      if (isLive) {
        manualStop = true;
        isLive = false;
        stopCameraVisionLoop();
        stopAllAudioPlayback();
        if (ws) { ws.close(); ws = null; }
        if (micProcessor) { micProcessor.disconnect(); micProcessor = null; }
        if (micStream) { micStream.getTracks().forEach(t => t.stop()); micStream = null; }
        document.getElementById("liveBtn").textContent = "🎙️ Start Live";
        document.getElementById("liveBtn").className = "py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs";
        setStatus("অফ — Start Live চাপুন", "bg-slate-500");
        logMsg("লাইভ বন্ধ করা হয়েছে।", "text-amber-400");
        return;
      }

      const key = document.getElementById("apiKeyInput").value.trim();
      if (!key) { logMsg("আগে Gemini API Key দিয়ে Save করুন!", "text-red-400"); return; }
      const voice = document.getElementById("voiceSelect").value || "Kore";
      manualStop = false;
      isLive = true;
      document.getElementById("liveBtn").textContent = "⏹ Stop Live";
      document.getElementById("liveBtn").className = "py-2.5 rounded-xl bg-rose-600 hover:bg-rose-500 text-white font-bold text-xs";
      setStatus("সংযোগ হচ্ছে...", "bg-amber-400");

      const wsUrl = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(key)}`;
      ws = new WebSocket(wsUrl);

      ws.onopen = async () => {
        ws.send(JSON.stringify({
          setup: {
            model: "models/gemini-2.5-flash-native-audio-preview-12-2025",
            generationConfig: {
              responseModalities: ["AUDIO"],
              speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: voice } } }
            },
            inputAudioTranscription: {},
            outputAudioTranscription: {},
            systemInstruction: { parts: [{ text: buildSystemPrompt() }] }
          }
        }));
        setStatus("লাইভ চালু — কথা বলুন!", "bg-emerald-400");
        logMsg("সুফিয়া v5 লাইভ চালু হয়েছে।", "text-emerald-400");
        try { await startMicStream(); } catch (e) { logMsg("মাইক্রোফোন চালু হয়নি: " + e.message, "text-amber-400"); }
        startCameraVisionLoop();
        setTimeout(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({
              clientContent: {
                turns: [{
                  role: "user",
                  parts: [{ text: "তুমি এখন অন হয়েছো। মানুষের মতো আন্তরিকভাবে 'আসসালামু আলাইকুম!' দিয়ে শুরু করো এবং আজকে কোন চার্ট বা বিষয় নিয়ে কথা বলবো তা জানতে চাও।" }]
                }],
                turnComplete: true
              }
            }));
          }
        }, 450);
      };

      ws.onmessage = async (event) => {
        let raw = event.data;
        if (raw instanceof Blob) raw = await raw.text();
        try {
          const msg = JSON.parse(raw);
          if (msg.serverContent?.interrupted) stopAllAudioPlayback();
          const parts = msg.serverContent?.modelTurn?.parts || [];
          for (const part of parts) {
            if (part.inlineData?.data) playPcm24k(part.inlineData.data);
          }
          const inTxt = msg.serverContent?.inputTranscription?.text;
          if (inTxt) {
            logMsg("তুমি: " + inTxt, "text-white");
            executeVoiceOrTextCommand(inTxt, false);
          }
          const outTxt = msg.serverContent?.outputTranscription?.text;
          if (outTxt) {
            logMsg("সুফিয়া: " + outTxt, "text-emerald-300");
            if (/বদল|খুল|দেখা|চালু|মার্ক|স্ক্যান|ক্যামেরা|স্ক্রিন|মিউট|আনমিউট|ডাউনলোড|রিসেট|সেভ|মিনিট|ঘন্টা|ঘণ্টা|জুম/.test(outTxt)) {
              executeVoiceOrTextCommand(outTxt, true);
            }
          }
        } catch (e) {}
      };

      ws.onerror = () => {
        logMsg("WebSocket সংযোগে সমস্যা হয়েছে। API Key বা নেটওয়ার্ক চেক করুন।", "text-red-400");
      };

      ws.onclose = (ev) => {
        if (!manualStop && isLive) {
          logMsg(`লাইভ সংযোগ বিচ্ছিন্ন (code: ${ev.code || "N/A"}) — রিকানেক্ট হচ্ছে...`, "text-amber-400");
          setStatus("নেট সমস্যা — রিকানেক্ট হচ্ছে...", "bg-amber-400");
          setTimeout(() => { if (!manualStop && isLive) { isLive = false; toggleLive(); } }, 2000);
        }
      };
    }

    async function sendTextToAI() {
      const inp = document.getElementById("textCmdInput");
      const txt = inp.value.trim();
      if (!txt) return;
      inp.value = "";
      logMsg("তুমি: " + txt, "text-white");
      executeVoiceOrTextCommand(txt, false);

      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({
          clientContent: { turns: [{ role: "user", parts: [{ text: txt }] }], turnComplete: true }
        }));
        return;
      }

      const key = document.getElementById("apiKeyInput").value.trim();
      if (!key) {
        logMsg("চ্যাটের উত্তরের জন্য API Key দিয়ে Save করুন।", "text-amber-400");
        return;
      }
      if (lastImageBase64) {
        await triggerScan("deep_all_snr");
        return;
      }
      try {
        const payload = {
          contents: [{ parts: [{ text: `${buildSystemPrompt()}\n\nব্যবহারকারী: ${txt}` }] }],
          generationConfig: { temperature: 0.4 }
        };
        const r = await fetch(
          `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${encodeURIComponent(key)}`,
          { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }
        );
        const data = await r.json();
        const reply = data?.candidates?.[0]?.content?.parts?.[0]?.text || data?.error?.message || "উত্তর পাওয়া যায়নি।";
        logMsg("সুফিয়া: " + reply, "text-emerald-300");
      } catch (e) {
        logMsg("চ্যাট এরর: " + e.message, "text-red-400");
      }
    }

    function stopCurrentStream() {
      stopCameraVisionLoop();
      if (currentStream) {
        currentStream.getTracks().forEach(t => { try { t.stop(); } catch (e) {} });
        currentStream = null;
      }
      const v = document.getElementById("previewVideo");
      if (v) v.srcObject = null;
    }

    async function startCamera() {
      switchViewTab("media");
      stopCurrentStream();
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        logMsg("এই ব্রাউজারে ক্যামেরা API সাপোর্ট করছে না (HTTPS লাগবে)।", "text-red-400");
        return;
      }
      try {
        try {
          currentStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
        } catch (_) {
          currentStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
        }
        const v = document.getElementById("previewVideo");
        v.srcObject = currentStream;
        v.classList.remove("hidden");
        document.getElementById("previewImg").classList.add("hidden");
        document.getElementById("mediaPlaceholder").classList.add("hidden");
        await v.play().catch(() => {});
        startCameraVisionLoop();
        logMsg("ক্যামেরা চালু হয়েছে — বস্তু/চার্ট চেনার লাইভ ভিশন সক্রিয়।", "text-emerald-400");
      } catch (e) {
        logMsg("ক্যামেরা এরর: " + (e.message || e), "text-red-400");
      }
    }

    async function startScreenShare() {
      switchViewTab("media");
      stopCurrentStream();
      if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
        logMsg("এই ডিভাইস/ব্রাউজারে Screen Share সাপোর্ট করছে না।", "text-amber-400");
        return;
      }
      try {
        currentStream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
        const v = document.getElementById("previewVideo");
        v.srcObject = currentStream;
        v.classList.remove("hidden");
        document.getElementById("previewImg").classList.add("hidden");
        document.getElementById("mediaPlaceholder").classList.add("hidden");
        await v.play().catch(() => {});
        startCameraVisionLoop();
        logMsg("স্ক্রিন শেয়ার চালু হয়েছে।", "text-emerald-400");
      } catch (e) {
        logMsg("স্ক্রিন শেয়ার এরর: " + (e.message || e), "text-amber-400");
      }
    }

    function handlePhotoUpload(event) {
      const file = event.target.files?.[0];
      if (!file) return;
      switchViewTab("media");
      stopCurrentStream();
      const reader = new FileReader();
      reader.onload = () => {
        const img = document.getElementById("previewImg");
        img.onload = () => {
          lastImageMime = file.type || "image/jpeg";
          lastImageBase64 = String(reader.result).split(",")[1] || null;
          logMsg("চার্ট ফটো লোড হয়েছে — এখন মার্ক বা স্ক্যান করুন।", "text-emerald-400");
        };
        img.src = reader.result;
        img.classList.remove("hidden");
        document.getElementById("previewVideo").classList.add("hidden");
        document.getElementById("mediaPlaceholder").classList.add("hidden");
      };
      reader.readAsDataURL(file);
    }

    async function captureLiveChartAndMark() {
      const v = document.getElementById("previewVideo");
      const img = document.getElementById("previewImg");
      const canvas = document.getElementById("workCanvas");
      if (!canvas) return;
      const ctx = canvas.getContext("2d");

      if (v && !v.classList.contains("hidden") && v.videoWidth > 0) {
        canvas.width = v.videoWidth;
        canvas.height = v.videoHeight;
        ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
        lastImageBase64 = canvas.toDataURL("image/jpeg", 0.88).split(",")[1];
        lastImageMime = "image/jpeg";
        logMsg("ভিডিও/স্ক্রিন থেকে চার্ট ক্যাপচার হয়েছে — সব SNR লেভেল মার্ক করা হচ্ছে...", "text-amber-300");
        await triggerScan("deep_all_snr");
      } else if (img && !img.classList.contains("hidden") && (img.naturalWidth > 0 || lastImageBase64)) {
        if (!lastImageBase64 && img.src && img.src.startsWith("data:")) {
          lastImageBase64 = img.src.split(",")[1];
        }
        logMsg("ফটো থেকে সব সাপোর্ট, রেজিস্ট্যান্স ও SNR লেভেল মার্ক করা হচ্ছে...", "text-amber-300");
        await triggerScan("deep_all_snr");
      } else if (lastImageBase64) {
        logMsg("সংরক্ষিত চার্ট থেকে সব SNR লেভেল মার্ক করা হচ্ছে...", "text-amber-300");
        await triggerScan("deep_all_snr");
      } else {
        logMsg("চার্ট মার্ক করতে Screen Share, Camera বা Chart Photo দিন।", "text-amber-400");
      }
    }

    function drawMarkedImageOnCanvas(levelsData) {
      if (!lastImageBase64) return;
      const sourceImg = new Image();
      sourceImg.onload = () => {
        const canvas = document.getElementById("workCanvas");
        canvas.width = sourceImg.naturalWidth || sourceImg.width;
        canvas.height = sourceImg.naturalHeight || sourceImg.height;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(sourceImg, 0, 0, canvas.width, canvas.height);

        const drawLevels = (arr, color, prefix) => {
          (arr || []).forEach((lvl, idx) => {
            const pct = Math.max(4, Math.min(96, Number(lvl.pct) || 50));
            const y = (pct / 100) * canvas.height;
            ctx.save();
            ctx.strokeStyle = color;
            ctx.lineWidth = Math.max(2, Math.round(canvas.height / 240));
            ctx.setLineDash(prefix === "SNR" ? [6, 5] : [12, 6]);
            ctx.beginPath();
            ctx.moveTo(0, y);
            ctx.lineTo(canvas.width, y);
            ctx.stroke();
            ctx.setLineDash([]);
            const label = lvl.label || `${prefix}${idx + 1}`;
            const fontSize = Math.max(13, Math.round(canvas.height / 38));
            ctx.font = `bold ${fontSize}px system-ui, sans-serif`;
            const tw = ctx.measureText(label).width;
            ctx.fillStyle = "rgba(6, 11, 22, 0.88)";
            ctx.fillRect(10, Math.max(2, y - fontSize - 6), tw + 14, fontSize + 8);
            ctx.fillStyle = color;
            ctx.fillText(label, 17, Math.max(fontSize, y - 3));
            ctx.restore();
          });
        };

        drawLevels(levelsData?.resistance, "#fb7185", "R");
        drawLevels(levelsData?.mid, "#fbbf24", "SNR");
        drawLevels(levelsData?.support, "#34d399", "S");

        lastMarkedDataUrl = canvas.toDataURL("image/png");
        const outImg = document.getElementById("markedOutputImg");
        const card = document.getElementById("markedPhotoCard");
        if (outImg && card) {
          outImg.src = lastMarkedDataUrl;
          card.classList.remove("hidden");
          logMsg("সমস্ত সাপোর্ট, রেজিস্ট্যান্স ও SNR লেভেল সফলভাবে মার্ক করা হয়েছে!", "text-emerald-400");
        }
      };
      sourceImg.src = `data:${lastImageMime || "image/jpeg"};base64,${lastImageBase64}`;
    }

    function downloadMarkedChart() {
      if (!lastMarkedDataUrl) { logMsg("ডাউনলোড করার মতো মার্ক করা ছবি নেই।", "text-amber-400"); return; }
      const a = document.createElement("a");
      a.href = lastMarkedDataUrl;
      a.download = `sufia_v5_marked_${Date.now()}.png`;
      a.click();
    }

    async function triggerScan(mode = "deep_all_snr") {
      const key = document.getElementById("apiKeyInput").value.trim();
      if (!key) { logMsg("API Key নেই!", "text-red-400"); return; }
      if (!lastImageBase64) { logMsg("স্ক্যান করার জন্য আগে ছবি বা স্ক্রিন নিন।", "text-amber-400"); return; }
      try {
        const r = await fetch("/api/scan", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            api_key: key,
            image_base64: lastImageBase64,
            mime_type: lastImageMime,
            mode: mode,
            pair: document.getElementById("pairInput").value || "EURUSD",
            timeframe: document.getElementById("tfSelect").value || "5m"
          })
        });
        const data = await r.json();
        if (!data.ok) { logMsg("স্ক্যান এরর: " + data.error, "text-red-400"); return; }
        logMsg(data.analysis.split("LEVELS_JSON:")[0].trim(), "text-sky-300");
        if (data.levels) drawMarkedImageOnCanvas(data.levels);
      } catch (e) {
        logMsg("নেটওয়ার্ক এরর: " + e.message, "text-red-400");
      }
    }

    async function refreshGuard() {
      try {
        const r = await fetch("/api/status");
        const d = await r.json();
        document.getElementById("gTrades").textContent = `${d.trades}/${d.max_trades}`;
        document.getElementById("gPnl").textContent = `${d.pnl_pct}%`;
        document.getElementById("gStreak").textContent = `${d.consec_losses}/${d.max_consec_losses}`;
        const badge = document.getElementById("guardBadge");
        badge.textContent = d.allowed ? `Guard: OK (${d.trades}/${d.max_trades} | ${d.pnl_pct}%)` : `Guard: BLOCKED`;
        badge.className = d.allowed
          ? "text-[11px] px-2.5 py-1 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 font-bold"
          : "text-[11px] px-2.5 py-1 rounded-full bg-rose-500/20 text-rose-300 border border-rose-500/30 font-bold";
      } catch (e) {}
    }

    async function logTrade() {
      const val = parseFloat(document.getElementById("tradePnlInput").value);
      if (isNaN(val)) return;
      try {
        await fetch("/api/log_trade", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pnl_pct: val, pair: document.getElementById("pairInput").value })
        });
        document.getElementById("tradePnlInput").value = "";
        refreshGuard();
        logMsg(`ট্রেড লগ হয়েছে: ${val}%`, "text-emerald-400");
      } catch (e) {
        logMsg("ট্রেড লগ এরর: " + e.message, "text-red-400");
      }
    }

    async function resetDay() {
      try {
        await fetch("/api/reset_day", { method: "POST" });
        refreshGuard();
        logMsg("ডিসিপ্লিন গার্ড রিসেট হয়েছে।", "text-amber-300");
      } catch (e) {
        logMsg("রিসেট এরর: " + e.message, "text-red-400");
      }
    }

    document.addEventListener("DOMContentLoaded", () => {
      loadSavedSettings();
      refreshGuard();
    });
    loadSavedSettings();
    refreshGuard();
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def root():
    return COACH_HTML


@app.get("/coach", response_class=HTMLResponse)
def coach():
    return COACH_HTML

from server.guard_extra import router as guard_extra_router
app.include_router(guard_extra_router)
