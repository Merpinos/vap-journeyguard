"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Cpu,
  Mic,
  MicOff,
  PhoneForwarded,
  Send,
  ShieldCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import { StatusChip } from "@/components/ui/StatusChip";
import { TruthBadge } from "@/components/ui/TruthBadge";
import { jgApi } from "@/lib/api";
import type { VoiceStatus, VoiceTurnResponse } from "@/lib/types";
import { startWavRecorder, type ActiveRecorder } from "@/lib/wavRecorder";

interface TranscriptTurn {
  id: string;
  userText: string;
  replyText: string;
  audioB64: string | null;
  language: string;
  journeyState: string;
  toolCalls: VoiceTurnResponse["tool_calls"];
  groundedSources: VoiceTurnResponse["grounded_sources"];
  safetyTrigger: VoiceTurnResponse["safety_trigger"];
  latencies: Record<string, number>;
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
  const [sessionId, setSessionId] = useState<string>("voice-demo-session");
  const [patientId, setPatientId] = useState<string>("PAT-1001");
  const [journeyId, setJourneyId] = useState<string | null>(null);
  const [journeyCode, setJourneyCode] = useState<string | null>("JRN-1001");
  const [journeyState, setJourneyState] = useState<string>("REGISTERED");
  const [languageHint, setLanguageHint] = useState<"en" | "hi" | "hinglish">("hinglish");

