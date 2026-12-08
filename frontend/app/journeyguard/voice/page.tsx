"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  ChevronDown,
  Cpu,
  Mic,
  MicOff,
  Phone,
  PhoneForwarded,
  PhoneOff,
  Send,
  ShieldCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import { StatusChip } from "@/components/ui/StatusChip";
import { TruthBadge } from "@/components/ui/TruthBadge";
import { ensureDemoToken, jgApi, WS_BASE } from "@/lib/api";
import { ChunkedAudioPlayer, ContinuousVadSession } from "@/lib/continuousVoice";
import type { VoiceStatus, VoiceTurnResponse } from "@/lib/types";

type LiveVoiceState =
  | "idle"
  | "connecting"
  | "listening"
  | "user_speaking"
  | "transcribing"
  | "thinking"
  | "speaking";

interface TranscriptTurn {
  id: string;
  userText: string;
  replyText: string;
  language: string;
  journeyState: string;
  toolCalls: VoiceTurnResponse["tool_calls"];
  groundedSources: VoiceTurnResponse["grounded_sources"];
  safetyTrigger: VoiceTurnResponse["safety_trigger"];
  latencies: Record<string, number>;
  audioB64?: string | null;
}

const DEMO_JOURNEY_PRESETS = [
  {
    label: "1. New Patient + Cardiology Booking",
    hint: "en" as const,
    utterance:
      "Hi, my name is Priya Nair. I am a new patient and want to book a cardiology slot with Dr. Patel.",
  },
  {
    label: "2. Hinglish Prep & Reschedule Check",
    hint: "hinglish" as const,
    utterance:
      "Namaste, mere lipid profile blood test ke liye kya khali pet aana hai aur cardiology slots kab open hain?",
  },
  {
    label: "3. Urgent Chest Pain -> Safety Escalation",
    hint: "en" as const,
    utterance:
      "I am having severe chest pain and difficulty breathing right now while waiting for my appointment.",
  },
];

