"use client";

import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, Info, LucideIcon, TriangleAlert, X } from "lucide-react";

import { DOCTOR_PROFILES, initials } from "@/lib/console";

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        {eyebrow && (
          <p className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.18em] text-gold-ink">
            <span aria-hidden="true" className="h-px w-6 bg-gold" />
            {eyebrow}
          </p>
        )}
        <h1 className="mt-1.5 text-2xl font-semibold tracking-[-0.015em] text-brand-900 sm:text-[28px]">{title}</h1>
        {description && <p className="mt-1 max-w-2xl text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({
  title,
  subtitle,
  action,
  children,
  className = "",
  bodyClassName = "p-5",
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <section className={`rounded-xl border border-line bg-card shadow-[0_1px_2px_rgba(16,28,53,0.06)] ${className}`}>
      {(title || action) && (
        <header className="flex items-start justify-between gap-3 border-b border-line-soft px-5 py-4">
          <div>
            {title && <h2 className="text-[15px] font-semibold text-ink">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-subtle">{subtitle}</p>}
          </div>
          {action}
        </header>
      )}
      <div className={bodyClassName}>{children}</div>
    </section>
  );
}

export function Kpi({
  label,
  value,
  hint,
  icon: Icon,
  tone = "brand",
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  icon: LucideIcon;
  tone?: "brand" | "action" | "cobalt" | "warning";
}) {
  const tile = {
    brand: "bg-brand-100 text-brand-900",
    action: "bg-action-surface text-action-ink",
    cobalt: "bg-cobalt-surface text-cobalt",
    warning: "bg-warning-surface text-warning",
  }[tone];
  return (
    <div className="rounded-xl border border-line bg-card p-4 shadow-[0_1px_2px_rgba(16,28,53,0.06)]">
      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-muted">{label}</p>
        <span className={`flex h-8 w-8 items-center justify-center rounded-lg ${tile}`}>
          <Icon className="h-4 w-4" aria-hidden="true" />
        </span>
      </div>
      <p className="mt-2 text-[28px] font-bold leading-none tracking-tight text-ink tabular-nums">{value}</p>
      {hint && <p className="mt-2 text-xs text-subtle">{hint}</p>}
    </div>
  );
}

export type Tone = "neutral" | "success" | "warning" | "danger" | "info" | "action" | "brand";

const TONES: Record<Tone, string> = {
  neutral: "bg-surface-2 text-ink-2 border-line",
  success: "bg-success-surface text-success border-success-border",
  warning: "bg-warning-surface text-warning border-warning-border",
  danger: "bg-danger-surface text-danger border-danger-border",
  info: "bg-info-surface text-info border-info-border",
  action: "bg-action-surface text-action-ink border-action-border",
  brand: "bg-brand-100 text-brand-900 border-brand-200",
};

