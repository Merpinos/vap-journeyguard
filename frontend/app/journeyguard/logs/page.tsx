"use client";

import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Download, FileClock } from "lucide-react";
import { jgApi } from "@/lib/api";
import type { AuditEventItem, RecoveryLogItem } from "@/lib/types";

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
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-[#E3EFFA] text-[#123A6B]">
            <FileClock className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-[#0A2540]">Recovery Logs</h1>
            <p className="text-sm text-[#475467]">
              Audit trail of every failure, automated reconciliation, and human intervention.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <span className="rounded-lg bg-[#E3EFFA] px-2.5 py-1 text-xs font-semibold text-[#123A6B]">
            PHI redacted on export
          </span>
          <button
            type="button"
            disabled={exporting}
            onClick={() => void handleExportCsv()}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-[#D0D5DD] bg-white px-4 py-2 text-sm font-semibold text-[#0A2540] shadow-sm hover:bg-[#F3F8FD] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
          >
            <Download className="h-4 w-4" aria-hidden="true" />
            <span>{exporting ? "Exporting..." : "Export CSV Report"}</span>
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[#B42318]/30 bg-[#FEF2F2] p-4 text-sm text-[#B42318]"
        >
          {error}
        </div>
      )}

      {/* Filter Bar */}
      <section
        aria-label="Log filters"
        className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#D0D5DD] bg-white p-4 shadow-sm"
      >
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="search"
            aria-label="Search recovery logs"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search action, failure, or journey..."
            className="min-h-[40px] rounded-lg border border-[#D0D5DD] bg-[#F3F8FD] px-3 text-sm"
          />

          <select
            aria-label="Filter by failure type"
            value={failureType}
            onChange={(e) => setFailureType(e.target.value)}
            className="min-h-[40px] rounded-lg border border-[#D0D5DD] bg-[#F3F8FD] px-3 text-sm"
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
            className="min-h-[40px] rounded-lg border border-[#D0D5DD] bg-[#F3F8FD] px-3 text-sm"
          >
            <option value="">All outcomes</option>
            <option value="RECOVERED">Recovered</option>
            <option value="IN_PROGRESS">In progress</option>
            <option value="UNRESOLVED_HUMAN">Needs human</option>
          </select>
        </div>

        <label className="inline-flex min-h-[40px] cursor-pointer items-center gap-2 text-sm font-semibold text-[#0A2540]">
          <input
            type="checkbox"
            checked={needsHumanOnly}
            onChange={(e) => setNeedsHumanOnly(e.target.checked)}
            className="rounded border-[#D0D5DD]"
          />
          <span>Needs human only</span>
        </label>
      </section>

      {/* Logs Table */}
      <div className="overflow-hidden rounded-xl border border-[#D0D5DD] bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead className="border-b border-[#D0D5DD] bg-[#F3F8FD] text-xs font-semibold uppercase text-[#475467]">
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
            <tbody className="divide-y divide-[#E4E7EC] text-sm">
              {filteredLogs.map((row) => {
                const expanded = expandedId === row.recovery_id;
                const correlatedEvents = eventsByJourney[row.journey_id] || [];
                return (
                  <Fragment key={row.recovery_id}>
                    <tr
                      onClick={() => void toggleExpand(row)}
                      className="cursor-pointer hover:bg-[#F3F8FD]"
                    >
                      <td className="px-4 py-3.5 font-semibold text-[#0A2540]">
                        <button
                          type="button"
                          aria-expanded={expanded}
                          onClick={(e) => {
                            e.stopPropagation();
                            void toggleExpand(row);
                          }}
                          className="inline-flex items-center gap-2 text-left focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
                        >
                          {expanded ? (
                            <ChevronDown className="h-4 w-4 text-[#475467]" aria-hidden="true" />
                          ) : (
                            <ChevronRight className="h-4 w-4 text-[#475467]" aria-hidden="true" />
                          )}
                          <span>{row.failure_type}</span>
                        </button>
                      </td>
                      <td className="px-4 py-3.5 font-mono text-xs tabular-nums text-[#475467]">
                        {new Date(row.detected_at).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                          second: "2-digit",
                        })}
                      </td>
                      <td className="px-4 py-3.5 text-[#475467]">{row.detected_by}</td>
                      <td className="px-4 py-3.5 text-[#101828]">{row.recovery_action}</td>
                      <td className="px-4 py-3.5">
                        <span
                          className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                            row.outcome === "RECOVERED"
                              ? "bg-[#ECFDF3] text-[#1B7F4B]"
                              : row.outcome === "UNRESOLVED_HUMAN"
                                ? "bg-[#FEF2F2] text-[#B42318]"
                                : "bg-[#FEF3C7] text-[#B45309]"
                          }`}
                        >
                          {row.outcome}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 text-[#475467]">
                        {row.staff_intervention ? "Yes" : "No"}
                      </td>
                    </tr>

                    {expanded && (
                      <tr className="bg-[#F3F8FD]/70">
                        <td colSpan={6} className="border-t border-[#E4E7EC] px-6 py-4">
                          <div className="space-y-3 text-xs">
                            <div className="flex flex-wrap gap-4">
                              <span className="font-mono text-[#0A2540]">
                                Journey: {row.journey_id}
                              </span>
                              <span className="font-mono text-[#475467]">
                                Recovery ID: {row.recovery_id}
                              </span>
                            </div>

                            <div>
                              <p className="font-semibold uppercase text-[#475467]">
                                Correlated Event Timeline
                              </p>
                              <ul className="mt-2 space-y-1.5">
                                {correlatedEvents.map((ev) => (
                                  <li
                                    key={ev.event_id}
                                    className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#D0D5DD] bg-white px-3 py-1.5 font-mono"
                                  >
                                    <span className="font-semibold text-[#0A2540]">
                                      #{ev.seq} {ev.event_type}
                                    </span>
                                    <span className="text-[#475467]">
                                      {ev.from_state || "-"} -&gt; {ev.to_state || "-"}
                                    </span>
                                  </li>
                                ))}
                                {correlatedEvents.length === 0 && (
                                  <li className="text-[#475467]">Loading event timeline...</li>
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
                  <td colSpan={6} className="px-4 py-8 text-center text-sm text-[#475467]">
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
