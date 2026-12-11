"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bot, CalendarCheck2, Clock, Gauge, Headset, PhoneIncoming, Table2, UserCheck } from "lucide-react";

import { CallsOverTime, hourLabel, OutcomeRing, PeakHours, RankedBars, SERIES } from "@/components/console/charts";
import { Card, ErrorNote, Kpi, PageHeader, Segmented, Skeleton } from "@/components/console/ui";
import { consoleApi, pct } from "@/lib/console";

type Range = "today" | "7d" | "30d";

export default function AnalyticsPage() {
  const [range, setRange] = useState<Range>("7d");
  const [withEval, setWithEval] = useState(true);
  const [table, setTable] = useState(false);
  const q = useQuery({ queryKey: ["console", "analytics", range, withEval], queryFn: () => consoleApi.analytics(range, withEval) });
  const s = q.data;

  return (
    <div>
      <PageHeader
        eyebrow="Performance"
        title="Analytics"
        description="How the AI receptionist is doing, computed from every saved call."
        actions={
          <>
            <label className="flex items-center gap-2 text-xs text-muted">
              <input type="checkbox" checked={withEval} onChange={(e) => setWithEval(e.target.checked)} className="h-4 w-4 accent-brand-900" />
              Include evaluation runs
            </label>
            <Segmented
              label="Period"
              value={range}
              onChange={setRange}
              options={[
                { value: "today", label: "Day" },
                { value: "7d", label: "Week" },
                { value: "30d", label: "Month" },
              ]}
            />
          </>
        }
      />
      <p className="-mt-3 mb-5 text-xs text-subtle">
        Evaluation runs are scripted test callers talking to the real receptionist. Untick the box to see only real calls.
      </p>
      <ErrorNote error={q.error} />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {s ? (
          <>
            <Kpi label="Total calls" value={s.total_calls} icon={PhoneIncoming} hint={s.channels.map((c) => `${c.calls} ${c.name.toLowerCase()}`).join(" · ") || "No calls"} />
            <Kpi label="AI resolution rate" value={pct(s.ai_resolution_rate)} icon={Bot} hint="Finished with no person needed" />
            <Kpi label="Human takeover rate" value={pct(s.human_rate)} icon={Headset} tone="action" hint="Callback or safety escalation" />
            <Kpi label="Booking conversion" value={pct(s.booking.conversion)} icon={CalendarCheck2} tone="cobalt" hint={`${s.booking.booked} of ${s.booking.attempted} booking calls`} />
            <Kpi label="Avg call duration" value={s.avg_duration_s !== null ? `${Math.floor(s.avg_duration_s / 60)}m ${s.avg_duration_s % 60}s` : "—"} icon={Clock} hint={`${s.avg_turns ?? "—"} turns per call`} />
            <Kpi label="Median AI response" value={s.response_ms.median ? `${(s.response_ms.median / 1000).toFixed(1)}s` : "—"} icon={Gauge} tone="warning" hint={s.response_ms.p90 ? `p90 ${(s.response_ms.p90 / 1000).toFixed(1)}s` : undefined} />
            <Kpi label="Callers verified" value={pct(s.verified_rate)} icon={UserCheck} hint="Name and registered mobile matched" />
            <Kpi label="Peak hour" value={s.peak_hour !== null ? hourLabel(s.peak_hour) : "—"} icon={PhoneIncoming} tone="brand" hint="Busiest hour, IST" />
          </>
        ) : (
          Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-[118px] rounded-2xl" />)
        )}
      </div>

      <div className="mt-5 grid gap-5 xl:grid-cols-3">
        <Card
          className="xl:col-span-2"
          title="Call volume"
          subtitle="Who finished each call"
          action={
            <button type="button" onClick={() => setTable((t) => !t)} aria-pressed={table} className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs font-semibold text-cobalt hover:bg-cobalt-surface">
              <Table2 className="h-3.5 w-3.5" aria-hidden="true" /> {table ? "Chart" : "Table"}
            </button>
          }
        >
          {!s ? (
            <Skeleton className="h-[260px]" />
          ) : table ? (
            <div className="max-h-[280px] overflow-y-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-subtle">
                    <th className="py-1.5">{range === "today" ? "Hour" : "Day"}</th>
                    <th className="py-1.5 text-right">{SERIES.ai.label}</th>
                    <th className="py-1.5 text-right">{SERIES.person.label}</th>
                    <th className="py-1.5 text-right">Total</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line-soft tabular-nums">
                  {s.series.map((r) => (
                    <tr key={r.label}>
                      <td className="py-1.5 text-ink-2">{r.label}</td>
                      <td className="py-1.5 text-right">{r.ai}</td>
                      <td className="py-1.5 text-right">{r.person}</td>
                      <td className="py-1.5 text-right font-semibold">{r.calls}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <CallsOverTime data={s.series} height={260} />
          )}
        </Card>
        <Card title="AI vs human" subtitle="How calls ended">
          {s ? <OutcomeRing outcomes={s.outcomes} total={s.total_calls} /> : <Skeleton className="h-[170px]" />}
        </Card>
      </div>

      <div className="mt-5 grid gap-5 lg:grid-cols-2 xl:grid-cols-4">
        <Card className="xl:col-span-2" title="Peak calling hours" subtitle="Calls by hour, IST">
          {s ? <PeakHours hourly={s.hourly} peak={s.peak_hour} height={220} /> : <Skeleton className="h-[220px]" />}
        </Card>
        <Card title="Most common enquiries">{s ? <RankedBars data={s.intents} total={s.total_calls} /> : <Skeleton className="h-[220px]" />}</Card>
        <Card title="Languages spoken">
          {s ? <RankedBars data={s.languages} total={s.total_calls} color="#1f4fb5" /> : <Skeleton className="h-[120px]" />}
          {s && (
            <div className="mt-6">
              <p className="mb-3 text-xs font-semibold text-subtle">Channels</p>
              <RankedBars data={s.channels} total={s.total_calls} color="#0f4a2e" />
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
