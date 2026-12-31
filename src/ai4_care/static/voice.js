// Gemini Live voice read-back. The browser opens a WebSocket straight to the
// Gemini Live API with a one-use ephemeral token from our server; the API key
// stays on the server. Voice can read and explain, never sign off.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const V = {
    ws: null, ready: false, packetId: null, context: "", model: "",
    playCtx: null, playHead: 0, sources: [],
    micCtx: null, micStream: null, micNode: null, talking: false,
    outText: "", inText: "", turnDone: null,
  };
  window.AI4Voice = V;

  function setState(msg, err = false) {
    const el = $("voice-status");
    if (!el) return;
    el.textContent = msg || "";
    el.classList.toggle("err", !!err);
  }

  function log(who, text) {
    if (!text) return;
    const box = $("voice-log");
    const empty = box.querySelector(".voice-empty");
    if (empty) empty.remove();
    const row = document.createElement("div");
    row.className = "vline";
    const k = document.createElement("div");
    k.className = "vwho";
    k.textContent = who;
    const t = document.createElement("div");
    t.className = "vtext";
    t.textContent = text;
    row.append(k, t);
    box.appendChild(row);
    box.scrollTop = box.scrollHeight;
  }

  function b64FromBytes(bytes) {
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }
  function bytesFromB64(b64) {
    const s = atob(b64);
    const out = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
    return out;
  }

  function playChunk(b64, rate) {
    const bytes = bytesFromB64(b64);
    const n = Math.floor(bytes.length / 2);
    if (!n) return;
    if (!V.playCtx) V.playCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (V.playCtx.state === "suspended") V.playCtx.resume();
    const buf = V.playCtx.createBuffer(1, n, rate);
    const ch = buf.getChannelData(0);
    const view = new DataView(bytes.buffer, bytes.byteOffset, n * 2);
    for (let i = 0; i < n; i++) ch[i] = view.getInt16(i * 2, true) / 32768;
    const src = V.playCtx.createBufferSource();
    src.buffer = buf;
    src.connect(V.playCtx.destination);
    const start = Math.max(V.playCtx.currentTime + 0.02, V.playHead);
    src.start(start);
    V.playHead = start + buf.duration;
    V.sources.push(src);
  }

  function stopPlayback() {
    V.sources.forEach((s) => { try { s.stop(); } catch (e) { /* already stopped */ } });
    V.sources = [];
    V.playHead = 0;
  }

  function handleMessage(msg) {
    if (msg.setupComplete) {
      V.ready = true;
      setState("Connected to Gemini Live (" + V.model + ").");
      $("voice-read").disabled = false;
      $("voice-ask").disabled = false;
      $("voice-talk").disabled = false;
      return;
    }
    const sc = msg.serverContent;
    if (!sc) return;
    if (sc.interrupted) stopPlayback();
    const parts = (sc.modelTurn && sc.modelTurn.parts) || [];
    parts.forEach((p) => {
      if (p.inlineData && p.inlineData.data) {
        const m = /rate=(\d+)/.exec(p.inlineData.mimeType || "");
        playChunk(p.inlineData.data, m ? parseInt(m[1], 10) : 24000);
      }
    });
    if (sc.outputTranscription && sc.outputTranscription.text) V.outText += sc.outputTranscription.text;
    if (sc.inputTranscription && sc.inputTranscription.text) V.inText += sc.inputTranscription.text;
    if (sc.turnComplete) {
      if (V.inText.trim()) log("You asked", V.inText.trim());
      if (V.outText.trim()) log("Gemini Live", V.outText.trim());
      V.outText = ""; V.inText = "";
      setState("Connected to Gemini Live (" + V.model + ").");
      if (V.turnDone) { V.turnDone(); V.turnDone = null; }
    }
  }

  async function connect(packetId) {
    if (V.ws && V.ready && V.packetId === packetId) return;
    close();
    setState("Asking the server for a short-lived voice token…");
    const res = await fetch("/api/packets/" + encodeURIComponent(packetId) + "/live-token", { method: "POST", credentials: "same-origin" });
    const tok = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(tok.detail || "Could not start voice.");
    V.packetId = packetId;
    V.context = tok.context || "";
    V.model = tok.model;
    await new Promise((resolve, reject) => {
      const ws = new WebSocket(tok.ws_url + "?access_token=" + encodeURIComponent(tok.token));
      V.ws = ws;
      const timer = setTimeout(() => { reject(new Error("Voice connection timed out.")); try { ws.close(); } catch (e) {} }, 15000);
      ws.onopen = () => ws.send(JSON.stringify({ setup: {
        model: "models/" + tok.model,
        generationConfig: { responseModalities: ["AUDIO"] },
        inputAudioTranscription: {},
        outputAudioTranscription: {},
      } }));
      ws.onmessage = async (ev) => {
        let text = ev.data;
        if (text instanceof Blob) text = await text.text();
        else if (text instanceof ArrayBuffer) text = new TextDecoder().decode(text);
        let msg;
        try { msg = JSON.parse(text); } catch (e) { return; }
        if (msg.setupComplete) { clearTimeout(timer); resolve(); }
        handleMessage(msg);
      };
      ws.onerror = () => { clearTimeout(timer); reject(new Error("Voice connection failed.")); };
      ws.onclose = (ev) => {
        clearTimeout(timer);
        if (V.ws === ws) {
          V.ready = false;
          ["voice-read", "voice-ask", "voice-talk"].forEach((id) => { $(id).disabled = true; });
          $("voice-start").disabled = false;
          $("voice-start").textContent = "Start voice";
          if (ev.code !== 1000 && ev.code !== 1005) setState("Voice session ended (" + ev.code + (ev.reason ? ": " + ev.reason : "") + ").", true);
          else setState("Voice session ended.");
          V.ws = null;
        }
        reject(new Error("Voice connection closed."));
      };
    });
    $("voice-start").textContent = "End voice";
  }

  function close() {
    stopTalk();
    stopPlayback();
    if (V.ws) { const ws = V.ws; V.ws = null; try { ws.close(1000); } catch (e) {} }
    V.ready = false;
  }

  function sendText(text) {
    if (!V.ws || !V.ready) return;
    V.ws.send(JSON.stringify({ clientContent: { turns: [{ role: "user", parts: [{ text }] }], turnComplete: true } }));
  }

  function withContext(request) {
    return V.context + "\n\nREQUEST: " + request;
  }

  async function start(packetId) {
    const btn = $("voice-start");
    if (V.ws && V.ready) {
      close();
      btn.textContent = "Start voice";
      ["voice-read", "voice-ask", "voice-talk"].forEach((id) => { $(id).disabled = true; });
      setState("Voice ended.");
      return;
    }
    btn.disabled = true;
    try {
      // Unlock audio playback from this user gesture.
      if (!V.playCtx) V.playCtx = new (window.AudioContext || window.webkitAudioContext)();
      await connect(packetId);
    } catch (e) {
      setState(e.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  // Microphone: capture, downsample to 16 kHz PCM16, stream to Gemini Live.
  async function startTalk() {
    if (!V.ws || !V.ready || V.talking) return;
    try {
      V.micStream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    } catch (e) {
      setState("Microphone not available. You can type a question instead.", true);
      return;
    }
    V.micCtx = new (window.AudioContext || window.webkitAudioContext)();
    const src = V.micCtx.createMediaStreamSource(V.micStream);
    const node = V.micCtx.createScriptProcessor(4096, 1, 1);
    const inRate = V.micCtx.sampleRate;
    node.onaudioprocess = (ev) => {
      if (!V.talking || !V.ws || !V.ready) return;
      const input = ev.inputBuffer.getChannelData(0);
      const ratio = inRate / 16000;
      const outLen = Math.floor(input.length / ratio);
      const pcm = new Int16Array(outLen);
      for (let i = 0; i < outLen; i++) {
        const s = Math.max(-1, Math.min(1, input[Math.floor(i * ratio)]));
        pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      V.ws.send(JSON.stringify({ realtimeInput: { audio: { data: b64FromBytes(new Uint8Array(pcm.buffer)), mimeType: "audio/pcm;rate=16000" } } }));
    };
    src.connect(node);
    node.connect(V.micCtx.destination);
    V.micNode = node;
    V.talking = true;
    stopPlayback();
    $("voice-talk").textContent = "Release to send";
    $("voice-talk").setAttribute("aria-pressed", "true");
    setState("Listening… release the button when you finish speaking.");
  }

  function stopTalk() {
    if (!V.talking) return;
    V.talking = false;
    if (V.ws && V.ready) V.ws.send(JSON.stringify({ realtimeInput: { audioStreamEnd: true } }));
    if (V.micNode) { try { V.micNode.disconnect(); } catch (e) {} V.micNode = null; }
    if (V.micStream) { V.micStream.getTracks().forEach((t) => t.stop()); V.micStream = null; }
    if (V.micCtx) { V.micCtx.close().catch(() => {}); V.micCtx = null; }
    const b = $("voice-talk");
    if (b) { b.textContent = "Hold to talk"; b.setAttribute("aria-pressed", "false"); }
    setState("Gemini Live is answering…");
  }

  V.bind = (getPacketId) => {
    $("voice-start").addEventListener("click", () => start(getPacketId()));
    $("voice-read").addEventListener("click", () => {
      setState("Gemini Live is reading…");
      sendText(withContext("Read back the draft schedule and what is waiting for the caregiver's review, then list the pharmacist questions. Do not add advice."));
    });
    const ask = () => {
      const q = $("voice-q").value.trim();
      if (!q) return;
      $("voice-q").value = "";
      setState("Gemini Live is answering…");
      log("You asked", q);
      sendText(withContext("The caregiver asks: " + q));
    };
    $("voice-ask").addEventListener("click", ask);
    $("voice-q").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); ask(); } });
    const talk = $("voice-talk");
    talk.addEventListener("pointerdown", (e) => { e.preventDefault(); startTalk(); });
    ["pointerup", "pointerleave", "pointercancel"].forEach((ev) => talk.addEventListener(ev, stopTalk));
    talk.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); startTalk(); } });
    talk.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") stopTalk(); });
  };
  V.reset = () => {
    close();
    const box = $("voice-log");
    if (box) box.innerHTML = '<div class="voice-empty">The transcript of each spoken turn appears here.</div>';
    const b = $("voice-start");
    if (b) { b.textContent = "Start voice"; b.disabled = false; }
    ["voice-read", "voice-ask", "voice-talk"].forEach((id) => { const x = $(id); if (x) x.disabled = true; });
    setState("");
  };
  // Test hook: resolves when the next spoken turn finishes.
  V.nextTurn = () => new Promise((r) => { V.turnDone = r; });
})();