export default function VoiceReceptionistPage() {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [sessionId, setSessionId] = useState<string>("voice-live-session");
  const [patientId, setPatientId] = useState<string>("PAT-1001");
  const [journeyId, setJourneyId] = useState<string | null>(null);
  const [journeyCode, setJourneyCode] = useState<string | null>("JRN-1001");
  const [journeyState, setJourneyState] = useState<string>("REGISTERED");
  const [languageHint, setLanguageHint] = useState<"en" | "hi" | "hinglish">("hinglish");

  const [callActive, setCallActive] = useState(false);
  const [liveState, setLiveState] = useState<LiveVoiceState>("idle");
  const [muted, setMuted] = useState(false);
  const [volumeLevel, setVolumeLevel] = useState(0);
  const [turns, setTurns] = useState<TranscriptTurn[]>([]);
  const [inputText, setInputText] = useState("");
  const [busyFallback, setBusyFallback] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const vadRef = useRef<ContinuousVadSession | null>(null);
  const playerRef = useRef<ChunkedAudioPlayer | null>(null);
  const activeTurnsRef = useRef<Map<string, Partial<TranscriptTurn>>>(new Map());

  useEffect(() => {
    void jgApi
      .getVoiceStatus()
      .then(setStatus)
      .catch(() => setStatus(null));

    playerRef.current = new ChunkedAudioPlayer((playing) => {
      vadRef.current?.setAgentSpeaking(playing);
      if (playing) {
        setLiveState("speaking");
      } else if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        setLiveState("listening");
      }
    });

    return () => {
      playerRef.current?.stopAll();
      vadRef.current?.destroy();
      wsRef.current?.close();
    };
  }, []);

  const interruptAgent = useCallback(() => {
    playerRef.current?.stopAll();
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "interrupt" }));
    }
    if (callActive) {
      setLiveState("listening");
    }
  }, [callActive]);

  const handleServerEvent = useCallback((raw: string) => {
    try {
      const ev = JSON.parse(raw) as Record<string, unknown>;
      const type = String(ev.type || "");
      const turnId = String(ev.turn_id || "default");

      if (type === "ready" && ev.session_id) {
        setSessionId(String(ev.session_id));
        return;
      }

      if (type === "state") {
        const s = String(ev.state || "listening");
        if (s === "transcribing" || s === "thinking" || s === "speaking" || s === "listening") {
          setLiveState(s);
        }
        return;
      }

      if (type === "interrupted") {
        playerRef.current?.stopAll();
        setLiveState("listening");
        return;
      }

      if (type === "turn.ignored") {
        setLiveState("listening");
        return;
      }

      if (type === "stt.final") {
        const prev = activeTurnsRef.current.get(turnId) || { id: turnId };
        const updated: Partial<TranscriptTurn> = {
          ...prev,
          id: turnId,
          userText: String(ev.transcript || ""),
          language: String(ev.language_detected || "en"),
        };
        activeTurnsRef.current.set(turnId, updated);
        setTurns((list) => {
          const exists = list.some((t) => t.id === turnId);
          const item: TranscriptTurn = {
            id: turnId,
            userText: updated.userText || "",
            replyText: updated.replyText || "...",
            language: updated.language || "en",
            journeyState: updated.journeyState || "REGISTERED",
            toolCalls: updated.toolCalls || [],
            groundedSources: updated.groundedSources || [],
            safetyTrigger: updated.safetyTrigger || null,
            latencies: updated.latencies || {},
          };
          return exists ? list.map((t) => (t.id === turnId ? item : t)) : [...list, item];
        });
        return;
      }

      if (type === "reply.text") {
        if (ev.patient_id) setPatientId(String(ev.patient_id));
        if (ev.journey_id) setJourneyId(String(ev.journey_id));
        if (ev.journey_code) setJourneyCode(String(ev.journey_code));
        if (ev.journey_state) setJourneyState(String(ev.journey_state));

        const prev = activeTurnsRef.current.get(turnId) || { id: turnId };
        const item: TranscriptTurn = {
          id: turnId,
          userText:
            turnId === "greeting"
              ? "(Call connected)"
              : String(prev.userText || ev.transcript || "(voice)"),
          replyText: String(ev.reply_text || ""),
          language: String(ev.language_detected || prev.language || "en"),
          journeyState: String(ev.journey_state || "REGISTERED"),
          toolCalls: (ev.tool_calls as VoiceTurnResponse["tool_calls"]) || [],
          groundedSources: (ev.grounded_sources as VoiceTurnResponse["grounded_sources"]) || [],
          safetyTrigger: (ev.safety_trigger as VoiceTurnResponse["safety_trigger"]) || null,
          latencies: {},
        };
        activeTurnsRef.current.set(turnId, item);
        setTurns((list) => {
          const exists = list.some((t) => t.id === turnId);
          return exists ? list.map((t) => (t.id === turnId ? item : t)) : [...list, item];
        });
        return;
      }

      if (type === "tts.chunk" && ev.audio_wav_b64) {
        playerRef.current?.enqueue(String(ev.audio_wav_b64));
        return;
      }

      if (type === "turn.complete") {
        const latencies = (ev.latencies_ms as Record<string, number>) || {};
        setTurns((list) =>
          list.map((t) => (t.id === turnId ? { ...t, latencies } : t))
        );
        return;
      }

      if (type === "error") {
        setError(String(ev.message || "Voice stream error"));
        setLiveState("listening");
      }
    } catch {
      // Ignore malformed JSON frames
    }
  }, []);

  const endLiveCall = useCallback(() => {
    playerRef.current?.stopAll();
    vadRef.current?.destroy();
    vadRef.current = null;
    if (wsRef.current) {
      try {
        if (wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({ type: "hangup" }));
        }
        wsRef.current.close();
      } catch {
        // ignore close errors
      }
      wsRef.current = null;
    }
    setCallActive(false);
    setLiveState("idle");
    setVolumeLevel(0);
    setMuted(false);
  }, []);

  const startLiveCall = useCallback(async () => {
    try {
      setError(null);
      setLiveState("connecting");
      const token = await ensureDemoToken("staff");

      // Start continuous VAD microphone first inside user gesture
      const vad = new ContinuousVadSession({
        onVolumeLevel: (lvl) => setVolumeLevel(lvl),
        onSpeechStart: () => setLiveState("user_speaking"),
        onBargeIn: () => {
          playerRef.current?.stopAll();
          if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
            wsRef.current.send(JSON.stringify({ type: "interrupt" }));
          }
        },
        onUtteranceReady: (wavB64) => {
          if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
            setLiveState("transcribing");
            wsRef.current.send(
              JSON.stringify({
                type: "audio_utterance",
                turn_id: `turn-${Date.now()}`,
                audio_wav_b64: wavB64,
                language_hint: languageHint,
              })
            );
          }
        },
      });
      await vad.start();
      vadRef.current = vad;

      const ws = new WebSocket(`${WS_BASE}/api/jg/v1/voice/ws`);
      wsRef.current = ws;

      ws.onopen = () => {
        setCallActive(true);
        ws.send(
          JSON.stringify({
            token,
            patient_id: patientId,
            journey_id: journeyId,
            session_id: sessionId,
            language_hint: languageHint,
            greet: true,
            synthesize_audio: true,
          })
        );
      };

      ws.onmessage = (msg) => {
        handleServerEvent(String(msg.data));
      };

      ws.onclose = () => {
        vadRef.current?.destroy();
        vadRef.current = null;
        setCallActive(false);
        setLiveState("idle");
      };

      ws.onerror = () => {
        setError("Live voice WebSocket connection lost. You can restart the call or use presets below.");
      };
    } catch (err) {
      vadRef.current?.destroy();
      vadRef.current = null;
      setCallActive(false);
      setLiveState("idle");
      setError(
        err instanceof Error
          ? `Could not start live voice call: ${err.message}`
          : "Microphone or WebSocket unavailable"
      );
    }
  }, [handleServerEvent, journeyId, languageHint, patientId, sessionId]);

  const toggleMute = () => {
    const next = !muted;
    setMuted(next);
    vadRef.current?.setMuted(next);
  };

  // Fallback / Preset single turn (either over active WS or REST)
  const submitPresetOrTextTurn = useCallback(
    async (utterance: string, hint?: "en" | "hi" | "hinglish") => {
      if (!utterance.trim()) return;
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        playerRef.current?.stopAll();
        wsRef.current.send(
          JSON.stringify({
            type: "text_utterance",
            turn_id: `txt-${Date.now()}`,
            utterance: utterance.trim(),
            language_hint: hint || languageHint,
          })
        );
        return;
      }

      try {
        playerRef.current?.stopAll();
        setBusyFallback(true);
        setError(null);
        const res = await jgApi.sendVoiceTurn({
          utterance: utterance.trim(),
          patient_id: patientId,
          journey_id: journeyId || undefined,
          session_id: sessionId,
          language_hint: hint || languageHint,
          synthesize_audio: true,
        });
        setSessionId(res.session_id);
        if (res.patient_id) setPatientId(res.patient_id);
        if (res.journey_id) setJourneyId(res.journey_id);
        if (res.journey_code) setJourneyCode(res.journey_code);
        setJourneyState(res.journey_state);

        setTurns((prev) => [
          ...prev,
          {
            id: `${Date.now()}`,
            userText: res.transcript || utterance.trim(),
            replyText: res.reply_text,
            audioB64: res.audio_wav_b64,
            language: res.language_detected,
            journeyState: res.journey_state,
            toolCalls: res.tool_calls || [],
            groundedSources: res.grounded_sources || [],
            safetyTrigger: res.safety_trigger,
            latencies: res.latencies_ms || {},
          },
        ]);
        if (res.audio_wav_b64) {
          playerRef.current?.enqueue(res.audio_wav_b64);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Voice turn failed");
      } finally {
        setBusyFallback(false);
      }
    },
    [journeyId, languageHint, patientId, sessionId]
  );

  const handleSendText = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputText.trim() || busyFallback) return;
    const text = inputText.trim();
    setInputText("");
    await submitPresetOrTextTurn(text);
  };

  const latestTurn = turns[turns.length - 1] || null;
  const hasVerifiedBooking = latestTurn?.toolCalls.some(
    (tc) =>
      (tc.name === "book_appointment" || tc.name === "reschedule_appointment") &&
      (tc.result?.verified === true ||
        (tc.result?.new_booking as Record<string, unknown> | undefined)?.verified === true)
  );

  const stateCaption: Record<LiveVoiceState, string> = {
    idle: "Click Start Live Call to converse naturally — no send button needed.",
    connecting: "Connecting full-duplex voice stream & warming speech engine...",
    listening: muted ? "Microphone muted." : "Listening continuously — just speak anytime.",
    user_speaking: "Hearing you... keep speaking naturally.",
    transcribing: "Understanding your words...",
    thinking: "Checking hospital schedules & safety rules...",
    speaking: "Vaani is speaking — talk anytime to interrupt.",
  };

  const orbScale =
    liveState === "user_speaking"
      ? 1 + Math.min(0.28, volumeLevel * 0.35)
      : liveState === "speaking"
        ? 1.12
        : 1.0;

  return (
    <div className="space-y-6">
      {/* Header */}
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-[#D0D5DD] bg-gradient-to-r from-[#E3EFFA] via-white to-[#F3F8FD] p-5 shadow-sm lg:flex-row lg:items-center">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold text-[#0A2540]">
              Live Voice Receptionist (Vaani)
            </h1>
            <StatusChip state={journeyState} />
          </div>
          <p className="text-sm text-[#475467]">
            Hands-free full-duplex voice conversation (Smallest AI Pulse + OpenAI{" "}
            <span className="font-mono text-xs">{status?.llm_model || "gpt-5-nano"}</span> +
            Smallest Lightning TTS) guarded by JourneyGuard.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <span
            className={`rounded-full px-3 py-1 text-xs font-semibold ${
              status?.speech_configured
                ? "bg-[#ECFDF3] text-[#1B7F4B]"
                : "bg-[#FEF3C7] text-[#B45309]"
            }`}
          >
            {status?.speech_configured ? "Speech Live (Smallest AI)" : "Speech Offline"}
          </span>
          <span
            className={`rounded-full px-3 py-1 text-xs font-semibold ${
              status?.llm_configured
                ? "bg-[#ECFDF3] text-[#1B7F4B]"
                : "bg-[#FEF3C7] text-[#B45309]"
            }`}
          >
            {status?.llm_configured ? "LLM Live (gpt-5-nano)" : "Fallback Mode"}
          </span>
          {journeyCode && (
            <Link
              href={`/journey/${journeyCode}`}
              className="rounded-lg border border-[#D0D5DD] bg-white px-3 py-1.5 text-xs font-semibold text-[#123A6B] hover:bg-[#E3EFFA]"
            >
              Passport {journeyCode}
            </Link>
          )}
        </div>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[#B42318]/30 bg-[#FEF2F2] p-4 text-sm text-[#B42318]"
        >
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-12">
        {/* Left 7 Cols: Voice Orb Stage + Streaming Transcript */}
        <div className="space-y-4 xl:col-span-7">
          {/* ChatGPT / Gemini Voice Mode Stage */}
          <section
            aria-label="Continuous live voice stage"
            className="flex flex-col items-center space-y-5 rounded-2xl border border-[#D0D5DD] bg-gradient-to-b from-[#0A2540] to-[#123A6B] p-8 text-center text-white shadow-md"
          >
            {/* Reactive Orb */}
            <div className="relative flex h-36 w-36 items-center justify-center">
              <div
                style={{ transform: `scale(${orbScale})` }}
                className={`flex h-28 w-28 items-center justify-center rounded-full transition-transform duration-150 ${
                  journeyState === "ESCALATED"
                    ? "bg-[#B42318] shadow-[0_0_40px_rgba(180,35,24,0.65)]"
                    : liveState === "speaking"
                      ? "bg-[#1B7F4B] shadow-[0_0_40px_rgba(27,127,75,0.65)]"
                      : liveState === "user_speaking"
                        ? "bg-[#1D6FB8] shadow-[0_0_45px_rgba(29,111,184,0.85)]"
                        : callActive
                          ? "bg-[#1D6FB8]/80 shadow-[0_0_30px_rgba(29,111,184,0.5)]"
                          : "bg-white/15"
                }`}
              >
                {liveState === "speaking" ? (
                  <Volume2 className="h-10 w-10 text-white" aria-hidden="true" />
                ) : muted ? (
                  <MicOff className="h-10 w-10 text-white/80" aria-hidden="true" />
                ) : (
                  <Mic className="h-10 w-10 text-white" aria-hidden="true" />
                )}
              </div>
            </div>

            <div className="space-y-1">
              <p className="text-lg font-bold tracking-tight">
                {journeyState === "ESCALATED"
                  ? "Escalated to Hospital Triage Staff"
                  : liveState === "idle"
                    ? "Hands-Free Continuous Voice Mode"
                    : liveState === "user_speaking"
                      ? "Hearing You..."
                      : liveState === "transcribing"
                        ? "Listening Complete — Understanding..."
                        : liveState === "thinking"
                          ? "Checking Hospital Systems..."
                          : liveState === "speaking"
                            ? "Vaani Speaking"
                            : liveState === "connecting"
                              ? "Connecting Call..."
                              : "Listening"}
              </p>
              <p className="text-xs text-[#E3EFFA]">{stateCaption[liveState]}</p>
            </div>

            {/* Call Controls */}
            <div className="flex flex-wrap items-center justify-center gap-3">
              {!callActive ? (
                <button
                  type="button"
                  disabled={liveState === "connecting"}
                  onClick={() => void startLiveCall()}
                  className="inline-flex min-h-[48px] items-center gap-2 rounded-full bg-[#1B7F4B] px-6 py-2.5 text-sm font-semibold text-white shadow-md hover:opacity-95 disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-white"
                >
                  <Phone className="h-4 w-4" aria-hidden="true" />
                  <span>{liveState === "connecting" ? "Starting..." : "Start Live Call"}</span>
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    aria-pressed={muted}
                    onClick={toggleMute}
                    className={`inline-flex min-h-[44px] items-center gap-2 rounded-full border px-4 text-sm font-semibold transition ${
                      muted
                        ? "border-[#FDE68A] bg-[#FEF3C7] text-[#B45309]"
                        : "border-white/30 bg-white/10 text-white hover:bg-white/20"
                    }`}
                  >
                    {muted ? (
                      <MicOff className="h-4 w-4" aria-hidden="true" />
                    ) : (
                      <Mic className="h-4 w-4" aria-hidden="true" />
                    )}
                    <span>{muted ? "Unmute Mic" : "Mute Mic"}</span>
                  </button>

                  {liveState === "speaking" && (
                    <button
                      type="button"
                      onClick={interruptAgent}
                      className="inline-flex min-h-[44px] items-center gap-2 rounded-full border border-[#FDE68A] bg-[#FEF3C7] px-4 text-sm font-semibold text-[#B45309]"
                    >
                      <VolumeX className="h-4 w-4" aria-hidden="true" />
                      <span>Interrupt</span>
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={endLiveCall}
                    className="inline-flex min-h-[44px] items-center gap-2 rounded-full bg-[#B42318] px-5 text-sm font-semibold text-white hover:opacity-90"
                  >
                    <PhoneOff className="h-4 w-4" aria-hidden="true" />
                    <span>End Call</span>
                  </button>
                </>
              )}

              <div className="flex items-center gap-1.5 rounded-full border border-white/25 bg-white/10 px-3 py-1">
                <label htmlFor="voice-lang-select" className="text-[11px] font-semibold text-[#E3EFFA]">
                  Lang
                </label>
                <select
                  id="voice-lang-select"
                  value={languageHint}
                  onChange={(e) => setLanguageHint(e.target.value as "en" | "hi" | "hinglish")}
                  className="bg-transparent text-xs font-semibold text-white focus:outline-none"
                >
                  <option value="hinglish" className="text-[#0A2540]">
                    Auto Hinglish
                  </option>
                  <option value="en" className="text-[#0A2540]">
                    English
                  </option>
                  <option value="hi" className="text-[#0A2540]">
                    Hindi (हिन्दी)
                  </option>
                </select>
              </div>
            </div>
          </section>

          {/* Live Streaming Conversation Feed */}
          <section
            aria-label="Voice call transcript"
            className="space-y-3 rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm"
          >
            <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-3">
              <h2 className="text-base font-bold text-[#0A2540]">Live Call Transcript</h2>
              <TruthBadge level={hasVerifiedBooking ? "VERIFIED" : "RECORDED"} />
            </div>

            <div className="max-h-[380px] space-y-4 overflow-y-auto pr-1">
              {turns.map((turn) => (
                <div
                  key={turn.id}
                  className="space-y-2 border-b border-[#E4E7EC] pb-3 last:border-0"
                >
                  <div className="rounded-lg bg-[#F3F8FD] p-3">
                    <p className="text-xs font-semibold text-[#475467]">
                      Caller ({turn.language})
                    </p>
                    <p className="mt-0.5 text-sm text-[#101828]">{turn.userText}</p>
                  </div>

                  <div
                    className={`rounded-lg p-3 ${
                      turn.safetyTrigger?.must_escalate
                        ? "border border-[#B42318]/40 bg-[#FEF2F2]"
                        : "border border-[#D0D5DD] bg-white"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-semibold text-[#123A6B]">
                        Vaani (AI Receptionist)
                      </p>
                      <div className="flex items-center gap-2">
                        {turn.latencies.total_ms !== undefined && (
                          <span className="font-mono text-[11px] text-[#475467]">
                            {turn.latencies.total_ms} ms
                          </span>
                        )}
                        {turn.audioB64 && (
                          <button
                            type="button"
                            onClick={() => playerRef.current?.enqueue(turn.audioB64!)}
                            className="inline-flex h-7 items-center gap-1 rounded-md border border-[#D0D5DD] px-2 text-xs font-semibold text-[#0A2540] hover:bg-[#E3EFFA]"
                          >
                            <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
                            Replay
                          </button>
                        )}
                      </div>
                    </div>
                    <p className="mt-1 text-sm text-[#101828]">{turn.replyText}</p>
                  </div>
                </div>
              ))}

              {turns.length === 0 && (
                <p className="py-6 text-center text-sm text-[#475467]">
                  Start a live call above to talk naturally, or open Demo Shortcuts below.
                </p>
              )}
            </div>
          </section>

          {/* Optional Collapsed Keyboard / Judge Presets */}
          <details className="rounded-xl border border-[#D0D5DD] bg-white p-4 shadow-sm">
            <summary className="flex cursor-pointer items-center justify-between text-xs font-semibold uppercase tracking-wide text-[#475467]">
              <span>Demo Shortcuts &amp; Keyboard Fallback (Silent Room Mode)</span>
              <ChevronDown className="h-4 w-4" aria-hidden="true" />
            </summary>

            <div className="mt-3 space-y-3 border-t border-[#E4E7EC] pt-3">
              <div className="flex flex-wrap gap-2">
                {DEMO_JOURNEY_PRESETS.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    disabled={busyFallback}
                    onClick={() => void submitPresetOrTextTurn(preset.utterance, preset.hint)}
                    className="min-h-[38px] rounded-lg border border-[#D0D5DD] bg-[#F3F8FD] px-3 py-1.5 text-xs font-semibold text-[#123A6B] hover:bg-[#E3EFFA] disabled:opacity-50"
                  >
                    {preset.label}
                  </button>
                ))}
              </div>

              <form onSubmit={handleSendText} className="flex gap-2">
                <label htmlFor="voice-text-input" className="sr-only">
                  Type a patient utterance
                </label>
                <input
                  id="voice-text-input"
                  type="text"
                  value={inputText}
                  onChange={(e) => setInputText(e.target.value)}
                  placeholder="Optional text fallback in English, Hindi, or Hinglish..."
                  className="min-h-[40px] flex-1 rounded-lg border border-[#D0D5DD] bg-white px-3 text-sm"
                />
                <button
                  type="submit"
                  disabled={!inputText.trim() || busyFallback}
                  className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg bg-[#1D6FB8] px-4 text-sm font-semibold text-white hover:bg-[#123A6B] disabled:opacity-50"
                >
                  <Send className="h-4 w-4" aria-hidden="true" />
                  <span>Send</span>
                </button>
              </form>
            </div>
          </details>
        </div>

        {/* Right 5 Cols: Supervisor Telemetry + Grounding + AI Boundary */}
        <div className="space-y-4 xl:col-span-5">
          <section className="space-y-3 rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm">
            <h2 className="text-base font-bold text-[#0A2540]">Live Orchestration Telemetry</h2>
            <dl className="grid grid-cols-2 gap-3 text-xs">
              <div className="rounded-lg bg-[#F3F8FD] p-3">
                <dt className="font-semibold text-[#475467]">Patient ID</dt>
                <dd className="mt-1 font-mono font-semibold text-[#0A2540]">{patientId}</dd>
              </div>
              <div className="rounded-lg bg-[#F3F8FD] p-3">
                <dt className="font-semibold text-[#475467]">Journey Code</dt>
                <dd className="mt-1 font-mono font-semibold text-[#0A2540]">
                  {journeyCode || "Pending"}
                </dd>
              </div>
            </dl>

            {latestTurn?.safetyTrigger && (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-lg border border-[#B42318]/40 bg-[#FEF2F2] p-3 text-xs text-[#B42318]"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <div>
                  <p className="font-bold">
                    Safety Boundary: {latestTurn.safetyTrigger.category}
                  </p>
                  <p className="mt-0.5">
                    Rule: <span className="font-mono">{latestTurn.safetyTrigger.matched_rule}</span>
                    {latestTurn.safetyTrigger.must_escalate
                      ? " -> Deterministic ESCALATED handoff triggered."
                      : " -> Advice refused; offered clinical path."}
                  </p>
                  {latestTurn.safetyTrigger.must_escalate && (
                    <Link
                      href="/journeyguard/staff"
                      className="mt-1.5 inline-flex items-center gap-1 font-semibold underline"
                    >
                      <PhoneForwarded className="h-3.5 w-3.5" aria-hidden="true" />
                      Open Staff Escalation Queue
                    </Link>
                  )}
                </div>
              </div>
            )}

            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-[#475467]">
                Executed Backend Tools (Last Turn)
              </h3>
              <ul className="mt-2 space-y-1.5 text-xs">
                {(latestTurn?.toolCalls || []).map((tc, idx) => (
                  <li key={idx} className="rounded-lg bg-[#F3F8FD] px-3 py-2 font-mono text-[#0A2540]">
                    {tc.name}
                  </li>
                ))}
                {(latestTurn?.toolCalls || []).length === 0 && (
                  <li className="text-[#475467]">No backend tool calls in last turn.</li>
                )}
              </ul>
            </div>

            <div>
              <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-[#475467]">
                <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
                Grounded Knowledge Sources
              </h3>
              <ul className="mt-2 space-y-1.5 text-xs">
                {(latestTurn?.groundedSources || []).map((src) => (
                  <li key={src.doc_id} className="rounded-lg border border-[#D0D5DD] p-2.5">
                    <p className="font-semibold text-[#0A2540]">{src.title}</p>
                    <p className="font-mono text-[11px] text-[#475467]">{src.doc_id}</p>
                  </li>
                ))}
                {(latestTurn?.groundedSources || []).length === 0 && (
                  <li className="text-[#475467]">Ask about prep, timings, or policies to retrieve sources.</li>
                )}
              </ul>
            </div>
          </section>

          <section className="space-y-3 rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm">
            <h2 className="flex items-center gap-2 text-base font-bold text-[#0A2540]">
              <Cpu className="h-4 w-4 text-[#123A6B]" aria-hidden="true" />
              AI vs. Deterministic Boundary
            </h2>
            <div className="space-y-2 text-xs">
              <div className="rounded-lg bg-[#EDF5FD] p-3">
                <p className="font-semibold text-[#123A6B]">Probabilistic AI Components</p>
                <p className="mt-1 text-[#475467]">
                  Smallest Pulse STT · OpenAI {status?.llm_model || "gpt-5-nano"} intent &amp;
                  Hinglish dialogue · {status?.embedding_model || "text-embedding-3-small"} policy
                  retrieval · Smallest Lightning v3.1 TTS
                </p>
              </div>
              <div className="rounded-lg bg-[#ECFDF3] p-3">
                <p className="flex items-center gap-1.5 font-semibold text-[#1B7F4B]">
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  Deterministic Reliability &amp; Clinical Safety
                </p>
                <p className="mt-1 text-[#101828]">
                  PostgreSQL 18-state machine · ClinicalSafetyCircuitBreaker (red-flag &amp; diagnosis
                  block) · G1 verified-only confirmations · G2 4-layer idempotency · Staff human
                  handoff
                </p>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
