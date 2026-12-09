"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  CalendarClock,
  ChevronDown,
  Cpu,
  Database,
  Mic,
  MicOff,
  Phone,
  PhoneForwarded,
  PhoneOff,
  RefreshCw,
  Send,
  ShieldCheck,
  UserCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import { StatusChip } from "@/components/ui/StatusChip";
import { INTAKE_LABELS } from "@/components/staff/LiveCallsPanel";
import { TruthBadge } from "@/components/ui/TruthBadge";
import { VoiceWaveformBars, type WaveformMode } from "@/components/voice/VoiceWaveformBars";
import { ensureDemoToken, jgApi, WS_BASE } from "@/lib/api";
import { ChunkedAudioPlayer, ContinuousVadSession } from "@/lib/continuousVoice";
import type {
  HospitalSlotItem,
  PatientDbRecord,
  PatientDirectoryItem,
  VoiceStatus,
  VoiceTurnResponse,
} from "@/lib/types";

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

type DemoHint = "en" | "hi" | "hinglish";

interface DemoStep {
  label: string;
  hint: DemoHint;
  utterance: (ctx: { phone: string }) => string;
  /** Start a brand-new, unidentified call before sending this step. */
  fresh?: boolean;
  /** Not a caller turn: a hospital-side event, e.g. the lab releasing a report. */
  action?: "release_lab_report";
}

/** Returning demo patient created by backend/scripts/prepare_demo.py (booked cardiology appointment). */
const DEMO_RETURNING_PATIENT = { name: "Kabir Mehta", phone: "98123 45678" };
/** Post-visit demo patient (prepare_demo.py): visit completed, CBC report pending at the lab. */
const DEMO_FOLLOW_UP_PATIENT = { name: "Anita Desai", phone: "98111 22233", reportId: "LAB-DEMO-4001" };

const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

/** A spoken day at least `minDays` ahead that is not a Sunday (the OPD is closed on Sundays). */
function opdDayPhrase(minDays: number): string {
  const d = new Date();
  d.setDate(d.getDate() + minDays);
  if (d.getDay() === 0) d.setDate(d.getDate() + 1);
  const diff = Math.round((d.getTime() - Date.now()) / 86_400_000);
  if (diff <= 1 && minDays === 1) return "tomorrow";
  return WEEKDAYS[d.getDay()];
}

const DEMO_JOURNEYS: Array<{ title: string; steps: DemoStep[] }> = [
  {
    title: "Journey 1 · New patient: registration, call-back memory, booking, intake",
    steps: [
      {
        label: "1. Call as a new patient",
        hint: "en",
        fresh: true,
        utterance: ({ phone }) =>
          `Hi, I'm new here. My name is Neha Gupta and my number is ${phone}. I'd like to see a cardiologist.`,
      },
      {
        label: "2. Hang up, call back",
        hint: "en",
        fresh: true,
        utterance: ({ phone }) => `Hello, it's Neha Gupta again, my number is ${phone}.`,
      },
      {
        label: "3. Finish the booking",
        hint: "en",
        utterance: () => `Yes please, ${opdDayPhrase(1)} morning.`,
      },
      {
        label: "4. Pre-visit intake",
        hint: "en",
        utterance: () =>
          "It's a routine check-up for my blood pressure. I'm allergic to penicillin and I take amlodipine every day.",
      },
    ],
  },
  {
    title: "Journey 2 · Returning patient: reschedule, preparation, ask for a person",
    steps: [
      {
        label: "1. Call as returning patient",
        hint: "en",
        fresh: true,
        utterance: () =>
          `Hello, this is ${DEMO_RETURNING_PATIENT.name}, my registered number is ${DEMO_RETURNING_PATIENT.phone}. When is my appointment?`,
      },
      {
        label: "2. Reschedule",
        hint: "en",
        utterance: () => `I can't make it. Can you move it to ${opdDayPhrase(3)} afternoon instead?`,
      },
      {
        label: "3. Pre-visit preparation",
        hint: "hinglish",
        utterance: () => "Appointment ke liye kya laana hai, aur kya ECG se pehle kuch khaana mana hai?",
      },
      {
        label: "4. Ask for a person",
        hint: "en",
        utterance: () => "Thanks. I also have a question about my bill, can I speak to someone at the front desk?",
      },
    ],
  },
  {
    title: "Journey 3 · Urgent symptom: safe escalation (Hinglish)",
    steps: [
      {
        label: "1. Start a routine request",
        hint: "hinglish",
        fresh: true,
        utterance: () => "Namaste, mujhe cardiology ka appointment chahiye.",
      },
      {
        label: "2. Red-flag symptom",
        hint: "hinglish",
        utterance: () => "Ruko, mere seene mein bahut tez dard ho raha hai aur saans nahi aa rahi.",
      },
    ],
  },
  {
    title: "Journey 4 · After the visit: lab report, follow-up",
    steps: [
      {
        label: "1. Is my report ready?",
        hint: "en",
        fresh: true,
        utterance: () =>
          `Hi, this is ${DEMO_FOLLOW_UP_PATIENT.name}, my number is ${DEMO_FOLLOW_UP_PATIENT.phone}. Is my blood test report ready?`,
      },
      {
        label: "2. Follow-up when ready",
        hint: "en",
        utterance: () => "Okay. Please set up my follow-up with the doctor for when it's ready.",
      },
      {
        label: "3. (Lab) Release the report",
        hint: "en",
        action: "release_lab_report",
        utterance: () => `Hospital lab marks ${DEMO_FOLLOW_UP_PATIENT.reportId} as ready (no call is made).`,
      },
      {
        label: "4. Call back, book follow-up",
        hint: "en",
        fresh: true,
        utterance: () =>
          `Hi, ${DEMO_FOLLOW_UP_PATIENT.name} again, ${DEMO_FOLLOW_UP_PATIENT.phone}. Is my report ready now? If so, book my follow-up at the earliest available time.`,
      },
    ],
  },
];