  const [inputText, setInputText] = useState("");
  const [turns, setTurns] = useState<TranscriptTurn[]>([]);
  const [recording, setRecording] = useState(false);
  const [busy, setBusy] = useState(false);
  const [playingAudio, setPlayingAudio] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const recorderRef = useRef<ActiveRecorder | null>(null);
  const audioElRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    void jgApi
      .getVoiceStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
  }, []);

  const stopPlayback = useCallback(() => {
    if (audioElRef.current) {
      audioElRef.current.pause();
      audioElRef.current.currentTime = 0;
      audioElRef.current = null;
    }
    setPlayingAudio(false);
  }, []);

  const playBase64Wav = useCallback(
    (b64: string) => {
      stopPlayback();
      const audio = new Audio(`data:audio/wav;base64,${b64}`);
      audioElRef.current = audio;
      setPlayingAudio(true);
      audio.onended = () => setPlayingAudio(false);
      audio.onerror = () => setPlayingAudio(false);
      void audio.play().catch(() => setPlayingAudio(false));
    },
    [stopPlayback]
  );

  const submitTurn = useCallback(
    async (payload: { utterance?: string; audio_wav_b64?: string; hint?: "en" | "hi" | "hinglish" }) => {
      try {
        stopPlayback();
        setBusy(true);
        setError(null);
        const res = await jgApi.sendVoiceTurn({
          utterance: payload.utterance,
          audio_wav_b64: payload.audio_wav_b64,
          patient_id: patientId,
          journey_id: journeyId || undefined,
          session_id: sessionId,
          language_hint: payload.hint || languageHint,
          synthesize_audio: true,
        });
        setSessionId(res.session_id);
        if (res.patient_id) setPatientId(res.patient_id);
        if (res.journey_id) setJourneyId(res.journey_id);
        if (res.journey_code) setJourneyCode(res.journey_code);
        setJourneyState(res.journey_state);

        const nextTurn: TranscriptTurn = {
          id: `${Date.now()}-${Math.random()}`,
          userText: res.transcript || payload.utterance || "(voice audio)",
          replyText: res.reply_text,
          audioB64: res.audio_wav_b64,
          language: res.language_detected,
          journeyState: res.journey_state,
          toolCalls: res.tool_calls || [],
          groundedSources: res.grounded_sources || [],
          safetyTrigger: res.safety_trigger,
          latencies: res.latencies_ms || {},
        };
        setTurns((prev) => [...prev, nextTurn]);
        if (res.audio_wav_b64) {
          playBase64Wav(res.audio_wav_b64);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Voice turn failed");
      } finally {
        setBusy(false);
      }
    },
    [journeyId, languageHint, patientId, playBase64Wav, sessionId, stopPlayback]
  );

  const toggleRecording = async () => {
    if (recording) {
      setRecording(false);
      try {
        const b64 = await recorderRef.current?.stop();
        recorderRef.current = null;
        if (b64) {
          await submitTurn({ audio_wav_b64: b64 });
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to finish audio recording");
      }
      return;
    }

    try {
      stopPlayback(); // Barge-in immediately stops ongoing speech
      setError(null);
      const rec = await startWavRecorder();
      recorderRef.current = rec;
      setRecording(true);
    } catch (err) {
      setError(
        err instanceof Error
          ? `Microphone error: ${err.message}. You can still type or use the preset demo buttons.`
          : "Microphone unavailable"
      );
    }
  };

  const handleSendText = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputText.trim() || busy) return;
    const text = inputText.trim();
    setInputText("");
    await submitTurn({ utterance: text });
  };

  const latestTurn = turns[turns.length - 1] || null;
  const hasVerifiedBooking = latestTurn?.toolCalls.some(
    (tc) =>
      (tc.name === "book_appointment" || tc.name === "reschedule_appointment") &&
      (tc.result?.verified === true ||
        (tc.result?.new_booking as Record<string, unknown> | undefined)?.verified === true)
  );

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-[#D0D5DD] bg-gradient-to-r from-[#E3EFFA] via-white to-[#F3F8FD] p-5 shadow-sm lg:flex-row lg:items-center">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold text-[#0A2540]">
              Autonomous Voice Receptionist (Vaani)
            </h1>
            <StatusChip state={journeyState} />
          </div>
          <p className="text-sm text-[#475467]">
            Smallest AI Pulse STT + OpenAI{" "}
            <span className="font-mono text-xs">{status?.llm_model || "gpt-5-nano"}</span> +
            Smallest Lightning TTS ({status?.voice_id || "chinmayi"}), guarded by JourneyGuard.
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

      {/* Main Split: Call Controls + Transcript | Telemetry + AI Boundary */}
      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-12">
        {/* Left 7 Cols: Voice Interaction */}
        <div className="space-y-4 xl:col-span-7">
          {/* Mic + Barge-in Controls */}
          <section className="space-y-4 rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2.5">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void toggleRecording()}
                  className={`inline-flex min-h-[48px] items-center gap-2 rounded-lg px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition focus-visible:outline-2 focus-visible:outline-[#1D6FB8] ${
                    recording
                      ? "bg-[#B42318] hover:opacity-90"
                      : "bg-[#123A6B] hover:bg-[#0A2540]"
                  } disabled:opacity-50`}
                >
                  {recording ? (
                    <>
                      <MicOff className="h-4 w-4" aria-hidden="true" />
                      <span>Stop &amp; Send Voice</span>
                    </>
                  ) : (
                    <>
                      <Mic className="h-4 w-4" aria-hidden="true" />
                      <span>{busy ? "Processing turn..." : "Speak to Receptionist"}</span>
                    </>
                  )}
                </button>

                {playingAudio && (
                  <button
                    type="button"
                    onClick={stopPlayback}
                    className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-[#B45309]/40 bg-[#FEF3C7] px-3.5 text-sm font-semibold text-[#B45309]"
                  >
                    <VolumeX className="h-4 w-4" aria-hidden="true" />
                    <span>Interrupt / Barge-in</span>
                  </button>
                )}
              </div>

              <div className="flex items-center gap-2">
                <label htmlFor="voice-lang-select" className="text-xs font-semibold text-[#475467]">
                  Language
                </label>
                <select
                  id="voice-lang-select"
                  value={languageHint}
                  onChange={(e) => setLanguageHint(e.target.value as "en" | "hi" | "hinglish")}
                  className="min-h-[40px] rounded-lg border border-[#D0D5DD] bg-[#F3F8FD] px-2.5 text-xs font-semibold text-[#0A2540]"
                >
                  <option value="hinglish">Hinglish (Code-mix)</option>
                  <option value="en">English</option>
                  <option value="hi">Hindi (हिन्दी)</option>
                </select>
              </div>
            </div>

            {/* 1-Click PS 01 Demo Presets */}
            <div className="space-y-2 border-t border-[#E4E7EC] pt-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-[#475467]">
                PS 01 Quick Demo Journeys
              </p>
              <div className="flex flex-wrap gap-2">
                {DEMO_JOURNEY_PRESETS.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    disabled={busy || recording}
                    onClick={() =>
                      void submitTurn({ utterance: preset.utterance, hint: preset.hint })
                    }
                    className="min-h-[38px] rounded-lg border border-[#D0D5DD] bg-[#F3F8FD] px-3 py-1.5 text-xs font-semibold text-[#123A6B] hover:bg-[#E3EFFA] disabled:opacity-50"
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Text Utterance Fallback Form */}
            <form onSubmit={handleSendText} className="flex gap-2 pt-1">
              <label htmlFor="voice-text-input" className="sr-only">
                Type a patient utterance
              </label>
              <input
                id="voice-text-input"
                type="text"
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                placeholder="Or type caller speech in English, Hindi, or Hinglish..."
                className="min-h-[44px] flex-1 rounded-lg border border-[#D0D5DD] bg-white px-3.5 text-sm"
              />
              <button
                type="submit"
                disabled={!inputText.trim() || busy || recording}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg bg-[#1D6FB8] px-4 text-sm font-semibold text-white hover:bg-[#123A6B] disabled:opacity-50"
              >
                <Send className="h-4 w-4" aria-hidden="true" />
                <span>Send</span>
              </button>
            </form>
          </section>

          {/* Live Transcript */}
          <section
            aria-label="Voice call transcript"
            className="space-y-3 rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm"
          >
            <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-3">
              <h2 className="text-base font-bold text-[#0A2540]">Live Call Transcript</h2>
              <TruthBadge level={hasVerifiedBooking ? "VERIFIED" : "RECORDED"} />
            </div>

            <div className="max-h-[440px] space-y-4 overflow-y-auto pr-1">
              {turns.map((turn) => (
                <div key={turn.id} className="space-y-2 border-b border-[#E4E7EC] pb-3 last:border-0">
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
                            aria-label="Replay spoken response"
                            onClick={() => playBase64Wav(turn.audioB64!)}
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
                <p className="py-8 text-center text-sm text-[#475467]">
                  Click &ldquo;Speak to Receptionist&rdquo; or run a PS 01 demo preset to start a call.
                </p>
              )}
            </div>
          </section>
        </div>

        {/* Right 5 Cols: Supervisor Telemetry + Grounding + AI Boundary */}
        <div className="space-y-4 xl:col-span-5">
          {/* Active Journey & Escalation Alert Indicator */}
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

            {/* Tool Calls */}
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

            {/* Grounded Hospital Knowledge Sources */}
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

          {/* AI vs Deterministic Boundary Disclosure (PS 01 Required) */}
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
