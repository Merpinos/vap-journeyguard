"use client";

import { Headset, X } from "lucide-react";
import Link from "next/link";
import type { AuditEventItem, JourneySummary } from "../../lib/types";
import { StatusChip } from "../ui/StatusChip";

interface JourneyDrawerProps {
  journey: JourneySummary | null;
  events: AuditEventItem[];
  onClose?: () => void;
  onTakeover: (journeyId: string) => Promise<void> | void;
  takingOver?: boolean;
}

export function JourneyDrawer({
  journey,
  events,
  onClose,
  onTakeover,
  takingOver = false,
}: JourneyDrawerProps) {
  if (!journey) {
    return (
      <aside
        aria-label="Journey inspection drawer"
        className="rounded-xl border border-line bg-card p-5 text-sm text-muted shadow-sm"
      >
        Select an active journey to inspect its verified state, timeline, and staff controls.
      </aside>
    );
  }

  return (
    <aside
      aria-label="Journey inspection drawer"
      className="space-y-4 rounded-xl border border-line bg-card p-5 shadow-md"
    >
      <header className="flex items-start justify-between gap-2 border-b border-line-soft pb-3">
        <div>
          <p className="font-mono text-xs text-muted">
            {journey.journey_code} · {journey.patient_id}
          </p>
          <h2 className="text-lg font-bold text-brand-900">Journey Details</h2>
        </div>
        {onClose && (
          <button
            type="button"
            aria-label="Close journey drawer"
            onClick={onClose}
            className="flex h-10 w-10 items-center justify-center rounded-lg border border-line text-muted hover:text-brand-900 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
      </header>

      <div className="space-y-2.5 text-sm">
        <div className="flex items-center justify-between gap-2">
          <span className="text-muted">Current State</span>
          <StatusChip state={journey.state} />
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-muted">Last Verified</span>
          <span className="font-mono text-xs font-semibold text-brand-900">
            {journey.last_verified_state}
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-muted">Human Needed</span>
          <span className="font-semibold text-brand-900">
            {journey.needs_human ? "Yes" : "No"}
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-muted">Passport</span>
          <Link
            href={`/journey/${journey.journey_code}`}
            className="text-xs font-semibold text-cobalt underline hover:text-brand-900"
          >
            Open Patient Passport
          </Link>
        </div>
      </div>

      <div className="border-t border-line-soft pt-3">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">
          Recent Audit Events
        </h3>
        <ul className="mt-2 max-h-56 space-y-2 overflow-y-auto text-xs">
          {events.map((ev) => (
            <li key={ev.event_id} className="rounded-lg bg-canvas p-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono font-semibold text-brand-900">{ev.event_type}</span>
                <span className="font-mono text-[11px] text-muted">#{ev.seq}</span>
              </div>
              {(ev.from_state || ev.to_state) && (
                <p className="mt-0.5 font-mono text-[11px] text-muted">
                  {ev.from_state || "-"} -&gt; {ev.to_state || "-"}
                </p>
              )}
            </li>
          ))}
          {events.length === 0 && <li className="text-muted">No events loaded yet.</li>}
        </ul>
      </div>

      <div className="border-t border-line-soft pt-3">
        <button
          type="button"
          disabled={takingOver}
          onClick={() => void onTakeover(journey.journey_id)}
          className="flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg bg-action px-4 py-2 text-sm font-semibold text-white hover:bg-action-hover disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <Headset className="h-4 w-4" aria-hidden="true" />
          <span>{takingOver ? "Taking over..." : "Take over"}</span>
        </button>
      </div>
    </aside>
  );
}
