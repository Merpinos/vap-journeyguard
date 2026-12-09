"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, ClipboardList, History, PhoneCall, ShieldAlert, ShieldCheck, UserRound } from "lucide-react";
import type { LiveCall, StaffHandoff } from "../../lib/types";
import { CallBackLink, waited } from "./HandoffsPanel";

interface LiveCallsPanelProps {
  calls: LiveCall[];
  /** Callers waiting for a person: a call handed to the front desk shows its call-back action on its card. */
  handoffs?: StaffHandoff[];
  onOpenJourney?: (journeyId: string) => void;
}

/** Where the call came in: the web call page (/call), the phone line, or the staff console. */
function channelOf(sessionId: string): string | null {
  if (sessionId.startsWith("web-")) return "Web call";
  if (sessionId.startsWith("phone-")) return "Phone line";
  return null;
}

const OUTCOME_STYLE: Record<string, string> = {
  CONFIRMED: "bg-success-surface text-success",
  MOVED: "bg-success-surface text-success",
  REGISTERED: "bg-success-surface text-success",
  VERIFIED: "bg-success-surface text-success",
  PENDING: "bg-warning-surface text-warning",
  SAVED: "bg-success-surface text-success",
  QUEUED: "bg-care-surface text-care",
  READY: "bg-success-surface text-success",
  OFFER_ISSUED: "bg-success-surface text-success",
};

export const INTAKE_LABELS: Record<string, string> = {
  visit_reason: "Reason",
  existing_conditions: "Conditions",
  allergies: "Allergies",
  current_medications: "Medicines",
  insurance: "Insurance",
  assistance_needs: "Assistance",
};

const LANGUAGE_LABEL: Record<string, string> = { en: "English", hi: "Hindi", hinglish: "Hinglish" };

function toolLabel(name: string): string {
  return name.replace(/_/g, " ");
}

