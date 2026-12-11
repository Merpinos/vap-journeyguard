"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Clock4, ListOrdered, Stethoscope } from "lucide-react";

import { Badge, Card, DoctorAvatar, EmptyState, ErrorNote, PageHeader, Skeleton } from "@/components/console/ui";
import { addDays, consoleApi, istDate, istDay, istTime, QueueEntry } from "@/lib/console";

const STAGE: Record<QueueEntry["stage"], { label: string; tone: "success" | "action" | "warning" | "neutral" }> = {
  IN_CONSULTATION: { label: "With doctor", tone: "action" },
  WAITING: { label: "Waiting", tone: "neutral" },
  DUE: { label: "Slot passed · not checked in", tone: "warning" },
  SEEN: { label: "Seen", tone: "success" },
};

export default function QueuePage() {
  const today = istDay();
  const [day, setDay] = useState(today);
  const queue = useQuery({ queryKey: ["console", "queue", day], queryFn: () => consoleApi.queue(day), refetchInterval: 30000 });
  const queues = queue.data?.queues ?? [];
  const totals = queues.reduce(
    (t, q) => ({ booked: t.booked + q.items.length, waiting: t.waiting + q.waiting, seen: t.seen + q.seen, now: t.now + (q.now_serving ? 1 : 0) }),
    { booked: 0, waiting: 0, seen: 0, now: 0 }
  );

  return (
    <div>
      <PageHeader
        eyebrow="OPD flow"
        title="Patient Queue"
        description="Today's confirmed patients for each doctor, in slot order. Who is with the doctor follows the slot clock; a visit marked complete moves a patient to Seen."
        actions={
          <div className="flex gap-1" role="radiogroup" aria-label="Day">
            {[0, 1, 2].map((n) => {
              const d = addDays(today, n);
              return (
                <button
                  key={d}
                  type="button"
                  role="radio"
                  aria-checked={day === d}
                  onClick={() => setDay(d)}
                  className={`min-h-[36px] rounded-lg border px-3 text-xs font-semibold ${day === d ? "border-brand-900 bg-brand-900 text-white" : "border-line text-ink-2 hover:bg-surface-3"}`}
                >
                  {n === 0 ? "Today" : n === 1 ? "Tomorrow" : istDate(`${d}T12:00:00+05:30`, { weekday: "short", day: "numeric" })}
                </button>
              );
            })}
          </div>
        }
      />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        {[
          ["Booked", totals.booked],
          ["With a doctor now", totals.now],
          ["Waiting", totals.waiting],
          ["Seen", totals.seen],
        ].map(([k, v]) => (
          <div key={String(k)} className="rounded-2xl border border-line bg-card px-4 py-3">
            <p className="text-xs text-muted">{k}</p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-ink">{queue.isLoading ? "…" : v}</p>
          </div>
        ))}
      </div>
      <ErrorNote error={queue.error} />
      {queue.isLoading ? (
        <Skeleton className="h-[400px]" />
      ) : totals.booked === 0 ? (
        <Card>
          <EmptyState icon={ListOrdered} title={`No confirmed patients ${day === today ? "today" : "that day"}`}>
            When Vaani or the desk books someone for this day, they join their doctor&apos;s queue here.
          </EmptyState>
        </Card>
      ) : (
        <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
          {queues
            .filter((q) => q.items.length)
            .map((q) => (
              <Card
                key={q.doctor_id}
                title={
                  <span className="flex items-center gap-3">
                    <DoctorAvatar doctorId={q.doctor_id} name={q.name} size={40} />
                    <span>
                      <span className="block">{q.name}</span>
                      <span className="block text-xs font-normal text-muted">{q.department}</span>
                    </span>
                  </span>
                }
                action={<Badge tone="brand">{q.waiting} waiting</Badge>}
                bodyClassName="p-2"
              >
                {q.now_serving && (
                  <div className="m-2 rounded-xl bg-action-surface px-3 py-2.5">
                    <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-action-ink">
                      <Stethoscope className="h-3.5 w-3.5" aria-hidden="true" /> Now serving
                    </p>
                    <p className="mt-0.5 text-sm font-semibold text-ink">{q.now_serving.patient_name}</p>
                  </div>
                )}
                <ol>
                  {q.items.map((it) => (
                    <li key={it.request_id} className="flex items-center gap-3 rounded-xl px-3 py-2.5">
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-surface-2 text-xs font-bold tabular-nums text-ink-2">
                        {it.stage === "SEEN" ? <CheckCircle2 className="h-4 w-4 text-success" aria-label="Seen" /> : it.position ?? "·"}
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold text-ink">{it.patient_name ?? it.patient_id}</p>
                        <p className="flex items-center gap-1 text-xs text-muted">
                          <Clock4 className="h-3 w-3" aria-hidden="true" />
                          {istTime(it.starts_at)}
                          {it.stage === "WAITING" && it.wait_minutes !== undefined ? ` · in ${it.wait_minutes} min` : ""}
                        </p>
                      </div>
                      <Badge tone={STAGE[it.stage].tone}>{STAGE[it.stage].label}</Badge>
                    </li>
                  ))}
                </ol>
              </Card>
            ))}
        </div>
      )}
    </div>
  );
}
