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

export class ChunkedAudioPlayer {
  private queue: string[] = [];
  private currentAudio: HTMLAudioElement | null = null;
  private isPlaying = false;
  private onPlayingChange?: (playing: boolean) => void;

  constructor(onPlayingChange?: (playing: boolean) => void) {
    this.onPlayingChange = onPlayingChange;
  }

  enqueue(wavBase64: string): void {
    if (!wavBase64) return;
    this.queue.push(wavBase64);
    if (!this.isPlaying) {
      this.playNext();
    }
  }

  stopAll(): void {
    this.queue = [];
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

  private playNext(): void {
    const nextB64 = this.queue.shift();
    if (!nextB64) {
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

    const audio = new Audio(`data:audio/wav;base64,${nextB64}`);
    this.currentAudio = audio;
    audio.onended = () => {
      if (this.currentAudio === audio) {
        this.currentAudio = null;
        this.playNext();
      }
    };
    audio.onerror = () => {
      if (this.currentAudio === audio) {
        this.currentAudio = null;
        this.playNext();
      }
    };
    void audio.play().catch(() => {
      this.currentAudio = null;
      this.playNext();
    });
  }
}

export interface ContinuousVadCallbacks {
  onSpeechStart?: () => void;
  onBargeIn?: () => void;
  onUtteranceReady: (wavBase64: string) => void;
  onVolumeLevel?: (rmsNormalized: number) => void;
}

export class ContinuousVadSession {
  private stream: MediaStream | null = null;
  private ctx: AudioContext | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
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
    this.processor = this.ctx.createScriptProcessor(1024, 1, 1);

    this.processor.onaudioprocess = (ev) => {
      if (this.muted) {
        this.callbacks.onVolumeLevel?.(0);
        return;
      }

      const input = new Float32Array(ev.inputBuffer.getChannelData(0));
      let sumSq = 0;
      for (let i = 0; i < input.length; i++) {
        sumSq += input[i] * input[i];
      }
      const rms = Math.sqrt(sumSq / input.length);
      this.callbacks.onVolumeLevel?.(Math.min(1, rms * 10));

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

      // Commit on ~700ms trailing silence (11 frames) OR 18s safety cap (~280 frames)
      if (this.silenceCount >= 11 || this.activeFrames.length >= 280) {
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
      this.source?.disconnect();
    } catch {
      // ignore disconnect errors
    }
    this.stream?.getTracks().forEach((t) => t.stop());
    if (this.ctx && this.ctx.state !== "closed") {
      void this.ctx.close();
    }
    this.processor = null;
    this.source = null;
    this.stream = null;
    this.ctx = null;
  }
}
