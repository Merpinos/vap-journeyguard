"use client";

import { useState } from "react";
import Link from "next/link";
import { AlertTriangle, ChevronDown, ChevronUp, RefreshCw, Activity } from "lucide-react";

interface ErrorStateProps {
  title?: string;
  message?: string;
  technicalDetails?: string | null;
  onRetry?: () => void;
  retryLabel?: string;
  showStatusLink?: boolean;
}

export function ErrorState({
  title = "Unable to connect to JourneyGuard",
  message = "We're having trouble connecting to the hospital system. Your information has not been confirmed.",
  technicalDetails,
  onRetry,
  retryLabel = "Try Again",
  showStatusLink = true,
}: ErrorStateProps) {
  const [showDetails, setShowDetails] = useState(false);

  return (
    <div
      role="alert"
      className="rounded-xl border border-danger-border bg-danger-surface p-5 text-ink"
    >
      <div className="flex items-start gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-danger/10 text-danger">
          <AlertTriangle className="h-5 w-5" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-bold text-danger-strong">{title}</h2>
          <p className="mt-1 text-sm text-ink-2">{message}</p>

          <div className="mt-4 flex flex-wrap items-center gap-3">
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex min-h-[40px] items-center gap-2 rounded-lg bg-danger px-4 py-2 text-sm font-semibold text-white transition hover:bg-danger-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-danger"
              >
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                {retryLabel}
              </button>
            )}
            {showStatusLink && (
              <Link
                href="/journeyguard"
                className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg border border-line bg-card px-3.5 py-2 text-sm font-semibold text-ink transition hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-cobalt"
              >
                <Activity className="h-4 w-4 text-brand-800" aria-hidden="true" />
                View System Status
              </Link>
            )}
          </div>

          {technicalDetails && (
            <div className="mt-4 border-t border-danger-border/60 pt-3">
              <button
                type="button"
                onClick={() => setShowDetails((prev) => !prev)}
                aria-expanded={showDetails}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-muted hover:text-ink focus-visible:outline-2 focus-visible:outline-cobalt"
              >
                {showDetails ? (
                  <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                Developer diagnostics
              </button>
              {showDetails && (
                <pre className="mt-2 overflow-x-auto rounded-lg border border-danger-border bg-card p-3 font-mono-code text-xs text-danger-strong">
                  {technicalDetails}
                </pre>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
