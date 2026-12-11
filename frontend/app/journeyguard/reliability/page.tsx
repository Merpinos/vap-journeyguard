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
      tone: "text-brand-900",
      bg: "bg-card",
      Icon: Activity,
    },
    {
      label: "Recovered Today",
      value: kpis.recovered_today,
      tone: "text-success",
      bg: "bg-card",
      Icon: CheckCircle2,
    },
    {
      label: "Pending Actions",
      value: kpis.pending_actions,
      tone: "text-info",
      bg: "bg-card",
      Icon: Clock,
    },
    {
      label: "Open Recoveries",
      value: kpis.failed_operations_open,
      tone: "text-warning",
      bg: "bg-card",
      Icon: RefreshCw,
    },
    {
      label: "Escalation Alerts",
      value: kpis.escalation_alerts_open,
      tone: kpis.escalation_alerts_open > 0 ? "text-danger" : "text-brand-900",
      bg: kpis.escalation_alerts_open > 0 ? "bg-danger-surface" : "bg-card",
      Icon: ShieldAlert,
    },
  ];

  return (
    <div className="space-y-6">
      {/* Hero Strip */}
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-line bg-card p-6 shadow-sm md:flex-row md:items-center">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold text-brand-900">
              The receptionist that knows how to recover.
            </h1>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                connected
                  ? "bg-action-surface text-action-ink"
                  : "bg-surface-2 text-muted"
              }`}
            >
              {connected ? "Live stream" : "Polling 3s"}
            </span>
          </div>
          <p className="text-sm text-muted">
            Real-time patient-journey health. No action is marked confirmed until verified by the
            hospital system.
          </p>
        </div>

        <Link
          href="/journeyguard/lab"
          className="inline-flex min-h-[44px] shrink-0 items-center gap-2 rounded-lg bg-action px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-action-hover focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <FlaskConical className="h-4 w-4" aria-hidden="true" />
          <span>Open Simulation Lab</span>
        </Link>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-danger/30 bg-danger-surface p-4 text-sm text-danger"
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
              className={`rounded-xl border border-line p-4 shadow-sm ${card.bg}`}
            >
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted">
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
        <section className="rounded-xl border border-line bg-card shadow-sm">
          <header className="flex items-center justify-between border-b border-line-soft px-5 py-4">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-warning" aria-hidden="true" />
              <h2 className="text-base font-bold text-brand-900">Needs Attention</h2>
            </div>
            <Link
              href="/journeyguard/staff"
              className="text-xs font-semibold text-cobalt hover:underline"
            >
              Staff queue
            </Link>
          </header>

          <ul className="divide-y divide-line-soft">
            {(data?.needs_attention || []).map((item) => (
              <li
                key={item.journey_id}
                className="flex items-center justify-between gap-3 px-5 py-3.5 hover:bg-canvas"
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-brand-900">{item.journey_code}</span>
                    <span className="font-mono text-xs text-muted">{item.patient_id}</span>
                    <StatusChip state={item.state} />
                  </div>
                  <p className="text-xs text-muted">
                    {item.needs_human ? "Requires staff review" : "Automated recovery running"}
                  </p>
                </div>

                <Link
                  href={`/journeyguard/staff?journey=${item.journey_id}`}
                  className="inline-flex min-h-[36px] items-center gap-1 rounded-lg border border-line bg-card px-3 text-xs font-semibold text-brand-900 hover:bg-brand-100"
                >
                  <span>Inspect</span>
                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </li>
            ))}

            {(data?.needs_attention || []).length === 0 && (
              <li className="px-5 py-8 text-center text-sm text-muted">
                All active journeys are healthy.
              </li>
            )}
          </ul>
        </section>

        <section className="rounded-xl border border-line bg-card shadow-sm">
          <header className="flex items-center justify-between border-b border-line-soft px-5 py-4">
            <h2 className="text-base font-bold text-brand-900">Recent Activity</h2>
            <Link
              href="/journeyguard/logs"
              className="text-xs font-semibold text-cobalt hover:underline"
            >
              Recovery logs
            </Link>
          </header>

          <ul className="max-h-96 divide-y divide-line-soft overflow-y-auto">
            {(data?.recent_activity || []).map((ev) => (
              <li key={ev.event_id} className="flex items-center justify-between gap-3 px-5 py-3 text-sm">
                <div>
                  <p className="font-mono text-xs font-semibold text-brand-900">{ev.event_type}</p>
                  <p className="text-xs text-muted">
                    {ev.actor_type}
                    {ev.to_state ? ` · ${ev.from_state || "-"} -> ${ev.to_state}` : ""}
                  </p>
                </div>
                <span className="font-mono text-xs tabular-nums text-muted">
                  {new Date(ev.created_at).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                    second: "2-digit",
                  })}
                </span>
              </li>
            ))}

            {(data?.recent_activity || []).length === 0 && (
              <li className="px-5 py-8 text-center text-sm text-muted">
                No recent audit events recorded yet.
              </li>
            )}
          </ul>
        </section>
      </div>
    </div>
  );
}
