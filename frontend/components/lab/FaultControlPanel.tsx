"use client";

import {
  AlertOctagon,
  CalendarPlus,
  CopyCheck,
  FileClock,
  Loader2,
  PhoneOff,
  RefreshCw,
  ServerCrash,
  Wrench,
} from "lucide-react";
import { useState } from "react";

interface FaultControlPanelProps {
  runActive: boolean;
  pendingControl: string | null;
  onInjectFault: (faultType: string, params?: Record<string, unknown>) => Promise<void>;
  onAction: (action: string, payload?: Record<string, unknown>) => Promise<void>;
}

export function FaultControlPanel({
  runActive,
  pendingControl,
  onInjectFault,
  onAction,
}: FaultControlPanelProps) {
  const [dropPoint, setDropPoint] = useState<"after_submit" | "before_submit">("after_submit");
  const [apiMode, setApiMode] = useState<"HOSPITAL_UNAVAILABLE" | "HOSPITAL_RESPONSE_LOST" | "HOSPITAL_SLOW">(
    "HOSPITAL_UNAVAILABLE"
  );

  const disabled = !runActive || pendingControl !== null;

  return (
    <section
      aria-label="Fault Controls and Actions"
      className="rounded-lg border border-line bg-card p-4 shadow-xs"
    >
      <h2 className="text-base font-semibold text-brand-900">2. Break & Recover Controls</h2>
      <p className="mt-1 text-xs text-muted">
        Inject faults into <span className="font-mono-code">mock_hospital.*</span> or drive patient turns.
      </p>

      <div className="mt-4 space-y-3">
        {/* Call Drop */}
        <div className="rounded-lg border border-line bg-canvas p-3">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="drop-point-select" className="text-sm font-semibold text-brand-900">
              Call Drop
            </label>
            <select
              id="drop-point-select"
              value={dropPoint}
              onChange={(e) => setDropPoint(e.target.value as "after_submit" | "before_submit")}
              className="min-h-[36px] rounded-md border border-line bg-card px-2 text-xs font-medium"
            >
              <option value="after_submit">After submit</option>
              <option value="before_submit">Before submit</option>
            </select>
          </div>
          <button
            type="button"
            disabled={disabled}
            onClick={() => void onAction("drop-call", { drop_point: dropPoint })}
            className="mt-2 inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg border border-warning bg-warning-surface px-3 text-sm font-semibold text-warning hover:bg-warning-border disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            {pendingControl === "drop-call" ? (
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <PhoneOff className="h-4 w-4" aria-hidden="true" />
            )}
            <span>Trigger Call Drop</span>
          </button>
        </div>

        {/* API Failure */}
        <div className="rounded-lg border border-line bg-canvas p-3">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="api-failure-select" className="text-sm font-semibold text-brand-900">
              API Failure
            </label>
            <select
              id="api-failure-select"
              value={apiMode}
              onChange={(e) =>
                setApiMode(
                  e.target.value as "HOSPITAL_UNAVAILABLE" | "HOSPITAL_RESPONSE_LOST" | "HOSPITAL_SLOW"
                )
              }
              className="min-h-[36px] rounded-md border border-line bg-card px-2 text-xs font-medium"
            >
              <option value="HOSPITAL_UNAVAILABLE">503 Unavailable</option>
              <option value="HOSPITAL_RESPONSE_LOST">Response Lost</option>
              <option value="HOSPITAL_SLOW">Slow Beyond Timeout</option>
            </select>
          </div>
          <button
            type="button"
            disabled={disabled}
            onClick={() => void onInjectFault(apiMode, { service: "appointments" })}
            className="mt-2 inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg border border-warning bg-card px-3 text-sm font-semibold text-warning hover:bg-warning-surface disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            {pendingControl === apiMode ? (
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <ServerCrash className="h-4 w-4" aria-hidden="true" />
            )}
            <span>Inject API Fault</span>
          </button>
        </div>

        {/* Lab Report Delay */}
        <div className="rounded-lg border border-line bg-canvas p-3">
          <p className="text-sm font-semibold text-brand-900">Lab Report Delay (LAB-3001)</p>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onInjectFault("LAB_REPORT_DELAY", { report_id: "LAB-3001" })}
              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg border border-line bg-card px-2 text-xs font-semibold text-ink hover:bg-brand-100 disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <FileClock className="h-4 w-4" aria-hidden="true" />
              <span>Hold Pending</span>
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onAction("release-report", { report_id: "LAB-3001" })}
              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg border border-success bg-success-surface px-2 text-xs font-semibold text-success hover:bg-success-tint disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <span>Release Ready</span>
            </button>
          </div>
        </div>

        {/* Scripted Patient & Recovery Actions */}
        <div className="grid grid-cols-1 gap-2 pt-1">
          <button
            type="button"
            disabled={disabled}
            onClick={() => void onAction("book", {})}
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg bg-cobalt px-3 text-sm font-semibold text-white hover:bg-cobalt-hover disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <CalendarPlus className="h-4 w-4" aria-hidden="true" />
            <span>Book Slot (Patient Turn)</span>
          </button>

          <button
            type="button"
            disabled={disabled}
            onClick={() => void onAction("reconnect", {})}
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-cobalt bg-card px-3 text-sm font-semibold text-cobalt hover:bg-brand-100 disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            <span>Reconnect & Reconcile</span>
          </button>

          <button
            type="button"
            disabled={disabled}
            onClick={() => void onAction("duplicate", { concurrent: true })}
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-line bg-card px-3 text-sm font-semibold text-ink hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <CopyCheck className="h-4 w-4" aria-hidden="true" />
            <span>Duplicate Request (2x Race)</span>
          </button>

          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onAction("restore-service", {})}
              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg border border-success bg-success-surface px-2 text-xs font-semibold text-success hover:bg-success-tint disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <Wrench className="h-4 w-4" aria-hidden="true" />
              <span>Restore Service</span>
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onAction("retry", {})}
              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg border border-line bg-card px-2 text-xs font-semibold text-ink hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
              <span>Retry Operation</span>
            </button>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onAction("mark-visit-completed", {})}
              className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-line bg-card px-2 text-xs font-semibold text-ink hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              Visit Done
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onAction("request-followup", {})}
              className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-line bg-card px-2 text-xs font-semibold text-ink hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              Ask Follow-up
            </button>
          </div>

          <button
            type="button"
            disabled={disabled}
            onClick={() =>
              void onAction("emergency", {
                concern_summary: "I have chest pain and my left arm feels heavy",
              })
            }
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg bg-danger px-3 text-sm font-semibold text-white hover:bg-danger-strong disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <AlertOctagon className="h-4 w-4" aria-hidden="true" />
            <span>Emergency Trigger (Chest Pain)</span>
          </button>
        </div>
      </div>
    </section>
  );
}
