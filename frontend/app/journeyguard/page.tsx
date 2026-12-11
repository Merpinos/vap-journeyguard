"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  ArrowRight,
  Bot,
  CalendarCheck2,
  Gauge,
  Headset,
  PhoneCall,
  PhoneIncoming,
  Sparkles,
  UserRoundCheck,
  Users,
} from "lucide-react";

import { CallsOverTime, OutcomeRing, PeakHours, RankedBars } from "@/components/console/charts";
import { Badge, Card, DoctorAvatar, EmptyState, ErrorNote, Kpi, Monogram, Segmented, Skeleton } from "@/components/console/ui";
import { VoiceField, VoiceMode } from "@/components/console/VoiceField";
import { durationSeconds, languageOf, toolLabel } from "@/lib/callInsight";
import { ago, clock, consoleApi, doctorById, istDate, istDay, istTime, PLACE_PHOTOS, stateLabel } from "@/lib/console";
import { API_BASE } from "@/lib/api";
import type { LiveCall } from "@/lib/types";

const CALL_PAGE = `${new URL(API_BASE).origin}/call`;

type Range = "today" | "7d" | "30d";
const RANGE_LABEL: Record<Range, string> = { today: "today", "7d": "in the last 7 days", "30d": "in the last 30 days" };

function greeting(now: Date) {
  const h = Number(now.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", hour12: false }));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

export default function OverviewPage() {
  const [range, setRange] = useState<Range>("today");
  const [chosen, setChosen] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  const stats = useQuery({ queryKey: ["console", "analytics", range], queryFn: () => consoleApi.analytics(range) });
  // With no calls yet today, show the last week rather than a wall of zeros (and say so).
  useEffect(() => {
    if (!chosen && range === "today" && stats.data && stats.data.total_calls === 0) setRange("7d");
  }, [chosen, range, stats.data]);

  const calls = useQuery({ queryKey: ["live-calls"], queryFn: consoleApi.liveCalls, refetchInterval: 5000 });
  const today = istDay();
  const book = useQuery({
    queryKey: ["console", "appointments", today, 7],
    queryFn: () => consoleApi.appointments({ start: today, days: 7 }),
  });
  const patients = useQuery({ queryKey: ["console", "patients", "recent"], queryFn: () => consoleApi.patients({ limit: 7, status: "called" }) });

  const s = stats.data;
  const upcoming = useMemo(
    () =>
      (book.data?.appointments ?? [])
        .filter((a) => a.status === "CONFIRMED" && new Date(a.starts_at).getTime() >= now)
        .slice(0, 6),
    [book.data, now]
  );
  const current = (calls.data?.items ?? []).find((c) => c.status === "ACTIVE");

  return (
    <div className="space-y-6">
      {/* Hero */}
      <section className="relative overflow-hidden rounded-3xl bg-brand-900 text-white">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={PLACE_PHOTOS.reception.src}
          alt="Hospital reception desk"
          className="absolute inset-y-0 right-0 hidden h-full w-[46%] object-cover md:block"
        />
        <div aria-hidden="true" className="absolute inset-y-0 hidden w-24 bg-brand-900 md:block" style={{ clipPath: "polygon(0 0, 100% 0, 0 100%)", right: "calc(46% - 6rem)" }} />
        <div className="relative max-w-2xl p-6 sm:p-8">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-brand-300">
            {istDate(new Date(now).toISOString(), { weekday: "long", day: "numeric", month: "long" })}
          </p>
          <h1 className="mt-2 text-2xl font-bold tracking-tight sm:text-3xl">{greeting(new Date(now))}, Anjali.</h1>
          <p className="mt-2 max-w-lg text-sm text-brand-200">
            Vaani is answering the hospital line. You will be called in when a caller needs a person, and straight away when a
            safety rule fires.
          </p>
          <div className="mt-5 flex flex-wrap gap-2">
            <Link href="/journeyguard/calls" className="inline-flex min-h-[40px] items-center gap-2 rounded-xl bg-action px-4 text-sm font-semibold text-white hover:bg-action-hover">
              <PhoneCall className="h-4 w-4" aria-hidden="true" /> Open live calls
            </Link>
            <Link href="/journeyguard/appointments" className="inline-flex min-h-[40px] items-center gap-2 rounded-xl bg-white/10 px-4 text-sm font-semibold text-white hover:bg-white/15">
              <CalendarCheck2 className="h-4 w-4" aria-hidden="true" /> Book an appointment
            </Link>
          </div>
        </div>
        <p className="absolute bottom-2 right-3 hidden text-[10px] text-white/70 md:block">Photo: {PLACE_PHOTOS.reception.credit}</p>
      </section>

      {/* KPIs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted">
          {s ? (
            <>
              AI receptionist activity <span className="font-semibold text-ink">{RANGE_LABEL[range]}</span>
              {!chosen && range === "7d" && " · no calls yet today"}
            </>
          ) : (
            "Loading call activity…"
          )}
        </p>
        <Segmented
          label="Period"
          value={range}
          onChange={(v) => {
            setChosen(true);
            setRange(v);
          }}
          options={[
            { value: "today", label: "Today" },
            { value: "7d", label: "7 days" },
            { value: "30d", label: "30 days" },
          ]}
        />
      </div>
      <ErrorNote error={stats.error} />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
        {s ? (
          <>
            <Kpi label="Total calls" value={s.total_calls} icon={PhoneIncoming} hint={`${s.channels.map((c) => `${c.calls} ${c.name.toLowerCase()}`).join(" · ") || "No calls"}`} />
            <Kpi label="Handled by AI" value={s.outcomes.AI_RESOLVED} icon={Bot} tone="brand" hint={s.ai_resolution_rate !== null ? `${Math.round(s.ai_resolution_rate * 100)}% resolved without a person` : "—"} />
            <Kpi label="Appointments booked" value={s.booking.booked} icon={CalendarCheck2} tone="cobalt" hint={s.booking.attempted ? `${s.booking.attempted} booking calls · ${Math.round((s.booking.conversion ?? 0) * 100)}% booked` : "No booking calls"} />
            <Kpi label="Avg response time" value={s.response_ms.median ? `${(s.response_ms.median / 1000).toFixed(1)}s` : "—"} icon={Gauge} tone="warning" hint={s.response_ms.p90 ? `9 in 10 replies within ${(s.response_ms.p90 / 1000).toFixed(1)}s` : "Median AI reply"} />
            <Kpi label="Needed a human" value={s.outcomes.HANDOFF + s.outcomes.EMERGENCY} icon={Headset} tone="action" hint={`${s.outcomes.EMERGENCY} safety escalations · ${s.outcomes.HANDOFF} callbacks`} />
          </>
        ) : (
          [0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-[118px] rounded-2xl" />)
        )}
      </div>

      {/* Voice + activity */}
      <div className="grid gap-5 xl:grid-cols-3">
        <VoiceStatusCard call={current} now={now} />
        <ActivityFeed calls={calls.data?.items ?? []} now={now} loading={calls.isLoading} />
      </div>

      {/* Charts */}
      <div className="grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2" title="Calls over time" subtitle={`Who finished each call, ${RANGE_LABEL[range]}`}>
          {s ? <CallsOverTime data={s.series} /> : <Skeleton className="h-[240px]" />}
        </Card>
        <Card title="AI vs human" subtitle="How calls ended">
          {s ? <OutcomeRing outcomes={s.outcomes} total={s.total_calls} /> : <Skeleton className="h-[170px]" />}
        </Card>
      </div>
      <div className="grid gap-5 xl:grid-cols-3">
        <Card title="Call categories" subtitle="What callers wanted">
          {s ? <RankedBars data={s.intents.slice(0, 6)} total={s.total_calls} /> : <Skeleton className="h-[200px]" />}
        </Card>
        <Card title="Peak hours" subtitle="Calls by hour, IST">
          {s ? <PeakHours hourly={s.hourly} peak={s.peak_hour} /> : <Skeleton className="h-[200px]" />}
        </Card>
        <Card
          title="Upcoming appointments"
          subtitle="Confirmed with the hospital"
          action={
            <Link href="/journeyguard/appointments" className="text-xs font-semibold text-cobalt hover:underline">
              Calendar
            </Link>
          }
          bodyClassName="p-2"
        >
          {book.isLoading ? (
            <Skeleton className="m-3 h-[200px]" />
          ) : upcoming.length === 0 ? (
            <EmptyState icon={CalendarCheck2} title="No confirmed appointments this week">
              New bookings from Vaani or the desk will show up here.
            </EmptyState>
          ) : (
            <ul>
              {upcoming.map((a) => {
                const doc = doctorById(a.doctor_id, book.data?.doctors);
                return (
                  <li key={a.request_id} className="flex items-center gap-3 rounded-xl px-3 py-2.5 hover:bg-surface-3">
                    {doc && <DoctorAvatar doctorId={doc.doctor_id} name={doc.name} size={36} />}
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-ink">{a.patient_name ?? a.patient_id}</p>
                      <p className="truncate text-xs text-muted">
                        {doc?.name} · {doc?.department}
                      </p>
                    </div>
                    <div className="text-right">
                      <p className="text-sm font-semibold tabular-nums text-ink">{istTime(a.starts_at)}</p>
                      <p className="text-[11px] text-subtle">{istDate(a.starts_at, { weekday: "short", day: "numeric", month: "short" })}</p>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
      </div>

      {/* Recent patient activity */}
      <div className="grid gap-5 xl:grid-cols-3">
        <Card
          className="xl:col-span-2"
          title="Recent patient activity"
          action={
            <Link href="/journeyguard/patients" className="text-xs font-semibold text-cobalt hover:underline">
              All patients
            </Link>
          }
        >
          {patients.isLoading ? (
            <Skeleton className="h-[220px]" />
          ) : (
            <ol className="relative space-y-4 border-l border-line pl-6">
              {(patients.data?.items ?? []).map((p) => (
                <li key={p.patient_id} className="relative">
                  <span aria-hidden="true" className={`absolute -left-[29px] top-1.5 h-2.5 w-2.5 rounded-full ring-4 ring-card ${p.needs_human ? "bg-vermilion" : "bg-brand-500"}`} />
                  <Link href={`/journeyguard/patients?id=${encodeURIComponent(p.patient_id)}`} className="group flex flex-wrap items-baseline justify-between gap-x-3">
                    <span className="text-sm font-semibold text-ink group-hover:underline">{p.full_name}</span>
                    <span className="text-xs text-subtle">{ago(p.last_activity_at, now)}</span>
                  </Link>
                  <p className="text-xs text-muted">
                    {stateLabel(p.state)}
                    {p.next_appointment ? ` · next visit ${istDate(p.next_appointment.starts_at)} ${istTime(p.next_appointment.starts_at)}` : ""}
                    {p.calls ? ` · ${p.calls} call${p.calls === 1 ? "" : "s"} with Vaani` : ""}
                  </p>
                </li>
              ))}
            </ol>
          )}
        </Card>
        <section className="relative min-h-[240px] overflow-hidden rounded-2xl">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={PLACE_PHOTOS.corridor.src} alt="Quiet hospital corridor with waiting chairs" className="absolute inset-0 h-full w-full object-cover" />
          <div className="absolute inset-0 bg-brand-950/70" />
          <div className="relative flex h-full flex-col justify-end p-5 text-white">
            <Sparkles className="h-5 w-5 text-vermilion" aria-hidden="true" />
            <p className="mt-2 text-lg font-semibold leading-snug">Every booking is checked with the hospital before a patient is told it is confirmed.</p>
            <p className="mt-1 text-xs text-brand-200">Pending until verified · never diagnoses · a person on every emergency</p>
            <p className="mt-3 text-[10px] text-white/70">Photo: {PLACE_PHOTOS.corridor.credit}</p>
          </div>
        </section>
      </div>
    </div>
  );
}

function VoiceStatusCard({ call, now }: { call: LiveCall | undefined; now: number }) {
  const mode: VoiceMode = !call ? "idle" : now - new Date(call.last_activity_at).getTime() < 6000 ? "speaking" : "listening";
  const label = { idle: "Ready for the next call", listening: "Listening", speaking: "Speaking", processing: "Processing" }[mode];
  return (
    <section className="relative overflow-hidden rounded-2xl bg-brand-950 text-white xl:col-span-2">
      <div className="flex flex-wrap items-start justify-between gap-3 p-5">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-brand-300">AI voice receptionist</p>
          <div className="mt-1 flex items-center gap-2">
            <h2 className="text-xl font-semibold">Vaani</h2>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-2.5 py-1 text-xs font-semibold">
              <span className={`h-2 w-2 rounded-full ${call ? "animate-pulse bg-vermilion" : "bg-success-500"}`} aria-hidden="true" />
              {label}
            </span>
          </div>
        </div>
        {call ? (
          <Link
            href={`/journeyguard/calls?call=${encodeURIComponent(call.session_id)}`}
            className="inline-flex min-h-[40px] items-center gap-2 rounded-xl bg-action px-4 text-sm font-semibold text-white hover:bg-action-hover"
          >
            <Headset className="h-4 w-4" aria-hidden="true" /> Human takeover
          </Link>
        ) : (
          <a href={CALL_PAGE} className="inline-flex min-h-[40px] items-center gap-2 rounded-xl bg-white/10 px-4 text-sm font-semibold text-white hover:bg-white/15">
            Place a test call <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </a>
        )}
      </div>
      <div className="h-40">
        <VoiceField mode={mode} label={`Vaani is ${label.toLowerCase()}`} />
      </div>
      <dl className="grid grid-cols-2 gap-px border-t border-white/10 bg-white/10 sm:grid-cols-4">
        {[
          ["Current call", call ? call.caller_name || "Unidentified caller" : "None"],
          ["Duration", call ? clock(durationSeconds(call, now)) : "—"],
          ["Language", call ? languageOf(call) : "English · Hindi · Hinglish"],
          ["Intent", call ? call.intent ?? "Listening for it" : "—"],
        ].map(([k, v]) => (
          <div key={k} className="bg-brand-950 px-5 py-3">
            <dt className="text-[11px] text-brand-300">{k}</dt>
            <dd className="mt-0.5 truncate text-sm font-semibold">{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function ActivityFeed({ calls, now, loading }: { calls: LiveCall[]; now: number; loading: boolean }) {
  const items = useMemo(() => {
    const out: Array<{ key: string; at: string; who: string; text: string; tone: "danger" | "care" | "ok" | "plain"; sid: string }> = [];
    calls.forEach((c) => {
      const who = c.caller_name || "Unidentified caller";
      c.turns.forEach((t, i) => {
        const tool = t.tools.find((x) => x.name !== "search_hospital_knowledge") ?? t.tools[0];
        out.push({
          key: `${c.session_id}-${i}`,
          at: t.at,
          who,
          sid: c.session_id,
          text: t.safety ? `Safety rule: ${t.safety}` : tool ? `${toolLabel(tool.name)}${tool.outcome && tool.outcome !== "done" ? ` · ${tool.outcome.toLowerCase().replace(/_/g, " ")}` : ""}` : `Answered: “${t.reply.slice(0, 70)}${t.reply.length > 70 ? "…" : ""}”`,
          tone: t.safety || tool?.name === "escalate_to_human_staff" ? "danger" : tool?.name === "transfer_to_staff" ? "care" : tool ? "ok" : "plain",
        });
      });
    });
    return out.sort((a, b) => (a.at < b.at ? 1 : -1)).slice(0, 9);
  }, [calls]);

  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          Live AI activity
          <span className="relative flex h-2 w-2" aria-hidden="true">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-vermilion opacity-60" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-vermilion" />
          </span>
        </span>
      }
      subtitle="What Vaani is doing, as it happens"
      bodyClassName="p-2"
    >
      {loading ? (
        <Skeleton className="m-3 h-[260px]" />
      ) : items.length === 0 ? (
        <EmptyState icon={Users} title="Quiet line">
          Vaani&apos;s actions on calls appear here in real time.
        </EmptyState>
      ) : (
        <ul className="max-h-[330px] overflow-y-auto">
          {items.map((it, i) => (
            <motion.li key={it.key} initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: i * 0.03 }}>
              <Link href={`/journeyguard/calls?call=${encodeURIComponent(it.sid)}`} className="flex gap-3 rounded-xl px-3 py-2.5 hover:bg-surface-3">
                <Monogram name={it.who} size={30} tone="bone" />
                <span className="min-w-0 flex-1">
                  <span className="flex items-baseline justify-between gap-2">
                    <span className="truncate text-sm font-semibold text-ink">{it.who}</span>
                    <span className="shrink-0 text-[11px] text-subtle">{ago(it.at, now)}</span>
                  </span>
                  <span className="mt-0.5 flex items-center gap-1.5 text-xs text-muted">
                    {it.tone === "danger" ? (
                      <Badge tone="danger">Escalated</Badge>
                    ) : it.tone === "care" ? (
                      <Badge tone="info">Needs a person</Badge>
                    ) : it.tone === "ok" ? (
                      <UserRoundCheck className="h-3.5 w-3.5 shrink-0 text-success" aria-hidden="true" />
                    ) : null}
                    <span className="truncate">{it.text}</span>
                  </span>
                </span>
              </Link>
            </motion.li>
          ))}
        </ul>
      )}
    </Card>
  );
}
