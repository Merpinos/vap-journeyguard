"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import {
  Bot,
  CheckCircle2,
  Clock3,
  Headset,
  Languages,
  Lightbulb,
  PhoneCall,
  PhoneForwarded,
  PhoneOff,
  Play,
  Siren,
  Sparkles,
  Target,
  UserRound,
} from "lucide-react";

import { Badge, buttonClass, Card, EmptyState, ErrorNote, Modal, Monogram, PageHeader, SimulatedTag, Skeleton, useToast } from "@/components/console/ui";
import { VoiceField, VoiceMode } from "@/components/console/VoiceField";
import { jgApi } from "@/lib/api";
import {
  CALLER_KIND_LABEL,
  callerKind,
  channelOf,
  durationSeconds,
  languageOf,
  suggestions,
  summarise,
  toolLabel,
} from "@/lib/callInsight";
import { CallAction, clock, consoleApi, istTime } from "@/lib/console";
import type { LiveCall } from "@/lib/types";

/** The scripted demo caller's lines. Vaani's replies are generated live by the real AI receptionist. */
const DEMO_SCRIPT = [
  "Hello, I want to book an appointment with a cardiologist.",
  "No, this is my first visit.",
  "My name is Kavya Menon.",
];

const ACTIONS: Array<{ action: CallAction; label: string; icon: typeof Headset; style: string; confirm?: string }> = [
  { action: "takeover", label: "Take Over Call", icon: Headset, style: buttonClass.primary },
  { action: "transfer", label: "Transfer to Receptionist", icon: PhoneForwarded, style: buttonClass.cobalt },
  {
    action: "escalate",
    label: "Escalate to Nurse",
    icon: Siren,
    style: buttonClass.secondary,
    confirm: "The nurse on duty is alerted at once and asked to call this caller back. Vaani tells the caller, and reminds them to dial 108 in an emergency.",
  },
  {
    action: "end",
    label: "End Call",
    icon: PhoneOff,
    style: buttonClass.danger,
    confirm: "The caller hears that the front desk has ended the call, and the line closes.",
  },
];

const ACTION_DONE: Record<CallAction, string> = {
  takeover: "You have the call. Ring the caller back now.",
  transfer: "Transferred: the caller is in Callers waiting for a call back.",
  escalate: "Nurse on duty alerted. The escalation is in the Escalation Centre.",
  end: "Call ended.",
};

