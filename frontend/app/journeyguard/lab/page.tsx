"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { AssertionList } from "@/components/lab/AssertionList";
import { DbVerificationPanel } from "@/components/lab/DbVerificationPanel";
import { FaultControlPanel } from "@/components/lab/FaultControlPanel";
import { LiveTimeline } from "@/components/lab/LiveTimeline";
import { RecoveryStatusCard } from "@/components/lab/RecoveryStatusCard";
import { ResultBanner } from "@/components/lab/ResultBanner";
import { RunSetupBar } from "@/components/lab/RunSetupBar";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { useDbSnapshot } from "@/hooks/useDbSnapshot";
import { useJourneyStream } from "@/hooks/useJourneyStream";
import { useRun } from "@/hooks/useRun";
import { jgApi } from "@/lib/api";

export default function FailureSimulationLabPage() {
  const queryClient = useQueryClient();
  const [selectedJourneyId, setSelectedJourneyId] = useState("");
  const [selectedScenario, setSelectedScenario] = useState("CALL_DROP");
  const [runId, setRunId] = useState<string | null>(null);
  const [pendingControl, setPendingControl] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);
  const [mobileTab, setMobileTab] = useState<"Controls" | "Timeline" | "Database" | "Result">("Controls");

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
      setSelectedJourneyId(syntheticJourneys[0].journey_id);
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
    () => {
      if (runId) refreshRun();
    },
    "judge"
  );

  const handleStart = async () => {
    if (!selectedJourneyId) return;
    setErrorMsg(null);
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

  const handleInjectFault = async (faultType: string, params: Record<string, unknown> = {}) => {
    if (!runId) return;
    setErrorMsg(null);
    setPendingControl(faultType);
    try {
      await jgApi.injectFault(runId, faultType, params);
      refreshRun();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to inject fault");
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
      setErrorMsg(err instanceof Error ? err.message : "Action failed");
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
      const res = await jgApi.resetRun(runId);
      setRunId(null);
      setSelectedJourneyId(res.new_journey_id);
      await queryClient.invalidateQueries({ queryKey: ["synthetic-journeys"] });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to reset scenario");
    } finally {
      setPendingControl(null);
    }
  };

  const backendUnavailable = journeysQuery.isError || scenariosQuery.isError;
  const activeError =
    errorMsg ||
    (backendUnavailable ? "Backend unreachable. Controls are disabled until connection recovers." : null);

  const assertions = runQuery.data?.assertions || [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-[#0A2540]">
            Failure Simulation Lab
          </h1>
          <p className="text-sm text-[#475467]">
            Break the happy path on synthetic journeys and verify deterministic recovery in PostgreSQL.
          </p>
        </div>
      </div>

      <ResultBanner
        assertions={activeError ? [] : assertions}
        outcome={runQuery.data?.outcome || null}
        errorMessage={activeError}
      />

      {/* Mobile Tabs */}
      <div className="flex gap-2 overflow-x-auto pb-1 lg:hidden">
        {(["Controls", "Timeline", "Database", "Result"] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setMobileTab(t)}
            className={`min-h-[44px] rounded-lg px-3 text-sm font-semibold ${
              mobileTab === t
                ? "bg-[#123A6B] text-white"
                : "border border-[#D0D5DD] bg-white text-[#475467]"
            }`}
          >
            {t}
          </button>
        ))}
      </div>

      {/* Desktop 3-Column Grid */}
      <div className="grid gap-4 lg:grid-cols-12">
        <div className={`space-y-4 lg:col-span-4 ${mobileTab === "Controls" ? "block" : "hidden lg:block"}`}>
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
            onRequestReset={() => setConfirmResetOpen(true)}
          />

          <FaultControlPanel
            runActive={Boolean(runId) && !backendUnavailable}
            pendingControl={pendingControl}
            onInjectFault={handleInjectFault}
            onAction={handleAction}
          />
        </div>

        <div className={`lg:col-span-4 ${mobileTab === "Timeline" ? "block" : "hidden lg:block"}`}>
          <LiveTimeline events={snapshotQuery.data?.events || []} />
        </div>

        <div
          className={`space-y-4 lg:col-span-4 ${
            mobileTab === "Database" || mobileTab === "Result" ? "block" : "hidden lg:block"
          }`}
        >
          <RecoveryStatusCard run={runQuery.data} snapshot={snapshotQuery.data} />
          <DbVerificationPanel snapshot={snapshotQuery.data} />
          <AssertionList assertions={assertions} />
        </div>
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