export function Badge({ tone = "neutral", children, dot = false }: { tone?: Tone; children: ReactNode; dot?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-semibold ${TONES[tone]}`}>
      {dot && <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}

/** A real photo when the doctor has one, otherwise a monogram tile. */
export function DoctorAvatar({
  doctorId,
  name,
  size = 40,
  className = "",
}: {
  doctorId: string;
  name: string;
  size?: number;
  className?: string;
}) {
  const photo = DOCTOR_PROFILES[doctorId]?.photo;
  const [failed, setFailed] = useState(false);
  if (photo && !failed) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={photo}
        alt={`Portrait of ${name}`}
        width={size}
        height={size}
        loading="lazy"
        onError={() => setFailed(true)}
        className={`shrink-0 rounded-full bg-surface-2 object-cover ${className}`}
        style={{ width: size, height: size }}
      />
    );
  }
  return <Monogram name={name} size={size} className={className} />;
}

export function Monogram({
  name,
  size = 40,
  tone = "brand",
  className = "",
}: {
  name: string | null | undefined;
  size?: number;
  tone?: "brand" | "bone";
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      className={`flex shrink-0 items-center justify-center rounded-full font-semibold ${
        tone === "brand" ? "bg-brand-900 text-brand-50" : "bg-surface-2 text-brand-900"
      } ${className}`}
      style={{ width: size, height: size, fontSize: Math.max(11, size * 0.36) }}
    >
      {initials(name)}
    </span>
  );
}

export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: Array<{ value: T; label: string }>;
  onChange: (v: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-line bg-surface-3 p-1">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={`min-h-[36px] rounded-lg px-3 text-xs font-semibold transition focus-visible:outline-2 focus-visible:outline-cobalt ${
            value === o.value ? "bg-brand-900 text-white shadow-sm" : "text-muted hover:text-ink"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function EmptyState({ icon: Icon, title, children }: { icon: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-10 text-center">
      <span className="flex h-11 w-11 items-center justify-center rounded-full bg-brand-100 text-brand-900">
        <Icon className="h-5 w-5" aria-hidden="true" />
      </span>
      <p className="mt-3 text-sm font-semibold text-ink">{title}</p>
      {children && <div className="mt-1 max-w-sm text-xs text-muted">{children}</div>}
    </div>
  );
}

export function Skeleton({ className = "" }: { className?: string }) {
  return <div aria-hidden="true" className={`animate-pulse rounded-lg bg-surface-2 ${className}`} />;
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="rounded-lg border border-danger-border bg-danger-surface px-4 py-3 text-sm text-danger">
      {error instanceof Error ? error.message : "Something went wrong loading this."}
    </p>
  );
}

/** Marks anything on screen that is a demonstration rather than live hospital data. */
export function SimulatedTag({ children = "Simulated" }: { children?: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-dashed border-warning-500 bg-warning-surface px-2 py-0.5 text-[11px] font-semibold text-warning">
      {children}
    </span>
  );
}

export const buttonClass = {
  primary:
    "inline-flex min-h-[40px] items-center justify-center gap-2 rounded-lg bg-action px-4 text-sm font-semibold text-white transition hover:bg-action-hover disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt",
  secondary:
    "inline-flex min-h-[40px] items-center justify-center gap-2 rounded-lg border border-line-strong bg-card px-4 text-sm font-semibold text-ink transition hover:bg-surface-3 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt",
  cobalt:
    "inline-flex min-h-[40px] items-center justify-center gap-2 rounded-lg bg-cobalt px-4 text-sm font-semibold text-white transition hover:bg-cobalt-hover disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt",
  danger:
    "inline-flex min-h-[40px] items-center justify-center gap-2 rounded-lg bg-danger px-4 text-sm font-semibold text-white transition hover:bg-danger-strong disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt",
  ghost:
    "inline-flex min-h-[36px] items-center justify-center gap-1.5 rounded-lg px-2.5 text-sm font-semibold text-cobalt transition hover:bg-cobalt-surface focus-visible:outline-2 focus-visible:outline-cobalt",
};

// ------------------------------------------------------------------------------------------ toasts

type ToastTone = "success" | "info" | "error";
interface ToastItem {
  id: number;
  tone: ToastTone;
  title: string;
  body?: string;
}

const ToastContext = createContext<(t: Omit<ToastItem, "id">) => void>(() => undefined);

export function useToast() {
  return useContext(ToastContext);
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const push = useCallback((t: Omit<ToastItem, "id">) => {
    setItems((cur) => [...cur.slice(-3), { ...t, id: Date.now() + Math.random() }]);
  }, []);
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-20 right-4 z-50 flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2 md:bottom-6">
        <AnimatePresence initial={false}>
          {items.map((t) => (
            <Toast key={t.id} item={t} onDone={() => setItems((cur) => cur.filter((x) => x.id !== t.id))} />
          ))}
        </AnimatePresence>
      </div>
    </ToastContext.Provider>
  );
}

function Toast({ item, onDone }: { item: ToastItem; onDone: () => void }) {
  useEffect(() => {
    const id = setTimeout(onDone, 5200);
    return () => clearTimeout(id);
  }, [onDone]);
  const Icon = item.tone === "success" ? CheckCircle2 : item.tone === "error" ? TriangleAlert : Info;
  const color = item.tone === "success" ? "text-success" : item.tone === "error" ? "text-danger" : "text-cobalt";
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 12, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: 8, scale: 0.98 }}
      transition={{ duration: 0.18 }}
      className="pointer-events-auto flex items-start gap-3 rounded-lg border border-line bg-card p-3.5 shadow-lg"
      role="status"
    >
      <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${color}`} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-ink">{item.title}</p>
        {item.body && <p className="mt-0.5 text-xs text-muted">{item.body}</p>}
      </div>
      <button type="button" onClick={onDone} aria-label="Dismiss" className="rounded p-1 text-subtle hover:bg-surface-2">
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </motion.div>
  );
}

// ------------------------------------------------------------------------------------------- modal

export function Modal({
  open,
  title,
  onClose,
  children,
  wide = false,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-4"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(e) => e.target === e.currentTarget && onClose()}
        >
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label={title}
            initial={{ y: 24, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: 16, opacity: 0 }}
            transition={{ type: "spring", stiffness: 380, damping: 32 }}
            className={`max-h-[92vh] w-full overflow-y-auto rounded-t-xl border border-line bg-card shadow-2xl sm:rounded-xl ${wide ? "sm:max-w-3xl" : "sm:max-w-lg"}`}
          >
            <header className="sticky top-0 z-10 flex items-center justify-between border-b border-line-soft bg-card px-5 py-4">
              <h2 className="text-base font-semibold text-ink">{title}</h2>
              <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-2 text-subtle hover:bg-surface-2">
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </header>
            <div className="p-5">{children}</div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
