"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Bell,
  CalendarDays,
  FileClock,
  FlaskConical,
  HeartHandshake,
  LayoutDashboard,
  ListOrdered,
  Menu,
  Mic,
  PhoneCall,
  Search,
  Settings,
  ShieldAlert,
  Siren,
  Stethoscope,
  Users,
  X,
} from "lucide-react";
import { FormEvent, ReactNode, useEffect, useMemo, useRef, useState } from "react";

import { ToastProvider } from "@/components/console/ui";
import { useStaffStream } from "@/hooks/useStaffStream";
import { jgApi } from "@/lib/api";
import { ago, consoleApi } from "@/lib/console";

const NAV_GROUPS = [
  {
    label: "Front desk",
    items: [
      { href: "/journeyguard", label: "Overview", icon: LayoutDashboard },
      { href: "/journeyguard/calls", label: "Live Calls", icon: PhoneCall, live: true },
      { href: "/journeyguard/patients", label: "Patients", icon: Users },
      { href: "/journeyguard/appointments", label: "Appointments", icon: CalendarDays },
      { href: "/journeyguard/doctors", label: "Doctor Schedule", icon: Stethoscope },
      { href: "/journeyguard/queue", label: "Patient Queue", icon: ListOrdered },
      { href: "/journeyguard/escalations", label: "Escalations", icon: Siren },
      { href: "/journeyguard/analytics", label: "Analytics", icon: BarChart3 },
    ],
  },
  {
    label: "Reliability",
    items: [
      { href: "/journeyguard/staff", label: "Front Desk Board", icon: ShieldAlert },
      { href: "/journeyguard/voice", label: "Talk to Vaani", icon: Mic },
      { href: "/journeyguard/reliability", label: "Journey Health", icon: Activity },
      { href: "/journeyguard/lab", label: "Simulation Lab", icon: FlaskConical },
      { href: "/journeyguard/logs", label: "Recovery Logs", icon: FileClock },
      { href: "/journey/JRN-1001", label: "Patient Passport", icon: HeartHandshake },
    ],
  },
  {
    label: "",
    items: [{ href: "/journeyguard/settings", label: "Settings", icon: Settings }],
  },
];

const MOBILE_TABS = [
  { href: "/journeyguard", label: "Overview", icon: LayoutDashboard },
  { href: "/journeyguard/calls", label: "Calls", icon: PhoneCall },
  { href: "/journeyguard/patients", label: "Patients", icon: Users },
  { href: "/journeyguard/appointments", label: "Book", icon: CalendarDays },
];

function isActive(pathname: string | null, href: string) {
  return href === "/journeyguard" ? pathname === "/journeyguard" : !!pathname?.startsWith(href);
}

/** Calls, escalations and callers waiting, shared by the shell and every page through the query cache. */
function useDeskPulse() {
  const calls = useQuery({ queryKey: ["live-calls"], queryFn: consoleApi.liveCalls, refetchInterval: 15000 });
  const escalations = useQuery({ queryKey: ["escalations", "open"], queryFn: () => consoleApi.escalations("open") });
  const handoffs = useQuery({ queryKey: ["handoffs"], queryFn: jgApi.listHandoffs });
  const status = useQuery({ queryKey: ["voice-status"], queryFn: jgApi.getVoiceStatus, staleTime: 60000 });
  return { calls, escalations, handoffs, status };
}

/** One live connection for the whole console: each staff event refreshes the data it changes. */
function DeskStream({ onConnected }: { onConnected: (c: boolean) => void }) {
  const qc = useQueryClient();
  const { connected } = useStaffStream(
    (ev) => {
      if (ev.type === "voice.call") void qc.invalidateQueries({ queryKey: ["live-calls"] });
      else if (ev.type.includes("escalation")) void qc.invalidateQueries({ queryKey: ["escalations"] });
      else if (ev.type.includes("handoff")) void qc.invalidateQueries({ queryKey: ["handoffs"] });
      void qc.invalidateQueries({ queryKey: ["console"] });
    },
    () => {
      void qc.invalidateQueries({ queryKey: ["live-calls"] });
      void qc.invalidateQueries({ queryKey: ["escalations"] });
      void qc.invalidateQueries({ queryKey: ["handoffs"] });
    }
  );
  useEffect(() => onConnected(connected), [connected, onConnected]);
  return null;
}

