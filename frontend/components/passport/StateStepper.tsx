"use client";

import { AlertTriangle, Calendar, Check, Clock, CircleDot } from "lucide-react";
import type { I18nDict, SupportedLang } from "../../lib/i18n";
import { getDict } from "../../lib/i18n";
import type { PassportStep } from "../../lib/types";

interface StateStepperProps {
  steps: PassportStep[];
  lang: SupportedLang;
}

export function StateStepper({ steps, lang }: StateStepperProps) {
  const dict: I18nDict = getDict(lang);

  return (
    <section
      aria-label={dict.journey_progress_aria}
      className="rounded-lg border border-line bg-card p-5 shadow-sm sm:p-6"
    >
      <ol className="grid grid-cols-1 gap-4 sm:grid-cols-5">
        {steps.map((step) => {
          const isDone = step.status === "done";
          const isActive = step.status === "active";
          const isAttention = step.status === "attention";

          const circleClass = isDone
            ? "bg-success-surface text-success border border-success/30"
            : isAttention
              ? "bg-warning-surface text-warning border-2 border-warning"
              : isActive
                ? "bg-brand-50 text-brand-800 border-2 border-brand-800"
                : "bg-surface-2 text-muted border border-line";

          const statusTextClass = isDone
            ? "text-success"
            : isAttention
              ? "text-warning"
              : isActive
                ? "text-brand-800"
                : "text-muted";

          const Icon = isDone
            ? Check
            : isAttention
              ? AlertTriangle
              : isActive
                ? Clock
                : step.id === "followup"
                  ? Calendar
                  : CircleDot;

          return (
            <li key={step.id} className="flex items-center gap-3 sm:flex-col sm:items-start sm:gap-2">
              <span
                className={`inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${circleClass}`}
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
              </span>
              <div>
                <p className="text-sm font-semibold text-brand-900">
                  {dict.step_labels[step.id] || step.label}
                </p>
                <p className={`text-xs font-semibold ${statusTextClass}`}>
                  {dict.step_status[step.status]}
                </p>
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
