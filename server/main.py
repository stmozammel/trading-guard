
@app.get("/coach", ...) response_class=HTMLResponse)
def live_ai_coach():
    html = r"""<!DOCTYPE html>
<html lang="bn">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Live AI Assistant — All Markets & Discipline</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #070b14; color: #f8fafc; font-family: system-ui, -apple-system, sans-serif; overflow-x: hidden; }
    @keyframes pulseRing {
      0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.55); }
      70% { transform: scale(1.04); box-shadow: 0 0 0 14px rgba(16, 185, 129, 0); }
      100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
    }
    .live-glow { animation: pulseRing 1.8s infinite; }
    #leftDockBubble {
      position: fixed; left: 0; top: 42%; transform: translateY(-50%); z-index: 60;
      border-top-right-radius: 9999px; border-bottom-right-radius: 9999px;
    }
    #leftDockDrawer {
      position: fixed; left: 0; top: 0; bottom: 0; width: min(92vw, 390px); z-index: 70;
      transform: translateX(-102%); transition: transform 0.25s ease;
    }
    #leftDockDrawer.open { transform: translateX(0); }
  </style>
</head>
<body class="min-h-screen flex flex-col items-center p-3 pl-12 sm:p-4 sm:pl-16">
  <button id="leftDockBubble" onclick="toggleDrawer(true)"
    class="px-2.5 py-3 bg-emerald-500 text-slate-950 font-bold shadow-xl border border-emerald-300/60 flex flex-col items-center gap-1"
    title="AI Assistant খুলুন">
    <span id="dockDot" class="w-2.5 h-2.5 rounded-full bg-slate-900"></span>
    <span class="text-[11px] leading-none">AI</span>
  </button>

  <aside id="leftDockDrawer" class="bg-slate-950/95 border-r border-slate-800 p-4 flex flex-col gap-3 shadow-2xl backdrop-blur">
    <div class="flex items-center justify-between border-b border-slate-800 pb-2.5">
      <div class="flex items-center gap-2">
        <span id="drawerDot" class="w-2.5 h-2.5 rounded-full bg-slate-500"></span>
        <span class="font-bold text-sm">Left AI Assistant</span>
      </div>
      <button onclick="toggleDrawer(false)" class="px-2.5 py-1 rounded-lg bg-slate-800 text-xs text-slate-200">✕ বন্ধ</button>
    </div>

    <div class="flex gap-2">
      <button id="drawerLiveBtn" onclick="toggleLive()"
        class="flex-1 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs">
        🎙️ Start Live
      </button>
      <button id="drawerMuteBtn" onclick="toggleMute()" disabled
        class="px-3 py-2.5 rounded-xl bg-slate-800 disabled:opacity-40 text-xs font-semibold">
        🔇 Mute
      </button>
    </div>

    <div class="flex gap-2">
      <button onclick="triggerPhotoUpload()" class="flex-1 py-2 rounded-xl bg-emerald-600 text-white text-xs font-semibold">📸 Chart Photo</button>
      <button onclick="toggleVision('camera')" class="flex-1 py-2 rounded-xl bg-slate-800 text-white text-xs font-semibold border border-slate-700">📷 Camera</button>
    </div>

    <div id="drawerStatus" class="text-xs text-emerald-300 bg-slate-900 border border-slate-800 rounded-xl p-2.5">
      প্রস্তুত — বাম পাশের বাটন থেকে যেকোনো সময় অন করুন
    </div>
  </aside>

  <div class="w-full max-w-xl min-w-0 flex flex-col gap-3.5">
    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2.5 min-w-0">
        <button onclick="if (history.length > 1) history.back(); else window.location.href = '/';"
          class="px-2.5 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-xs font-semibold shrink-0">
          ← Back
        </button>
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <span id="dot" class="w-3 h-3 rounded-full bg-slate-500 shrink-0"></span>
            <h1 class="font-bold text-base sm:text-lg truncate">Live Assistant (All Markets)</h1>
          </div>
          <p id="stateText" class="text-xs text-slate-400 mt-0.5 break-words">অফ — চালু করতে Start Live চাপুন</p>
        </div>
      </div>
      <div class="flex items-center gap-2 shrink-0">
        <a href="/" class="text-xs px-2.5 py-1 rounded-full bg-slate-800 text-slate-200 border border-slate-700">Guard</a>
        <span id="guardPill" class="text-xs px-2.5 py-1 rounded-full bg-slate-800 text-slate-300 border border-slate-700">Guard: ...</span>
      </div>
    </div>

    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex flex-col gap-2.5 min-w-0">
      <div class="flex flex-col sm:flex-row gap-2 min-w-0">
        <input id="apiKey" type="password" placeholder="Gemini API Key"
          class="flex-1 min-w-0 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-sm focus:outline-none focus:border-emerald-400" />
        <div class="flex gap-2 shrink-0">
          <select id="voiceSelect" onchange="saveSettings()"
            class="flex-1 sm:w-auto px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200 focus:outline-none focus:border-emerald-400">
            <option value="Kore" selected>Kore (Female)</option>
            <option value="Aoede">Aoede (Female)</option>
            <option value="Leda">Leda (Female)</option>
            <option value="Puck">Puck (Male)</option>
          </select>
          <button onclick="saveSettings()" class="px-4 py-2 rounded-xl bg-sky-500 text-slate-950 font-bold text-sm shrink-0">Save</button>
        </div>
      </div>

      <!-- Market Focus Switcher (Binary + Forex + All Markets) -->
      <div class="flex flex-col sm:flex-row gap-2 min-w-0">
        <select id="marketFocus" onchange="updateMarketFocus(true)"
          class="sm:w-44 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-emerald-300 focus:outline-none focus:border-emerald-400">
          <option value="Binary Options (Priority)" selected>Binary (Priority)</option>
          <option value="Forex (Majors/Crosses)">Forex</option>
          <option value="OTC Binary">OTC Binary</option>
          <option value="Crypto (BTC/ETH/Alts)">Crypto</option>
          <option value="Commodities (Gold/Oil)">Gold / Commodities</option>
          <option value="Indices (US30/NAS100)">Indices</option>
          <option value="Stocks / ETFs">Stocks</option>
          <option value="All Markets">All Markets</option>
        </select>
        <input id="customPair" type="text" placeholder="পেয়ার/মার্কেট আপডেট (যেমন: EURUSD OTC, XAUUSD, BTCUSDT)"
          onkeydown="if(event.key==='Enter') updateMarketFocus(true)"
          class="flex-1 min-w-0 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200 focus:outline-none focus:border-emerald-400" />
        <button onclick="updateMarketFocus(true)" class="px-3 py-2 rounded-xl bg-emerald-600 text-white font-semibold text-xs shrink-0">Apply</button>
      </div>

      <input id="serverUrl" type="text" value=""
        class="w-full min-w-0 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-300 focus:outline-none focus:border-sky-400" />
      <p id="notice" class="text-[11px] text-amber-300/90 leading-relaxed">
        নোট: যে মার্কেট বা পেয়ার বলবেন/সেট করবেন, AI সাথে সাথে সেটার সেশন, ঝুঁকি ও রুলস আপডেট করবে। (লাইভ টিক/ব্রেকিং নিউজের জন্য নিজস্ব ব্রোকার/ইকোনমিক ক্যালেন্ডারও দেখুন।)
      </p>
    </div>

    <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3.5 flex flex-col items-center gap-3.5 min-w-0">
      <div class="w-full aspect-video bg-slate-950 rounded-xl border border-slate-800 overflow-hidden relative flex items-center justify-center">
        <video id="previewVideo" autoplay playsinline muted class="w-full h-full object-contain hidden"></video>
        <img id="previewImg" alt="Chart preview" class="w-full h-full object-contain hidden" />
        <div id="placeholder" class="text-center px-4">
          <div id="waveLabel" class="text-emerald-400 font-semibold text-sm">Always-On Voice Ready</div>
          <p class="text-slate-500 text-xs mt-1">Start Live দিলে মাইক্রোফোন চালু থাকবে — কথা বললেই উত্তর পাবেন</p>
        </div>
      </div>
      <canvas id="snapCanvas" class="hidden"></canvas>
      <input id="photoInput" type="file" accept="image/*" class="hidden" onchange="handlePhotoSelected(event)" />

      <div class="grid grid-cols-2 sm:flex sm:flex-wrap justify-center gap-2 w-full">
        <button id="startBtn" onclick="toggleLive()"
          class="col-span-2 sm:flex-1 px-5 py-3 rounded-full bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm transition">
          🎙️ Start Live
        </button>
        <button id="photoBtn" onclick="triggerPhotoUpload()"
          class="px-3.5 py-2.5 rounded-full bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-xs sm:text-sm transition">
          📸 Chart Photo
        </button>
        <button id="screenBtn" onclick="toggleVision('screen')"
          class="px-3.5 py-2.5 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-xs sm:text-sm transition">
          🖥️ Screen
        </button>
        <button id="camBtn" onclick="toggleVision('camera')"
          class="px-3.5 py-2.5 rounded-full bg-slate-800 hover:bg-slate-700 text-white font-semibold text-xs sm:text-sm border border-slate-700 transition">
          📷 Camera
        </button>
        <button id="muteBtn" onclick="toggleMute()" disabled
          class="col-span-2 sm:col-span-1 px-4 py-2.5 rounded-full bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-white font-semibold text-xs sm:text-sm border border-slate-700 transition">
          🔇 Mute
        </button>
      </div>
    </div>
  </div>

  <script>
    const LIVE_MODEL = 'models/gemini-2.5-flash-native-audio-preview-12-2025';
    let ws = null, live = false, muted = false;
    let micCtx = null, micStream = null, micProc = null, micSrc = null;
    let outCtx = null, nextAudioTime = 0, sources = new Set();
    let visionStream = null, visionMode = null, frameTimer = null;
    let guardSummary = 'blocked=unknown';
    let pendingImageB64 = null;
    let activeMarket = 'Binary Options (Priority)';
    let activePair = '';

    window.addEventListener('DOMContentLoaded', () => {
      const k = localStorage.getItem('gemini_api_key');
      const u = localStorage.getItem('dd_server_url') || window.location.origin;
      const v = localStorage.getItem('dd_coach_voice') || 'Kore';
      const m = localStorage.getItem('dd_market_focus') || 'Binary Options (Priority)';
      const p = localStorage.getItem('dd_custom_pair') || '';
      if (k) document.getElementById('apiKey').value = k;
      document.getElementById('serverUrl').value = u;
      document.getElementById('voiceSelect').value = v;
      document.getElementById('marketFocus').value = m;
      document.getElementById('customPair').value = p;
      activeMarket = m;
      activePair = p;
      checkGuard();
    });

    function toggleDrawer(open) {
      document.getElementById('leftDockDrawer').classList.toggle('open', open);
    }

    function saveSettings() {
      localStorage.setItem('gemini_api_key', document.getElementById('apiKey').value.trim());
      localStorage.setItem('dd_server_url', (document.getElementById('serverUrl').value.trim() || window.location.origin).replace(/\/$/, ''));
      localStorage.setItem('dd_coach_voice', document.getElementById('voiceSelect').value);
      updateMarketFocus(false);
      setStateText('সেটিংস সেভ হয়েছে।');
      checkGuard();
    }

    function updateMarketFocus(notifyLive) {
      activeMarket = document.getElementById('marketFocus').value;
      activePair = document.getElementById('customPair').value.trim();
      localStorage.setItem('dd_market_focus', activeMarket);
      localStorage.setItem('dd_custom_pair', activePair);
      const label = activePair ? `${activeMarket} — ${activePair}` : activeMarket;
      setStateText(`মার্কেট আপডেট: ${label}`);

      if (notifyLive && ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({
          clientContent: {
            turns: [{
              role: 'user',
              parts: [{
                text: `Market focus updated immediately to: ${label}. Acknowledge in 1 short Bengali sentence and give key rules/session/risk notes for this market.`
              }]
            }],
            turnComplete: true
          }
        }));
      }
    }

    function log(who, msg) {
      if (who === 'Error' || who === 'Mic' || who === 'Vision') {
        setStateText(`${who}: ${msg}`);
      }
    }

    async function checkGuard() {
      const base = (document.getElementById('serverUrl').value.trim() || window.location.origin).replace(/\/$/, '');
      const pill = document.getElementById('guardPill');
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 1200);
      try {
        const res = await fetch(`${base}/status`, { signal: ctrl.signal });
        clearTimeout(timer);
        if (!res.ok) throw new Error();
        const d = await res.json();
        guardSummary = `blocked=${d.blocked}, trades=${d.metrics?.trades_today ?? 0}, pnl=${d.metrics?.pnl_pct_today ?? 0}%, max_loss=${d.rules?.max_daily_loss_pct ?? 2}%`;
        pill.textContent = d.blocked ? 'Guard: LOCKED' : `Guard: OK (${d.metrics?.pnl_pct_today ?? 0}%)`;
        pill.className = d.blocked
          ? 'text-xs px-2.5 py-1 rounded-full bg-red-500/20 text-red-300 border border-red-500/40'
          : 'text-xs px-2.5 py-1 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/40';
      } catch (_) {
        clearTimeout(timer);
        pill.textContent = 'Guard: Offline';
      }
    }

    function setStateText(txt) {
      document.getElementById('stateText').textContent = txt;
      document.getElementById('drawerStatus').textContent = txt;
    }

    function setLiveUI(on) {
      live = on;
      const btn = document.getElementById('startBtn');
      const dBtn = document.getElementById('drawerLiveBtn');
      const dot = document.getElementById('dot');
      const dDot = document.getElementById('drawerDot');
      const lDot = document.getElementById('dockDot');
      document.getElementById('muteBtn').disabled = !on;
      document.getElementById('drawerMuteBtn').disabled = !on;
      if (on) {
        btn.textContent = '⏹ Stop Live';
        btn.className = 'col-span-2 sm:flex-1 px-5 py-3 rounded-full bg-red-500 hover:bg-red-400 text-white font-bold text-sm transition live-glow';
        dBtn.textContent = '⏹ Stop Live';
        dBtn.className = 'flex-1 py-2.5 rounded-xl bg-red-500 text-white font-bold text-xs';
        dot.className = 'w-3 h-3 rounded-full bg-emerald-400';
        dDot.className = 'w-2.5 h-2.5 rounded-full bg-emerald-400';
        lDot.className = 'w-2.5 h-2.5 rounded-full bg-red-600';
      } else {
        btn.textContent = '🎙️ Start Live';
        btn.className = 'col-span-2 sm:flex-1 px-5 py-3 rounded-full bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm transition';
        dBtn.textContent = '🎙️ Start Live';
        dBtn.className = 'flex-1 py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-bold text-xs';
        dot.className = 'w-3 h-3 rounded-full bg-slate-500';
        dDot.className = 'w-2.5 h-2.5 rounded-full bg-slate-500';
        lDot.className = 'w-2.5 h-2.5 rounded-full bg-slate-900';
      }
    }

    function toggleMute() {
      muted = !muted;
      const label = muted ? '🎙️ Unmute' : '🔇 Mute';
      document.getElementById('muteBtn').textContent = label;
      document.getElementById('drawerMuteBtn').textContent = label;
    }

    function triggerPhotoUpload() {
      document.getElementById('photoInput').click();
    }

    function sendImageToLive(b64) {
      if (!ws || ws.readyState !== WebSocket.OPEN) return false;
      const marketLabel = activePair ? `${activeMarket} (${activePair})` : activeMarket;
      ws.send(JSON.stringify({
        clientContent: {
          turns: [{
            role: 'user',
            parts: [
              { inlineData: { mimeType: 'image/jpeg', data: b64 } },
              { text: `মার্কেট: ${marketLabel}। এই চার্ট/ছবি বিশ্লেষণ করো (ট্রেন্ড, S/R, লিকুইডিটি, এক্সপায়ারি/SL-TP, OTC/নিউজ ঝুঁকি ও ডিসিপ্লিন রুলস অনুযায়ী সংক্ষেপে বলো)।` }
            ]
          }],
          turnComplete: true
        }
      }));
      return true;
    }

    function handlePhotoSelected(ev) {
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const img = new Image();
        img.onload = () => {
          const canvas = document.getElementById('snapCanvas');
          canvas.width = Math.min(img.width, 960);
          canvas.height = Math.round((canvas.width / img.width) * img.height);
          canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
          const b64 = canvas.toDataURL('image/jpeg', 0.65).split(',')[1];

          const previewImg = document.getElementById('previewImg');
          previewImg.src = canvas.toDataURL('image/jpeg', 0.8);
          previewImg.classList.remove('hidden');
          document.getElementById('previewVideo').classList.add('hidden');
          document.getElementById('placeholder').classList.add('hidden');

          if (sendImageToLive(b64)) {
            pendingImageB64 = null;
            setStateText('চার্ট পাঠানো হয়েছে — AI বিশ্লেষণ করছে...');
          } else {
            pendingImageB64 = b64;
            setStateText('ছবি রেডি — Start Live চাপলেই AI দেখবে।');
          }
        };
        img.src = reader.result;
      };
      reader.readAsDataURL(file);
      ev.target.value = '';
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
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error('এই ব্রাউজারে মাইক্রোফোন API সাপোর্ট করছে না।');
      }
      micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      micCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      if (micCtx.state === 'suspended') await micCtx.resume();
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
      const img = document.getElementById('previewImg');
      const ph = document.getElementById('placeholder');
      if (visionStream && visionMode === mode) {
        clearInterval(frameTimer); frameTimer = null;
        visionStream.getTracks().forEach(t => t.stop());
        visionStream = null; visionMode = null;
        video.classList.add('hidden');
        if (!img.src) ph.classList.remove('hidden');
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
        video.srcObject = visionStream;
        video.classList.remove('hidden'); img.classList.add('hidden'); ph.classList.add('hidden');
        if (mode === 'screen') document.getElementById('screenBtn').textContent = '⏹ Stop Screen';
        else document.getElementById('camBtn').textContent = '⏹ Stop Cam';
        visionStream.getVideoTracks()[0].onended = () => { if (visionStream) toggleVision(mode); };

        const canvas = document.getElementById('snapCanvas');
        frameTimer = setInterval(() => {
          if (!live || !ws || ws.readyState !== WebSocket.OPEN || !video.videoWidth) return;
          canvas.width = Math.min(video.videoWidth, 640);
          canvas.height = Math.round((canvas.width / video.videoWidth) * video.videoHeight);
          canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
          const b64 = canvas.toDataURL('image/jpeg', 0.55).split(',')[1];
          ws.send(JSON.stringify({ realtimeInput: { mediaChunks: [{ data: b64, mimeType: 'image/jpeg' }] } }));
        }, 2500);
      } catch (err) {
        log('Vision', mode === 'screen' ? 'Screen Share ব্লক/অসমর্থিত — 📸 Chart Photo বা Camera ব্যবহার করুন।' : 'ক্যামেরা চালু করা যায়নি।');
      }
    }

    async function toggleLive() {
      if (live) { stopLive(); return; }
      const apiKey = document.getElementById('apiKey').value.trim();
      const voiceName = document.getElementById('voiceSelect').value || 'Kore';
      if (!apiKey) { setStateText('আগে Gemini API Key দিন ও Save চাপুন।'); return; }
      if (!outCtx) outCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
      if (outCtx.state === 'suspended') outCtx.resume().catch(() => {});
      checkGuard();
      setStateText('কানেক্ট হচ্ছে...');

      const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent?key=${encodeURIComponent(apiKey)}`;
      ws = new WebSocket(url);

      const marketLabel = activePair ? `${activeMarket} (${activePair})` : activeMarket;
      const marketAndDisciplineInstruction = [
        'Always-on Bengali Live Trading Coach (female voice). Reply in 1-2 short, fast sentences.',
        `Active Market: ${marketLabel}. Master BOTH Binary Options (priority: expiry timing, payout/OTC risk, noise/chop avoidance, no martingale) AND Forex (sessions, liquidity, spread, SL/TP, RR), plus Crypto, Gold/Commodities, Indices, and Stocks.`,
        'Whenever the user names any market or pair in voice, immediately switch focus to it and give relevant session/volatility/discipline guidance.',
        'Offline/discipline coaching: no revenge or martingale trades, obey daily loss/profit lock, cooldown, journal & psychology.',
        `Guard: ${guardSummary}. If blocked=true, say STOP trading.`
      ].join(' ');

      ws.onopen = async () => {
        setLiveUI(true);
        setStateText(`লাইভ অন (${voiceName} • ${marketLabel}) — কথা বলুন`);
        ws.send(JSON.stringify({
          setup: {
            model: LIVE_MODEL,
            generationConfig: {
              responseModalities: ['AUDIO'],
              speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName } } }
            },
            systemInstruction: {
              parts: [{ text: marketAndDisciplineInstruction }]
            }
          }
        }));
        if (pendingImageB64) {
          sendImageToLive(pendingImageB64);
          pendingImageB64 = null;
        }
        try {
          await startMic();
        } catch (e) {
          log('Mic', 'মাইক্রোফোন চালু করা যায়নি: ' + e.message);
        }
      };

      ws.onmessage = async (ev) => {
        let raw = ev.data instanceof Blob ? await ev.data.text() : ev.data;
        let msg; try { msg = JSON.parse(raw); } catch (_) { return; }
        const sc = msg.serverContent;
        if (!sc) return;
        if (sc.interrupted) { stopAudioOut(); setStateText('আপনার কথা শুনছে...'); }
        for (const p of (sc.modelTurn?.parts || [])) {
          if (p.inlineData?.mimeType?.startsWith('audio/pcm')) {
            setStateText('AI কথা বলছে...');
            playPCM24k(p.inlineData.data);
          }
        }
        if (sc.turnComplete) setStateText('লাইভ অন — কথা বলুন');
      };

      ws.onerror = () => log('Error', 'WebSocket ত্রুটি হয়েছে (API Key/নেটওয়ার্ক চেক করুন)।');
      ws.onclose = (ev) => {
        setStateText(`সংযোগ বন্ধ হয়েছে (code ${ev.code})`);
        stopLive();
      };
    }

    function stopLive() {
      clearInterval(frameTimer); frameTimer = null;
      stopMic(); stopAudioOut();
      if (ws) { try { ws.close(); } catch (_) {} ws = null; }
      setLiveUI(false);
      setStateText('অফ — চালু করতে Start Live চাপুন');
    }
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)
