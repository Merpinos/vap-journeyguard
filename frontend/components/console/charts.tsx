"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { CallAnalytics, NamedCount } from "@/lib/console";

/** Validated categorical order (white surface, colour-blind safe): AI handled (royal), needed a person (gold),
 * emergency escalation (burgundy). */
export const SERIES = {
  ai: { color: "#2b5797", label: "Handled by AI" },
  person: { color: "#b3893c", label: "Needed a person" },
  emergency: { color: "#a93645", label: "Emergency escalation" },
};
const SURFACE = "#ffffff";
const GRID = "#e4e8ef";
const AXIS = { fontSize: 11, fill: "#5a6578" };

function Legend({ items }: { items: Array<{ color: string; label: string }> }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      {items.map((i) => (
        <li key={i.label} className="flex items-center gap-1.5">
          <span aria-hidden="true" className="h-2.5 w-2.5 rounded-sm" style={{ background: i.color }} />
          {i.label}
        </li>
      ))}
    </ul>
  );
}

function TipBox({ title, rows }: { title: string; rows: Array<{ color?: string; label: string; value: string | number }> }) {
  return (
    <div className="rounded-lg border border-line bg-card px-3 py-2 text-xs shadow-lg">
      <p className="mb-1 font-semibold text-ink">{title}</p>
      {rows.map((r) => (
        <p key={r.label} className="flex items-center gap-2 text-muted">
          {r.color && <span aria-hidden="true" className="h-2 w-2 rounded-sm" style={{ background: r.color }} />}
          <span className="flex-1">{r.label}</span>
          <span className="font-semibold tabular-nums text-ink">{r.value}</span>
        </p>
      ))}
    </div>
  );
}

