/*
 * Web call page: talk to Vaani, the hospital's AI receptionist, from a phone's browser.
 *
 * It uses the staff console's voice pipeline (/api/jg/v1/voice/ws): the phone cuts the microphone into utterances
 * (voice activity detection), sends each as a 16 kHz WAV, and plays the reply as it streams back, sentence by
 * sentence. Talking over the reply stops it (barge-in). No library and no build step.
 */
(() => {
  "use strict";

  const SESSION_URL = "/api/jg/v1/call/session";
  const SOCKET_PATH = "/api/jg/v1/voice/ws";
  const SEND_RATE = 16000;
  const FRAME = 2048;
  const LANG_KEY = "vaani-call-language";
  const LANGUAGES = ["en", "hi", "hinglish"];
  const MAX_CAPTIONS = 40;

  const $ = (id) => document.getElementById(id);
  const ui = {
    app: $("app"),
    avatar: $("avatar"),
    status: $("status"),
    timer: $("timer"),
    notice: $("notice"),
    start: $("start-view"),
    live: $("live-view"),
    ended: $("ended-view"),
    callBtn: $("call-btn"),
    againBtn: $("again-btn"),
    endBtn: $("end-btn"),
    muteBtn: $("mute-btn"),
    muteLabel: $("mute-label"),
    phone: $("phone"),
    phoneHint: $("phone-hint"),
    captions: $("captions"),
    typeForm: $("type-form"),
    typeInput: $("type-input"),
    handoff: $("handoff-banner"),
    handoffText: $("handoff-text"),
    callbackForm: $("callback-form"),
    callbackInput: $("callback-input"),
    emergency: $("emergency-banner"),
    endedSub: $("ended-sub"),
  };
  const accessKey = new URLSearchParams(location.search).get("k") || "";
  const PHONE_HINT = ui.phoneHint.textContent;

  let call = null;
  let noticeTimer = 0;

  /* ---------- phone numbers (same rules as the server) ---------- */

  function normalizePhone(raw) {
    const text = String(raw || "").trim();
    if (!text) return "";
    if (!/^[\d\s().+-]{6,24}$/.test(text) || text.indexOf("+", 1) !== -1) return null;
    const d = text.replace(/\D/g, "");
    if (text[0] === "+") {
      if (d.startsWith("91")) return d.length === 12 && "6789".includes(d[2]) ? "+" + d : null; // +91: a mobile
      return d.length >= 8 && d.length <= 15 && d[0] !== "0" ? "+" + d : null;
    }
    if (d.length === 10 && "6789".includes(d[0])) return "+91" + d;
    if (d.length === 11 && d[0] === "0" && "6789".includes(d[1])) return "+91" + d.slice(1);
    if (d.length === 12 && d.startsWith("91") && "6789".includes(d[2])) return "+" + d;
    return null;
  }

  function prettyPhone(e164) {
    return /^\+91\d{10}$/.test(e164) ? `+91 ${e164.slice(3, 8)} ${e164.slice(8)}` : e164;
  }

  /* ---------- audio helpers ---------- */

  function rms(samples) {
    let sum = 0;
    for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
    return Math.sqrt(sum / Math.max(1, samples.length));
  }

  function toBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    }
    return btoa(binary);
  }

  function fromBase64(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes.buffer;
  }

  /** Average each block of input samples into one output sample: a simple low-pass and resample in one step. */
  function downsample(input, fromRate, toRate) {
    if (fromRate === toRate) return input;
    const ratio = fromRate / toRate;
    const out = new Float32Array(Math.floor(input.length / ratio));
    for (let i = 0; i < out.length; i++) {
      const start = Math.round(i * ratio);
      const end = Math.min(input.length, Math.round((i + 1) * ratio));
      let sum = 0;
      for (let j = start; j < end; j++) sum += input[j];
      out[i] = end > start ? sum / (end - start) : 0;
    }
    return out;
  }

  function encodeWav(samples, rate) {
    const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
    const text = (at, s) => { for (let i = 0; i < s.length; i++) view.setUint8(at + i, s.charCodeAt(i)); };
    text(0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    text(8, "WAVE");
    text(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, rate, true);
    view.setUint32(28, rate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    text(36, "data");
    view.setUint32(40, samples.length * 2, true);
    for (let i = 0, at = 44; i < samples.length; i++, at += 2) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(at, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return view.buffer;
  }

  /** decodeAudioData with callbacks too, for older Safari. */
  function decodeAudio(ctx, data) {
    return new Promise((resolve, reject) => {
      const p = ctx.decodeAudioData(data, resolve, reject);
      if (p && typeof p.catch === "function") p.catch(reject);
    });
  }

  /** Plays reply sentences in order, with no gap; stop() cuts it off at once (barge-in). */
  class Player {
    constructor(ctx, onActive) {
      this.ctx = ctx;
      this.onActive = onActive;
      this.queue = [];
      this.source = null;
      this.busy = false;
      this.active = false;
      this.generation = 0;
      this.analyser = ctx.createAnalyser();
      this.analyser.fftSize = 512;
      this.analyser.connect(ctx.destination);
      this.analyser.smoothingTimeConstant = 0.7;
      this.samples = new Float32Array(this.analyser.fftSize);
      this.freq = new Uint8Array(this.analyser.frequencyBinCount);
    }

    enqueue(b64) {
      this.queue.push(b64);
      if (!this.busy) this.playNext();
    }

    async playNext() {
      const generation = this.generation;
      const next = this.queue.shift();
      if (!next) {
        this.busy = false;
        this.setActive(false);
        return;
      }
      this.busy = true;
      this.setActive(true);
      let buffer = null;
      try {
        buffer = await decodeAudio(this.ctx, fromBase64(next));
      } catch (err) {
        buffer = null;
      }
      if (generation !== this.generation) return; // stopped while decoding
      if (!buffer) {
        this.playNext();
        return;
      }
      const source = this.ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(this.analyser);
      source.onended = () => {
        if (this.source === source) {
          this.source = null;
          this.playNext();
        }
      };
      this.source = source;
      source.start();
    }

    level() {
      if (!this.active || !this.analyser.getFloatTimeDomainData) return 0;
      this.analyser.getFloatTimeDomainData(this.samples);
      return rms(this.samples);
    }

    spectrum() {
      if (!this.active || !this.analyser.getByteFrequencyData) return null;
      this.analyser.getByteFrequencyData(this.freq);
      return this.freq;
    }

    stop() {
      this.generation += 1;
      this.queue = [];
      this.busy = false;
      const source = this.source;
      this.source = null;
      if (source) {
        source.onended = null;
        try { source.stop(); } catch (err) { /* already stopped */ }
      }
      this.setActive(false);
    }

    setActive(active) {
      if (this.active !== active) {
        this.active = active;
        this.onActive(active);
      }
    }
  }

  /**
   * Microphone with voice activity detection: an adaptive noise floor, a short pre-roll so first syllables are
   * kept, and an utterance ends after about 0.7 s of quiet. While Vaani speaks, starting needs a louder, longer
   * sound, so her own voice from the speaker is not taken for the caller's.
   */
  class Mic {
    constructor(ctx, stream, on) {
      this.ctx = ctx;
      this.stream = stream;
      this.on = on;
      this.muted = false;
      this.agentSpeaking = false;
      this.guardUntil = 0;
      this.capturing = false;
      this.frames = [];
      this.preRoll = [];
      this.onset = 0;
      this.silence = 0;
      this.speech = 0;
      this.floor = 0.008;
      this.level = 0;
      const ms = (FRAME / ctx.sampleRate) * 1000;
      this.n = {
        preRoll: Math.ceil(380 / ms),
        onset: Math.ceil(120 / ms),
        onsetOverAgent: Math.ceil(200 / ms),
        endSilence: Math.ceil(END_SILENCE_MS / ms),
        minSpeech: Math.ceil(300 / ms),
        maxFrames: Math.ceil(18000 / ms),
      };
    }

    start() {
      this.source = this.ctx.createMediaStreamSource(this.stream);
      this.node = this.ctx.createScriptProcessor(FRAME, 1, 1);
      this.sink = this.ctx.createGain();
      this.sink.gain.value = 0; // the node must reach the output to run, but the caller should not hear themselves
      this.node.onaudioprocess = (ev) => this.frame(ev.inputBuffer.getChannelData(0));
      this.source.connect(this.node);
      this.node.connect(this.sink);
      this.sink.connect(this.ctx.destination);
    }

    setMuted(muted) {
      this.muted = muted;
      if (muted) this.reset();
    }

    setAgentSpeaking(speaking) {
      if (this.agentSpeaking && !speaking) this.guardUntil = performance.now() + 300; // room echo dies away
      this.agentSpeaking = speaking;
      this.onset = 0;
    }

    reset() {
      this.capturing = false;
      this.frames = [];
      this.onset = 0;
      this.silence = 0;
      this.speech = 0;
    }

    frame(data) {
      const input = new Float32Array(data);
      const r = rms(input);
      this.level = this.muted ? 0 : this.level * 0.6 + Math.min(1, r * 10) * 0.4;
      if (this.muted) return;
      const guarded = this.agentSpeaking || performance.now() < this.guardUntil;

      if (!this.capturing) {
        this.preRoll.push(input);
        if (this.preRoll.length > this.n.preRoll) this.preRoll.shift();
        if (!guarded && r < 0.04) this.floor = this.floor * 0.96 + r * 0.04;
        const startAt = guarded ? Math.max(0.048, this.floor * 4.5) : Math.max(0.018, this.floor * 2.8);
        if (r > startAt) {
          this.onset += 1;
          if (this.onset >= (guarded ? this.n.onsetOverAgent : this.n.onset)) {
            this.capturing = true;
            this.frames = this.preRoll;
            this.preRoll = [];
            this.speech = this.onset;
            this.silence = 0;
            this.onset = 0;
            this.on.speechStart(this.agentSpeaking);
          }
        } else {
          this.onset = 0;
        }
        return;
      }

      this.frames.push(input);
      if (r > Math.max(0.013, this.floor * 1.9)) {
        this.silence = 0;
        this.speech += 1;
      } else {
        this.silence += 1;
      }
      if (this.silence >= this.n.endSilence || this.frames.length >= this.n.maxFrames) {
        const frames = this.frames;
        const enough = this.speech >= this.n.minSpeech;
        this.reset();
        if (!enough) {
          this.on.speechEnd();
          return;
        }
        const pcm = new Float32Array(frames.reduce((n, f) => n + f.length, 0));
        let at = 0;
        for (const f of frames) {
          pcm.set(f, at);
          at += f.length;
        }
        this.on.utterance(toBase64(encodeWav(downsample(pcm, this.ctx.sampleRate, SEND_RATE), SEND_RATE)));
      }
    }

    stop() {
      try {
        this.node.onaudioprocess = null;
        this.source.disconnect();
        this.node.disconnect();
        this.sink.disconnect();
      } catch (err) { /* not started */ }
      this.stream.getTracks().forEach((t) => t.stop());
    }
  }

  /* ---------- the call ---------- */

  function chosenLanguage() {
    const picked = document.querySelector('input[name="lang"]:checked');
    return picked && LANGUAGES.includes(picked.value) ? picked.value : "hinglish";
  }

  // Speech is sent in segments cut at this much silence. The server decides when the caller has finished their
  // turn (a pause to think, or a mobile number said in parts, is not the end of it) and joins the segments.
  const END_SILENCE_MS = 1000;

  function newTurnId(c) {
    c.turnSeq += 1;
    return `w${Date.now().toString(36)}${c.turnSeq}`;
  }

  function send(c, msg) {
    if (c && c.ws && c.ws.readyState === WebSocket.OPEN) c.ws.send(JSON.stringify(msg));
  }

  async function openMic() {
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      return { stream: null, problem: "The microphone needs a secure (https) link. You can still type below." };
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
      return { stream, problem: "" };
    } catch (err) {
      const blocked = err && (err.name === "NotAllowedError" || err.name === "SecurityError");
      return {
        stream: null,
        problem: blocked
          ? "Microphone access is blocked. Allow it in your browser's site settings and call again, or type below."
          : "No microphone was found. You can type below.",
      };
    }
  }

  async function createSession(language) {
    let res;
    try {
      res = await fetch(SESSION_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json", "ngrok-skip-browser-warning": "1" },
        body: JSON.stringify({ key: accessKey, language }),
      });
    } catch (err) {
      throw new Error("Could not reach the hospital. Check your internet connection and try again.");
    }
    let data = {};
    try {
      data = await res.json();
    } catch (err) {
      data = {};
    }
    if (!res.ok || !data.token) {
      throw new Error((data.error && data.error.message) || "The call could not be started. Please try again.");
    }
    return data;
  }

  async function startCall() {
    if (call) return;
    hideNotice();
    const phone = normalizePhone(ui.phone.value);
    if (phone === null) {
      phoneError(true);
      ui.phone.focus();
      return;
    }
    phoneError(false);
    const language = chosenLanguage();
    try { localStorage.setItem(LANG_KEY, language); } catch (err) { /* private mode */ }

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx || !window.WebSocket) {
      showNotice("This browser cannot make calls. Please open the link in Chrome or Safari.");
      return;
    }
    const c = {
      language,
      callbackPhone: phone,
      pendingPhone: "",
      token: "",
      ws: null,
      ctx: new AudioCtx(), // made inside the tap, so phones let it play sound
      player: null,
      mic: null,
      startedAt: 0,
      timerId: 0,
      pingId: 0,
      wakeLock: null,
      muted: false,
      ending: false,
      reconnects: 0,
      reconnecting: false,
      waitingForMic: false,
      serverState: "listening",
      userSpeaking: false,
      pausing: false,
      heard: new Map(),
      lastAudioTurn: null,
      dropped: new Set(),
      endReason: "",
      rejected: "",
      handoff: false,
      turnSeq: 0,
    };
    call = c;
    c.ctx.resume().catch(() => {});
    c.player = new Player(c.ctx, (active) => {
      if (c.mic) c.mic.setAgentSpeaking(active);
      render();
    });
    ui.muteBtn.setAttribute("aria-pressed", "false");
    ui.muteLabel.textContent = "Mute";
    setView("connecting");
    render();

    const micReady = openMic();
    const micHint = setTimeout(() => {
      if (call === c && !c.startedAt) {
        c.waitingForMic = true;
        render();
      }
    }, 2000);
    let session;
    try {
      session = await createSession(language);
    } catch (err) {
      clearTimeout(micHint);
      const mic = await micReady;
      if (mic.stream) mic.stream.getTracks().forEach((t) => t.stop());
      if (call === c) {
        teardown(c);
        call = null;
        setView("start");
        render();
        showNotice(err.message);
      }
      return;
    }
    const mic = await micReady;
    clearTimeout(micHint);
    c.waitingForMic = false;
    if (call !== c || c.ending) {
      if (mic.stream) mic.stream.getTracks().forEach((t) => t.stop());
      return;
    }
    c.token = session.token;
    if (mic.stream) {
      c.mic = new Mic(c.ctx, mic.stream, {
        speechStart: (overAgent) => onSpeechStart(c, overAgent),
        speechEnd: () => {
          c.userSpeaking = false;
          send(c, { type: "speech.end" }); // too short to send: the server stops waiting for it
          render();
        },
        utterance: (b64) => sendUtterance(c, b64),
      });
      try {
        c.mic.start();
      } catch (err) {
        c.mic.stop();
        c.mic = null;
      }
      c.ctx.resume().catch(() => {});
    }
    if (!c.mic) showNotice(mic.problem || "The microphone could not start. You can type below.");
    openSocket(c, true);
    keepAwake(c);
  }

  function openSocket(c, greet) {
    const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + SOCKET_PATH);
    c.ws = ws;
    ws.onopen = () => {
      ws.send(JSON.stringify({
        token: c.token,
        language_hint: c.language,
        greet,
        callback_phone: c.callbackPhone || undefined,
      }));
    };
    ws.onmessage = (m) => {
      let ev;
      try {
        ev = JSON.parse(m.data);
      } catch (err) {
        return;
      }
      if (call === c && c.ws === ws) onEvent(c, ev);
    };
    ws.onclose = (e) => {
      if (call === c && c.ws === ws) onSocketClosed(c, e);
    };
  }

  function onEvent(c, ev) {
    switch (ev.type) {
      case "ready":
        c.reconnects = 0;
        c.reconnecting = false;
        if (!c.startedAt) {
          c.startedAt = Date.now();
          setView("live");
          startClock(c);
        } else {
          caption("system", "Reconnected.");
        }
        clearInterval(c.pingId);
        c.pingId = setInterval(() => send(c, { type: "ping" }), 20000);
        render();
        break;
      case "state":
        c.serverState = ev.state || "listening";
        c.pausing = c.serverState === "listening" && Boolean(ev.pause);
        if (c.serverState === "transcribing" || c.serverState === "thinking") c.replyShown = false;
        render();
        break;
      case "stt.final":
        if (ev.transcript) heardCaption(c, ev.turn_id, ev.transcript);
        break;
      case "reply.text":
        c.replyShown = true;
        if (ev.reply_text) caption("agent", ev.reply_text);
        if (ev.handoff) showHandoff(c);
        if (ev.emergency) ui.emergency.hidden = false;
        break;
      case "tts.chunk":
        if (ev.audio_wav_b64 && !c.dropped.has(ev.turn_id)) {
          c.lastAudioTurn = ev.turn_id;
          c.player.enqueue(ev.audio_wav_b64);
        }
        break;
      case "turn.ignored":
        if (ev.reason === "too_long") caption("system", "That was a little long. Please say it in shorter parts.");
        break;
      case "error":
        caption("system", ev.message || "Sorry, something went wrong. Please say that again.");
        break;
      case "callback.saved":
        onCallbackSaved(c, ev);
        break;
      case "call.ended":
        c.endReason = ev.reason || "ended";
        c.endMessage = ev.message || "";
        break;
      case "call.rejected":
        c.rejected = ev.message || "All our lines are busy. Please try again in a few minutes.";
        break;
      default:
        break;
    }
  }

  /** The caller started talking. Over Vaani's reply, that is a barge-in: stop her at once. */
  function onSpeechStart(c, overAgent) {
    c.userSpeaking = true;
    c.pausing = false;
    if (overAgent || c.player.active) cutReply(c, true);
    else send(c, { type: "speech.start" }); // Vaani holds a reply she has not started while the caller speaks
    render();
  }

  /** Stop Vaani's audio. Over her reply, the rest of that turn's audio is dropped; over only her "one moment",
   * the reply is kept: the server holds it, and answers it together with what the caller is adding. */
  function cutReply(c, tellServer) {
    if (c.lastAudioTurn && c.replyShown) c.dropped.add(c.lastAudioTurn);
    c.player.stop();
    if (tellServer) send(c, { type: "interrupt" });
  }

  function sendUtterance(c, b64) {
    c.userSpeaking = false;
    if (c.player.active) cutReply(c, false);
    send(c, {
      type: "audio_utterance",
      audio_wav_b64: b64,
      turn_id: newTurnId(c),
      language_hint: c.language,
      end_silence_ms: END_SILENCE_MS,
    });
    render();
  }

  /** What the caller said this turn. A turn said in parts arrives again, longer, under the same id: one line. */
  function heardCaption(c, turnId, text) {
    const known = turnId && c.heard.get(turnId);
    if (known && known.isConnected) {
      known.lastChild.textContent = text;
      ui.captions.scrollTop = ui.captions.scrollHeight;
      return;
    }
    const item = caption("you", text);
    if (turnId) {
      c.heard.set(turnId, item);
      if (c.heard.size > 40) c.heard.delete(c.heard.keys().next().value);
    }
  }

  function onSocketClosed(c, e) {
    clearInterval(c.pingId);
    if (c.ending) return;
    if (c.rejected) {
      const message = c.rejected;
      teardown(c);
      call = null;
      setView("start");
      render();
      showNotice(message);
      return;
    }
    if (c.endReason) {
      finish(c, c.endReason === "idle"
        ? "The call ended after a few quiet minutes."
        : c.endReason === "time_limit" ? "The call reached its time limit."
        : c.endReason === "front_desk" ? c.endMessage : "");
      return;
    }
    if (e && e.code === 4401) {
      finish(c, "This call link has expired. Please start a new call.");
      return;
    }
    if (c.startedAt && c.reconnects < 3) {
      // A dropped connection (say, Wi-Fi to mobile data): the same session continues, without a new greeting.
      c.reconnects += 1;
      c.reconnecting = true;
      cutReply(c, false);
      render();
      setTimeout(() => {
        if (call === c && !c.ending) openSocket(c, false);
      }, 700 * 2 ** (c.reconnects - 1));
      return;
    }
    if (!c.startedAt) {
      teardown(c);
      call = null;
      setView("start");
      render();
      showNotice("The call could not connect. Please try again.");
      return;
    }
    finish(c, "The call was cut off. Check your connection and call again.");
  }

  function hangUp() {
    const c = call;
    if (!c) return;
    c.ending = true;
    send(c, { type: "hangup" });
    finish(c, "");
  }

  function finish(c, reason) {
    c.ending = true;
    const duration = c.startedAt ? formatDuration(Date.now() - c.startedAt) : "";
    teardown(c);
    if (call === c) call = null;
    hideNotice(); // in-call notices (no microphone, and so on) no longer apply; the reason shows below
    ui.endedSub.textContent = [duration && `Duration ${duration}.`, reason].filter(Boolean).join(" ");
    setView("ended");
    render();
  }

  function teardown(c) {
    clearInterval(c.timerId);
    clearInterval(c.pingId);
    if (c.mic) c.mic.stop();
    if (c.player) c.player.stop();
    if (c.ws) {
      c.ws.onclose = null;
      try { c.ws.close(1000); } catch (err) { /* already closed */ }
    }
    if (c.wakeLock) c.wakeLock.release().catch(() => {});
    if (c.ctx && c.ctx.state !== "closed") c.ctx.close().catch(() => {});
    ui.timer.hidden = true;
  }

  /* ---------- Vaani's voice orb ---------- */

  /**
   * A living ring around Vaani's mark. It breathes while she waits, swells with the caller's voice while she
   * listens, takes the shape of her own voice (its frequency spectrum) while she speaks, and a gold arc circles
   * while she thinks. Every change eases in, so it never jumps. With reduced motion it holds still and shows only
   * the state's colour and how loud the voice is.
   */
  const ORB_STATES = {
    idle: { amp: 5, gain: 0, spec: 0, speed: 0.45, alpha: 0.42, fill: 0.06, motes: 0.55, colors: [[21, 59, 112], [36, 86, 166], [198, 165, 106]] },
    connecting: { amp: 3, gain: 0, spec: 0, speed: 0.7, alpha: 0.3, fill: 0.05, motes: 0.35, colors: [[21, 59, 112], [36, 86, 166], [36, 86, 166]] },
    listening: { amp: 5, gain: 30, spec: 0, speed: 1, alpha: 0.58, fill: 0.07, motes: 0.6, colors: [[21, 59, 112], [36, 86, 166], [86, 114, 160]] },
    thinking: { amp: 4, gain: 0, spec: 0, speed: 0.6, alpha: 0.36, fill: 0.06, motes: 0.45, colors: [[21, 59, 112], [36, 86, 166], [198, 165, 106]] },
    speaking: { amp: 5, gain: 10, spec: 22, speed: 1.4, alpha: 0.8, fill: 0.09, motes: 0.85, colors: [[179, 137, 60], [43, 87, 151], [198, 165, 106]] },
    muted: { amp: 1, gain: 0, spec: 0, speed: 0.1, alpha: 0.34, fill: 0.03, motes: 0.15, colors: [[98, 109, 128], [98, 109, 128], [162, 170, 184]] },
  };
  const BANDS = 16;
  // A few points of light drifting around the rings: orbit radius, speed (radians a second), size, start angle.
  const MOTES = [
    [62, 0.32, 1.6, 0.2], [70, -0.22, 1.3, 1.4], [79, 0.18, 2, 2.3], [86, -0.14, 1.4, 3.1], [66, 0.27, 1.2, 4],
    [74, -0.3, 1.7, 4.8], [83, 0.2, 1.3, 5.6], [90, -0.11, 1.8, 0.9], [76, 0.24, 1.2, 3.7],
  ];
  const STILL = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };

  /** What the orb hears: Vaani while she speaks, otherwise the caller's microphone. */
  function voiceInput() {
    const c = call;
    if (!c || !c.player) return { level: 0, spectrum: null };
    if (c.player.active) return { level: Math.min(1, c.player.level() * 5), spectrum: c.player.spectrum() };
    if (c.mic && !c.muted) return { level: c.mic.level, spectrum: null };
    return { level: 0, spectrum: null };
  }

  function startOrb(canvas, face, avatar) {
    const g = canvas.getContext && canvas.getContext("2d");
    if (!g) return;
    const bands = new Float32Array(BANDS);
    const shape = new Float32Array(BANDS); // bands blended with their neighbours, so the outline flows
    const cur = { ...ORB_STATES.idle, colors: ORB_STATES.idle.colors.map((rgb) => rgb.slice()), arc: 0, sweep: 0 };
    let size = 0;
    let level = 0;
    let t = 0;
    let spin = 0;
    let last = performance.now();

    const rgba = (rgb, a) => `rgba(${rgb[0] | 0}, ${rgb[1] | 0}, ${rgb[2] | 0}, ${a.toFixed(3)})`;

    // Voice energy by angle: low pitches swell the bottom of the ring, high ones the top, mirrored left and right.
    function spectral(angle) {
      const u = 1 - Math.abs(Math.atan2(Math.sin(angle), Math.cos(angle))) / Math.PI;
      const x = u * (BANDS - 1);
      const i = Math.floor(x);
      const f = (1 - Math.cos((x - i) * Math.PI)) / 2;
      return shape[i] * (1 - f) + shape[Math.min(BANDS - 1, i + 1)] * f;
    }

    function ring(radius, amp, spec, layer) {
      const steps = 120;
      g.beginPath();
      for (let i = 0; i <= steps; i += 1) {
        const a = (i / steps) * Math.PI * 2;
        const wobble = 0.55 * Math.sin(2 * a + t * 1.1 + layer * 2.1)
          + 0.33 * Math.sin(3 * a - t * 1.5 + layer)
          + 0.12 * Math.sin(5 * a + t * 2.1 + layer * 3);
        const r = Math.min(97, radius + amp * wobble + spec * spectral(a));
        const x = 100 + Math.sin(a) * r;
        const y = 100 - Math.cos(a) * r;
        if (i) g.lineTo(x, y);
        else g.moveTo(x, y);
      }
      g.closePath();
    }

    function arc(radius, head, length, rgb, alpha, width) {
      const pieces = 16;
      g.lineWidth = width;
      g.lineCap = "round";
      for (let i = 0; i < pieces; i += 1) {
        const from = head - length + (length * i) / pieces;
        g.strokeStyle = rgba(rgb, alpha * ((i + 1) / pieces) ** 1.6);
        g.beginPath();
        g.arc(100, 100, radius, from - Math.PI / 2, from + length / pieces - Math.PI / 2 + 0.01);
        g.stroke();
      }
    }

    function frame(now) {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const still = STILL.matches;
      const state = avatar.dataset.state || "idle";
      const target = ORB_STATES[state] || ORB_STATES.idle;
      const ease = 1 - Math.pow(0.9, dt * 60);
      for (const key of ["amp", "gain", "spec", "speed", "alpha", "fill", "motes"]) cur[key] += (target[key] - cur[key]) * ease;
      cur.colors.forEach((rgb, i) => rgb.forEach((v, j) => { rgb[j] = v + (target.colors[i][j] - v) * ease; }));
      cur.arc += ((state === "thinking" ? 1 : 0) - cur.arc) * ease;
      cur.sweep += ((state === "connecting" ? 1 : 0) - cur.sweep) * ease;

      const heard = voiceInput();
      level += (heard.level - level) * (heard.level > level ? 0.45 : 0.12); // quick to rise, slow to settle
      for (let j = 0; j < BANDS; j += 1) {
        let v = 0;
        if (heard.spectrum) {
          // Speech sits in roughly the first 45 bins (about 4 kHz); lower bands get finer slices.
          const lo = 1 + Math.floor(44 * (j / BANDS) ** 1.6);
          const hi = Math.max(lo + 1, 1 + Math.floor(44 * ((j + 1) / BANDS) ** 1.6));
          for (let b = lo; b < hi; b += 1) v += heard.spectrum[b];
          v /= (hi - lo) * 255;
        }
        bands[j] += (v - bands[j]) * (v > bands[j] ? 0.55 : 0.18);
      }
      for (let j = 0; j < BANDS; j += 1) {
        shape[j] = 0.25 * bands[Math.max(0, j - 1)] + 0.5 * bands[j] + 0.25 * bands[Math.min(BANDS - 1, j + 1)];
      }

      if (!still) {
        t += dt * cur.speed * 2;
        spin += dt * 2.6;
      }

      const css = canvas.clientWidth;
      const px = Math.round(css * Math.min(2, window.devicePixelRatio || 1));
      if (px && px !== size) {
        canvas.width = px;
        canvas.height = px;
        size = px;
      }
      if (size) {
        const k = size / 200;
        g.setTransform(k, 0, 0, k, 0, 0);
        g.clearRect(0, 0, 200, 200);
        const amp = cur.amp + level * cur.gain;
        const spec = cur.spec;
        // Three rings, outermost and faintest first; the innermost one is also lightly filled.
        for (let layer = 2; layer >= 0; layer -= 1) {
          ring(58 + layer * 9, amp * (1 - layer * 0.15), spec * (1 - layer * 0.2), layer);
          if (layer === 0) {
            g.fillStyle = rgba(cur.colors[0], cur.fill + level * 0.06);
            g.fill();
          }
          g.lineWidth = layer === 0 ? 1.8 : 1.3;
          g.strokeStyle = rgba(cur.colors[layer], cur.alpha * (1 - layer * 0.28));
          g.stroke();
        }
        MOTES.forEach(([radius, speed, dot, start], i) => {
          const a = start + t * speed;
          const r = radius + level * 10 + Math.sin(t * 0.9 + i) * 3;
          const twinkle = 0.55 + 0.45 * Math.sin(t * 1.7 + i * 2.4);
          g.fillStyle = rgba(cur.colors[i % 3 === 1 ? 1 : 2], cur.motes * twinkle);
          g.beginPath();
          g.arc(100 + Math.sin(a) * r, 100 - Math.cos(a) * r, dot + level * 0.8, 0, Math.PI * 2);
          g.fill();
        });
        if (cur.arc > 0.01) arc(72, still ? Math.PI * 0.75 : spin, 1.5, [198, 165, 106], 0.95 * cur.arc, 3);
        if (cur.sweep > 0.01) {
          const head = still ? 0 : spin * 1.4;
          arc(70, head, 0.9, [36, 86, 166], 0.7 * cur.sweep, 2.5);
          arc(70, head + Math.PI, 0.9, [36, 86, 166], 0.7 * cur.sweep, 2.5);
        }
      }
      const breath = still ? 0 : Math.sin(now / 700) * 0.02;
      face.style.transform = `scale(${(1 + breath + level * 0.07).toFixed(4)})`;
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  /* ---------- what the caller sees ---------- */

  function setView(view) {
    ui.app.dataset.view = view;
    ui.start.hidden = !(view === "start" || view === "connecting");
    ui.callBtn.disabled = view === "connecting";
    ui.callBtn.querySelector("span").textContent = view === "connecting" ? "Connecting…" : "Call the front desk";
    ui.live.hidden = view !== "live";
    ui.ended.hidden = view !== "ended";
    if (view === "live") {
      ui.captions.textContent = "";
      ui.handoff.hidden = true;
      ui.callbackForm.hidden = true;
      ui.emergency.hidden = true;
    }
  }

  function render() {
    const c = call;
    let state = "idle";
    let text = "Ready when you are";
    if (c) {
      if (!c.startedAt || c.reconnecting) {
        state = "connecting";
        text = c.reconnecting
          ? "Reconnecting…"
          : c.waitingForMic ? "Allow the microphone to start the call" : "Connecting…";
      } else if (c.player.active) {
        state = "speaking";
        text = c.mic && !c.muted ? "Vaani is speaking · talk to interrupt" : "Vaani is speaking";
      } else if (c.userSpeaking) {
        state = "listening";
        text = "Listening…";
      } else if (c.serverState === "transcribing" || c.serverState === "thinking") {
        state = "thinking";
        text = "One moment…";
      } else if (c.muted) {
        state = "muted";
        text = "You are muted";
      } else if (c.pausing) {
        state = "listening";
        text = "Take your time · I'm listening";
      } else if (!c.mic) {
        state = "listening";
        text = "Type your message below";
      } else {
        state = "listening";
        text = "Listening · go ahead";
      }
    }
    ui.avatar.dataset.state = state;
    if (ui.status.textContent !== text) ui.status.textContent = text;
    showThinking(Boolean(c && c.startedAt && !c.replyShown) && state === "thinking");
  }

  /** Three dots in a Vaani bubble while she works on a reply. Hidden from screen readers: the status line says it. */
  function showThinking(on) {
    const bubble = ui.captions.querySelector("li.pending");
    if (on && !bubble) {
      const item = document.createElement("li");
      item.className = "agent pending";
      item.setAttribute("aria-hidden", "true");
      item.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
      ui.captions.appendChild(item);
      ui.captions.scrollTop = ui.captions.scrollHeight;
    } else if (!on && bubble) {
      bubble.remove();
    }
  }

  /** Vaani's words appear one at a time, as if spoken; screen readers get the whole reply at once. */
  function typeOut(target, text) {
    const words = text.split(/(\s+)/);
    let i = 0;
    const step = () => {
      if (!target.isConnected || i >= words.length) return;
      const nearEnd = ui.captions.scrollHeight - ui.captions.scrollTop - ui.captions.clientHeight < 40;
      target.textContent += words[i] + (words[i + 1] || "");
      i += 2;
      if (nearEnd) ui.captions.scrollTop = ui.captions.scrollHeight;
      setTimeout(step, 85);
    };
    step();
  }

  function caption(who, text) {
    const item = document.createElement("li");
    item.className = who;
    if (who !== "system") {
      const label = document.createElement("span");
      label.className = "who";
      label.textContent = who === "agent" ? "Vaani" : "You";
      item.appendChild(label);
    }
    let shown = null;
    if (who === "agent" && !STILL.matches) {
      const spoken = document.createElement("span");
      spoken.className = "sr-only";
      spoken.textContent = text;
      shown = document.createElement("span");
      shown.setAttribute("aria-hidden", "true");
      item.append(spoken, shown);
    } else {
      item.appendChild(document.createTextNode(text));
    }
    const pending = ui.captions.querySelector("li.pending");
    if (pending && who === "agent") pending.remove();
    ui.captions.insertBefore(item, who === "agent" ? null : pending);
    while (ui.captions.children.length > MAX_CAPTIONS) ui.captions.removeChild(ui.captions.firstChild);
    ui.captions.scrollTop = ui.captions.scrollHeight;
    if (shown) typeOut(shown, text); // after the bubble is on the page, which the typing checks for
    return item;
  }

  function showHandoff(c) {
    if (c.handoff) return;
    c.handoff = true;
    ui.handoff.hidden = false;
    if (c.callbackPhone) {
      ui.handoffText.textContent =
        `The front desk has your details and will call you back on ${prettyPhone(c.callbackPhone)}.`;
      ui.callbackForm.hidden = true;
    } else {
      ui.handoffText.textContent = "The front desk has your details. Add your mobile number so they can call you back:";
      ui.callbackForm.hidden = false;
    }
  }

  function onCallbackSaved(c, ev) {
    if (!c.pendingPhone) return;
    if (!ev.saved) {
      ui.callbackInput.setAttribute("aria-invalid", "true");
      return;
    }
    c.callbackPhone = c.pendingPhone;
    c.pendingPhone = "";
    ui.callbackForm.hidden = true;
    ui.handoffText.textContent = `Thank you. The front desk will call you back on ${prettyPhone(c.callbackPhone)}.`;
  }

  function startClock(c) {
    ui.timer.hidden = false;
    const tick = () => { ui.timer.textContent = formatDuration(Date.now() - c.startedAt); };
    tick();
    c.timerId = setInterval(tick, 1000);
  }

  function formatDuration(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }

  function phoneError(on) {
    ui.phone.setAttribute("aria-invalid", on ? "true" : "false");
    ui.phoneHint.classList.toggle("error", on);
    ui.phoneHint.textContent = on ? "Enter a 10-digit mobile number, or leave this empty." : PHONE_HINT;
  }

  function showNotice(text, hideAfterMs) {
    clearTimeout(noticeTimer);
    ui.notice.textContent = text;
    ui.notice.hidden = false;
    if (hideAfterMs) noticeTimer = setTimeout(hideNotice, hideAfterMs);
  }

  function hideNotice() {
    clearTimeout(noticeTimer);
    ui.notice.hidden = true;
  }

  async function keepAwake(c) {
    try {
      if (navigator.wakeLock && document.visibilityState === "visible") {
        c.wakeLock = await navigator.wakeLock.request("screen");
      }
    } catch (err) { /* not supported, or battery saver */ }
  }

  /* ---------- wiring ---------- */

  ui.callBtn.addEventListener("click", startCall);
  ui.againBtn.addEventListener("click", () => {
    setView("start");
    render();
    startCall();
  });
  ui.endBtn.addEventListener("click", hangUp);
  ui.phone.addEventListener("keydown", (e) => {
    if (e.key === "Enter") startCall();
  });
  ui.phone.addEventListener("input", () => {
    if (ui.phone.getAttribute("aria-invalid") === "true" && normalizePhone(ui.phone.value) !== null) phoneError(false);
  });

  ui.muteBtn.addEventListener("click", () => {
    const c = call;
    if (!c) return;
    if (!c.mic) {
      showNotice("The microphone is not on for this call. You can type below.", 4000);
      return;
    }
    c.muted = !c.muted;
    c.mic.setMuted(c.muted);
    ui.muteBtn.setAttribute("aria-pressed", String(c.muted));
    ui.muteLabel.textContent = c.muted ? "Unmute" : "Mute";
    render();
  });

  ui.typeForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const c = call;
    const text = ui.typeInput.value.trim();
    if (!c || !text) return;
    if (c.player.active) cutReply(c, false);
    send(c, { type: "text_utterance", utterance: text, turn_id: newTurnId(c), language_hint: c.language });
    ui.typeInput.value = "";
    c.serverState = "thinking";
    c.replyShown = false;
    render();
  });

  ui.callbackForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const c = call;
    if (!c) return;
    const phone = normalizePhone(ui.callbackInput.value);
    if (!phone) {
      ui.callbackInput.setAttribute("aria-invalid", "true");
      ui.callbackInput.focus();
      return;
    }
    ui.callbackInput.removeAttribute("aria-invalid");
    c.pendingPhone = phone;
    send(c, { type: "callback_phone", phone });
  });

  document.addEventListener("visibilitychange", () => {
    const c = call;
    if (document.visibilityState === "visible" && c && c.startedAt && !c.ending) {
      keepAwake(c);
      if (c.ctx.state !== "running") c.ctx.resume().catch(() => {});
    }
  });
  window.addEventListener("pagehide", () => {
    if (call) send(call, { type: "hangup" });
  });

  try {
    const saved = localStorage.getItem(LANG_KEY);
    if (LANGUAGES.includes(saved)) {
      const radio = document.querySelector(`input[name="lang"][value="${saved}"]`);
      if (radio) radio.checked = true;
    }
  } catch (err) { /* private mode */ }

  setView("start");
  render();
  startOrb($("aura"), $("face"), ui.avatar);
})();
