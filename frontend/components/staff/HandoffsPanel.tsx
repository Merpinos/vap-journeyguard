"use client";

import { useState } from "react";
import { CheckCircle2, UserRound } from "lucide-react";
import type { StaffHandoff } from "../../lib/types";

interface HandoffsPanelProps {
  handoffs: StaffHandoff[];
  busyId: string | null;
  onResolve: (handoffId: string, note: string) => void;
  onOpenJourney?: (journeyId: string) => void;
}

const REASON_LABEL: Record<StaffHandoff["reason"], string> = {
  CALLER_REQUEST: "Asked for a person",
  CALLER_UPSET: "Caller upset",
  CALLER_CONFUSED: "Caller confused",
  AGENT_CANNOT_HELP: "AI could not help",
  VERIFICATION_FAILED: "Could not verify",
};

function waited(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  return `${Math.round(seconds / 3600)} h`;
}

function unfinished(req: Record<string, string> | null): string | null {
  if (!req) return null;
  const parts = [req.intent, req.department, req.doctor, req.preferred_time].filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}

/** Non-urgent callers the AI receptionist passed to the front desk (emergencies use the red banner). */
export function HandoffsPanel({ handoffs, busyId, onResolve, onOpenJourney }: HandoffsPanelProps) {
  const [notes, setNotes] = useState<Record<string, string>>({});

  return (
    <section className="overflow-hidden rounded-xl border border-[#D0D5DD] bg-white shadow-sm">
      <header className="flex items-center justify-between border-b border-[#E4E7EC] px-5 py-4">
        <h2 className="flex items-center gap-2 text-lg font-bold text-[#0A2540]">
          <UserRound className="h-5 w-5 text-[#3538CD]" aria-hidden /> Callers waiting for a person
        </h2>
        <span className="text-xs font-semibold text-[#475467]">{handoffs.length} waiting</span>
      </header>
      {handoffs.length === 0 ? (
        <p className="p-5 text-sm text-[#475467]">
          No one is waiting. When a caller asks for a person, or is upset or confused, the receptionist queues them
          here with a summary so they do not have to repeat themselves.
        </p>
      ) : (
        <ul className="divide-y divide-[#E4E7EC]">
          {handoffs.map((h) => {
            const note = notes[h.handoff_id] ?? "";
            const pending = unfinished(h.unfinished_request);
            return (
              <li key={h.handoff_id} className="space-y-2 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-bold text-[#0A2540]">{h.caller_name || "Unidentified caller"}</p>
                  <span className="rounded-md bg-[#EEF4FF] px-2 py-0.5 text-xs font-semibold text-[#3538CD]">
                    {REASON_LABEL[h.reason] || h.reason}
                  </span>
                  <span className="text-xs text-[#667085]">
                    {h.journey_code} · waiting {waited(h.waiting_s)}
                  </span>
                </div>
                {h.summary && <p className="text-sm text-[#344054]">{h.summary}</p>}
                {pending && (
                  <p className="text-xs text-[#475467]">
                    <span className="font-semibold">Unfinished request:</span> {pending}
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-2">
                  <label htmlFor={`handoff-note-${h.handoff_id}`} className="sr-only">
                    Note for {h.caller_name || "caller"}
                  </label>
                  <input
                    id={`handoff-note-${h.handoff_id}`}
                    value={note}
                    onChange={(e) => setNotes((prev) => ({ ...prev, [h.handoff_id]: e.target.value }))}
                    placeholder="What was done (required)"
                    className="min-h-[36px] min-w-[220px] flex-1 rounded-lg border border-[#D0D5DD] px-3 text-sm"
                  />
                  <button
                    type="button"
                    disabled={!note.trim() || busyId === h.handoff_id}
                    onClick={() => onResolve(h.handoff_id, note.trim())}
                    className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg bg-[#1B7F4B] px-3 text-sm font-semibold text-white hover:bg-[#166A3F] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
                  >
                    <CheckCircle2 className="h-4 w-4" aria-hidden /> Spoke to caller
                  </button>
                  {onOpenJourney && (
                    <button
                      type="button"
                      onClick={() => onOpenJourney(h.journey_id)}
                      className="min-h-[36px] rounded-lg border border-[#D0D5DD] bg-white px-3 text-sm font-semibold text-[#0A2540] hover:bg-[#F3F8FD] focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
                    >
                      Open journey
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