export default function ConsoleLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [drawer, setDrawer] = useState(false);
  const [connected, setConnected] = useState(false);
  useEffect(() => setDrawer(false), [pathname]);

  return (
    <ToastProvider>
      <DeskStream onConnected={setConnected} />
      <div className="min-h-screen bg-canvas text-ink lg:flex">
        <aside className="hidden lg:sticky lg:top-0 lg:flex lg:h-screen lg:w-[264px] lg:shrink-0 lg:flex-col lg:bg-brand-900 lg:text-white">
          <SidebarBody pathname={pathname} connected={connected} />
        </aside>

        {drawer && (
          <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
            <button type="button" aria-label="Close navigation" className="absolute inset-0 bg-ink/40" onClick={() => setDrawer(false)} />
            <aside className="relative flex h-full w-[280px] flex-col bg-brand-900 text-white shadow-2xl">
              <button
                type="button"
                onClick={() => setDrawer(false)}
                aria-label="Close navigation"
                className="absolute right-3 top-4 rounded-lg p-2 text-brand-200 hover:bg-white/10"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
              <SidebarBody pathname={pathname} connected={connected} />
            </aside>
          </div>
        )}

        <div className="min-w-0 flex-1 pb-20 lg:pb-8">
          <TopBar onMenu={() => setDrawer(true)} />
          <main className="mx-auto max-w-[1440px] p-4 sm:p-6">{children}</main>
        </div>

        <nav
          aria-label="Mobile navigation"
          className="fixed inset-x-0 bottom-0 z-30 flex h-16 items-center justify-around border-t border-line bg-card px-1 lg:hidden"
        >
          {MOBILE_TABS.map((item) => {
            const Icon = item.icon;
            const active = isActive(pathname, item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`flex min-h-[44px] min-w-[56px] flex-col items-center justify-center rounded-lg px-2 text-[11px] font-semibold ${
                  active ? "text-brand-900" : "text-muted"
                }`}
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
                <span className="mt-0.5">{item.label}</span>
              </Link>
            );
          })}
          <button
            type="button"
            onClick={() => setDrawer(true)}
            className="flex min-h-[44px] min-w-[56px] flex-col items-center justify-center rounded-lg px-2 text-[11px] font-semibold text-muted"
          >
            <Menu className="h-4 w-4" aria-hidden="true" />
            <span className="mt-0.5">More</span>
          </button>
        </nav>
      </div>
    </ToastProvider>
  );
}

