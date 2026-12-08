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
      className="rounded-xl border border-[#D0D5DD] bg-white p-4 shadow-xs"
    >
      <h2 className="text-base font-semibold text-[#0A2540]">2. Break & Recover Controls</h2>
      <p className="mt-1 text-xs text-[#475467]">
        Inject faults into <span className="font-mono-code">mock_hospital.*</span> or drive patient turns.
      </p>

      <div className="mt-4 space-y-3">
        {/* Call Drop */}
        <div className="rounded-lg border border-[#D0D5DD] bg-[#F3F8FD] p-3">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="drop-point-select" className="text-sm font-semibold text-[#0A2540]">
              Call Drop
            </label>
            <select
              id="drop-point-select"
              value={dropPoint}
              onChange={(e) => setDropPoint(e.target.value as "after_submit" | "before_submit")}
              className="min-h-[36px] rounded-md border border-[#D0D5DD] bg-white px-2 text-xs font-medium"
            >
              <option value="after_submit">After submit</option>
              <option value="before_submit">Before submit</option>
            </select>
          </div>
          <button
            type="button"
            disabled={disabled}
            onClick={() => void onAction("drop-call", { drop_point: dropPoint })}
            className="mt-2 inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg border border-[#B45309] bg-[#FEF3C7] px-3 text-sm font-semibold text-[#B45309] hover:bg-[#FDE68A] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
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
        <div className="rounded-lg border border-[#D0D5DD] bg-[#F3F8FD] p-3">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="api-failure-select" className="text-sm font-semibold text-[#0A2540]">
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
              className="min-h-[36px] rounded-md border border-[#D0D5DD] bg-white px-2 text-xs font-medium"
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
            className="mt-2 inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg border border-[#B45309] bg-white px-3 text-sm font-semibold text-[#B45309] hover:bg-[#FEF3C7] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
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
        <div className="rounded-lg border border-[#D0D5DD] bg-[#F3F8FD] p-3">
          <p className="text-sm font-semibold text-[#0A2540]">Lab Report Delay (LAB-3001)</p>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onInjectFault("LAB_REPORT_DELAY", { report_id: "LAB-3001" })}
              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white px-2 text-xs font-semibold text-[#101828] hover:bg-[#E3EFFA] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
            >
              <FileClock className="h-4 w-4" aria-hidden="true" />
              <span>Hold Pending</span>
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onAction("release-report", { report_id: "LAB-3001" })}
              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg border border-[#1B7F4B] bg-[#ECFDF3] px-2 text-xs font-semibold text-[#1B7F4B] hover:bg-[#D1FADF] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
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
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg bg-[#1D6FB8] px-3 text-sm font-semibold text-white hover:bg-[#123A6B] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
          >
            <CalendarPlus className="h-4 w-4" aria-hidden="true" />
            <span>Book Slot (Patient Turn)</span>
          </button>

          <button
            type="button"
            disabled={disabled}
            onClick={() => void onAction("reconnect", {})}
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-[#1D6FB8] bg-white px-3 text-sm font-semibold text-[#1D6FB8] hover:bg-[#E3EFFA] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            <span>Reconnect & Reconcile</span>
          </button>

          <button
            type="button"
            disabled={disabled}
            onClick={() => void onAction("duplicate", { concurrent: true })}
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-[#D0D5DD] bg-white px-3 text-sm font-semibold text-[#101828] hover:bg-[#F3F8FD] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
          >
            <CopyCheck className="h-4 w-4" aria-hidden="true" />
            <span>Duplicate Request (2x Race)</span>
          </button>

          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onAction("restore-service", {})}
              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg border border-[#1B7F4B] bg-[#ECFDF3] px-2 text-xs font-semibold text-[#1B7F4B] hover:bg-[#D1FADF] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
            >
              <Wrench className="h-4 w-4" aria-hidden="true" />
              <span>Restore Service</span>
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onAction("retry", {})}
              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white px-2 text-xs font-semibold text-[#101828] hover:bg-[#F3F8FD] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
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
              className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-[#D0D5DD] bg-white px-2 text-xs font-semibold text-[#101828] hover:bg-[#F3F8FD] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
            >
              Visit Done
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => void onAction("request-followup", {})}
              className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-[#D0D5DD] bg-white px-2 text-xs font-semibold text-[#101828] hover:bg-[#F3F8FD] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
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
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg bg-[#B42318] px-3 text-sm font-semibold text-white hover:bg-[#912018] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
          >
            <AlertOctagon className="h-4 w-4" aria-hidden="true" />
            <span>Emergency Trigger (Chest Pain)</span>
          </button>
        </div>
      </div>
    </section>
  );
}
