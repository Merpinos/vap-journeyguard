"use client";

import { useEffect, useRef, useState } from "react";
import { Siren } from "lucide-react";
import type { EscalationItem } from "../../lib/types";

function formatUnfinishedRequest(val: EscalationItem["unfinished_request"]): string {
  if (!val) return "Pending clinical triage";
  if (typeof val === "string") return val.trim() || "Pending clinical triage";
  if (typeof val === "object") {
    const parts: string[] = [];
    for (const [k, v] of Object.entries(val)) {
      if (v === null || v === undefined || v === "") continue;
      if (k === "doctor_id") parts.push(`Doctor ${String(v)}`);
      else if (k === "slot_id") parts.push(`Slot ${String(v)}`);
      else if (k === "department") parts.push(String(v));
      else parts.push(`${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`);
    }
    return parts.length > 0 ? parts.join(" · ") : "Pending clinical triage";
  }
  return String(val);
}

interface UrgentAlertBannerProps {
  escalations: EscalationItem[];
  onAcknowledge: (escalationId: string) => Promise<void> | void;
  onHandoffComplete: (escalationId: string) => Promise<void> | void;
  onResolve: (
    escalationId: string,
    resolution: "RESUME" | "CLOSE" | "CANCEL_JOURNEY",
    note: string
  ) => Promise<void> | void;
  busyId?: string | null;
}

export function UrgentAlertBanner({
  escalations,
  onAcknowledge,
  onHandoffComplete,
  onResolve,
  busyId,
}: UrgentAlertBannerProps) {
  const bannerRef = useRef<HTMLElement | null>(null);
  const lastFocusedId = useRef<string | null>(null);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [resolveNote, setResolveNote] = useState("");
  const [closingId, setClosingId] = useState<string | null>(null);

  const primary = escalations[0] || null;

  useEffect(() => {
    if (!primary) return;
    if (lastFocusedId.current !== primary.escalation_id) {
      lastFocusedId.current = primary.escalation_id;
      bannerRef.current?.focus();
    }
  }, [primary]);

  useEffect(() => {
    if (!primary) return;
    const timer = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [primary]);

  if (!primary) return null;

  const deadlineMs = primary.ack_deadline_at ? new Date(primary.ack_deadline_at).getTime() : nowMs;
  const remainingSec = Math.max(0, Math.floor((deadlineMs - nowMs) / 1000));
  const mins = String(Math.floor(remainingSec / 60)).padStart(2, "0");
  const secs = String(remainingSec % 60).padStart(2, "0");
  const isBusy = busyId === primary.escalation_id;
  const canAck = ["OPEN", "NOTIFIED", "FALLBACK_TRIGGERED", "UNRESOLVED_ALERT"].includes(
    primary.status
  );
  const canHandoff = [
    "OPEN",
    "NOTIFIED",
    "ACKNOWLEDGED",
    "FALLBACK_TRIGGERED",
    "UNRESOLVED_ALERT",
  ].includes(primary.status);

  return (
    <section
      ref={bannerRef}
      tabIndex={-1}
      role="alert"
      aria-label="Urgent patient escalation"
      className="flex flex-col justify-between gap-4 rounded-xl border border-danger/40 bg-danger-surface p-5 shadow-sm focus:outline-2 focus:outline-danger xl:flex-row xl:items-center"
    >
      <div className="flex items-start gap-4">
        <span className="shrink-0 rounded-full bg-danger p-3 text-white">
          <Siren className="h-5 w-5" aria-hidden="true" />
        </span>
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-bold text-danger">
              Urgent Escalation · {primary.urgency}
            </h2>
            <span className="rounded-full bg-danger px-2.5 py-0.5 text-xs font-semibold text-white">
              {primary.status}
            </span>
            <span className="rounded-full border border-line bg-card px-2.5 py-0.5 font-mono text-xs font-semibold text-brand-900">
              {primary.risk_source}
            </span>
          </div>

          <p className="text-sm text-ink">
            <strong>Summary:</strong>{" "}
            {primary.concern_summary || "Safety signal reported during patient call."}
          </p>

          <p className="text-xs text-muted">
            Unfinished request: {formatUnfinishedRequest(primary.unfinished_request)} · SLA
            countdown:{" "}
            <span className="font-mono font-semibold tabular-nums text-danger">
              {mins}:{secs}
            </span>
            {escalations.length > 1 && ` (+${escalations.length - 1} more open)`}
          </p>
        </div>
      </div>

      <div className="flex flex-col items-stretch gap-2 shrink-0 sm:flex-row sm:flex-wrap sm:items-center">
        {canAck && (
          <button
            type="button"
            disabled={isBusy}
            onClick={() => void onAcknowledge(primary.escalation_id)}
            className="min-h-[44px] rounded-lg bg-danger px-4 py-2 text-sm font-semibold text-white hover:opacity-95 disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-danger"
          >
            Acknowledge
          </button>
        )}
        {canHandoff && (
          <button
            type="button"
            disabled={isBusy}
            onClick={() => void onHandoffComplete(primary.escalation_id)}
            className="min-h-[44px] rounded-lg border border-line bg-card px-4 py-2 text-sm font-semibold text-brand-900 hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            Handoff complete
          </button>
        )}
        <button
          type="button"
          disabled={isBusy}
          onClick={() => void onResolve(primary.escalation_id, "RESUME", "Clinical staff cleared resume")}
          className="min-h-[44px] rounded-lg border border-line bg-card px-4 py-2 text-sm font-semibold text-brand-900 hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          Resume
        </button>
        <button
          type="button"
          disabled={isBusy}
          onClick={() =>
            setClosingId((prev) =>
              prev === primary.escalation_id ? null : primary.escalation_id
            )
          }
          className="min-h-[44px] rounded-lg border border-danger/40 bg-card px-4 py-2 text-sm font-semibold text-danger hover:bg-danger-surface disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-danger"
        >
          Close (note required)
        </button>
      </div>

      {closingId === primary.escalation_id && (
        <div className="flex w-full flex-wrap items-center gap-2 border-t border-danger/20 pt-3">
          <label htmlFor="resolve-note-input" className="sr-only">
            Resolution note
          </label>
          <input
            id="resolve-note-input"
            type="text"
            value={resolveNote}
            onChange={(e) => setResolveNote(e.target.value)}
            placeholder="Enter staff resolution note..."
            className="min-h-[40px] flex-1 rounded-lg border border-line bg-card px-3 text-sm"
          />
          <button
            type="button"
            disabled={!resolveNote.trim() || isBusy}
            onClick={() => {
              void onResolve(primary.escalation_id, "CLOSE", resolveNote.trim());
              setResolveNote("");
              setClosingId(null);
            }}
            className="min-h-[40px] rounded-lg bg-cobalt px-4 text-sm font-semibold text-white hover:bg-cobalt-hover disabled:opacity-40"
          >
            Confirm Close
          </button>
        </div>
      )}
    </section>
  );
}
