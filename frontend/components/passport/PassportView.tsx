"use client";

import {
  AlertTriangle,
  Calendar,
  CheckCircle2,
  ChevronDown,
  Clock,
  Code2,
  FlaskConical,
  Languages,
  ShieldCheck,
} from "lucide-react";
import { formatMessage, getDict, translateStatusLabel, type SupportedLang } from "../../lib/i18n";
import type { PassportData } from "../../lib/types";
import { StateStepper } from "./StateStepper";
import { TechnicalDetailsPanel } from "./TechnicalDetailsPanel";

interface PassportViewProps {
  passport: PassportData;
  lang: SupportedLang;
  onChangeLang: (lang: SupportedLang) => void;
  staffMode: boolean;
  onToggleStaffMode: () => void;
  liveConnected?: boolean;
}

export function PassportView({
  passport,
  lang,
  onChangeLang,
  staffMode,
  onToggleStaffMode,
  liveConnected = false,
}: PassportViewProps) {
  const dict = getDict(lang);
  const localizedStatus = translateStatusLabel(passport.status_label, lang);

  const toneBadgeClass =
    passport.status_tone === "success"
      ? "bg-success-surface text-success border-success/20"
      : passport.status_tone === "danger"
        ? "bg-danger-surface text-danger border-danger/20"
        : passport.status_tone === "warning"
          ? "bg-warning-surface text-warning border-warning/20"
          : "bg-info-surface text-info border-info/20";

  const ToneIcon =
    passport.status_tone === "success"
      ? CheckCircle2
      : passport.status_tone === "danger" || passport.status_tone === "warning"
        ? AlertTriangle
        : Clock;

  const formattedApptWhen = passport.appointment?.when
    ? new Date(passport.appointment.when).toLocaleString(lang === "hi" ? "hi-IN" : "en-IN", {
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : null;

  return (
    <div className="min-h-screen bg-canvas text-ink">
      {/* Clean Patient Header (No Admin Sidebar) */}
      <header className="sticky top-0 z-30 border-b border-line bg-card/95 px-4 py-3 backdrop-blur-md sm:px-6">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-vermilion text-white">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <span className="text-base font-bold text-brand-900">{dict.brand}</span>
              {liveConnected && (
                <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-action-surface px-2 py-0.5 text-[11px] font-semibold text-action-ink">
                  Live
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span className="rounded-lg bg-brand-100 px-2.5 py-1 font-mono text-xs font-semibold text-brand-900">
              {passport.journey_code}
            </span>

            <div
              role="group"
              aria-label={dict.language_label}
              className="inline-flex rounded-lg border border-line bg-card p-0.5"
            >
              <button
                type="button"
                onClick={() => onChangeLang("en")}
                aria-pressed={lang === "en"}
                className={`inline-flex min-h-[36px] items-center gap-1 rounded-md px-2.5 text-xs font-semibold transition focus-visible:outline-2 focus-visible:outline-cobalt ${
                  lang === "en" ? "bg-brand-800 text-white" : "text-muted hover:bg-brand-100"
                }`}
              >
                <Languages className="h-3.5 w-3.5" aria-hidden="true" />
                EN
              </button>
              <button
                type="button"
                onClick={() => onChangeLang("hi")}
                aria-pressed={lang === "hi"}
                className={`inline-flex min-h-[36px] items-center rounded-md px-2.5 text-xs font-semibold transition focus-visible:outline-2 focus-visible:outline-cobalt ${
                  lang === "hi" ? "bg-brand-800 text-white" : "text-muted hover:bg-brand-100"
                }`}
              >
                हिन्दी
              </button>
            </div>

            <button
              type="button"
              role="switch"
              aria-checked={staffMode}
              onClick={onToggleStaffMode}
              className={`inline-flex min-h-[40px] items-center gap-2 rounded-lg border px-3 py-1.5 text-xs font-semibold transition focus-visible:outline-2 focus-visible:outline-cobalt ${
                staffMode
                  ? "border-brand-800 bg-brand-800 text-white"
                  : "border-line bg-card text-muted hover:text-brand-900"
              }`}
            >
              <Code2 className="h-4 w-4" aria-hidden="true" />
              <span>{dict.staff_toggle}</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl space-y-6 p-4 sm:p-6">
        {/* Warm Greeting Hero */}
        <section className="space-y-4 rounded-2xl border border-line bg-card p-6 shadow-sm sm:p-8">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h1 className="text-2xl font-bold text-brand-900 sm:text-3xl">
              {formatMessage(dict.greeting, { name: passport.patient_first_name })}
            </h1>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-sm font-semibold ${toneBadgeClass}`}
            >
              <ToneIcon className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{localizedStatus}</span>
            </span>
          </div>

          <p className="max-w-prose text-base leading-relaxed text-ink">
            <strong>{dict.what_happens_next}</strong> {passport.what_happens_next}
          </p>
        </section>

        {/* 5-Step Progress */}
        <StateStepper steps={passport.steps} lang={lang} />

        {/* Appointment, Report, Follow-up Cards */}
        <div className="grid grid-cols-1 items-stretch gap-5 md:grid-cols-3">
          {/* Appointment Card */}
          <article className="flex flex-col justify-between gap-4 rounded-xl border border-line bg-card p-6 shadow-sm">
            <div className="space-y-3">
              <div className="space-y-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${
                    passport.appointment
                      ? "border-success/20 bg-success-surface text-success"
                      : "border-info/20 bg-info-surface text-info"
                  }`}
                >
                  {passport.appointment ? (
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  <span>
                    {passport.appointment ? dict.truth_labels.VERIFIED : dict.truth_labels.RECORDED}
                  </span>
                </span>
                <h2 className="text-lg font-bold text-brand-900">{dict.cards.appointment_title}</h2>
              </div>

              {passport.appointment ? (
                <>
                  <p className="text-base font-semibold text-brand-900">
                    {passport.appointment.doctor} · {passport.appointment.department}
                  </p>
                  <p className="text-sm tabular-nums text-ink">{formattedApptWhen}</p>
                </>
              ) : (
                <>
                  <p className="text-sm font-semibold text-brand-900">{dict.cards.appointment_empty}</p>
                  <p className="text-sm text-muted">{dict.cards.appointment_empty_note}</p>
                </>
              )}
            </div>

            <p className="border-t border-line-soft pt-3 font-mono text-xs text-muted">
              {passport.appointment
                ? `${dict.cards.reference_prefix} ${passport.appointment.reference}`
                : dict.step_status.waiting}
            </p>
          </article>

          {/* Lab Report Card */}
          <article className="flex flex-col justify-between gap-4 rounded-xl border border-line bg-card p-6 shadow-sm">
            <div className="space-y-3">
              <div className="space-y-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${
                    passport.report?.status === "Ready"
                      ? "border-success/20 bg-success-surface text-success"
                      : "border-info/20 bg-info-surface text-info"
                  }`}
                >
                  <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {passport.report?.status === "Ready"
                      ? dict.cards.report_ready
                      : dict.cards.report_waiting}
                  </span>
                </span>
                <h2 className="text-lg font-bold text-brand-900">{dict.cards.report_title}</h2>
              </div>

              {passport.report ? (
                <>
                  <p className="text-base font-semibold text-brand-900">{passport.report.test}</p>
                  <p className="text-sm text-muted">
                    {passport.report.status === "Ready"
                      ? dict.cards.followup_ready
                      : dict.cards.report_waiting_note}
                  </p>
                </>
              ) : (
                <p className="text-sm text-muted">{dict.cards.report_empty}</p>
              )}
            </div>

            <p className="border-t border-line-soft pt-3 text-xs font-medium text-muted">
              {passport.report ? passport.report.status : dict.step_status.waiting}
            </p>
          </article>

          {/* Follow-up Card */}
          <article className="flex flex-col justify-between gap-4 rounded-xl border border-line bg-card p-6 shadow-sm">
            <div className="space-y-3">
              <div className="space-y-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface-2 px-2.5 py-1 text-xs font-semibold text-muted">
                  <Calendar className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {passport.next_followup?.status || dict.cards.followup_planned}
                  </span>
                </span>
                <h2 className="text-lg font-bold text-brand-900">{dict.cards.followup_title}</h2>
              </div>

              <p className="text-base font-semibold text-brand-900">
                {passport.next_followup?.title || dict.cards.followup_empty}
              </p>
              <p className="text-sm text-muted">
                {passport.next_followup?.note || dict.cards.followup_note}
              </p>
            </div>

            <p className="border-t border-line-soft pt-3 text-xs font-medium text-muted">
              {passport.next_followup?.status || dict.step_status.waiting}
            </p>
          </article>
        </div>

        {/* Recovery Notes Collapsible Section */}
        <details className="rounded-xl border border-line bg-card p-5 shadow-sm">
          <summary className="flex cursor-pointer items-center justify-between gap-2 rounded-md text-brand-900 font-semibold focus-visible:outline-2 focus-visible:outline-cobalt">
            <div className="flex items-center gap-2.5">
              <ShieldCheck className="h-5 w-5 text-success" aria-hidden="true" />
              <span>{dict.recovery_notes_title}</span>
              {passport.recovery_notes.length > 0 && (
                <span className="rounded-full bg-brand-100 px-2 py-0.5 text-xs font-semibold text-brand-800">
                  {passport.recovery_notes.length}
                </span>
              )}
            </div>
            <ChevronDown className="h-4 w-4 text-muted" aria-hidden="true" />
          </summary>

          <div className="mt-3 border-t border-line-soft pt-3 text-sm text-muted">
            {passport.recovery_notes.length > 0 ? (
              <ul className="list-disc space-y-1.5 pl-5">
                {passport.recovery_notes.map((note, idx) => (
                  <li key={idx}>{note}</li>
                ))}
              </ul>
            ) : (
              <p>{dict.recovery_notes_empty}</p>
            )}
          </div>
        </details>

        {/* Staff-only Technical Audit Details (Rendered strictly when switch is ON & staff data present) */}
        {staffMode && passport.technical_details && (
          <TechnicalDetailsPanel details={passport.technical_details} lang={lang} />
        )}
      </main>
    </div>
  );
}