function seriesLabel(label: string, daily: boolean): string {
  if (!daily) return label;
  return new Date(`${label}T12:00:00+05:30`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

/** Calls per day (or hour), split by who finished them. */
export function CallsOverTime({ data, height = 220 }: { data: CallAnalytics["series"]; height?: number }) {
  const daily = data.length > 0 && data[0].label.includes("-");
  const rows = data.map((d) => ({ ...d, name: seriesLabel(d.label, daily) }));
  return (
    <figure>
      <Legend items={[SERIES.ai, SERIES.person]} />
      <div style={{ height }} className="mt-3">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} barCategoryGap="28%" margin={{ top: 4, right: 4, bottom: 0, left: -18 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="name" tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} interval="preserveStartEnd" minTickGap={12} />
            <YAxis allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} />
            <Tooltip
              cursor={{ fill: "rgba(21,59,112,0.06)" }}
              content={({ active, payload, label }) =>
                active && payload?.length ? (
                  <TipBox
                    title={String(label)}
                    rows={[
                      { color: SERIES.ai.color, label: SERIES.ai.label, value: Number(payload[0]?.payload?.ai ?? 0) },
                      { color: SERIES.person.color, label: SERIES.person.label, value: Number(payload[0]?.payload?.person ?? 0) },
                    ]}
                  />
                ) : null
              }
            />
            <Bar dataKey="ai" stackId="calls" fill={SERIES.ai.color} stroke={SURFACE} strokeWidth={2} />
            <Bar dataKey="person" stackId="calls" fill={SERIES.person.color} stroke={SURFACE} strokeWidth={2} radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="sr-only">
        {rows.map((r) => `${r.name}: ${r.ai} by AI, ${r.person} needed a person`).join("; ")}
      </figcaption>
    </figure>
  );
}

/** Who finished the calls: a ring with the AI share as the headline. */
export function OutcomeRing({ outcomes, total }: { outcomes: CallAnalytics["outcomes"]; total: number }) {
  const rows = [
    { key: "ai", value: outcomes.AI_RESOLVED, ...SERIES.ai },
    { key: "person", value: outcomes.HANDOFF, ...SERIES.person },
    { key: "emergency", value: outcomes.EMERGENCY, ...SERIES.emergency },
  ];
  const share = total ? Math.round((outcomes.AI_RESOLVED / total) * 100) : 0;
  return (
    <figure className="flex flex-col items-center gap-4 sm:flex-row">
      <div className="relative h-[168px] w-[168px] shrink-0">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={total ? rows : [{ key: "none", value: 1, color: GRID, label: "No calls" }]}
              dataKey="value"
              nameKey="label"
              innerRadius={58}
              outerRadius={80}
              startAngle={90}
              endAngle={-270}
              stroke={SURFACE}
              strokeWidth={2}
              isAnimationActive
            >
              {(total ? rows : [{ color: GRID }]).map((r, i) => (
                <Cell key={i} fill={r.color} />
              ))}
            </Pie>
            {total > 0 && (
              <Tooltip
                content={({ active, payload }) =>
                  active && payload?.length ? (
                    <TipBox
                      title={String(payload[0].name)}
                      rows={[{ label: "Calls", value: `${payload[0].value} (${Math.round((Number(payload[0].value) / total) * 100)}%)` }]}
                    />
                  ) : null
                }
              />
            )}
          </PieChart>
        </ResponsiveContainer>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
          <span className="text-2xl font-bold tabular-nums text-ink">{total ? `${share}%` : "—"}</span>
          <span className="text-[11px] text-subtle">by AI alone</span>
        </div>
      </div>
      <ul className="w-full space-y-2 text-sm">
        {rows.map((r) => (
          <li key={r.key} className="flex items-center gap-2">
            <span aria-hidden="true" className="h-2.5 w-2.5 rounded-sm" style={{ background: r.color }} />
            <span className="flex-1 text-muted">{r.label}</span>
            <span className="font-semibold tabular-nums text-ink">{r.value}</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

/** Calls by hour of the day (IST); the busiest hour is named. */
export function PeakHours({ hourly, peak, height = 180 }: { hourly: CallAnalytics["hourly"]; peak: number | null; height?: number }) {
  const rows = hourly.filter((h) => h.hour >= 7 && h.hour <= 21).map((h) => ({ ...h, name: hourLabel(h.hour) }));
  return (
    <figure>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} barCategoryGap="22%" margin={{ top: 8, right: 4, bottom: 0, left: -18 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="name" tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} interval={1} />
            <YAxis allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} />
            <Tooltip
              cursor={{ fill: "rgba(21,59,112,0.06)" }}
              content={({ active, payload }) =>
                active && payload?.length ? (
                  <TipBox title={`${payload[0].payload.name} – ${hourLabel(payload[0].payload.hour + 1)}`} rows={[{ label: "Calls", value: Number(payload[0].value) }]} />
                ) : null
              }
            />
            <Bar dataKey="calls" radius={[4, 4, 0, 0]}>
              {rows.map((r) => (
                <Cell key={r.hour} fill={r.hour === peak ? "#153b70" : "#7089b4"} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-2 text-xs text-muted">
        {peak !== null ? (
          <>
            Busiest hour: <span className="font-semibold text-ink">{hourLabel(peak)} – {hourLabel(peak + 1)}</span> (darker bar)
          </>
        ) : (
          "No calls in this period."
        )}
      </figcaption>
    </figure>
  );
}

export function hourLabel(h: number): string {
  const hh = ((h % 24) + 24) % 24;
  const suffix = hh < 12 ? "am" : "pm";
  return `${hh % 12 === 0 ? 12 : hh % 12}${suffix}`;
}

/** A ranked list: what callers asked for, which languages they spoke. One hue; numbers in text ink. */
export function RankedBars({ data, total, color = "#2b5797" }: { data: NamedCount[]; total: number; color?: string }) {
  const max = Math.max(1, ...data.map((d) => d.calls));
  if (!data.length) return <p className="text-sm text-muted">No calls in this period.</p>;
  return (
    <ul className="space-y-3">
      {data.map((d) => (
        <li key={d.name} title={`${d.name}: ${d.calls} calls`}>
          <div className="flex items-baseline justify-between gap-2 text-sm">
            <span className="truncate text-ink-2">{d.name}</span>
            <span className="shrink-0 tabular-nums text-subtle">
              <span className="font-semibold text-ink">{d.calls}</span> · {total ? Math.round((d.calls / total) * 100) : 0}%
            </span>
          </div>
          <div className="mt-1.5 h-2 rounded-full bg-surface-2">
            <div className="h-2 rounded-full transition-[width] duration-700" style={{ width: `${(d.calls / max) * 100}%`, background: color }} />
          </div>
        </li>
      ))}
    </ul>
  );
}