function useNow(intervalMs = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

function aiMode(call: LiveCall | undefined, now: number, thinking: boolean): VoiceMode {
  if (!call || call.status !== "ACTIVE") return "idle";
  if (thinking) return "processing";
  const last = new Date(call.last_activity_at).getTime();
  return now - last < 6000 ? "speaking" : "listening";
}

const MODE_LABEL: Record<VoiceMode, string> = {
  idle: "Idle",
  listening: "Listening",
  speaking: "Speaking",
  processing: "Processing",
};

export default function LiveCallsPage() {
  return (
    <Suspense fallback={<Skeleton className="h-[70vh]" />}>
      <LiveCalls />
    </Suspense>
  );
}

function LiveCalls() {
  const params = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const now = useNow();
  const calls = useQuery({ queryKey: ["live-calls"], queryFn: consoleApi.liveCalls, refetchInterval: 5000 });
  const items = useMemo(() => {
    const list = calls.data?.items ?? [];
    return [...list].sort((a, b) =>
      a.status === b.status ? (a.last_activity_at < b.last_activity_at ? 1 : -1) : a.status === "ACTIVE" ? -1 : 1
    );
  }, [calls.data]);
  const selectedId = params.get("call") ?? items[0]?.session_id ?? null;
  const selected = items.find((c) => c.session_id === selectedId);
  const select = (sid: string) => router.replace(`/journeyguard/calls?call=${encodeURIComponent(sid)}`, { scroll: false });

  const demo = useDemoCaller((sid) => {
    void qc.invalidateQueries({ queryKey: ["live-calls"] });
    select(sid);
  });

  const live = items.filter((c) => c.status === "ACTIVE").length;

  return (
    <div>
      <PageHeader
        eyebrow="Monitoring"
        title="Live Calls"
        description="Every call Vaani is taking, as it happens: who is calling, what they need and what she has done. Step in at any moment."
        actions={
          <>
            <Badge tone={live ? "action" : "neutral"} dot>
              {live} live now
            </Badge>
            <button
              type="button"
              className={buttonClass.secondary}
              disabled={demo.running}
              onClick={() =>
                demo.start().catch((e: unknown) =>
                  toast({ tone: "error", title: "Demo call stopped", body: e instanceof Error ? e.message : undefined })
                )
              }
            >
              <Play className="h-4 w-4" aria-hidden="true" />
              {demo.running ? "Demo call running…" : "Start demo call"}
            </button>
          </>
        }
      />
      {demo.running && (
        <p className="mb-4 flex flex-wrap items-center gap-2 text-xs text-muted">
          <SimulatedTag>Scripted demo caller</SimulatedTag>
          The caller&apos;s lines are scripted; every reply is generated live by the real AI receptionist.
        </p>
      )}
      <ErrorNote error={calls.error} />

      <div className="grid gap-5 xl:grid-cols-[300px_minmax(0,1fr)_340px]">
        <Card title="Calls" subtitle="Last 24 hours" bodyClassName="p-2">
          {calls.isLoading ? (
            <div className="space-y-2 p-2">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-16" />
              ))}
            </div>
          ) : items.length === 0 ? (
            <EmptyState icon={PhoneCall} title="No calls yet today">
              Calls appear here the moment Vaani answers. Try the demo call, or open the web call page.
            </EmptyState>
          ) : (
            <ul className="max-h-[70vh] space-y-1 overflow-y-auto" aria-label="Calls">
              {items.map((c) => (
                <li key={c.session_id}>
                  <CallRow call={c} now={now} active={c.session_id === selectedId} onSelect={() => select(c.session_id)} />
                </li>
              ))}
            </ul>
          )}
        </Card>

        {selected ? (
          <CallDetail call={selected} now={now} thinking={demo.thinking && demo.sessionId === selected.session_id} />
        ) : (
          <Card className="xl:col-span-2">
            <EmptyState icon={Headset} title="Select a call">
              Pick a call to see the live transcript, Vaani&apos;s summary and the controls.
            </EmptyState>
          </Card>
        )}
      </div>
    </div>
  );
}

function CallRow({ call, now, active, onSelect }: { call: LiveCall; now: number; active: boolean; onSelect: () => void }) {
  const live = call.status === "ACTIVE";
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-current={active ? "true" : undefined}
      className={`flex w-full items-start gap-3 rounded-xl px-3 py-3 text-left transition focus-visible:outline-2 focus-visible:outline-cobalt ${
        active ? "bg-brand-100" : "hover:bg-surface-3"
      }`}
    >
      <span className="relative">
        <Monogram name={call.caller_name ?? "?"} size={36} tone={live ? "brand" : "bone"} />
        {live && <span aria-hidden="true" className="absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-card bg-vermilion" />}
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center justify-between gap-2">
          <span className="truncate text-sm font-semibold text-ink">{call.caller_name || "Unidentified caller"}</span>
          <span className="shrink-0 text-[11px] tabular-nums text-subtle">{clock(durationSeconds(call, now))}</span>
        </span>
        <span className="mt-0.5 block truncate text-xs text-muted">{call.intent ?? "General enquiry"}</span>
        <span className="mt-1.5 flex flex-wrap gap-1">
          {live ? <Badge tone="action" dot>Live</Badge> : <Badge>Ended {istTime(call.ended_at ?? call.last_activity_at)}</Badge>}
          {call.escalation && <Badge tone="danger">Escalated</Badge>}
          {call.handoff && !call.escalation && <Badge tone="info">Needs a person</Badge>}
        </span>
      </span>
    </button>
  );
}

