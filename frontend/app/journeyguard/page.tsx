"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  FlaskConical,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { StatusChip } from "../../components/ui/StatusChip";
import { useStaffStream } from "../../hooks/useStaffStream";
import { jgApi } from "../../lib/api";
import type { OverviewData } from "../../lib/types";

export default function JourneyGuardOverviewPage() {
  const [data, setData] = useState<OverviewData | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setError(null);
      const res = await jgApi.getOverview();
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load overview");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const { connected } = useStaffStream(
    () => {
      void load();
    },
    () => {
      void load();
    }
  );

  const kpis = data?.kpis || {
    active_journeys: 0,
    recovered_today: 0,
    pending_actions: 0,
    failed_operations_open: 0,
    escalation_alerts_open: 0,
  };

  const kpiCards = [
    {
      label: "Active Journeys",
      value: kpis.active_journeys,
      tone: "text-[#0A2540]",
      bg: "bg-white",
      Icon: Activity,
    },
    {
      label: "Recovered Today",
      value: kpis.recovered_today,
      tone: "text-[#1B7F4B]",
      bg: "bg-[#ECFDF3]/50",
      Icon: CheckCircle2,
    },
    {
      label: "Pending Actions",
      value: kpis.pending_actions,
      tone: "text-[#1D6FB8]",
      bg: "bg-[#EDF5FD]/60",
      Icon: Clock,
    },
    {
      label: "Open Recoveries",
      value: kpis.failed_operations_open,
      tone: "text-[#B45309]",
      bg: "bg-[#FEF3C7]/40",
      Icon: RefreshCw,
    },
    {
      label: "Escalation Alerts",
      value: kpis.escalation_alerts_open,
      tone: kpis.escalation_alerts_open > 0 ? "text-[#B42318]" : "text-[#0A2540]",
      bg: kpis.escalation_alerts_open > 0 ? "bg-[#FEF2F2]/60" : "bg-white",
      Icon: ShieldAlert,
    },
  ];

  return (
    <div className="space-y-6">
      {/* Hero Strip */}
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-[#D0D5DD] bg-gradient-to-r from-[#E3EFFA] via-white to-[#F3F8FD] p-6 shadow-sm md:flex-row md:items-center">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold text-[#0A2540]">
              The receptionist that knows how to recover.
            </h1>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                connected
                  ? "bg-[#ECFDF3] text-[#1B7F4B]"
                  : "bg-[#F2F4F7] text-[#475467]"
              }`}
            >
              {connected ? "Live stream" : "Polling 3s"}
            </span>
          </div>
          <p className="text-sm text-[#475467]">
            Real-time patient-journey health. No action is marked confirmed until verified by the
            hospital system.
          </p>
        </div>

        <Link
          href="/journeyguard/lab"
          className="inline-flex min-h-[44px] shrink-0 items-center gap-2 rounded-lg bg-[#123A6B] px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-[#0A2540] focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
        >
          <FlaskConical className="h-4 w-4" aria-hidden="true" />
          <span>Open Simulation Lab</span>
        </Link>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[#B42318]/30 bg-[#FEF2F2] p-4 text-sm text-[#B42318]"
        >
          {error}
        </div>
      )}

      {/* 5 KPI Cards */}
      <section aria-label="Journey reliability metrics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {kpiCards.map((card) => {
          const Icon = card.Icon;
          return (
            <div
              key={card.label}
              className={`rounded-xl border border-[#D0D5DD] p-4 shadow-sm ${card.bg}`}
            >
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold uppercase tracking-wide text-[#475467]">
                  {card.label}
                </p>
                <Icon className={`h-4 w-4 ${card.tone}`} aria-hidden="true" />
              </div>
              <p className={`mt-2 text-3xl font-bold tabular-nums ${card.tone}`}>{card.value}</p>
            </div>
          );
        })}
      </section>

      {/* Needs Attention + Recent Activity */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-[#D0D5DD] bg-white shadow-sm">
          <header className="flex items-center justify-between border-b border-[#E4E7EC] px-5 py-4">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-[#B45309]" aria-hidden="true" />
              <h2 className="text-base font-bold text-[#0A2540]">Needs Attention</h2>
            </div>
            <Link
              href="/journeyguard/staff"
              className="text-xs font-semibold text-[#1D6FB8] hover:underline"
            >
              Staff queue
            </Link>
          </header>

          <ul className="divide-y divide-[#E4E7EC]">
            {(data?.needs_attention || []).map((item) => (
              <li
                key={item.journey_id}
                className="flex items-center justify-between gap-3 px-5 py-3.5 hover:bg-[#F3F8FD]"
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-[#0A2540]">{item.journey_code}</span>
                    <span className="font-mono text-xs text-[#475467]">{item.patient_id}</span>
                    <StatusChip state={item.state} />
                  </div>
                  <p className="text-xs text-[#475467]">
                    {item.needs_human ? "Requires staff review" : "Automated recovery running"}
                  </p>
                </div>

                <Link
                  href={`/journeyguard/staff?journey=${item.journey_id}`}
                  className="inline-flex min-h-[36px] items-center gap-1 rounded-lg border border-[#D0D5DD] bg-white px-3 text-xs font-semibold text-[#0A2540] hover:bg-[#E3EFFA]"
                >
                  <span>Inspect</span>
                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </li>
            ))}

            {(data?.needs_attention || []).length === 0 && (
              <li className="px-5 py-8 text-center text-sm text-[#475467]">
                All active journeys are healthy.
              </li>
            )}
          </ul>
        </section>

        <section className="rounded-xl border border-[#D0D5DD] bg-white shadow-sm">
          <header className="flex items-center justify-between border-b border-[#E4E7EC] px-5 py-4">
            <h2 className="text-base font-bold text-[#0A2540]">Recent Activity</h2>
            <Link
              href="/journeyguard/logs"
              className="text-xs font-semibold text-[#1D6FB8] hover:underline"
            >
              Recovery logs
            </Link>
          </header>

          <ul className="max-h-96 divide-y divide-[#E4E7EC] overflow-y-auto">
            {(data?.recent_activity || []).map((ev) => (
              <li key={ev.event_id} className="flex items-center justify-between gap-3 px-5 py-3 text-sm">
                <div>
                  <p className="font-mono text-xs font-semibold text-[#0A2540]">{ev.event_type}</p>
                  <p className="text-xs text-[#475467]">
                    {ev.actor_type}
                    {ev.to_state ? ` · ${ev.from_state || "-"} -> ${ev.to_state}` : ""}
                  </p>
                </div>
                <span className="font-mono text-xs tabular-nums text-[#475467]">
                  {new Date(ev.created_at).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                    second: "2-digit",
                  })}
                </span>
              </li>
            ))}

            {(data?.recent_activity || []).length === 0 && (
              <li className="px-5 py-8 text-center text-sm text-[#475467]">
                No recent audit events recorded yet.
              </li>
            )}
          </ul>
        </section>
      </div>
    </div>
  );
}
