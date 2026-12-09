"use client";

import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  PauseCircle,
  RefreshCw,
  ShieldAlert,
  UserCheck,
  XCircle,
} from "lucide-react";

interface StatusChipProps {
  state: string;
  label?: string;
}

const STYLE_MAP: Record<
  string,
  { bg: string; text: string; border: string; Icon: typeof CheckCircle2; defaultLabel: string }
> = {
  APPOINTMENT_CONFIRMED: {
    bg: "bg-success-surface",
    text: "text-success",
    border: "border-success-border",
    Icon: CheckCircle2,
    defaultLabel: "Confirmed",
  },
  FOLLOW_UP_SCHEDULED: {
    bg: "bg-success-surface",
    text: "text-success",
    border: "border-success-border",
    Icon: CheckCircle2,
    defaultLabel: "Follow-up Scheduled",
  },
  REPORT_READY: {
    bg: "bg-success-surface",
    text: "text-success",
    border: "border-success-border",
    Icon: CheckCircle2,
    defaultLabel: "Report Ready",
  },
  RECOVERED: {
    bg: "bg-success-surface",
    text: "text-success",
    border: "border-success-border",
    Icon: CheckCircle2,
    defaultLabel: "Recovered",
  },
  INTERRUPTED: {
    bg: "bg-warning-surface",
    text: "text-warning",
    border: "border-warning-border",
    Icon: PauseCircle,
    defaultLabel: "Interrupted",
  },
  SERVICE_UNAVAILABLE: {
    bg: "bg-warning-surface",
    text: "text-warning",
    border: "border-warning-border",
    Icon: AlertTriangle,
    defaultLabel: "Service Down",
  },
  PENDING_VERIFICATION: {
    bg: "bg-warning-surface",
    text: "text-warning",
    border: "border-warning-border",
    Icon: Clock,
    defaultLabel: "Pending Verification",
  },
  REPORT_PENDING: {
    bg: "bg-warning-surface",
    text: "text-warning",
    border: "border-warning-border",
    Icon: Clock,
    defaultLabel: "Waiting for Report",
  },
  HUMAN_REVIEW_REQUIRED: {
    bg: "bg-warning-surface",
    text: "text-warning",
    border: "border-warning-border",
    Icon: UserCheck,
    defaultLabel: "Staff Review",
  },
  ESCALATED: {
    bg: "bg-danger-surface",
    text: "text-danger",
    border: "border-danger-border",
    Icon: ShieldAlert,
    defaultLabel: "Escalated",
  },
  CANCELLED: {
    bg: "bg-surface-2",
    text: "text-muted",
    border: "border-line",
    Icon: XCircle,
    defaultLabel: "Cancelled",
  },
};

const FRIENDLY_LABELS: Record<string, string> = {
  REGISTERED: "Registered",
  APPOINTMENT_REQUESTED: "Booking Requested",
  APPOINTMENT_PROCESSING: "Booking in Progress",
  RECOVERY_IN_PROGRESS: "Recovering",
  VISIT_COMPLETED: "Visit Completed",
  FOLLOW_UP_PENDING: "Follow-up Pending",
};

function humanizeState(state: string): string {
  return (
    FRIENDLY_LABELS[state] ??
    state
      .toLowerCase()
      .split("_")
      .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
      .join(" ")
  );
}

export function StatusChip({ state, label }: StatusChipProps) {
  const cfg = STYLE_MAP[state] ?? {
    bg: "bg-info-surface",
    text: "text-cobalt",
    border: "border-info-border",
    Icon: RefreshCw,
    defaultLabel: humanizeState(state || "UNKNOWN"),
  };
  const Icon = cfg.Icon;

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${cfg.bg} ${cfg.text} ${cfg.border}`}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{label || cfg.defaultLabel}</span>
    </span>
  );
}
