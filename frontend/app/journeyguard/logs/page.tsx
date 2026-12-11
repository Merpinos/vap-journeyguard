"use client";

import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Download, FileClock } from "lucide-react";
import { jgApi } from "@/lib/api";
import type { AuditEventItem, RecoveryLogItem } from "@/lib/types";

const OUTCOME_LABELS: Record<string, string> = {
  RECOVERED: "Recovered",
  RESOLVED: "Resolved",
  UNRESOLVED_HUMAN: "Needs Staff Review",
  ESCALATED: "Escalated",
  RETRY_SUCCEEDED: "Recovered on Retry",
  RECONCILED: "Reconciled",
};

function formatOutcomeLabel(outcome: string): string {
  return OUTCOME_LABELS[outcome] || outcome.replace(/_/g, " ");
}

export default function RecoveryLogsPage() {
  const [logs, setLogs] = useState<RecoveryLogItem[]>([]);
  const [failureType, setFailureType] = useState("");
  const [outcome, setOutcome] = useState("");
  const [needsHumanOnly, setNeedsHumanOnly] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [eventsByJourney, setEventsByJourney] = useState<Record<string, AuditEventItem[]>>({});
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const loadLogs = useCallback(async () => {
    try {
      setError(null);
      const q = new URLSearchParams();
      if (failureType) q.set("failure_type", failureType);
      if (outcome) q.set("outcome", outcome);
      const qs = q.toString() ? `?${q.toString()}` : "";
      const res = await jgApi.listRecoveryLogs(qs);
      setLogs(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load recovery logs");
    }
  }, [failureType, outcome]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  const filteredLogs = useMemo(() => {
    return logs.filter((row) => {
      if (needsHumanOnly && !row.staff_intervention && row.outcome !== "UNRESOLVED_HUMAN") {
        return false;
      }
      if (!searchQuery.trim()) return true;
      const needle = searchQuery.toLowerCase();
      return (
        row.failure_type.toLowerCase().includes(needle) ||
        row.recovery_action.toLowerCase().includes(needle) ||
        row.journey_id.toLowerCase().includes(needle) ||
        row.outcome.toLowerCase().includes(needle)
      );
    });
  }, [logs, needsHumanOnly, searchQuery]);

  const toggleExpand = async (row: RecoveryLogItem) => {
    if (expandedId === row.recovery_id) {
      setExpandedId(null);
      return;
    }
    setExpandedId(row.recovery_id);
    if (!eventsByJourney[row.journey_id]) {
      try {
        const res = await jgApi.listEvents(row.journey_id, 25);
        setEventsByJourney((prev) => ({ ...prev, [row.journey_id]: res.items }));
      } catch {
        // leave empty if unavailable
      }
    }
  };

  const handleExportCsv = async () => {
    try {
      setExporting(true);
      const q = new URLSearchParams();
      if (failureType) q.set("failure_type", failureType);
      if (outcome) q.set("outcome", outcome);
      const qs = q.toString() ? `?${q.toString()}` : "";
      const csv = await jgApi.exportRecoveryLogsCsv(qs);
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "recovery-logs.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export CSV");
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-100 text-brand-800">
            <FileClock className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-brand-900">Recovery Logs</h1>
            <p className="text-sm text-muted">
              Audit trail of every failure, automated reconciliation, and human intervention.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <span className="rounded-lg bg-brand-100 px-2.5 py-1 text-xs font-semibold text-brand-800">
            PHI redacted on export
          </span>
          <button
            type="button"
            disabled={exporting}
            onClick={() => void handleExportCsv()}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-line bg-card px-4 py-2 text-sm font-semibold text-brand-900 shadow-sm hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <Download className="h-4 w-4" aria-hidden="true" />
            <span>{exporting ? "Exporting..." : "Export CSV Report"}</span>
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-danger/30 bg-danger-surface p-4 text-sm text-danger"
        >
          {error}
        </div>
      )}

      {/* Filter Bar */}
      <section
        aria-label="Log filters"
        className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-card p-4 shadow-sm"
      >
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="search"
            aria-label="Search recovery logs"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search action, failure, or journey..."
            className="min-h-[40px] rounded-lg border border-line bg-canvas px-3 text-sm"
          />

          <select
            aria-label="Filter by failure type"
            value={failureType}
            onChange={(e) => setFailureType(e.target.value)}
            className="min-h-[40px] rounded-lg border border-line bg-canvas px-3 text-sm"
          >
            <option value="">All failure types</option>
            <option value="CALL_DROP">Call drop</option>
            <option value="API_UNAVAILABLE">API unavailable</option>
            <option value="RESPONSE_LOST">Response lost</option>
            <option value="DUPLICATE_REQUEST">Duplicate request</option>
            <option value="EMERGENCY">Emergency</option>
          </select>

          <select
            aria-label="Filter by final result"
            value={outcome}
            onChange={(e) => setOutcome(e.target.value)}
            className="min-h-[40px] rounded-lg border border-line bg-canvas px-3 text-sm"
          >
            <option value="">All outcomes</option>
            <option value="RECOVERED">Recovered</option>
            <option value="IN_PROGRESS">In progress</option>
            <option value="UNRESOLVED_HUMAN">Needs human</option>
          </select>
        </div>

        <label className="inline-flex min-h-[40px] cursor-pointer items-center gap-2 text-sm font-semibold text-brand-900">
          <input
            type="checkbox"
            checked={needsHumanOnly}
            onChange={(e) => setNeedsHumanOnly(e.target.checked)}
            className="rounded border-line"
          />
          <span>Needs human only</span>
        </label>
      </section>

      {/* Logs Table */}
      <div className="overflow-hidden rounded-xl border border-line bg-card shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead className="border-b border-line bg-canvas text-xs font-semibold uppercase text-muted">
              <tr>
                <th scope="col" className="px-4 py-3">
                  Failure Type
                </th>
                <th scope="col" className="px-4 py-3">
                  Detected At
                </th>
                <th scope="col" className="px-4 py-3">
                  Detected By
                </th>
                <th scope="col" className="px-4 py-3">
                  Recovery Action
                </th>
                <th scope="col" className="px-4 py-3">
                  Outcome
                </th>
                <th scope="col" className="px-4 py-3">
                  Staff
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-soft text-sm">
              {filteredLogs.map((row) => {
                const expanded = expandedId === row.recovery_id;
                const correlatedEvents = eventsByJourney[row.journey_id] || [];
                return (
                  <Fragment key={row.recovery_id}>
                    <tr
                      onClick={() => void toggleExpand(row)}
                      className="cursor-pointer hover:bg-canvas"
                    >
                      <td className="px-4 py-3.5 font-semibold text-brand-900">
                        <button
                          type="button"
                          aria-expanded={expanded}
                          onClick={(e) => {
                            e.stopPropagation();
                            void toggleExpand(row);
                          }}
                          className="inline-flex items-center gap-2 text-left focus-visible:outline-2 focus-visible:outline-cobalt"
                        >
                          {expanded ? (
                            <ChevronDown className="h-4 w-4 text-muted" aria-hidden="true" />
                          ) : (
                            <ChevronRight className="h-4 w-4 text-muted" aria-hidden="true" />
                          )}
                          <span>{row.failure_type}</span>
                        </button>
                      </td>
                      <td className="px-4 py-3.5 font-mono text-xs tabular-nums text-muted">
                        {new Date(row.detected_at).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                          second: "2-digit",
                        })}
                      </td>
                      <td className="px-4 py-3.5 text-muted">{row.detected_by}</td>
                      <td className="px-4 py-3.5 text-ink">{row.recovery_action}</td>
                      <td className="px-4 py-3.5">
                        <span
                          title={row.outcome}
                          className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                            row.outcome === "RECOVERED" || row.outcome === "RESOLVED"
                              ? "bg-success-surface text-success"
                              : row.outcome === "UNRESOLVED_HUMAN" || row.outcome === "ESCALATED"
                                ? "bg-danger-surface text-danger"
                                : "bg-warning-surface text-warning"
                          }`}
                        >
                          {formatOutcomeLabel(row.outcome)}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 text-muted">
                        {row.staff_intervention ? "Yes" : "No"}
                      </td>
                    </tr>

                    {expanded && (
                      <tr className="bg-canvas/70">
                        <td colSpan={6} className="border-t border-line-soft px-6 py-4">
                          <div className="space-y-3 text-xs">
                            <div className="flex flex-wrap gap-4">
                              <span className="font-mono text-brand-900">
                                Journey: {row.journey_id}
                              </span>
                              <span className="font-mono text-muted">
                                Recovery ID: {row.recovery_id}
                              </span>
                            </div>

                            <div>
                              <p className="font-semibold uppercase text-muted">
                                Correlated Event Timeline
                              </p>
                              <ul className="mt-2 space-y-1.5">
                                {correlatedEvents.map((ev) => (
                                  <li
                                    key={ev.event_id}
                                    className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line bg-card px-3 py-1.5 font-mono"
                                  >
                                    <span className="font-semibold text-brand-900">
                                      #{ev.seq} {ev.event_type}
                                    </span>
                                    <span className="text-muted">
                                      {ev.from_state || "-"} -&gt; {ev.to_state || "-"}
                                    </span>
                                  </li>
                                ))}
                                {correlatedEvents.length === 0 && (
                                  <li className="text-muted">Loading event timeline...</li>
                                )}
                              </ul>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}

              {filteredLogs.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-sm text-muted">
                    No recovery log records match these filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
