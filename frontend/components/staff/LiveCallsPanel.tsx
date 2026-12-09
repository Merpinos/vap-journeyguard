"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, ClipboardList, History, PhoneCall, ShieldAlert, ShieldCheck, UserRound } from "lucide-react";
import type { LiveCall } from "../../lib/types";

interface LiveCallsPanelProps {
  calls: LiveCall[];
  onOpenJourney?: (journeyId: string) => void;
}

/** Where the call came in: the web call page (/call), the phone line, or the staff console. */
function channelOf(sessionId: string): string | null {
  if (sessionId.startsWith("web-")) return "Web call";
  if (sessionId.startsWith("phone-")) return "Phone line";
  return null;
}

const OUTCOME_STYLE: Record<string, string> = {
  CONFIRMED: "bg-[#ECFDF3] text-[#1B7F4B]",
  MOVED: "bg-[#ECFDF3] text-[#1B7F4B]",
  REGISTERED: "bg-[#ECFDF3] text-[#1B7F4B]",
  VERIFIED: "bg-[#ECFDF3] text-[#1B7F4B]",
  PENDING: "bg-[#FFFAEB] text-[#B54708]",
  SAVED: "bg-[#ECFDF3] text-[#1B7F4B]",
  QUEUED: "bg-[#EEF4FF] text-[#3538CD]",
  READY: "bg-[#ECFDF3] text-[#1B7F4B]",
  OFFER_ISSUED: "bg-[#ECFDF3] text-[#1B7F4B]",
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

function CallRow({ call, onOpenJourney }: { call: LiveCall; onOpenJourney?: (id: string) => void }) {
  const [open, setOpen] = useState(Boolean(call.escalation || call.handoff));
  const intake = Object.entries(call.extracted.intake ?? {});
  const last = call.turns[call.turns.length - 1];
  const details = [
    call.extracted.department && `Dept: ${call.extracted.department}`,
    call.extracted.doctor && `Doctor: ${call.extracted.doctor}`,
    call.extracted.preferred_time && `Wants: ${call.extracted.preferred_time}`,
  ].filter(Boolean) as string[];

  return (
    <div className={`p-4 ${call.escalation ? "bg-[#FEF2F2]" : ""}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-start gap-3 text-left focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
      >
        {open ? (
          <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-[#475467]" aria-hidden />
        ) : (
          <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-[#475467]" aria-hidden />
        )}
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold ${
                call.status === "ACTIVE" ? "bg-[#ECFDF3] text-[#1B7F4B]" : "bg-[#F2F4F7] text-[#475467]"
              }`}
            >
              {call.status === "ACTIVE" && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#1B7F4B]" />}
              {call.status === "ACTIVE" ? "Live" : "Ended"}
            </span>
            <p className="text-sm font-bold text-[#0A2540]">{call.caller_name || "Unidentified caller"}</p>
            {channelOf(call.session_id) && (
              <span className="inline-flex items-center gap-1 rounded-md bg-[#EEF4FF] px-2 py-0.5 text-xs font-semibold text-[#3538CD]">
                <PhoneCall className="h-3 w-3" aria-hidden /> {channelOf(call.session_id)}
              </span>
            )}
            {call.identity_verified ? (
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#1B7F4B]">
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden /> Verified
              </span>
            ) : (
              <span className="text-xs font-semibold text-[#667085]">Not verified</span>
            )}
            {call.intent && (
              <span className="rounded-md bg-[#F3F8FD] px-2 py-0.5 text-xs font-semibold text-[#123A6B]">
                {call.intent}
              </span>
            )}
            <span className="text-xs text-[#667085]">
              {LANGUAGE_LABEL[call.language || ""] || call.language} · {call.turn_count} turns · {timeAgo(call.last_activity_at)}
            </span>
          </div>

          {call.escalation && (
            <p className="flex items-center gap-1.5 text-sm font-semibold text-[#B42318]">
              <ShieldAlert className="h-4 w-4" aria-hidden />
              Escalated: {call.escalation.reason}
              <span className="font-normal text-[#B42318]/80">
                ({call.escalation.source === "safety_rule" ? "red-flag rule" : "agent handoff"})
              </span>
            </p>
          )}
          {call.handoff && (
            <p className="flex items-center gap-1.5 text-sm font-semibold text-[#3538CD]">
              <UserRound className="h-4 w-4" aria-hidden />
              Handed to front desk: {call.handoff.reason}
            </p>
          )}
          {call.extracted.recalled && (
            <p className="flex items-center gap-1.5 text-xs text-[#475467]">
              <History className="h-3.5 w-3.5" aria-hidden />
              Remembered from last call: {call.extracted.recalled}
            </p>
          )}
          {call.extracted.appointment && (
            <p className="text-sm font-semibold text-[#1B7F4B]">Booked: {call.extracted.appointment}</p>
          )}
          {details.length > 0 && <p className="text-xs text-[#475467]">{details.join(" · ")}</p>}
          {intake.length > 0 && (
            <p className="flex flex-wrap items-center gap-1.5 text-xs text-[#344054]">
              <ClipboardList className="h-3.5 w-3.5 text-[#475467]" aria-hidden />
              <span className="font-semibold">Intake:</span>
              {intake.map(([k, v]) => (
                <span key={k}>
                  {INTAKE_LABELS[k] || k}: {v}
                </span>
              ))}
            </p>
          )}
          {!open && last && (
            <p className="truncate text-xs text-[#475467]">
              <span className="font-semibold">Caller:</span> {last.caller}
            </p>
          )}
        </div>
      </button>

      {open && (
        <div className="mt-3 space-y-3 pl-7">
          <ol className="space-y-3">
            {call.turns.map((t, i) => (
              <li key={`${t.at}-${i}`} className="space-y-1 text-sm">
                <p className="text-[#0A2540]">
                  <span className="font-semibold">Caller:</span> {t.caller}
                </p>
                <p className="text-[#344054]">
                  <span className="font-semibold">Vaani:</span> {t.reply}
                </p>
                {(t.tools.length > 0 || t.sources.length > 0) && (
                  <div className="flex flex-wrap gap-1.5">
                    {t.tools.map((tool, j) => (
                      <span
                        key={`${tool.name}-${j}`}
                        className={`rounded px-1.5 py-0.5 font-mono text-[11px] ${
                          OUTCOME_STYLE[tool.outcome] ||
                          (tool.outcome === "done" ? "bg-[#F2F4F7] text-[#344054]" : "bg-[#FFFAEB] text-[#B54708]")
                        }`}
                      >
                        {toolLabel(tool.name)}
                        {tool.outcome !== "done" ? ` → ${tool.outcome}` : ""}
                      </span>
                    ))}
                    {t.sources.map((src) => (
                      <span key={src} className="rounded bg-[#EDF5FD] px-1.5 py-0.5 font-mono text-[11px] text-[#1D6FB8]">
                        source: {src}
                      </span>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ol>
          {call.handoff?.summary && (
            <p className="rounded-lg border border-[#C7D7FE] bg-[#EEF4FF] p-3 text-xs text-[#344054]">
              <span className="font-semibold">Handoff summary for staff:</span> {call.handoff.summary}
            </p>
          )}
          {(call.notifications ?? []).length > 0 && (
            <div className="rounded-lg border border-[#E4E7EC] bg-[#F9FAFB] p-3">
              <p className="mb-1 text-xs font-bold uppercase tracking-wide text-[#475467]">Notifications (mock outbox)</p>
              <ul className="space-y-1">
                {call.notifications.map((n) => (
                  <li key={`${n.channel}-${n.at}`} className="text-xs text-[#344054]">
                    <span className="font-semibold">
                      {n.channel} → {n.to}:
                    </span>{" "}
                    {n.text} <span className="text-[#667085]">({n.status})</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {call.journey_id && onOpenJourney && (
            <button
              type="button"
              onClick={() => onOpenJourney(call.journey_id as string)}
              className="min-h-[36px] rounded-lg border border-[#D0D5DD] bg-white px-3 text-sm font-semibold text-[#0A2540] hover:bg-[#F3F8FD] focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
            >
              Open journey {call.journey_code || ""}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function LiveCallsPanel({ calls, onOpenJourney }: LiveCallsPanelProps) {
  const active = calls.filter((c) => c.status === "ACTIVE").length;
  return (
    <section className="overflow-hidden rounded-xl border border-[#D0D5DD] bg-white shadow-sm">
      <header className="flex items-center justify-between border-b border-[#E4E7EC] px-5 py-4">
        <h2 className="flex items-center gap-2 text-lg font-bold text-[#0A2540]">
          <PhoneCall className="h-5 w-5 text-[#1D6FB8]" aria-hidden /> Live Calls
        </h2>
        <span className="text-xs font-semibold text-[#475467]">
          {active} live · {calls.length} recent
        </span>
      </header>
      {calls.length === 0 ? (
        <p className="p-5 text-sm text-[#475467]">
          No calls yet. Calls handled by the AI receptionist appear here as they happen, with the transcript, the
          actions it took and any escalation.
        </p>
      ) : (
        <div className="max-h-[560px] divide-y divide-[#E4E7EC] overflow-y-auto">
          {calls.map((c) => (
            <CallRow key={c.session_id} call={c} onOpenJourney={onOpenJourney} />
          ))}
        </div>
      )}
    </section>
  );
}