function CallDetail({ call, now, thinking }: { call: LiveCall; now: number; thinking: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState<CallAction | null>(null);
  const [confirming, setConfirming] = useState<CallAction | null>(null);
  const transcriptRef = useRef<HTMLDivElement | null>(null);
  const live = call.status === "ACTIVE";
  const mode = aiMode(call, now, thinking);
  const kind = callerKind(call);
  const taken = call.staff_actions?.[call.staff_actions.length - 1];

  useEffect(() => {
    const el = transcriptRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [call.turns.length]);

  const run = useCallback(
    async (action: CallAction) => {
      setConfirming(null);
      setBusy(action);
      try {
        const res = await consoleApi.controlCall(call.session_id, action);
        toast({
          tone: "success",
          title: ACTION_DONE[action],
          body: res.caller_told ? `The caller heard: “${res.message}”` : "The caller is no longer on the line, so nothing was played to them.",
        });
        void qc.invalidateQueries({ queryKey: ["live-calls"] });
        void qc.invalidateQueries({ queryKey: ["escalations"] });
        void qc.invalidateQueries({ queryKey: ["handoffs"] });
      } catch (e) {
        toast({ tone: "error", title: "That did not go through", body: e instanceof Error ? e.message : undefined });
      } finally {
        setBusy(null);
      }
    },
    [call.session_id, qc, toast]
  );

  const confirmSpec = ACTIONS.find((a) => a.action === confirming);

  return (
    <>
      <div className="min-w-0 space-y-5">
        {/* Caller profile and the live voice */}
        <section className="overflow-hidden rounded-2xl border border-line bg-card shadow-[0_1px_2px_rgba(27,36,32,0.05)]">
          <div className="flex flex-wrap items-center gap-4 p-5">
            <Monogram name={call.caller_name ?? "?"} size={52} />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-lg font-semibold text-ink">{call.caller_name || "Unidentified caller"}</h2>
                <Badge tone={kind === "returning" ? "success" : kind === "new" ? "info" : "warning"}>{CALLER_KIND_LABEL[kind]}</Badge>
                {call.identity_verified && (
                  <Badge tone="success">
                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" /> Verified
                  </Badge>
                )}
              </div>
              <dl className="mt-1.5 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted">
                <div className="flex gap-1">
                  <dt>Patient ID</dt>
                  <dd className="font-semibold text-ink">{call.patient_id ?? "—"}</dd>
                </div>
                <div className="flex gap-1">
                  <dt>Journey</dt>
                  <dd className="font-semibold text-ink">{call.journey_code ?? "—"}</dd>
                </div>
                <div className="flex gap-1">
                  <dt>Phone</dt>
                  <dd className="font-semibold text-ink">{call.identity_verified ? "Verified on file" : "Not shared yet"}</dd>
                </div>
                <div className="flex gap-1">
                  <dt>Channel</dt>
                  <dd className="font-semibold text-ink">{channelOf(call.session_id)}</dd>
                </div>
              </dl>
            </div>
            <div className="text-right">
              <p className="text-2xl font-bold tabular-nums text-ink">{clock(durationSeconds(call, now))}</p>
              <p className="text-xs text-subtle">{live ? "on the line" : `ended ${istTime(call.ended_at ?? call.last_activity_at)}`}</p>
            </div>
          </div>
          <div className="relative h-36 bg-brand-950">
            <VoiceField mode={mode} label={`Vaani is ${MODE_LABEL[mode].toLowerCase()}`} />
            <div className="absolute left-4 top-3 flex items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-2.5 py-1 text-[11px] font-semibold text-white">
                <Bot className="h-3.5 w-3.5" aria-hidden="true" /> Vaani · {live ? MODE_LABEL[mode] : "Call ended"}
              </span>
              <span className="rounded-full bg-white/10 px-2.5 py-1 text-[11px] font-semibold text-brand-200">{languageOf(call)}</span>
            </div>
            {taken && (
              <span className="absolute right-4 top-3 rounded-full bg-vermilion px-2.5 py-1 text-[11px] font-semibold text-white">
                Front desk: {taken.action === "takeover" ? "took over" : taken.action === "end" ? "ended" : `${taken.action}d`}
              </span>
            )}
          </div>
        </section>

        {/* Transcript */}
        <Card title="Live transcript" subtitle="Phone numbers are hidden from the transcript" bodyClassName="p-0">
          <div ref={transcriptRef} className="max-h-[46vh] space-y-4 overflow-y-auto p-5" aria-live="polite">
            {call.turns.length === 0 && <p className="text-sm text-muted">Waiting for the caller to speak…</p>}
            <AnimatePresence initial={false}>
              {call.turns.map((t, i) => (
                <motion.div key={`${t.at}-${i}`} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-3">
                  {t.caller && (
                    <div className="flex items-end gap-2">
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-surface-2 text-muted">
                        <UserRound className="h-3.5 w-3.5" aria-hidden="true" />
                      </span>
                      <div className="max-w-[80%]">
                        <p className="rounded-2xl rounded-bl-md bg-surface-2 px-4 py-2.5 text-sm text-ink">{t.caller}</p>
                        <p className="mt-1 pl-1 text-[11px] text-subtle">Caller · {istTime(t.at)}</p>
                      </div>
                    </div>
                  )}
                  {t.reply && (
                    <div className="flex items-end justify-end gap-2">
                      <div className="max-w-[80%] text-right">
                        <p className="rounded-2xl rounded-br-md bg-brand-900 px-4 py-2.5 text-left text-sm text-white">{t.reply}</p>
                        <div className="mt-1 flex flex-wrap items-center justify-end gap-1 pr-1">
                          {t.tools.map((tool, k) => (
                            <span key={k} className="rounded-full border border-line bg-card px-2 py-0.5 text-[10px] font-semibold text-ink-2">
                              {toolLabel(tool.name)}
                              {tool.outcome && tool.outcome !== "done" ? ` · ${tool.outcome.toLowerCase().replace(/_/g, " ")}` : ""}
                            </span>
                          ))}
                          {t.safety && <Badge tone="danger">Safety rule: {t.safety}</Badge>}
                          <span className="text-[11px] text-subtle">
                            Vaani · {istTime(t.at)}
                            {t.latency_ms ? ` · ${(t.latency_ms / 1000).toFixed(1)}s` : ""}
                          </span>
                        </div>
                      </div>
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-vermilion text-white">
                        <Bot className="h-3.5 w-3.5" aria-hidden="true" />
                      </span>
                    </div>
                  )}
                </motion.div>
              ))}
            </AnimatePresence>
            {thinking && (
              <p className="flex items-center justify-end gap-2 text-xs text-muted">
                <span className="inline-flex gap-1" aria-hidden="true">
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-brand-500" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-brand-500 [animation-delay:120ms]" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-brand-500 [animation-delay:240ms]" />
                </span>
                Vaani is thinking
              </p>
            )}
          </div>
        </Card>
      </div>

      {/* Insight and controls */}
      <div className="space-y-5">
        <Card title="Controls" subtitle={live ? "The caller is told what happens next" : "This call has ended"}>
          <div className="grid gap-2">
            {ACTIONS.map(({ action, label, icon: Icon, style, confirm }) => (
              <button
                key={action}
                type="button"
                className={`${style} w-full justify-start`}
                disabled={!live || busy !== null}
                onClick={() => (confirm ? setConfirming(action) : void run(action))}
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
                {busy === action ? "Working…" : label}
              </button>
            ))}
          </div>
          <p className="mt-3 text-[11px] leading-relaxed text-subtle">
            A browser call cannot be joined directly, so taking over or transferring stops Vaani and the desk rings the caller back.
          </p>
        </Card>

        <Card title="AI summary" action={<Sparkles className="h-4 w-4 text-action-ink" aria-hidden="true" />}>
          <p className="text-sm leading-relaxed text-ink-2">{summarise(call)}</p>
          <dl className="mt-4 grid grid-cols-2 gap-3 text-xs">
            <Fact icon={Target} label="Intent" value={call.intent ?? "General enquiry"} />
            <Fact icon={Languages} label="Language" value={languageOf(call)} />
            <Fact icon={Clock3} label="Turns" value={String(call.turn_count)} />
            <Fact icon={Bot} label="AI status" value={live ? MODE_LABEL[mode] : "Ended"} />
          </dl>
          {call.extracted?.appointment && (
            <p className="mt-4 rounded-xl border border-success-border bg-success-surface px-3 py-2 text-xs font-semibold text-success">
              Booked: {call.extracted.appointment}
            </p>
          )}
        </Card>

        <Card title="Suggested next actions" action={<Lightbulb className="h-4 w-4 text-warning" aria-hidden="true" />}>
          <ul className="space-y-2.5">
            {suggestions(call).map((s, i) => (
              <li key={i} className="flex gap-2.5 text-sm text-ink-2">
                <span
                  aria-hidden="true"
                  className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                    s.tone === "danger" ? "bg-danger" : s.tone === "care" ? "bg-cobalt" : s.tone === "action" ? "bg-vermilion" : "bg-brand-500"
                  }`}
                />
                {s.text}
              </li>
            ))}
          </ul>
          <p className="mt-3 text-[11px] text-subtle">Vaani never diagnoses. Escalations follow fixed safety rules and a clinician decides.</p>
        </Card>
      </div>

      <Modal open={!!confirmSpec} title={confirmSpec ? `${confirmSpec.label}?` : ""} onClose={() => setConfirming(null)}>
        <p className="text-sm text-ink-2">{confirmSpec?.confirm}</p>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" className={buttonClass.secondary} onClick={() => setConfirming(null)}>
            Keep Vaani on the call
          </button>
          {confirmSpec && (
            <button type="button" className={confirmSpec.action === "end" ? buttonClass.danger : buttonClass.primary} onClick={() => void run(confirmSpec.action)}>
              {confirmSpec.label}
            </button>
          )}
        </div>
      </Modal>
    </>
  );
}

function Fact({ icon: Icon, label, value }: { icon: typeof Bot; label: string; value: string }) {
  return (
    <div className="rounded-xl bg-surface-3 p-3">
      <dt className="flex items-center gap-1.5 text-subtle">
        <Icon className="h-3.5 w-3.5" aria-hidden="true" />
        {label}
      </dt>
      <dd className="mt-1 font-semibold text-ink">{value}</dd>
    </div>
  );
}

/** Plays the scripted caller lines to the real receptionist, one after another, waiting for each reply. */
function useDemoCaller(onStarted: (sessionId: string) => void) {
  const [running, setRunning] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const cancelled = useRef(false);
  useEffect(() => () => void (cancelled.current = true), []);

  const start = async () => {
    const sid = `demo-${Math.random().toString(36).slice(2, 10)}`;
    setSessionId(sid);
    setRunning(true);
    cancelled.current = false;
    try {
      for (let i = 0; i < DEMO_SCRIPT.length && !cancelled.current; i += 1) {
        setThinking(true);
        await jgApi.sendVoiceTurn({ utterance: DEMO_SCRIPT[i], session_id: sid, language_hint: "en", synthesize_audio: false });
        setThinking(false);
        onStarted(sid);
        await new Promise((r) => setTimeout(r, 2600));
      }
    } finally {
      setThinking(false);
      setRunning(false);
    }
  };
  return { running, thinking, sessionId, start };
}