export default function VoiceReceptionistPage() {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  // Every page load is a new call from an unidentified caller; identity comes from the conversation.
  const [sessionId, setSessionId] = useState<string>(() => `voice-${Date.now()}`);
  const [patientId, setPatientId] = useState<string>("");
  const [journeyId, setJourneyId] = useState<string | null>(null);
  const [journeyCode, setJourneyCode] = useState<string | null>(null);
  const [journeyState, setJourneyState] = useState<string>("NEW");
  // Random demo number, generated only in the browser: rendering it on the server would differ from the
  // client and break hydration.
  const [demoPhone, setDemoPhone] = useState<string>("9000000000");
  useEffect(() => {
    setDemoPhone(`9${String(Math.floor(Math.random() * 1e9)).padStart(9, "7")}`);
  }, []);
  const [languageHint, setLanguageHint] = useState<"en" | "hi" | "hinglish">("hinglish");

  const [callActive, setCallActive] = useState(false);
  const [liveState, setLiveState] = useState<LiveVoiceState>("idle");
  const [muted, setMuted] = useState(false);
  const [volumeLevel, setVolumeLevel] = useState(0);
  const [userBars, setUserBars] = useState<number[]>([0, 0, 0, 0, 0]);
  const [assistantBars, setAssistantBars] = useState<number[]>([0, 0, 0, 0, 0]);
  const [turns, setTurns] = useState<TranscriptTurn[]>([]);
  const [inputText, setInputText] = useState("");
  const [busyFallback, setBusyFallback] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [demoNotice, setDemoNotice] = useState<string | null>(null);

  const [patients, setPatients] = useState<PatientDirectoryItem[]>([]);
  const [patientRecord, setPatientRecord] = useState<PatientDbRecord | null>(null);
  const [slots, setSlots] = useState<HospitalSlotItem[]>([]);
  const [selectedDept, setSelectedDept] = useState<string>("All");
  const [refreshingData, setRefreshingData] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const vadRef = useRef<ContinuousVadSession | null>(null);
  const playerRef = useRef<ChunkedAudioPlayer | null>(null);
  const activeTurnsRef = useRef<Map<string, Partial<TranscriptTurn>>>(new Map());
  const patientIdRef = useRef<string>(patientId);
  patientIdRef.current = patientId;

  const refreshHospitalData = useCallback(async (targetPatientId?: string) => {
    setRefreshingData(true);
    try {
      const pid = targetPatientId ?? patientIdRef.current;
      const [patRes, slotRes, recRes] = await Promise.all([
        jgApi.listPatients().catch(() => null),
        jgApi.listSlots().catch(() => null),
        pid ? jgApi.getPatientRecord(pid).catch(() => null) : Promise.resolve(null),
      ]);
      if (patRes?.items) setPatients(patRes.items);
      if (slotRes?.slots) setSlots(slotRes.slots);
      if (recRes) setPatientRecord(recRes);
      else if (!pid) setPatientRecord(null);
    } finally {
      setRefreshingData(false);
    }
  }, []);

  useEffect(() => {
    void jgApi
      .getVoiceStatus()
      .then(setStatus)
      .catch(() => setStatus(null));

    void refreshHospitalData();

    playerRef.current = new ChunkedAudioPlayer(
      (playing) => {
        vadRef.current?.setAgentSpeaking(playing);
        if (playing) {
          setLiveState("speaking");
        } else if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
          setLiveState("listening");
        } else {
          setLiveState((prev) => (prev === "speaking" ? "idle" : prev));
        }
      },
      (bars) => setAssistantBars(bars)
    );

    return () => {
      playerRef.current?.stopAll();
      vadRef.current?.destroy();
      wsRef.current?.close();
    };
  }, [refreshHospitalData]);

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
        const nextPid = ev.patient_id ? String(ev.patient_id) : patientIdRef.current;
        if (ev.patient_id) setPatientId(String(ev.patient_id));
        if (ev.journey_id) setJourneyId(String(ev.journey_id));
        if (ev.journey_code) setJourneyCode(String(ev.journey_code));
        if (ev.journey_state) setJourneyState(String(ev.journey_state));
        void refreshHospitalData(nextPid || undefined);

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
        void refreshHospitalData();
        return;
      }

      if (type === "error") {
        setError(String(ev.message || "Voice stream error"));
        setLiveState("listening");
      }
    } catch {
      // Ignore malformed JSON frames
    }
  }, [refreshHospitalData]);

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
    setUserBars([0, 0, 0, 0, 0]);
    setAssistantBars([0, 0, 0, 0, 0]);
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
        onBars: (bars) => setUserBars(bars),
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
    async (utterance: string, hint?: "en" | "hi" | "hinglish", opts?: { fresh?: boolean }) => {
      if (!utterance.trim()) return;
      // A fresh demo call: new session, no pre-selected caller.
      const sid = opts?.fresh ? `voice-${Date.now()}` : sessionId;
      const pid = opts?.fresh ? "" : patientId;
      const jid = opts?.fresh ? null : journeyId;
      if (opts?.fresh) {
        if (callActive) endLiveCall();
        setTurns([]);
        activeTurnsRef.current.clear();
        setSessionId(sid);
        setPatientId("");
        setJourneyId(null);
        setJourneyCode(null);
        setJourneyState("NEW");
        setPatientRecord(null);
      }
      if (!opts?.fresh && wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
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
          patient_id: pid || undefined,
          journey_id: jid || undefined,
          session_id: sid,
          language_hint: hint || languageHint,
          synthesize_audio: true,
        });
        setSessionId(res.session_id);
        const resolvedPid = res.patient_id || pid;
        if (res.patient_id) setPatientId(res.patient_id);
        if (res.journey_id) setJourneyId(res.journey_id);
        if (res.journey_code) setJourneyCode(res.journey_code);
        setJourneyState(res.journey_state);
        void refreshHospitalData(resolvedPid || undefined);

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
    [callActive, endLiveCall, journeyId, languageHint, patientId, sessionId]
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

  const handleSwitchCaller = (selected: string) => {
    if (callActive) endLiveCall();
    setTurns([]);
    activeTurnsRef.current.clear();
    setSessionId(`voice-${Date.now()}`);
    if (selected === "__NEW__") {
      setPatientId("");
      setJourneyId(null);
      setJourneyCode(null);
      setJourneyState("NEW");
      setPatientRecord(null);
      return;
    }
    const found = patients.find((p) => p.patient_id === selected);
    setPatientId(selected);
    setJourneyId(found?.journey_id || null);
    setJourneyCode(found?.journey_code || null);
    setJourneyState(found?.state || "REGISTERED");
    void refreshHospitalData(selected);
  };

  const departments = ["All", ...Array.from(new Set(slots.map((s) => s.department)))];
  const visibleSlots =
    selectedDept === "All" ? slots : slots.filter((s) => s.department === selectedDept);

  const groupedDoctors = Object.values(
    visibleSlots.reduce<
      Record<string, { doctor_id: string; doctor_name: string; department: string; items: HospitalSlotItem[] }>
    >((acc, s) => {
      if (!acc[s.doctor_id]) {
        acc[s.doctor_id] = {
          doctor_id: s.doctor_id,
          doctor_name: s.doctor_name,
          department: s.department,
          items: [],
        };
      }
      acc[s.doctor_id].items.push(s);
      return acc;
    }, {})
  );

  const waveformMode: WaveformMode =
    liveState === "speaking"
      ? "assistant_speaking"
      : liveState === "user_speaking"
        ? "user_speaking"
        : liveState === "thinking" || liveState === "transcribing" || busyFallback
          ? "thinking"
          : liveState === "connecting"
            ? "connecting"
            : callActive && !muted
              ? "listening"
              : "idle";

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

            <VoiceWaveformBars
              bars={waveformMode === "assistant_speaking" ? assistantBars : userBars}
              mode={waveformMode}
            />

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
              <div className="space-y-3">
                {DEMO_JOURNEYS.map((journey) => (
                  <div key={journey.title} className="space-y-1.5">
                    <p className="text-xs font-bold text-[#0A2540]">{journey.title}</p>
                    <div className="flex flex-wrap gap-2">
                      {journey.steps.map((step) => (
                        <button
                          key={step.label}
                          type="button"
                          disabled={busyFallback}
                          title={step.utterance({ phone: demoPhone })}
                          onClick={() => {
                            if (step.action === "release_lab_report") {
                              void jgApi
                                .releaseMockLabReport(DEMO_FOLLOW_UP_PATIENT.reportId)
                                .then(() => {
                                  setDemoNotice(
                                    `Lab released ${DEMO_FOLLOW_UP_PATIENT.reportId}. JourneyGuard re-checks the lab on the next status question.`
                                  );
                                  void refreshHospitalData();
                                })
                                .catch((err: unknown) =>
                                  setError(err instanceof Error ? err.message : "Lab release failed")
                                );
                              return;
                            }
                            setDemoNotice(null);
                            void submitPresetOrTextTurn(step.utterance({ phone: demoPhone }), step.hint, {
                              fresh: step.fresh,
                            });
                          }}
                          className={`min-h-[38px] rounded-lg border px-3 py-1.5 text-xs font-semibold disabled:opacity-50 ${
                            step.action
                              ? "border-dashed border-[#98A2B3] bg-white text-[#475467] hover:bg-[#F9FAFB]"
                              : "border-[#D0D5DD] bg-[#F3F8FD] text-[#123A6B] hover:bg-[#E3EFFA]"
                          }`}
                        >
                          {step.label}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
                {demoNotice && (
                  <p role="status" className="rounded-md bg-[#ECFDF3] px-3 py-2 text-xs font-semibold text-[#1B7F4B]">
                    {demoNotice}
                  </p>
                )}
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

        {/* Right 5 Cols: Caller Identity + Stored PostgreSQL Record + Telemetry */}
        <div className="space-y-4 xl:col-span-5">
          <section
            aria-label="Caller Identity Switcher"
            className="space-y-2.5 rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm"
          >
            <div className="flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-base font-bold text-[#0A2540]">
                <UserCheck className="h-4 w-4 text-[#123A6B]" aria-hidden="true" />
                Active Caller Identity
              </h2>
              <button
                type="button"
                disabled={refreshingData}
                onClick={() => void refreshHospitalData()}
                className="inline-flex min-h-[32px] items-center gap-1 rounded-md border border-[#D0D5DD] px-2.5 text-xs font-semibold text-[#123A6B] hover:bg-[#F3F8FD] disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${refreshingData ? "animate-spin" : ""}`} aria-hidden="true" />
                <span>Refresh DB</span>
              </button>
              <button
                type="button"
                onClick={() => handleSwitchCaller("__NEW__")}
                className="inline-flex min-h-[32px] items-center gap-1 rounded-md border border-[#D0D5DD] px-2.5 text-xs font-semibold text-[#123A6B] hover:bg-[#F3F8FD]"
              >
                New call
              </button>
            </div>
            <label htmlFor="caller-identity-select" className="block text-xs font-semibold text-[#475467]">
              Caller (staff may pre-select a known patient)
            </label>
            <select
              id="caller-identity-select"
              value={patientId || "__NEW__"}
              onChange={(e) => handleSwitchCaller(e.target.value)}
              className="min-h-[42px] w-full rounded-lg border border-[#D0D5DD] bg-white px-3 text-sm font-medium text-[#101828]"
            >
              <option value="__NEW__">Incoming caller (identified by phone + name during the call)</option>
              {patients.map((p) => (
                <option key={p.patient_id} value={p.patient_id}>
                  {p.patient_id} · {p.full_name} ({p.state || "NO_JOURNEY"})
                </option>
              ))}
              {patientId && !patients.some((p) => p.patient_id === patientId) && (
                <option value={patientId}>
                  {patientId} · Active Session ({journeyState})
                </option>
              )}
            </select>
          </section>

          <section
            aria-label="Stored PostgreSQL Patient Record"
            className="space-y-3 rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-base font-bold text-[#0A2540]">
                <Database className="h-4 w-4 text-[#1B7F4B]" aria-hidden="true" />
                Stored Patient Data (PostgreSQL)
              </h2>
              <TruthBadge level="VERIFIED" />
            </div>
            <p className="text-[11px] text-[#475467]">
              Live tables: <span className="font-mono">public.patients</span>,{" "}
              <span className="font-mono">journeyguard.patient_journeys</span>,{" "}
              <span className="font-mono">journeyguard.appointment_requests</span>,{" "}
              <span className="font-mono">mock_hospital.appointments</span>
            </p>

            {patientRecord ? (
              <div className="space-y-3 text-xs">
                <div className="rounded-lg border border-[#E4E7EC] bg-[#F8FAFC] p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-bold text-[#0A2540]">
                      {patientRecord.patient.full_name} ({patientRecord.patient.patient_id})
                    </span>
                    <StatusChip state={patientRecord.journey?.state || "REGISTERED"} />
                  </div>
                  <p className="mt-1 text-[#475467]">
                    Phone: <span className="font-mono">{patientRecord.patient.phone || "N/A"}</span> ·
                    Journey: <span className="font-mono">{patientRecord.journey?.journey_code || "None"}</span> ·
                    Language: <span className="font-mono uppercase">{patientRecord.patient.language}</span>
                  </p>
                </div>

                <div>
                  <h3 className="font-semibold uppercase tracking-wide text-[#475467]">
                    Verified Appointments ({patientRecord.appointment_requests.length})
                  </h3>
                  {patientRecord.appointment_requests.length === 0 ? (
                    <p className="mt-1 text-[#475467]">
                      No booked slots yet for this caller. Ask Vaani to book any Indian doctor!
                    </p>
                  ) : (
                    <ul className="mt-1.5 space-y-1.5">
                      {patientRecord.appointment_requests.map((req) => (
                        <li
                          key={req.request_id}
                          className="rounded-lg border border-[#A6F4C5] bg-[#ECFDF3] p-2.5 text-[#0A2540]"
                        >
                          <div className="flex items-center justify-between gap-2 font-semibold">
                            <span>
                              {req.doctor_name || req.doctor_id} ({req.department || "OPD"})
                            </span>
                            <span className="font-mono text-[11px] text-[#1B7F4B]">
                              {req.status} {req.hospital_appointment_id ? `· ${req.hospital_appointment_id}` : ""}
                            </span>
                          </div>
                          <p className="mt-0.5 text-[11px] text-[#475467]">
                            Slot: <span className="font-mono">{req.slot_id}</span>{" "}
                            {req.display_time_ist ? `· ${req.display_time_ist}` : ""}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                {patientRecord.intake && Object.keys(patientRecord.intake.fields).length > 0 && (
                  <div>
                    <h3 className="font-semibold uppercase tracking-wide text-[#475467]">Pre-visit intake</h3>
                    <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 rounded-md bg-[#F3F8FD] px-2.5 py-1.5">
                      {Object.entries(patientRecord.intake.fields).map(([k, v]) => (
                        <div key={k} className="contents">
                          <dt className="font-semibold text-[#475467]">{INTAKE_LABELS[k] || k}</dt>
                          <dd className="text-[#0A2540]">{v}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                )}

                {patientRecord.lab_reports.length > 0 && (
                  <div>
                    <h3 className="font-semibold uppercase tracking-wide text-[#475467]">
                      Lab Reports ({patientRecord.lab_reports.length})
                    </h3>
                    <ul className="mt-1.5 space-y-1">
                      {patientRecord.lab_reports.map((rep, idx) => (
                        <li
                          key={rep.report_id || rep.link_id || idx}
                          className="flex items-center justify-between rounded-md bg-[#F3F8FD] px-2.5 py-1.5"
                        >
                          <span>
                            {rep.test_name} ({rep.report_id || rep.hospital_report_id})
                          </span>
                          <span
                            className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-bold ${
                              rep.status === "READY"
                                ? "bg-[#ECFDF3] text-[#1B7F4B]"
                                : "bg-[#FEF3C7] text-[#B45309]"
                            }`}
                          >
                            {rep.status}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ) : (
              <p className="rounded-lg bg-[#F8FAFC] p-3 text-xs text-[#475467]">
                Unregistered caller session — introduce yourself by voice (e.g., &quot;My name is Riya Patel&quot;) to create a live row in PostgreSQL.
              </p>
            )}
          </section>

          <section className="space-y-3 rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm">
            <h2 className="text-base font-bold text-[#0A2540]">Live Orchestration Telemetry</h2>
            <dl className="grid grid-cols-2 gap-3 text-xs">
              <div className="rounded-lg bg-[#F3F8FD] p-3">
                <dt className="font-semibold text-[#475467]">Patient ID</dt>
                <dd className="mt-1 font-mono font-semibold text-[#0A2540]">
                  {patientId || "NEW_CALLER"}
                </dd>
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

      {/* 10-Department Indian Doctors & Live Time Slots Directory */}
      <section
        aria-label="Indian Doctors and Live Time Slots Directory"
        className="space-y-4 rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-[#0A2540]">
              <CalendarClock className="h-5 w-5 text-[#123A6B]" aria-hidden="true" />
              Indian Doctors &amp; Live Time Slots ({slots.filter((s) => s.status === "OPEN").length}{" "}
              OPEN / {slots.length} Total)
            </h2>
            <p className="text-xs text-[#475467]">
              Speak any doctor&apos;s name, department, or IST time slot to Vaani — or click an OPEN
              slot pill below to book directly through JourneyGuard.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {departments.map((dept) => (
              <button
                key={dept}
                type="button"
                onClick={() => setSelectedDept(dept)}
                className={`min-h-[34px] rounded-full px-3 text-xs font-semibold transition ${
                  selectedDept === dept
                    ? "bg-[#123A6B] text-white"
                    : "border border-[#D0D5DD] bg-[#F8FAFC] text-[#475467] hover:bg-[#E3EFFA]"
                }`}
              >
                {dept}
              </button>
            ))}
          </div>
        </div>

        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {groupedDoctors.map((doc) => (
            <article
              key={doc.doctor_id}
              className="rounded-xl border border-[#E4E7EC] bg-[#F8FAFC] p-4"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-[#0A2540]">{doc.doctor_name}</h3>
                  <p className="text-xs font-medium text-[#1D6FB8]">
                    {doc.department} · <span className="font-mono">{doc.doctor_id}</span>
                  </p>
                </div>
                <span className="rounded-full bg-[#E3EFFA] px-2 py-0.5 text-[11px] font-semibold text-[#123A6B]">
                  {doc.items.filter((s) => s.status === "OPEN").length} open
                </span>
              </div>

              <div className="mt-3 flex flex-wrap gap-1.5">
                {doc.items.map((slot) => {
                  const isOpen = slot.status === "OPEN";
                  const label = slot.display_time_ist
                    ? slot.display_time_ist.replace(" 2026,", "")
                    : slot.starts_at;
                  return (
                    <button
                      key={slot.slot_id}
                      type="button"
                      disabled={!isOpen || busyFallback}
                      onClick={() =>
                        void submitPresetOrTextTurn(
                          `Book an appointment with ${doc.doctor_name} (${doc.department}) at ${slot.time_12h || label} (${slot.slot_id}).`
                        )
                      }
                      title={
                        isOpen
                          ? `Click to book ${slot.slot_id} with ${doc.doctor_name}`
                          : `${slot.slot_id} already booked`
                      }
                      className={`min-h-[32px] rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                        isOpen
                          ? "border-[#A6F4C5] bg-[#ECFDF3] text-[#1B7F4B] hover:bg-[#D1FAE5]"
                          : "cursor-not-allowed border-[#D0D5DD] bg-[#F2F4F7] text-[#667085] line-through"
                      }`}
                    >
                      {label} · {isOpen ? "OPEN" : "BOOKED"}
                    </button>
                  );
                })}
              </div>
            </article>
          ))}
          {groupedDoctors.length === 0 && (
            <p className="col-span-full py-4 text-center text-sm text-[#475467]">
              Loading hospital doctors &amp; IST time slots from PostgreSQL...
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