function SidebarBody({ pathname, connected }: { pathname: string | null; connected: boolean }) {
  const { calls, status } = useDeskPulse();
  const liveCount = (calls.data?.items ?? []).filter((c) => c.status === "ACTIVE").length;
  const aiReady = !!status.data?.llm_configured;
  return (
    <>
      <div className="flex h-16 items-center gap-3 border-b border-white/10 px-5">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-800 text-gold ring-1 ring-gold/40">
          <HeartHandshake className="h-[18px] w-[18px]" aria-hidden="true" />
        </span>
        <div>
          <p className="text-[15px] font-bold leading-tight tracking-tight">VAP Front Desk</p>
          <p className="text-[11px] text-brand-300">AI receptionist platform</p>
        </div>
      </div>
      <nav aria-label="Primary navigation" className="flex-1 overflow-y-auto px-3 py-3">
        {NAV_GROUPS.map((group, gi) => (
          <div key={gi} className={gi ? "mt-4" : ""}>
            {group.label && (
              <p className="px-3 pb-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-brand-300">{group.label}</p>
            )}
            <ul className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = isActive(pathname, item.href);
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      aria-current={active ? "page" : undefined}
                      className={`relative flex min-h-[36px] items-center gap-3 rounded-lg px-3 text-[13px] font-medium transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white ${
                        active ? "bg-white/10 font-semibold text-white" : "text-brand-200 hover:bg-white/5 hover:text-white"
                      }`}
                    >
                      {active && <span aria-hidden="true" className="absolute inset-y-2 left-0 w-1 rounded-r-full bg-vermilion" />}
                      <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <span className="flex-1">{item.label}</span>
                      {"live" in item && liveCount > 0 && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-gold px-1.5 py-0.5 text-[10px] font-bold text-brand-950">
                          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand-950" aria-hidden="true" />
                          {liveCount}
                        </span>
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <div className="space-y-3 border-t border-white/10 p-4">
        <div className="rounded-lg bg-white/5 px-3 py-2">
          <p className="text-sm font-semibold text-white">Team VAP Hospital</p>
          <p className="text-[11px] text-brand-300">OPD front desk · 10 departments</p>
        </div>
        <div className="flex items-center gap-3">
          <span aria-hidden="true" className="flex h-9 w-9 items-center justify-center rounded-full bg-brand-50 text-sm font-bold text-brand-900">
            AR
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-white">Anjali Rao</p>
            <p className="truncate text-xs text-brand-300">Receptionist · demo sign-in</p>
          </div>
        </div>
        <ul className="space-y-1 text-xs" aria-label="System status">
          <StatusLine ok={connected} label={connected ? "Live updates connected" : "Live updates reconnecting"} />
          <StatusLine ok={aiReady} label={aiReady ? "AI receptionist online" : "AI receptionist offline"} />
          <StatusLine ok={!!status.data?.speech_configured} label={status.data?.speech_configured ? "Speech ready" : "Speech not configured"} />
        </ul>
      </div>
    </>
  );
}

function StatusLine({ ok, label }: { ok: boolean; label: string }) {
  return (
    <li className="flex items-center gap-2 text-brand-200">
      <span aria-hidden="true" className={`h-2 w-2 rounded-full ${ok ? "bg-success-500" : "bg-warning-500"}`} />
      {label}
    </li>
  );
}

function IstClock() {
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    setNow(new Date());
    const id = setInterval(() => setNow(new Date()), 15000);
    return () => clearInterval(id);
  }, []);
  if (!now) return <span className="hidden w-40 md:block" />;
  return (
    <div className="hidden text-right leading-tight md:block">
      <p className="text-sm font-semibold text-ink tabular-nums">
        {now.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit" })} IST
      </p>
      <p className="text-[11px] text-subtle">
        {now.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short", year: "numeric" })}
      </p>
    </div>
  );
}

function TopBar({ onMenu }: { onMenu: () => void }) {
  const router = useRouter();
  const [term, setTerm] = useState("");
  const { calls, escalations, handoffs, status } = useDeskPulse();
  const [open, setOpen] = useState(false);
  const panelRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const notices = useMemo(() => {
    const out: Array<{ key: string; tone: "danger" | "care" | "live"; title: string; body: string; at: string; href: string }> = [];
    (escalations.data?.items ?? []).forEach((e) =>
      out.push({
        key: `e-${e.escalation_id}`,
        tone: "danger",
        title: `${e.urgency === "EMERGENT" ? "Emergency" : "Urgent"}: ${e.patient_name ?? "Unidentified caller"}`,
        body: e.concern_summary ?? "Safety rule raised an escalation",
        at: e.triggered_at,
        href: "/journeyguard/escalations",
      })
    );
    (handoffs.data?.items ?? [])
      .filter((h) => h.status === "PENDING")
      .forEach((h) =>
        out.push({
          key: `h-${h.handoff_id}`,
          tone: "care",
          title: `${h.caller_name ?? "A caller"} is waiting for a person`,
          body: h.summary?.split(" | ")[0] ?? "Call back requested",
          at: h.requested_at,
          href: "/journeyguard/staff",
        })
      );
    (calls.data?.items ?? [])
      .filter((c) => c.status === "ACTIVE")
      .forEach((c) =>
        out.push({
          key: `c-${c.session_id}`,
          tone: "live",
          title: `Live call: ${c.caller_name ?? "caller not yet identified"}`,
          body: c.intent ?? "On the line with Vaani",
          at: c.last_activity_at,
          href: `/journeyguard/calls?call=${encodeURIComponent(c.session_id)}`,
        })
      );
    return out.sort((a, b) => (a.at < b.at ? 1 : -1));
  }, [escalations.data, handoffs.data, calls.data]);

  const urgent = notices.filter((n) => n.tone !== "live").length;
  const aiReady = !!status.data?.llm_configured;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const v = term.trim();
    router.push(v ? `/journeyguard/patients?q=${encodeURIComponent(v)}` : "/journeyguard/patients");
  };

  return (
    <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-line bg-card px-4 sm:px-6">
      <button type="button" onClick={onMenu} aria-label="Open navigation" className="rounded-lg p-2 text-ink hover:bg-surface-2 lg:hidden">
        <Menu className="h-5 w-5" aria-hidden="true" />
      </button>
      <form role="search" onSubmit={submit} className="relative max-w-md flex-1">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden="true" />
        <label htmlFor="global-search" className="sr-only">
          Search patients
        </label>
        <input
          id="global-search"
          value={term}
          onChange={(e) => setTerm(e.target.value)}
          placeholder="Search patients by name, ID, journey or last 4 digits"
          className="h-10 w-full rounded-lg border border-line bg-surface-3 pl-9 pr-3 text-sm text-ink placeholder:text-subtle focus:border-cobalt focus:bg-card focus:outline-none focus:ring-2 focus:ring-cobalt/20"
        />
      </form>
      <div className="ml-auto flex items-center gap-2 sm:gap-4">
        <IstClock />
        <span
          className={`hidden items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-semibold sm:inline-flex ${
            aiReady ? "border-success-border bg-success-surface text-success" : "border-warning-border bg-warning-surface text-warning"
          }`}
        >
          <span className="relative flex h-2 w-2" aria-hidden="true">
            {aiReady && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-success-500 opacity-60" />}
            <span className={`relative inline-flex h-2 w-2 rounded-full ${aiReady ? "bg-success-500" : "bg-warning-500"}`} />
          </span>
          {aiReady ? "Vaani online" : status.isLoading ? "Checking AI…" : "AI offline"}
        </span>
        <div className="relative" ref={panelRef}>
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            aria-label={`Notifications, ${urgent} need attention`}
            className="relative rounded-lg p-2.5 text-ink hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <Bell className="h-5 w-5" aria-hidden="true" />
            {urgent > 0 && (
              <span className="absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-action px-1 text-[10px] font-bold text-white">
                {urgent}
              </span>
            )}
          </button>
          {open && (
            <div className="absolute right-0 top-12 z-30 w-[min(360px,calc(100vw-2rem))] overflow-hidden rounded-xl border border-line bg-card shadow-xl">
              <p className="border-b border-line-soft px-4 py-3 text-sm font-semibold text-ink">Needs attention</p>
              {notices.length === 0 ? (
                <p className="px-4 py-6 text-center text-sm text-muted">All clear. Nothing is waiting on the desk.</p>
              ) : (
                <ul className="max-h-[360px] divide-y divide-line-soft overflow-y-auto">
                  {notices.slice(0, 12).map((n) => (
                    <li key={n.key}>
                      <Link href={n.href} onClick={() => setOpen(false)} className="flex gap-3 px-4 py-3 hover:bg-surface-3">
                        <span
                          aria-hidden="true"
                          className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                            n.tone === "danger" ? "bg-danger" : n.tone === "care" ? "bg-cobalt" : "bg-vermilion"
                          }`}
                        />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-sm font-semibold text-ink">{n.title}</span>
                          <span className="block truncate text-xs text-muted">{n.body}</span>
                        </span>
                        <span className="shrink-0 text-[11px] text-subtle">{ago(n.at)}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
        <Link
          href="/journeyguard/settings"
          aria-label="Your profile and settings"
          className="flex h-9 w-9 items-center justify-center rounded-full bg-brand-900 text-sm font-bold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
        >
          AR
        </Link>
      </div>
    </header>
  );
}
