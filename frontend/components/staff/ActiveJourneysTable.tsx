"use client";

import type { JourneySummary } from "../../lib/types";
import { StatusChip } from "../ui/StatusChip";

interface ActiveJourneysTableProps {
  journeys: JourneySummary[];
  selectedJourneyId: string | null;
  onSelect: (journey: JourneySummary) => void;
}

export function ActiveJourneysTable({
  journeys,
  selectedJourneyId,
  onSelect,
}: ActiveJourneysTableProps) {
  return (
    <section className="overflow-hidden rounded-lg border border-line bg-card shadow-sm">
      <header className="flex items-center justify-between border-b border-line-soft px-5 py-4">
        <h2 className="text-lg font-bold text-brand-900">Active Journeys</h2>
        <span className="text-xs font-semibold text-muted">{journeys.length} shown</span>
      </header>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left">
          <thead className="border-b border-line bg-canvas text-xs font-semibold uppercase text-muted">
            <tr>
              <th scope="col" className="px-4 py-3">
                Journey
              </th>
              <th scope="col" className="px-4 py-3">
                State
              </th>
              <th scope="col" className="px-4 py-3">
                Verified State
              </th>
              <th scope="col" className="px-4 py-3">
                Flag
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line-soft text-sm">
            {journeys.map((j) => {
              const selected = j.journey_id === selectedJourneyId;
              return (
                <tr
                  key={j.journey_id}
                  onClick={() => onSelect(j)}
                  className={`cursor-pointer transition hover:bg-canvas ${
                    selected ? "bg-brand-50" : ""
                  }`}
                >
                  <td className="px-4 py-3.5">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelect(j);
                      }}
                      className="text-left font-semibold text-brand-900 hover:text-cobalt focus-visible:outline-2 focus-visible:outline-cobalt"
                    >
                      <span>{j.journey_code}</span>{" "}
                      <span className="font-mono text-xs text-muted">{j.patient_id}</span>
                    </button>
                  </td>
                  <td className="px-4 py-3.5">
                    <StatusChip state={j.state} />
                  </td>
                  <td className="px-4 py-3.5 font-mono text-xs text-muted">
                    {j.last_verified_state}
                  </td>
                  <td className="px-4 py-3.5">
                    {j.needs_human ? (
                      <span className="rounded-full bg-danger-surface px-2.5 py-0.5 text-xs font-semibold text-danger">
                        Needs human
                      </span>
                    ) : j.is_synthetic ? (
                      <span className="rounded-full bg-surface-2 px-2.5 py-0.5 text-xs font-semibold text-muted">
                        Simulated
                      </span>
                    ) : (
                      <span className="text-muted">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
            {journeys.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-8 text-center text-sm text-muted">
                  No journeys match the current filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
