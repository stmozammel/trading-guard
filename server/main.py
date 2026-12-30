--- a/server/main.py
+++ b/server/main.py
@@ -646,7 +646,7 @@
       setStatus(`${getAIName()} স্ক্রিনশট স্ক্যান করছে...`, 'text-sky-400');
       addNote('স্ক্রিনশট স্ক্যান করা হচ্ছে...', 'text-sky-300');
       try {
-        const res = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${encodeURIComponent(apiKey)}`, {
+        const res = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key=${encodeURIComponent(apiKey)}`, {
           method: 'POST',
           headers: { 'Content-Type': 'application/json' },
           body: JSON.stringify({
