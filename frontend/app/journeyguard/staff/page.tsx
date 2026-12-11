"use client";

import { useCallback, useEffect, useState } from "react";
import { ActiveJourneysTable } from "@/components/staff/ActiveJourneysTable";
import { HandoffsPanel } from "@/components/staff/HandoffsPanel";
import { JourneyDrawer } from "@/components/staff/JourneyDrawer";
import { LiveCallsPanel } from "@/components/staff/LiveCallsPanel";
import { PendingTasksPanel } from "@/components/staff/PendingTasksPanel";
import { UrgentAlertBanner } from "@/components/staff/UrgentAlertBanner";
import { useStaffStream, type StaffStreamEvent } from "@/hooks/useStaffStream";
import { jgApi } from "@/lib/api";
import type { AuditEventItem, EscalationItem, JourneySummary, LiveCall, StaffHandoff, TaskItem } from "@/lib/types";

export default function HospitalStaffDashboardPage() {
  const [escalations, setEscalations] = useState<EscalationItem[]>([]);
  const [journeys, setJourneys] = useState<JourneySummary[]>([]);
  const [selectedJourneyId, setSelectedJourneyId] = useState<string | null>(null);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [events, setEvents] = useState<AuditEventItem[]>([]);
  const [busyEscalationId, setBusyEscalationId] = useState<string | null>(null);
  const [busyTaskId, setBusyTaskId] = useState<string | null>(null);
  const [takingOver, setTakingOver] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [calls, setCalls] = useState<LiveCall[]>([]);
  const [handoffs, setHandoffs] = useState<StaffHandoff[]>([]);
  const [busyHandoffId, setBusyHandoffId] = useState<string | null>(null);

  const loadHandoffs = useCallback(async () => {
    try {
      const res = await jgApi.listHandoffs();
      setHandoffs(Array.isArray(res.items) ? res.items : []);
    } catch {
      // Keep the last list on a transient error
    }
  }, []);

  const loadCalls = useCallback(async () => {
    try {
      const res = await jgApi.listLiveCalls();
      setCalls(Array.isArray(res.items) ? res.items : []);
    } catch {
      // Live calls are an operational view; keep the last snapshot on a transient error
    }
  }, []);

  const loadBoard = useCallback(async () => {
    try {
      setError(null);
      const [escRes, jrnRes] = await Promise.all([
        jgApi.listEscalations(),
        jgApi.listJourneys("?limit=50"),
      ]);
      const openEscs = escRes.items.filter((e) => e.status !== "RESOLVED");
      setEscalations(openEscs);
      setJourneys(jrnRes.items);

      setSelectedJourneyId((current) => {
        if (current && jrnRes.items.some((j) => j.journey_id === current)) {
          return current;
        }
        if (typeof window !== "undefined") {
          const fromQuery = new URLSearchParams(window.location.search).get("journey");
          if (fromQuery && jrnRes.items.some((j) => j.journey_id === fromQuery)) {
            return fromQuery;
          }
        }
        return openEscs[0]?.journey_id || jrnRes.items[0]?.journey_id || null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load staff dashboard");
    }
  }, []);

  const loadSelectedDetails = useCallback(async (journeyId: string | null) => {
    if (!journeyId) {
      setTasks([]);
      setEvents([]);
      return;
    }
    try {
      const [tasksRes, eventsRes] = await Promise.all([
        jgApi.listTasks(journeyId),
        jgApi.listEvents(journeyId, 30),
      ]);
      setTasks(tasksRes.items);
      setEvents(eventsRes.items);
    } catch {
      // Keep prior view on transient detail error
    }
  }, []);

  useEffect(() => {
    void loadBoard();
    void loadCalls();
    void loadHandoffs();
  }, [loadBoard, loadCalls, loadHandoffs]);

  useEffect(() => {
    void loadSelectedDetails(selectedJourneyId);
  }, [selectedJourneyId, loadSelectedDetails]);

  const handleStreamEvent = useCallback(
    (ev: StaffStreamEvent) => {
      if (ev.type === "voice.call" && ev.call && typeof ev.call === "object") {
        const incoming = ev.call as LiveCall;
        setCalls((prev) => [incoming, ...prev.filter((c) => c.session_id !== incoming.session_id)]);
        if (incoming.handoff) void loadHandoffs();
        return;
      }
      if (ev.type === "handoff.requested") {
        void loadHandoffs();
        return;
      }
      if (
        ev.type === "escalation.created" ||
        ev.type === "ESCALATION_TRIGGERED" ||
        ev.escalation_id
      ) {
        const incoming: EscalationItem = {
          escalation_id: String(ev.escalation_id || `ws-${Date.now()}`),
          journey_id: String(ev.journey_id || selectedJourneyId || ""),
          risk_source: String(ev.risk_source || "WS_ALERT"),
          urgency: String(ev.urgency || "IMMEDIATE"),
          status: "OPEN",
          concern_summary:
            typeof ev.concern_summary === "string"
              ? ev.concern_summary
              : "Urgent escalation received on live stream.",
          unfinished_request:
            typeof ev.unfinished_request === "string" ||
            (typeof ev.unfinished_request === "object" && ev.unfinished_request !== null)
              ? (ev.unfinished_request as EscalationItem["unfinished_request"])
              : null,
          triggered_at: ev.ts || new Date().toISOString(),
          ack_deadline_at: new Date(Date.now() + 120_000).toISOString(),
          acknowledged_by: null,
        };
        setEscalations((prev) =>
          prev.some((e) => e.escalation_id === incoming.escalation_id)
            ? prev
            : [incoming, ...prev]
        );
      }
      void loadBoard();
      if (selectedJourneyId) {
        void loadSelectedDetails(selectedJourneyId);
      }
    },
    [loadBoard, loadHandoffs, loadSelectedDetails, selectedJourneyId]
  );

  const { connected } = useStaffStream(handleStreamEvent, () => {
    void loadBoard();
    void loadCalls();
    void loadHandoffs();
  });

  const handleResolveHandoff = async (handoffId: string, note: string) => {
    try {
      setBusyHandoffId(handoffId);
      await jgApi.resolveHandoff(handoffId, note);
      await loadHandoffs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to close the handoff");
    } finally {
      setBusyHandoffId(null);
    }
  };

  const selectedJourney =
    journeys.find((j) => j.journey_id === selectedJourneyId) || null;

  const handleAck = async (escalationId: string) => {
    try {
      setBusyEscalationId(escalationId);
      await jgApi.acknowledgeEscalation(escalationId);
      await loadBoard();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to acknowledge escalation");
    } finally {
      setBusyEscalationId(null);
    }
  };

  const handleHandoff = async (escalationId: string) => {
    try {
      setBusyEscalationId(escalationId);
      await jgApi.handoffComplete(escalationId, "DASHBOARD");
      await loadBoard();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to mark handoff complete");
    } finally {
      setBusyEscalationId(null);
    }
  };

  const handleResolve = async (
    escalationId: string,
    resolution: "RESUME" | "CLOSE" | "CANCEL_JOURNEY",
    note: string
  ) => {
    try {
      setBusyEscalationId(escalationId);
      await jgApi.resolveEscalation(escalationId, resolution, note);
      await loadBoard();
      await loadSelectedDetails(selectedJourneyId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve escalation");
    } finally {
      setBusyEscalationId(null);
    }
  };

  const handleRetryTask = async (taskId: string) => {
    try {
      setBusyTaskId(taskId);
      await jgApi.patchTask(taskId, "RETRY_NOW", "Staff manual retry");
      await loadBoard();
      await loadSelectedDetails(selectedJourneyId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to retry task");
    } finally {
      setBusyTaskId(null);
    }
  };

  const handleResolveTask = async (taskId: string) => {
    try {
      setBusyTaskId(taskId);
      await jgApi.patchTask(taskId, "RESOLVE", "Resolved by hospital staff");
      await loadBoard();
      await loadSelectedDetails(selectedJourneyId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve task");
    } finally {
      setBusyTaskId(null);
    }
  };

  const handleTakeover = async (journeyId: string) => {
    try {
      setTakingOver(true);
      await jgApi.takeoverJourney(journeyId, "Staff took over from dashboard");
      await loadBoard();
      await loadSelectedDetails(journeyId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to take over journey");
    } finally {
      setTakingOver(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-brand-900">Hospital Staff Dashboard</h1>
          <p className="text-sm text-muted">
            Live AI receptionist calls, real-time escalations, active patient journeys, and manual recovery controls.
          </p>
        </div>
        <span
          className={`inline-flex items-center rounded-full px-3 py-1 text-xs font-semibold ${
            connected
              ? "bg-success-surface text-success"
              : "bg-surface-2 text-muted"
          }`}
        >
          {connected ? "Staff Stream Connected" : "Auto-refresh 3s"}
        </span>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-danger/30 bg-danger-surface p-4 text-sm text-danger"
        >
          {error}
        </div>
      )}

      {/* Pinned Urgent Escalation Banner */}
      <UrgentAlertBanner
        escalations={escalations}
        onAcknowledge={handleAck}
        onHandoffComplete={handleHandoff}
        onResolve={handleResolve}
        busyId={busyEscalationId}
      />

      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-12">
        <div className="space-y-6 xl:col-span-8">
          <HandoffsPanel
            handoffs={handoffs}
            busyId={busyHandoffId}
            onResolve={handleResolveHandoff}
            onOpenJourney={(id) => setSelectedJourneyId(id)}
            onTestDeskPhone={async () => (await jgApi.testDeskPhone()).message}
          />
          <LiveCallsPanel calls={calls} handoffs={handoffs} onOpenJourney={(id) => setSelectedJourneyId(id)} />
          <ActiveJourneysTable
            journeys={journeys}
            selectedJourneyId={selectedJourneyId}
            onSelect={(j) => setSelectedJourneyId(j.journey_id)}
          />
          <PendingTasksPanel
            tasks={tasks}
            onRetryNow={handleRetryTask}
            onResolve={handleResolveTask}
            busyTaskId={busyTaskId}
          />
        </div>

        <div className="xl:col-span-4">
          <JourneyDrawer
            journey={selectedJourney}
            events={events}
            onTakeover={handleTakeover}
            takingOver={takingOver}
          />
        </div>
      </div>
    </div>
  );
}
