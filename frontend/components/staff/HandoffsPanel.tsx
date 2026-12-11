"use client";

import { useState } from "react";
import { BellRing, CheckCircle2, Phone, UserRound } from "lucide-react";
import type { StaffHandoff } from "../../lib/types";

interface HandoffsPanelProps {
  handoffs: StaffHandoff[];
  busyId: string | null;
  onResolve: (handoffId: string, note: string) => void;
  onOpenJourney?: (journeyId: string) => void;
  /** Sends one test push to the desk phone and returns what happened. */
  onTestDeskPhone?: () => Promise<string>;
}

const REASON_LABEL: Record<StaffHandoff["reason"], string> = {
  CALLER_REQUEST: "Asked for a person",
  CALLER_UPSET: "Caller upset",
  CALLER_CONFUSED: "Caller confused",
  AGENT_CANNOT_HELP: "AI could not help",
  VERIFICATION_FAILED: "Could not verify",
};

export function waited(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  return `${Math.round(seconds / 3600)} h`;
}

function prettyPhone(e164: string): string {
  return /^\+91\d{10}$/.test(e164) ? `+91 ${e164.slice(3, 8)} ${e164.slice(8)}` : e164;
}

/** Rings the caller from this device: a desk phone, or a computer that hands tel: links to a phone. */
export function CallBackLink({ phone }: { phone: string }) {
  return (
    <a
      href={`tel:${phone}`}
      className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg bg-cobalt px-3 text-sm font-semibold text-white hover:bg-cobalt-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
    >
      <Phone className="h-4 w-4" aria-hidden /> Call back {prettyPhone(phone)}
    </a>
  );
}

function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
}

function unfinished(req: Record<string, string> | null): string | null {
  if (!req) return null;
  const parts = [req.intent, req.department, req.doctor, req.preferred_time].filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}

/** Non-urgent callers the AI receptionist passed to the front desk (emergencies use the red banner). */
export function HandoffsPanel({ handoffs, busyId, onResolve, onOpenJourney, onTestDeskPhone }: HandoffsPanelProps) {
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [testing, setTesting] = useState(false);
  const [deskMessage, setDeskMessage] = useState<string | null>(null);

  const testDeskPhone = async () => {
    if (!onTestDeskPhone) return;
    setTesting(true);
    try {
      setDeskMessage(await onTestDeskPhone());
    } catch (err) {
      setDeskMessage(err instanceof Error ? err.message : "The test alert could not be sent");
    } finally {
      setTesting(false);
    }
  };

  return (
    <section className="overflow-hidden rounded-lg border border-line bg-card shadow-sm">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft px-5 py-4">
        <h2 className="flex items-center gap-2 text-lg font-bold text-brand-900">
          <UserRound className="h-5 w-5 text-care" aria-hidden /> Callers waiting for a person
        </h2>
        <div className="flex items-center gap-3">
          {onTestDeskPhone && (
            <button
              type="button"
              onClick={testDeskPhone}
              disabled={testing}
              className="inline-flex min-h-[32px] items-center gap-1.5 rounded-lg border border-line bg-card px-2.5 text-xs font-semibold text-brand-900 hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <BellRing className="h-3.5 w-3.5" aria-hidden /> {testing ? "Sending…" : "Test desk phone"}
            </button>
          )}
          <span className="text-xs font-semibold text-muted">{handoffs.length} waiting</span>
        </div>
      </header>
      {deskMessage && (
        <p role="status" className="border-b border-line-soft bg-surface-3 px-5 py-2 text-xs text-muted">
          {deskMessage}
        </p>
      )}
      {handoffs.length === 0 ? (
        <p className="p-5 text-sm text-muted">
          No one is waiting. When a caller asks for a person, or is upset or confused, the receptionist queues them
          here with a summary so they do not have to repeat themselves.
        </p>
      ) : (
        <ul className="divide-y divide-line-soft">
          {handoffs.map((h) => {
            const note = notes[h.handoff_id] ?? "";
            const pending = unfinished(h.unfinished_request);
            return (
              <li key={h.handoff_id} className="space-y-2 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-bold text-brand-900">{h.caller_name || "Unidentified caller"}</p>
                  <span className="rounded-md bg-care-surface px-2 py-0.5 text-xs font-semibold text-care">
                    {REASON_LABEL[h.reason] || h.reason}
                  </span>
                  <span className="text-xs text-subtle">
                    {h.journey_code} · waiting {waited(h.waiting_s)}
                  </span>
                </div>
                {h.summary && <p className="text-sm text-ink-2">{h.summary}</p>}
                {(h.callback_phone || h.desk_alert) && (
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    {h.callback_phone && <CallBackLink phone={h.callback_phone} />}
                    {h.desk_alert && (
                      <span
                        className={`font-semibold ${h.desk_alert.status === "SENT" ? "text-success" : "text-danger"}`}
                      >
                        {h.desk_alert.status === "SENT"
                          ? `Desk phone alerted at ${clock(h.desk_alert.at)}`
                          : "Desk phone alert failed: call back from here"}
                      </span>
                    )}
                  </div>
                )}
                {pending && (
                  <p className="text-xs text-muted">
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
                    className="min-h-[36px] min-w-[220px] flex-1 rounded-lg border border-line px-3 text-sm"
                  />
                  <button
                    type="button"
                    disabled={!note.trim() || busyId === h.handoff_id}
                    onClick={() => onResolve(h.handoff_id, note.trim())}
                    className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg bg-action px-3 text-sm font-semibold text-white hover:bg-action-hover disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
                  >
                    <CheckCircle2 className="h-4 w-4" aria-hidden /> Spoke to caller
                  </button>
                  {onOpenJourney && (
                    <button
                      type="button"
                      onClick={() => onOpenJourney(h.journey_id)}
                      className="min-h-[36px] rounded-lg border border-line bg-card px-3 text-sm font-semibold text-brand-900 hover:bg-canvas focus-visible:outline-2 focus-visible:outline-cobalt"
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
