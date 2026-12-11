"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  FileClock,
  FlaskConical,
  RefreshCw,
  ShieldAlert,
  Users,
} from "lucide-react";
import { StatusChip } from "../../components/ui/StatusChip";
import { ErrorState } from "../../components/ui/ErrorState";
import { EmptyState } from "../../components/ui/EmptyState";
import { CardSkeleton, TableSkeleton } from "../../components/ui/Skeleton";
import { useStaffStream } from "../../hooks/useStaffStream";
import { jgApi } from "../../lib/api";
import type { OverviewData } from "../../lib/types";

export default function JourneyGuardOverviewPage() {
  const [data, setData] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setError(null);
      const res = await jgApi.getOverview();
      setData(res);
      setLastUpdated(new Date().toLocaleTimeString());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load overview");
    } finally {
      setLoading(false);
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

  const attentionCount = kpis.escalation_alerts_open + kpis.failed_operations_open;

  const kpiCards = [
    {
      label: "Active Journeys",
      value: kpis.active_journeys,
      hint: "Currently in progress",
      tone: "text-brand-900",
      bg: "bg-card",
      Icon: Activity,
    },
    {
      label: "Needs Attention",
      value: attentionCount,
      hint: `${kpis.escalation_alerts_open} urgent · ${kpis.failed_operations_open} open`,
      tone: attentionCount > 0 ? "text-danger" : "text-brand-900",
      bg: attentionCount > 0 ? "bg-danger-surface border-danger-border" : "bg-card",
      Icon: ShieldAlert,
    },
    {
      label: "Pending Actions",
      value: kpis.pending_actions,
      hint: "Awaiting confirmation",
      tone: "text-info",
      bg: "bg-card",
      Icon: Clock,
    },
    {
      label: "Recovered Today",
      value: kpis.recovered_today,
      hint: "Verified & resolved",
      tone: "text-success",
      bg: "bg-card",
      Icon: CheckCircle2,
    },
  ];

  return (
    <div className="space-y-6">
      {/* Operational Header */}
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-line bg-card p-5 sm:p-6 md:flex-row md:items-center">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-bold text-brand-900">
              JourneyGuard Overview
            </h1>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                connected
                  ? "bg-success-surface text-success-strong"
                  : "bg-surface-2 text-muted"
              }`}
            >
              <span
                aria-hidden="true"
                className={`h-2 w-2 rounded-full ${connected ? "bg-success" : "bg-muted"}`}
              />
              {connected ? "Live updates active" : "Refreshing every 3s"}
            </span>
          </div>
          <p className="text-sm text-muted">
            Monitor patient journeys, catch silent failures, and verify every hospital confirmation.
            {lastUpdated && (
              <span className="ml-2 text-xs text-subtle">
                Last refreshed at {lastUpdated}
              </span>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex min-h-[40px] items-center gap-2 rounded-lg border border-line bg-surface-3 px-3.5 py-2 text-sm font-semibold text-ink hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            Refresh
          </button>
          <Link
            href="/journeyguard/staff"
            className="inline-flex min-h-[40px] items-center gap-2 rounded-lg bg-brand-900 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            Open Staff Dashboard
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>
      </section>

      {error && (
        <ErrorState
          title="Unable to load overview"
          message="We're having trouble connecting to the hospital system. Your information has not been confirmed."
          technicalDetails={error}
          onRetry={() => void load()}
          showStatusLink={false}
        />
      )}

      {/* Prominent Attention Banner */}
      {!loading && attentionCount > 0 && (
        <section
          aria-label="Cases requiring attention"
          className="flex flex-col justify-between gap-4 rounded-xl border border-danger-border bg-danger-surface p-5 sm:flex-row sm:items-center"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-danger" aria-hidden="true" />
            <div>
              <h2 className="text-base font-bold text-danger-strong">
                {attentionCount} {attentionCount === 1 ? "case requires" : "cases require"} staff attention
              </h2>
              <p className="mt-0.5 text-sm text-ink-2">
                {kpis.escalation_alerts_open > 0
                  ? `${kpis.escalation_alerts_open} urgent escalation(s) and ${kpis.failed_operations_open} open recovery task(s) need review.`
                  : `${kpis.failed_operations_open} open recovery task(s) need review.`}
              </p>
            </div>
          </div>
          <Link
            href="/journeyguard/staff"
            className="inline-flex min-h-[40px] shrink-0 items-center gap-2 rounded-lg bg-danger px-4 py-2 text-sm font-semibold text-white hover:bg-danger-strong focus-visible:outline-2 focus-visible:outline-danger"
          >
            Review Now
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </section>
      )}

      {/* KPI Metric Cards */}
      {loading && !data ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <CardSkeleton lines={1} />
          <CardSkeleton lines={1} />
          <CardSkeleton lines={1} />
          <CardSkeleton lines={1} />
        </div>
      ) : (
        <section aria-label="Key metrics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {kpiCards.map((card) => {
            const Icon = card.Icon;
            return (
              <div
                key={card.label}
                className={`rounded-xl border border-line p-5 ${card.bg}`}
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wide text-muted">
                    {card.label}
                  </span>
                  <Icon className={`h-4 w-4 ${card.tone}`} aria-hidden="true" />
                </div>
                <p className={`mt-2 text-3xl font-bold tabular-nums ${card.tone}`}>
                  {card.value}
                </p>
                <p className="mt-1 text-xs text-subtle">{card.hint}</p>
              </div>
            );
          })}
        </section>
      )}

      {/* Quick Actions */}
      <section aria-label="Quick actions" className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Link
          href="/journeyguard/staff"
          className="flex items-center justify-between rounded-xl border border-line bg-card p-4 transition hover:border-brand-700 hover:bg-brand-50/40 focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <div className="flex items-center gap-3">
            <Users className="h-5 w-5 text-brand-800" aria-hidden="true" />
            <div>
              <p className="text-sm font-bold text-ink">Staff Dashboard</p>
              <p className="text-xs text-muted">Handle escalations &amp; queue</p>
            </div>
          </div>
          <ArrowRight className="h-4 w-4 text-muted" aria-hidden="true" />
        </Link>

        <Link
          href="/journey/JRN-1001"
          className="flex items-center justify-between rounded-xl border border-line bg-card p-4 transition hover:border-brand-700 hover:bg-brand-50/40 focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <div className="flex items-center gap-3">
            <Activity className="h-5 w-5 text-brand-800" aria-hidden="true" />
            <div>
              <p className="text-sm font-bold text-ink">Patient Passport</p>
              <p className="text-xs text-muted">View active journey status</p>
            </div>
          </div>
          <ArrowRight className="h-4 w-4 text-muted" aria-hidden="true" />
        </Link>

        <Link
          href="/journeyguard/lab"
          className="flex items-center justify-between rounded-xl border border-line bg-card p-4 transition hover:border-brand-700 hover:bg-brand-50/40 focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <div className="flex items-center gap-3">
            <FlaskConical className="h-5 w-5 text-action" aria-hidden="true" />
            <div>
              <p className="text-sm font-bold text-ink">Simulation Lab</p>
              <p className="text-xs text-muted">Test failures &amp; recovery</p>
            </div>
          </div>
          <ArrowRight className="h-4 w-4 text-muted" aria-hidden="true" />
        </Link>

        <Link
          href="/journeyguard/logs"
          className="flex items-center justify-between rounded-xl border border-line bg-card p-4 transition hover:border-brand-700 hover:bg-brand-50/40 focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <div className="flex items-center gap-3">
            <FileClock className="h-5 w-5 text-cobalt" aria-hidden="true" />
            <div>
              <p className="text-sm font-bold text-ink">Recovery Logs</p>
              <p className="text-xs text-muted">Audit trail &amp; CSV export</p>
            </div>
          </div>
          <ArrowRight className="h-4 w-4 text-muted" aria-hidden="true" />
        </Link>
      </section>

      {/* Recent Active Journeys */}
      <section className="rounded-xl border border-line bg-card p-5">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-brand-900">Recent Patient Journeys</h2>
            <p className="text-xs text-muted">Latest journeys tracked by JourneyGuard</p>
          </div>
          <Link
            href="/journeyguard/staff"
            className="text-sm font-semibold text-cobalt hover:underline focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            View all in Staff Dashboard
          </Link>
        </div>

        {loading && !data ? (
          <TableSkeleton rows={3} />
        ) : (
          <EmptyState
            icon={<Activity className="h-5 w-5" />}
            title="Live journeys are managed in the Staff Dashboard"
            description="Open the Staff Dashboard to inspect active patient journeys, callers waiting for assistance, and emergency escalations."
            action={
              <Link
                href="/journeyguard/staff"
                className="inline-flex min-h-[40px] items-center gap-2 rounded-lg bg-brand-900 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800"
              >
                Open Staff Dashboard
              </Link>
            }
          />
        )}
      </section>
    </div>
  );
}
