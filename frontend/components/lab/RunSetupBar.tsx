"use client";

import { CheckCheck, Play, RotateCcw, Zap } from "lucide-react";
import type { JourneySummary, SimulationScenario } from "@/lib/types";

interface RunSetupBarProps {
  journeys: JourneySummary[];
  scenarios: SimulationScenario[];
  selectedJourneyId: string;
  selectedScenario: string;
  hasActiveRun: boolean;
  busy: boolean;
  onSelectJourney: (id: string) => void;
  onSelectScenario: (code: string) => void;
  onStart: () => void;
  onAutoRun?: () => void;
  onAutoRunAll?: () => void;
  onRequestReset: () => void;
}

export function RunSetupBar({
  journeys,
  scenarios,
  selectedJourneyId,
  selectedScenario,
  hasActiveRun,
  busy,
  onSelectJourney,
  onSelectScenario,
  onStart,
  onAutoRun,
  onAutoRunAll,
  onRequestReset,
}: RunSetupBarProps) {
  return (
    <section
      aria-label="Simulation Run Setup"
      className="rounded-xl border border-line bg-card p-4 shadow-xs"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold text-brand-900">1. Run Setup</h2>
        <span className="rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-semibold text-brand-800">
          Scripted Channel
        </span>
      </div>

      <div className="space-y-3">
        <div>
          <label htmlFor="journey-picker" className="block text-sm font-semibold text-ink">
            Synthetic Journey
          </label>
          <select
            id="journey-picker"
            value={selectedJourneyId}
            onChange={(e) => onSelectJourney(e.target.value)}
            className="mt-1 min-h-[44px] w-full rounded-lg border border-line bg-card px-3 text-sm text-ink focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            {journeys.map((j) => (
              <option key={j.journey_id} value={j.journey_id}>
                {j.journey_code} · {j.patient_id} ({j.state})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="scenario-picker" className="block text-sm font-semibold text-ink">
            Failure Scenario
          </label>
          <select
            id="scenario-picker"
            value={selectedScenario}
            onChange={(e) => onSelectScenario(e.target.value)}
            className="mt-1 min-h-[44px] w-full rounded-lg border border-line bg-card px-3 text-sm text-ink focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            {scenarios.map((s) => (
              <option key={s.code} value={s.code}>
                {s.title}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-2 pt-1">
          {onAutoRun && (
            <button
              type="button"
              disabled={busy}
              onClick={onAutoRun}
              className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg bg-action px-4 text-sm font-semibold text-white hover:bg-action-hover disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <Zap className="h-4 w-4" aria-hidden="true" />
              <span>Auto-Run Full Scenario</span>
            </button>
          )}

          {onAutoRunAll && (
            <button
              type="button"
              disabled={busy}
              onClick={onAutoRunAll}
              className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg border border-cobalt bg-card px-4 text-sm font-semibold text-cobalt hover:bg-cobalt-surface disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <CheckCheck className="h-4 w-4" aria-hidden="true" />
              <span>Run All 5 Scenarios</span>
            </button>
          )}

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy || !selectedJourneyId}
              onClick={onStart}
              className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-lg bg-cobalt px-4 text-sm font-semibold text-white hover:bg-cobalt-hover disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <Play className="h-4 w-4" aria-hidden="true" />
              <span>Start Simulation</span>
            </button>

            <button
              type="button"
              disabled={busy || !hasActiveRun}
              onClick={onRequestReset}
              className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-line bg-card px-3 text-sm font-semibold text-ink hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              <span>Reset</span>
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