function timeAgo(iso: string): string {
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function CallRow({
  call,
  waiting,
  onOpenJourney,
}: {
  call: LiveCall;
  waiting?: StaffHandoff;
  onOpenJourney?: (id: string) => void;
}) {
  const [open, setOpen] = useState(Boolean(call.escalation || call.handoff));
  const intake = Object.entries(call.extracted.intake ?? {});
  const last = call.turns[call.turns.length - 1];
  const details = [
    call.extracted.department && `Dept: ${call.extracted.department}`,
    call.extracted.doctor && `Doctor: ${call.extracted.doctor}`,
    call.extracted.preferred_time && `Wants: ${call.extracted.preferred_time}`,
  ].filter(Boolean) as string[];

  return (
    <div className={`p-4 ${call.escalation ? "bg-danger-surface" : ""}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-start gap-3 text-left focus-visible:outline-2 focus-visible:outline-cobalt"
      >
        {open ? (
          <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-muted" aria-hidden />
        ) : (
          <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-muted" aria-hidden />
        )}
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold ${
                call.status === "ACTIVE" ? "bg-action-surface text-action-ink" : "bg-surface-2 text-muted"
              }`}
            >
              {call.status === "ACTIVE" && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-vermilion" />}
              {call.status === "ACTIVE" ? "Live" : "Ended"}
            </span>
            <p className="text-sm font-bold text-brand-900">{call.caller_name || "Unidentified caller"}</p>
            {channelOf(call.session_id) && (
              <span className="inline-flex items-center gap-1 rounded-md bg-care-surface px-2 py-0.5 text-xs font-semibold text-care">
                <PhoneCall className="h-3 w-3" aria-hidden /> {channelOf(call.session_id)}
              </span>
            )}
            {call.identity_verified ? (
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-success">
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden /> Verified
              </span>
            ) : (
              <span className="text-xs font-semibold text-subtle">Not verified</span>
            )}
            {call.intent && (
              <span className="rounded-md bg-canvas px-2 py-0.5 text-xs font-semibold text-brand-800">
                {call.intent}
              </span>
            )}
            <span className="text-xs text-subtle">
              {LANGUAGE_LABEL[call.language || ""] || call.language} · {call.turn_count} turns · {timeAgo(call.last_activity_at)}
            </span>
          </div>

          {call.escalation && (
            <p className="flex items-center gap-1.5 text-sm font-semibold text-danger">
              <ShieldAlert className="h-4 w-4" aria-hidden />
              Escalated: {call.escalation.reason}
              <span className="font-normal text-danger/80">
                ({call.escalation.source === "safety_rule" ? "red-flag rule" : "agent handoff"})
              </span>
            </p>
          )}
          {call.handoff && (
            <p className="flex items-center gap-1.5 text-sm font-semibold text-care">
              <UserRound className="h-4 w-4" aria-hidden />
              Handed to front desk: {call.handoff.reason}
            </p>
          )}
          {call.extracted.recalled && (
            <p className="flex items-center gap-1.5 text-xs text-muted">
              <History className="h-3.5 w-3.5" aria-hidden />
              Remembered from last call: {call.extracted.recalled}
            </p>
          )}
          {call.extracted.appointment && (
            <p className="text-sm font-semibold text-success">Booked: {call.extracted.appointment}</p>
          )}
          {details.length > 0 && <p className="text-xs text-muted">{details.join(" · ")}</p>}
          {intake.length > 0 && (
            <p className="flex flex-wrap items-center gap-1.5 text-xs text-ink-2">
              <ClipboardList className="h-3.5 w-3.5 text-muted" aria-hidden />
              <span className="font-semibold">Intake:</span>
              {intake.map(([k, v]) => (
                <span key={k}>
                  {INTAKE_LABELS[k] || k}: {v}
                </span>
              ))}
            </p>
          )}
          {!open && last && (
            <p className="truncate text-xs text-muted">
              <span className="font-semibold">Caller:</span> {last.caller}
            </p>
          )}
        </div>
      </button>

      {waiting && (
        <div className="mt-2 flex flex-wrap items-center gap-3 pl-7">
          {waiting.callback_phone ? (
            <CallBackLink phone={waiting.callback_phone} />
          ) : (
            <span className="text-sm font-semibold text-ink-2">No call-back number given</span>
          )}
          <span className="text-xs text-muted">Waiting {waited(waiting.waiting_s)} for the front desk</span>
        </div>
      )}

      {open && (
        <div className="mt-3 space-y-3 pl-7">
          <ol className="space-y-3">
            {call.turns.map((t, i) => (
              <li key={`${t.at}-${i}`} className="space-y-1 text-sm">
                <p className="text-brand-900">
                  <span className="font-semibold">Caller:</span> {t.caller}
                </p>
                <p className="text-ink-2">
                  <span className="font-semibold">Vaani:</span> {t.reply}
                </p>
                {(t.tools.length > 0 || t.sources.length > 0) && (
                  <div className="flex flex-wrap gap-1.5">
                    {t.tools.map((tool, j) => (
                      <span
                        key={`${tool.name}-${j}`}
                        className={`rounded px-1.5 py-0.5 font-mono text-[11px] ${
                          OUTCOME_STYLE[tool.outcome] ||
                          (tool.outcome === "done" ? "bg-surface-2 text-ink-2" : "bg-warning-surface text-warning")
                        }`}
                      >
                        {toolLabel(tool.name)}
                        {tool.outcome !== "done" ? ` → ${tool.outcome}` : ""}
                      </span>
                    ))}
                    {t.sources.map((src) => (
                      <span key={src} className="rounded bg-info-surface px-1.5 py-0.5 font-mono text-[11px] text-info">
                        source: {src}
                      </span>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ol>
          {call.handoff?.summary && (
            <p className="rounded-lg border border-care-border bg-care-surface p-3 text-xs text-ink-2">
              <span className="font-semibold">Handoff summary for staff:</span> {call.handoff.summary}
            </p>
          )}
          {(call.notifications ?? []).length > 0 && (
            <div className="rounded-lg border border-line-soft bg-surface-3 p-3">
              <p className="mb-1 text-xs font-bold uppercase tracking-wide text-muted">Notifications (mock outbox)</p>
              <ul className="space-y-1">
                {call.notifications.map((n) => (
                  <li key={`${n.channel}-${n.at}`} className="text-xs text-ink-2">
                    <span className="font-semibold">
                      {n.channel} → {n.to}:
                    </span>{" "}
                    {n.text} <span className="text-subtle">({n.status})</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {call.journey_id && onOpenJourney && (
            <button
              type="button"
              onClick={() => onOpenJourney(call.journey_id as string)}
              className="min-h-[36px] rounded-lg border border-line bg-card px-3 text-sm font-semibold text-brand-900 hover:bg-canvas focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              Open journey {call.journey_code || ""}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function LiveCallsPanel({ calls, handoffs = [], onOpenJourney }: LiveCallsPanelProps) {
  const active = calls.filter((c) => c.status === "ACTIVE").length;
  return (
    <section className="overflow-hidden rounded-xl border border-line bg-card shadow-sm">
      <header className="flex items-center justify-between border-b border-line-soft px-5 py-4">
        <h2 className="flex items-center gap-2 text-lg font-bold text-brand-900">
          <PhoneCall className="h-5 w-5 text-cobalt" aria-hidden /> Live Calls
        </h2>
        <span className="text-xs font-semibold text-muted">
          {active} live · {calls.length} recent
        </span>
      </header>
      {calls.length === 0 ? (
        <p className="p-5 text-sm text-muted">
          No calls yet. Calls handled by the AI receptionist appear here as they happen, with the transcript, the
          actions it took and any escalation.
        </p>
      ) : (
        <div className="max-h-[560px] divide-y divide-line-soft overflow-y-auto">
          {calls.map((c) => (
            <CallRow
              key={c.session_id}
              call={c}
              waiting={c.handoff ? handoffs.find((h) => h.handoff_id === c.handoff?.handoff_id) : undefined}
              onOpenJourney={onOpenJourney}
            />
          ))}
        </div>
      )}
    </section>
  );
}
