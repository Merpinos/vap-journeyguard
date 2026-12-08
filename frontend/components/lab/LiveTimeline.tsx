"use client";

import { Bot, Cpu, Hospital, ShieldAlert, User, Wrench } from "lucide-react";
import type { DbSnapshot } from "@/lib/types";

const ACTOR_ICON: Record<string, typeof Cpu> = {
  PATIENT: User,
  VOICE_AGENT: Bot,
  ENGINE: Cpu,
  WORKER: Wrench,
  STAFF: ShieldAlert,
  SIMULATOR: Wrench,
  SYSTEM: Hospital,
};

const FAULT_EVENTS = new Set([
  "CALL_DROPPED",
  "HOSPITAL_CALL_FAILED",
  "HOSPITAL_CALL_AMBIGUOUS",
  "FAULT_INJECTED",
  "ESCALATION_RAISED",
  "DUPLICATE_REQUEST_BLOCKED",
]);

export function LiveTimeline({ events }: { events: DbSnapshot["events"] }) {
  return (
    <section
      aria-label="Live Audit Timeline"
      aria-live="polite"
      className="flex h-full flex-col rounded-xl border border-[#D0D5DD] bg-white p-4 shadow-xs"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold text-[#0A2540]">Live Event Timeline</h2>
        <span className="font-mono-code tabular-nums text-xs text-[#475467]">
          {events.length} event(s)
        </span>
      </div>

      {events.length === 0 ? (
        <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-[#D0D5DD] bg-[#F3F8FD] p-6 text-center text-sm text-[#475467]">
          Start a simulation run and inject a fault to see append-only audit events in real time.
        </div>
      ) : (
        <ol className="space-y-2.5 overflow-y-auto pr-1 max-h-[640px]">
          {events.map((ev) => {
            const Icon = ACTOR_ICON[ev.actor_type] || Cpu;
            const isFault = FAULT_EVENTS.has(ev.event_type);
            return (
              <li
                key={ev.seq}
                className={`rounded-lg border p-3 text-sm ${
                  isFault
                    ? "border-[#FECACA] bg-[#FEF2F2]"
                    : "border-[#E4E7EC] bg-[#F3F8FD]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-white text-[#123A6B] shadow-2xs">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </span>
                    <span className="font-mono-code text-xs font-semibold text-[#0A2540]">
                      #{ev.seq} · {ev.event_type}
                    </span>
                  </div>
                  <span className="font-mono-code tabular-nums text-[11px] text-[#475467]">
                    {ev.created_at.slice(11, 19)}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-xs text-[#475467]">
                  <span>
                    Actor: <strong>{ev.actor_type}</strong> · Source: <strong>{ev.source}</strong>
                  </span>
                  {ev.to_state && (
                    <span className="font-mono-code rounded bg-white px-1.5 py-0.5 text-[11px] font-semibold text-[#123A6B]">
                      {ev.from_state ? `${ev.from_state} → ` : ""}
                      {ev.to_state}
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
