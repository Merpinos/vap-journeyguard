"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp, FlaskConical, Play, RotateCcw, ShieldAlert } from "lucide-react";
import { AssertionList } from "@/components/lab/AssertionList";
import { DbVerificationPanel } from "@/components/lab/DbVerificationPanel";
import { FaultControlPanel } from "@/components/lab/FaultControlPanel";
import { LiveTimeline } from "@/components/lab/LiveTimeline";
import { RecoveryStatusCard } from "@/components/lab/RecoveryStatusCard";
import { ResultBanner } from "@/components/lab/ResultBanner";
import { RunSetupBar } from "@/components/lab/RunSetupBar";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { ErrorState } from "@/components/ui/ErrorState";
import { useDbSnapshot } from "@/hooks/useDbSnapshot";
import { useJourneyStream } from "@/hooks/useJourneyStream";
import { useRun } from "@/hooks/useRun";
import { jgApi } from "@/lib/api";
import type { SimulationRun } from "@/lib/types";

export default function FailureSimulationLabPage() {
  const queryClient = useQueryClient();
  const [selectedJourneyId, setSelectedJourneyId] = useState("");
  const [selectedScenario, setSelectedScenario] = useState("CALL_DROP");
  const [runId, setRunId] = useState<string | null>(null);
  const [batchRuns, setBatchRuns] = useState<Array<SimulationRun & { journey_code?: string }>>([]);
  const [pendingControl, setPendingControl] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);
  const [showAdvancedFaults, setShowAdvancedFaults] = useState(false);
  const [setupExpanded, setSetupExpanded] = useState(false);

  const journeysQuery = useQuery({
    queryKey: ["synthetic-journeys"],
    queryFn: () => jgApi.listJourneys("?limit=50"),
  });

  const scenariosQuery = useQuery({
    queryKey: ["simulation-scenarios"],
    queryFn: () => jgApi.listScenarios(),
  });

  const syntheticJourneys = (journeysQuery.data?.items || []).filter((j) => j.is_synthetic);
  const scenarios = scenariosQuery.data?.items || [];

  useEffect(() => {
    if (!selectedJourneyId && syntheticJourneys.length > 0) {
      const preferred =
        syntheticJourneys.find((j) => j.state === "REGISTERED") ||
        syntheticJourneys.find((j) => j.state !== "ESCALATED" && j.state !== "CANCELLED") ||
        syntheticJourneys[0];
      setSelectedJourneyId(preferred.journey_id);
    }
  }, [selectedJourneyId, syntheticJourneys]);

  const runQuery = useRun(runId);
  const snapshotQuery = useDbSnapshot(runId);

  const refreshRun = () => {
    void queryClient.invalidateQueries({ queryKey: ["simulation-run", runId] });
    void queryClient.invalidateQueries({ queryKey: ["simulation-snapshot", runId] });
  };

  useJourneyStream(
    runQuery.data?.journey_id || null,
    (ev) => {
      if (ev.type === "poll.tick") return;
      if (runId) refreshRun();
    },
    "judge"
  );

  const handleStart = async () => {
    if (!selectedJourneyId) return;
    setErrorMsg(null);
    setBatchRuns([]);
    setPendingControl("start");
    try {
      const created = await jgApi.createRun(selectedScenario, selectedJourneyId, "SCRIPTED");
      setRunId(created.run_id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to start simulation");
    } finally {
      setPendingControl(null);
    }
  };

  const handleAutoRun = async () => {
    setErrorMsg(null);
    setBatchRuns([]);
    setPendingControl("auto-run");
    try {
      const res = await jgApi.autoRunScenario(selectedScenario);
      setRunId(res.run_id);
      setSelectedJourneyId(res.journey_id);
      await queryClient.invalidateQueries({ queryKey: ["synthetic-journeys"] });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Auto-run simulation failed");
    } finally {
      setPendingControl(null);
    }
  };

  const handleAutoRunAll = async () => {
    setErrorMsg(null);
    setPendingControl("auto-run-all");
    try {
      const res = await jgApi.autoRunAllScenarios();
      setBatchRuns(res.runs);
      if (res.runs.length > 0) {
        const first = res.runs[0];
        setRunId(first.run_id);
        setSelectedScenario(first.scenario_code);
        setSelectedJourneyId(first.journey_id);
      }
      await queryClient.invalidateQueries({ queryKey: ["synthetic-journeys"] });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Batch auto-run failed");
    } finally {
      setPendingControl(null);
    }
  };

  const handleInjectFault = async (faultType: string) => {
    if (!runId) return;
    setErrorMsg(null);
    setPendingControl(faultType);
    try {
      await jgApi.injectFault(runId, faultType, { enabled: true });
      refreshRun();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : `Failed to inject ${faultType}`);
    } finally {
      setPendingControl(null);
    }
  };

  const handleAction = async (action: string, payload: Record<string, unknown> = {}) => {
    if (!runId) return;
    setErrorMsg(null);
    setPendingControl(action);
    try {
      await jgApi.runAction(runId, action, payload);
      refreshRun();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : `Action ${action} failed`);
    } finally {
      setPendingControl(null);
    }
  };

  const handleConfirmReset = async () => {
    setConfirmResetOpen(false);
    if (!runId) return;
    setErrorMsg(null);
    setPendingControl("reset");
    try {
      await jgApi.resetRun(runId);
      setRunId(null);
      setBatchRuns([]);
      await queryClient.invalidateQueries({ queryKey: ["synthetic-journeys"] });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to reset scenario");
    } finally {
      setPendingControl(null);
    }
  };

  const backendUnavailable = journeysQuery.isError || scenariosQuery.isError;
  const assertions = runQuery.data?.assertions || [];
  const hasActivity = Boolean(
    runId &&
      (runQuery.data?.faults_active.length ||
        (snapshotQuery.data?.events?.length || 0) > 0)
  );
  const selectedScenarioObj = scenarios.find((s) => s.code === selectedScenario);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <section className="flex flex-col justify-between gap-4 rounded-xl border border-line bg-card p-5 sm:flex-row sm:items-center">
        <div>
          <div className="flex items-center gap-2">
            <FlaskConical className="h-5 w-5 text-action" aria-hidden="true" />
            <h1 className="text-2xl font-bold text-brand-900">Failure Simulation Lab</h1>
          </div>
          <p className="mt-1 text-sm text-muted">
            Follow the guided steps below to test how JourneyGuard handles system failures, verifies database state, and recovers safely.
          </p>
        </div>
        {runId && (
          <button
            type="button"
            onClick={() => setConfirmResetOpen(true)}
            disabled={pendingControl !== null}
            className="inline-flex min-h-[40px] shrink-0 items-center gap-2 rounded-lg border border-line bg-surface-3 px-3.5 py-2 text-sm font-semibold text-ink hover:bg-surface-2 disabled:opacity-50"
          >
            <RotateCcw className="h-4 w-4" aria-hidden="true" />
            Reset Scenario
          </button>
        )}
      </section>

      {backendUnavailable && (
        <ErrorState
          title="Unable to connect to JourneyGuard"
          message="We're having trouble connecting to the hospital system. Simulation controls are paused until connection is restored."
          technicalDetails={
            journeysQuery.error instanceof Error
              ? journeysQuery.error.message
              : scenariosQuery.error instanceof Error
              ? scenariosQuery.error.message
              : "Backend unreachable"
          }
          onRetry={() => {
            void journeysQuery.refetch();
            void scenariosQuery.refetch();
          }}
        />
      )}

      {errorMsg && (
        <ErrorState
          title="Simulation action could not be completed"
          message={`The requested simulation step did not complete (${errorMsg}). No false confirmation was recorded.`}
          technicalDetails={errorMsg}
          onRetry={() => setErrorMsg(null)}
          retryLabel="Dismiss"
          showStatusLink={false}
        />
      )}

      {!errorMsg && !backendUnavailable && (
        <ResultBanner
          assertions={assertions}
          outcome={runQuery.data?.outcome ?? null}
          errorMessage={null}
          hasActivity={hasActivity}
        />
      )}

      {batchRuns.length > 0 && (
        <section
          aria-label="All 5 Scenarios Scorecard"
          className="rounded-xl border border-success-border bg-success-surface p-4"
        >
          <p className="mb-2 text-xs font-bold uppercase tracking-wide text-success-strong">
            5-Scenario Verification Scorecard — Click any run to inspect DB assertions
          </p>
          <div className="grid gap-2 sm:grid-cols-5">
            {batchRuns.map((r) => {
              const ok = r.assertions.length > 0 && r.assertions.every((a) => a.passed);
              const active = r.run_id === runId;
              return (
                <button
                  key={r.run_id}
                  type="button"
                  onClick={() => {
                    setRunId(r.run_id);
                    setSelectedScenario(r.scenario_code);
                    setSelectedJourneyId(r.journey_id);
                  }}
                  className={`min-h-[44px] rounded-lg border p-2 text-left text-xs transition ${
                    active
                      ? "border-brand-800 bg-card ring-2 ring-brand-800"
                      : "border-success-border bg-card hover:bg-canvas"
                  }`}
                >
                  <div className="flex items-center justify-between font-bold text-brand-900">
                    <span>{r.scenario_code}</span>
                    <span className={ok ? "text-success" : "text-danger"}>
                      {ok ? "PASS" : "FAIL"}
                    </span>
                  </div>
                  <p className="mt-0.5 text-[11px] text-muted">
                    {r.assertions.filter((a) => a.passed).length}/{r.assertions.length} assertions
                  </p>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Guided Step-by-Step Workflow */}
      <div className="space-y-5">
        {/* Steps 1–4: Setup & Run (compact summary strip when a run is active) */}
        <section aria-label="Simulation setup and execution" className="rounded-xl border border-line bg-card p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-line-soft pb-3">
            <div>
              <span className="text-xs font-bold uppercase tracking-wide text-brand-800">
                {runId ? "Active Simulation" : "Steps 1 – 4 · Setup & Run"}
              </span>
              <h2 className="text-lg font-bold text-brand-900">
                {runId
                  ? `Running: ${selectedScenarioObj?.title || selectedScenario}`
                  : "Choose a synthetic journey, select a failure scenario, and start"}
              </h2>
            </div>
            <div className="flex items-center gap-2">
              {selectedScenarioObj && (
                <span className="rounded-full bg-surface-2 px-3 py-1 text-xs font-semibold text-ink-2">
                  {selectedScenarioObj.title}
                </span>
              )}
              {runId && (
                <button
                  type="button"
                  onClick={() => setSetupExpanded((prev) => !prev)}
                  aria-expanded={setupExpanded}
                  className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-line bg-surface-3 px-3 py-1.5 text-xs font-semibold text-ink hover:bg-surface-2"
                >
                  {setupExpanded ? (
                    <>
                      <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                      Collapse Setup
                    </>
                  ) : (
                    <>
                      <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      Expand Setup
                    </>
                  )}
                </button>
              )}
            </div>
          </div>

          {(!runId || setupExpanded) && (
            <RunSetupBar
              journeys={syntheticJourneys}
              scenarios={scenarios}
              selectedJourneyId={selectedJourneyId}
              selectedScenario={selectedScenario}
              hasActiveRun={Boolean(runId)}
              busy={backendUnavailable || pendingControl !== null}
              onSelectJourney={setSelectedJourneyId}
              onSelectScenario={setSelectedScenario}
              onStart={() => void handleStart()}
              onAutoRun={() => void handleAutoRun()}
              onAutoRunAll={() => void handleAutoRunAll()}
              onRequestReset={() => setConfirmResetOpen(true)}
            />
          )}

          {/* Step 3: Progressive Disclosure for Fault Injection & Recovery Controls */}
          <div className="mt-5 border-t border-line-soft pt-4">
            <button
              type="button"
              onClick={() => setShowAdvancedFaults((prev) => !prev)}
              aria-expanded={showAdvancedFaults}
              className="inline-flex min-h-[40px] items-center gap-2 rounded-lg border border-line bg-surface-3 px-3.5 py-2 text-sm font-semibold text-ink hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              {showAdvancedFaults ? (
                <ChevronUp className="h-4 w-4" aria-hidden="true" />
              ) : (
                <ChevronDown className="h-4 w-4" aria-hidden="true" />
              )}
              {showAdvancedFaults ? "Hide" : "Show"} Step 3 &amp; 6: Manual Fault Injection &amp; Recovery Controls
            </button>
            {!runId && (
              <p className="mt-1.5 text-xs text-muted">
                Start a simulation above to enable manual fault injection and recovery actions.
              </p>
            )}

            {(showAdvancedFaults || Boolean(runId)) && (
              <div className="mt-4">
                <FaultControlPanel
                  runActive={Boolean(runId) && !backendUnavailable}
                  pendingControl={pendingControl}
                  onInjectFault={handleInjectFault}
                  onAction={handleAction}
                />
              </div>
            )}
          </div>
        </section>

        {/* Step 5 & 6: Observe Results & Recovery Status */}
        <section aria-label="Simulation results and verification" className="grid gap-5 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <LiveTimeline events={snapshotQuery.data?.events || []} />
          </div>
          <div className="space-y-4 lg:col-span-7">
            <RecoveryStatusCard run={runQuery.data} snapshot={snapshotQuery.data} />
            <DbVerificationPanel snapshot={snapshotQuery.data} />
            <AssertionList assertions={assertions} hasActivity={hasActivity} />
          </div>
        </section>
      </div>

      <ConfirmDialog
        open={confirmResetOpen}
        title="Reset Synthetic Scenario?"
        message="This resets synthetic data only. History is kept."
        confirmLabel="Reset Synthetic Data"
        onConfirm={() => void handleConfirmReset()}
        onCancel={() => setConfirmResetOpen(false)}
      />
    </div>
  );
}
