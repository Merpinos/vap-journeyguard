/**
 * Full-duplex browser voice helpers:
 * - ChunkedAudioPlayer: gapless sequential WAV playback with instant barge-in stopAll().
 * - ContinuousVadSession: continuous mic capture + adaptive RMS VAD + pre-roll + automatic barge-in.
 */

function encodeWavPcm16(samples: Float32Array, sampleRate: number): ArrayBuffer {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);

  const writeString = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeString(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeString(8, "WAVE");
  writeString(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, "data");
  view.setUint32(40, samples.length * 2, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i++, offset += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buffer;
}

function arrayBufferToBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function base64ToArrayBuffer(b64: string): ArrayBuffer {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return bytes.buffer;
}

function sampleFiveBands(analyser: AnalyserNode): number[] {
  const bins = new Uint8Array(analyser.frequencyBinCount);
  analyser.getByteFrequencyData(bins);
  const usable = Math.max(5, Math.min(bins.length, 25));
  const step = Math.max(1, Math.floor(usable / 5));
  const out: number[] = [];
  for (let b = 0; b < 5; b++) {
    let sum = 0;
    const start = b * step;
    const end = b === 4 ? usable : start + step;
    for (let i = start; i < end; i++) {
      sum += bins[i] || 0;
    }
    const avg = sum / Math.max(1, end - start);
    out.push(Math.min(1, avg / 185));
  }
  return out;
}

export class ChunkedAudioPlayer {
  private queue: string[] = [];
  private currentAudio: HTMLAudioElement | null = null;
  private currentSource: AudioBufferSourceNode | null = null;
  private ctx: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private rafId: number | null = null;
  private fallbackBarTimer: ReturnType<typeof setInterval> | null = null;
  private isPlaying = false;
  private onPlayingChange?: (playing: boolean) => void;
  private onBars?: (bars: number[]) => void;

  constructor(onPlayingChange?: (playing: boolean) => void, onBars?: (bars: number[]) => void) {
    this.onPlayingChange = onPlayingChange;
    this.onBars = onBars;
  }

  enqueue(wavBase64: string): void {
    if (!wavBase64) return;
    this.queue.push(wavBase64);
    if (!this.isPlaying) {
      void this.playNext();
    }
  }

  private stopVisualLoop(): void {
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    if (this.fallbackBarTimer !== null) {
      clearInterval(this.fallbackBarTimer);
      this.fallbackBarTimer = null;
    }
    this.onBars?.([0, 0, 0, 0, 0]);
  }

  stopAll(): void {
    this.queue = [];
    this.stopVisualLoop();
    if (this.currentSource) {
      try {
        this.currentSource.onended = null;
        this.currentSource.stop();
        this.currentSource.disconnect();
      } catch {
        // ignore stop errors
      }
      this.currentSource = null;
    }
    if (this.currentAudio) {
      this.currentAudio.onended = null;
      this.currentAudio.onerror = null;
      this.currentAudio.pause();
      this.currentAudio.currentTime = 0;
      this.currentAudio = null;
    }
    if (this.isPlaying) {
      this.isPlaying = false;
      this.onPlayingChange?.(false);
    }
  }

  private async playNext(): Promise<void> {
    const nextB64 = this.queue.shift();
    if (!nextB64) {
      this.stopVisualLoop();
      if (this.isPlaying) {
        this.isPlaying = false;
        this.onPlayingChange?.(false);
      }
      return;
    }

    if (!this.isPlaying) {
      this.isPlaying = true;
      this.onPlayingChange?.(true);
    }

    const AudioCtx =
      typeof window !== "undefined"
        ? window.AudioContext ||
          (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
        : undefined;

    if (AudioCtx) {
      try {
        if (!this.ctx || this.ctx.state === "closed") {
          this.ctx = new AudioCtx();
        }
        if (this.ctx.state === "suspended") {
          await this.ctx.resume();
        }
        if (typeof this.ctx.decodeAudioData === "function" && typeof this.ctx.createAnalyser === "function") {
          const decoded = await this.ctx.decodeAudioData(base64ToArrayBuffer(nextB64));
          const source = this.ctx.createBufferSource();
          source.buffer = decoded;
          const analyser = this.ctx.createAnalyser();
          analyser.fftSize = 64;
          analyser.smoothingTimeConstant = 0.65;
          source.connect(analyser);
          analyser.connect(this.ctx.destination);
          this.analyser = analyser;
          this.currentSource = source;

          const tick = () => {
            if (this.currentSource !== source || !this.analyser) return;
            this.onBars?.(sampleFiveBands(this.analyser));
            this.rafId = requestAnimationFrame(tick);
          };
          this.rafId = requestAnimationFrame(tick);

          source.onended = () => {
            if (this.currentSource === source) {
              this.currentSource = null;
              this.stopVisualLoop();
              void this.playNext();
            }
          };
          source.start(0);
          return;
        }
      } catch {
        this.stopVisualLoop();
      }
    }

    const audio = new Audio(`data:audio/wav;base64,${nextB64}`);
    this.currentAudio = audio;
    if (this.onBars) {
      let step = 0;
      this.fallbackBarTimer = setInterval(() => {
        step += 0.55;
        this.onBars?.([0, 1, 2, 3, 4].map((i) => 0.35 + 0.55 * Math.abs(Math.sin(step + i * 0.8))));
      }, 90);
    }
    audio.onended = () => {
      if (this.currentAudio === audio) {
        this.currentAudio = null;
        this.stopVisualLoop();
        void this.playNext();
      }
    };
    audio.onerror = () => {
      if (this.currentAudio === audio) {
        this.currentAudio = null;
        this.stopVisualLoop();
        void this.playNext();
      }
    };
    void audio.play().catch(() => {
      this.currentAudio = null;
      this.stopVisualLoop();
      void this.playNext();
    });
  }
}

/** Speech is sent in segments cut at this much silence; the server decides when the caller's turn is over. */
export const VAD_END_SILENCE_MS = 1000;
const FRAME_MS = 64; // 1024 samples at 16 kHz
const END_SILENCE_FRAMES = Math.ceil(VAD_END_SILENCE_MS / FRAME_MS);

export interface ContinuousVadCallbacks {
  onSpeechStart?: () => void;
  onBargeIn?: () => void;
  onUtteranceReady: (wavBase64: string) => void;
  /** Speech started but was too short to send (a cough, a click): no segment is coming. */
  onSpeechDiscarded?: () => void;
  onVolumeLevel?: (rmsNormalized: number) => void;
  onBars?: (bars: number[]) => void;
}

export class ContinuousVadSession {
  private stream: MediaStream | null = null;
  private ctx: AudioContext | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private analyser: AnalyserNode | null = null;
  private processor: ScriptProcessorNode | null = null;

  private muted = false;
  private agentSpeaking = false;
  private capturing = false;
  private activeFrames: Float32Array[] = [];
  private preRoll: Float32Array[] = [];
  private onsetCount = 0;
  private silenceCount = 0;
  private noiseFloor = 0.008;
  private speechFramesCount = 0;

  private readonly callbacks: ContinuousVadCallbacks;

  constructor(callbacks: ContinuousVadCallbacks) {
    this.callbacks = callbacks;
  }

  setMuted(muted: boolean): void {
    this.muted = muted;
    if (muted && this.capturing) {
      this.capturing = false;
      this.activeFrames = [];
      this.onsetCount = 0;
      this.silenceCount = 0;
      this.speechFramesCount = 0;
    }
  }

  setAgentSpeaking(speaking: boolean): void {
    this.agentSpeaking = speaking;
    this.onsetCount = 0;
  }

  async start(): Promise<void> {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    this.ctx = new AudioCtx({ sampleRate: 16000 });
    this.source = this.ctx.createMediaStreamSource(this.stream);
    if (typeof this.ctx.createAnalyser === "function") {
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 64;
      this.analyser.smoothingTimeConstant = 0.6;
      this.source.connect(this.analyser);
    }
    this.processor = this.ctx.createScriptProcessor(1024, 1, 1);

    this.processor.onaudioprocess = (ev) => {
      if (this.muted) {
        this.callbacks.onVolumeLevel?.(0);
        this.callbacks.onBars?.([0, 0, 0, 0, 0]);
        return;
      }

      const input = new Float32Array(ev.inputBuffer.getChannelData(0));
      let sumSq = 0;
      for (let i = 0; i < input.length; i++) {
        sumSq += input[i] * input[i];
      }
      const rms = Math.sqrt(sumSq / input.length);
      const norm = Math.min(1, rms * 10);
      this.callbacks.onVolumeLevel?.(norm);
      if (this.callbacks.onBars) {
        if (this.analyser) {
          this.callbacks.onBars(sampleFiveBands(this.analyser));
        } else {
          this.callbacks.onBars([norm * 0.55, norm * 0.85, norm, norm * 0.85, norm * 0.55]);
        }
      }

      // Keep rolling pre-roll of last 6 frames (~384ms at 16kHz / 1024)
      if (!this.capturing) {
        this.preRoll.push(input);
        if (this.preRoll.length > 6) {
          this.preRoll.shift();
        }
        // Adapt baseline noise floor slowly when idle
        if (!this.agentSpeaking && rms < 0.04) {
          this.noiseFloor = this.noiseFloor * 0.96 + rms * 0.04;
        }
      }

      const startThreshold = this.agentSpeaking
        ? Math.max(0.048, this.noiseFloor * 4.5)
        : Math.max(0.018, this.noiseFloor * 2.8);
      const requiredOnsetFrames = this.agentSpeaking ? 3 : 2;
      const keepThreshold = Math.max(0.013, this.noiseFloor * 1.9);

      if (!this.capturing) {
        if (rms > startThreshold) {
          this.onsetCount++;
          if (this.onsetCount >= requiredOnsetFrames) {
            this.capturing = true;
            this.silenceCount = 0;
            this.speechFramesCount = this.onsetCount;
            this.activeFrames = [...this.preRoll];
            this.preRoll = [];
            this.onsetCount = 0;
            if (this.agentSpeaking) {
              this.callbacks.onBargeIn?.();
            }
            this.callbacks.onSpeechStart?.();
          }
        } else {
          this.onsetCount = 0;
        }
        return;
      }

      // Currently capturing user speech
      this.activeFrames.push(input);
      if (rms > keepThreshold) {
        this.silenceCount = 0;
        this.speechFramesCount++;
      } else {
        this.silenceCount++;
      }

      // Commit on ~1 s trailing silence OR the 18 s safety cap (~280 frames)
      if (this.silenceCount >= END_SILENCE_FRAMES || this.activeFrames.length >= 280) {
        const frames = this.activeFrames;
        const hadEnoughSpeech = this.speechFramesCount >= 5;
        this.capturing = false;
        this.activeFrames = [];
        this.silenceCount = 0;
        this.speechFramesCount = 0;

        if (hadEnoughSpeech && this.ctx) {
          const totalLen = frames.reduce((acc, f) => acc + f.length, 0);
          const merged = new Float32Array(totalLen);
          let pos = 0;
          for (const f of frames) {
            merged.set(f, pos);
            pos += f.length;
          }
          const wavBuf = encodeWavPcm16(merged, this.ctx.sampleRate);
          this.callbacks.onUtteranceReady(arrayBufferToBase64(wavBuf));
        } else {
          this.callbacks.onSpeechDiscarded?.();
        }
      }
    };

    this.source.connect(this.processor);
    this.processor.connect(this.ctx.destination);
  }

  destroy(): void {
    this.capturing = false;
    this.activeFrames = [];
    this.preRoll = [];
    try {
      this.processor?.disconnect();
      this.analyser?.disconnect();
      this.source?.disconnect();
    } catch {
      // ignore disconnect errors
    }
    this.stream?.getTracks().forEach((t) => t.stop());
    if (this.ctx && this.ctx.state !== "closed") {
      void this.ctx.close();
    }
    this.callbacks.onBars?.([0, 0, 0, 0, 0]);
    this.processor = null;
    this.analyser = null;
    this.source = null;
    this.stream = null;
    this.ctx = null;
  }
}
