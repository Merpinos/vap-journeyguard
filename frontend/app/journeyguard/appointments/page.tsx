"use client";

import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, CalendarX2, ChevronLeft, ChevronRight, Clock } from "lucide-react";

import { BookingModal } from "@/components/console/BookingModal";
import { Badge, buttonClass, Card, DoctorAvatar, ErrorNote, Modal, PageHeader, Segmented, Skeleton, Tone, useToast } from "@/components/console/ui";
import { addDays, BookEntry, BookStatus, consoleApi, doctorById, FALLBACK_DOCTORS, istDate, istDay, istTime } from "@/lib/console";

const STATUS: Record<BookStatus, { label: string; tone: Tone; card: string }> = {
  CONFIRMED: { label: "Confirmed", tone: "success", card: "border-l-success bg-success-surface" },
  PENDING: { label: "Pending", tone: "warning", card: "border-l-warning-500 bg-warning-surface" },
  CANCELLED: { label: "Cancelled", tone: "neutral", card: "border-l-line-strong bg-surface-2 opacity-70" },
  NOT_BOOKED: { label: "Not booked", tone: "neutral", card: "border-l-line-strong bg-surface-2" },
};

const ist = (iso: string) => istDay(new Date(iso));
const timeKey = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" });

export default function AppointmentsPage() {
  const today = istDay();
  const [view, setView] = useState<"day" | "week">("week");
  const [anchor, setAnchor] = useState(today);
  const [doctor, setDoctor] = useState("");
  const [showCancelled, setShowCancelled] = useState(false);
  const [booking, setBooking] = useState<{ doctorId?: string; reschedule?: BookEntry } | null>(null);
  const [detail, setDetail] = useState<BookEntry | null>(null);

  const days = view === "day" ? 1 : 7;
  const book = useQuery({
    queryKey: ["console", "appointments", anchor, days, doctor],
    queryFn: () => consoleApi.appointments({ start: anchor, days, doctor_id: doctor || undefined }),
  });
  const doctors = book.data?.doctors.length ? book.data.doctors : FALLBACK_DOCTORS;
  const appts = (book.data?.appointments ?? []).filter((a) => showCancelled || a.status !== "CANCELLED");
  const counts = useMemo(() => {
    const all = book.data?.appointments ?? [];
    return {
      confirmed: all.filter((a) => a.status === "CONFIRMED").length,
      pending: all.filter((a) => a.status === "PENDING").length,
      cancelled: all.filter((a) => a.status === "CANCELLED").length,
      open: (book.data?.slots ?? []).filter((s) => s.status === "OPEN" && new Date(s.starts_at).getTime() > Date.now()).length,
    };
  }, [book.data]);

  const step = (n: number) => setAnchor((a) => addDays(a, n * days));
  const rangeLabel =
    view === "day"
      ? istDate(`${anchor}T12:00:00+05:30`, { weekday: "long", day: "numeric", month: "long" })
      : `${istDate(`${anchor}T12:00:00+05:30`)} – ${istDate(`${addDays(anchor, 6)}T12:00:00+05:30`, { day: "numeric", month: "short", year: "numeric" })}`;

  return (
    <div>
      <PageHeader
        eyebrow="Scheduling"
        title="Appointments"
        description="The OPD book: what Vaani and the desk have booked, verified with the hospital, and which slots are still open."
        actions={
          <button type="button" className={buttonClass.primary} onClick={() => setBooking({})}>
            <CalendarPlus className="h-4 w-4" aria-hidden="true" /> New appointment
          </button>
        }
      />

      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        {[
          ["Confirmed", counts.confirmed, "text-success"],
          ["Pending hospital check", counts.pending, "text-warning"],
          ["Cancelled", counts.cancelled, "text-muted"],
          ["Open slots left", counts.open, "text-cobalt"],
        ].map(([label, n, color]) => (
          <div key={String(label)} className="rounded-2xl border border-line bg-card px-4 py-3">
            <p className="text-xs text-muted">{label}</p>
            <p className={`mt-1 text-2xl font-bold tabular-nums ${color}`}>{book.isLoading ? "…" : n}</p>
          </div>
        ))}
      </div>

      <Card bodyClassName="p-0">
        <div className="flex flex-wrap items-center gap-3 border-b border-line-soft p-4">
          <div className="flex items-center gap-1">
            <button type="button" className={buttonClass.ghost} onClick={() => step(-1)} aria-label={`Previous ${view}`}>
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            </button>
            <button type="button" className={buttonClass.secondary} onClick={() => setAnchor(today)}>
              Today
            </button>
            <button type="button" className={buttonClass.ghost} onClick={() => step(1)} aria-label={`Next ${view}`}>
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          <p className="text-sm font-semibold text-ink">{rangeLabel}</p>
          <div className="ml-auto flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 text-xs text-muted">
              <input type="checkbox" checked={showCancelled} onChange={(e) => setShowCancelled(e.target.checked)} className="h-4 w-4 accent-brand-900" />
              Show cancelled
            </label>
            <label className="text-xs text-muted">
              <span className="sr-only">Doctor</span>
              <select value={doctor} onChange={(e) => setDoctor(e.target.value)} className="h-9 rounded-lg border border-line bg-card px-2 text-sm text-ink">
                <option value="">All doctors</option>
                {FALLBACK_DOCTORS.map((d) => (
                  <option key={d.doctor_id} value={d.doctor_id}>
                    {d.name} · {d.department}
                  </option>
                ))}
              </select>
            </label>
            <Segmented
              label="Calendar view"
              value={view}
              onChange={setView}
              options={[
                { value: "day", label: "Day" },
                { value: "week", label: "Week" },
              ]}
            />
          </div>
        </div>
        <ErrorNote error={book.error} />
        {book.isLoading ? (
          <Skeleton className="m-4 h-[420px]" />
        ) : view === "week" ? (
          <WeekView anchor={anchor} today={today} appts={appts} slots={book.data?.slots ?? []} onOpen={setDetail} />
        ) : (
          <DayView
            doctors={doctors.filter((d) => !doctor || d.doctor_id === doctor)}
            appts={appts}
            slots={book.data?.slots ?? []}
            onOpen={setDetail}
            onBook={(doctorId) => setBooking({ doctorId })}
          />
        )}
      </Card>

      <AppointmentDetail
        entry={detail}
        onClose={() => setDetail(null)}
        onReschedule={(e) => {
          setDetail(null);
          setBooking({ reschedule: e });
        }}
      />
      <BookingModal open={!!booking} onClose={() => setBooking(null)} doctorId={booking?.doctorId} reschedule={booking?.reschedule} />
    </div>
  );
}

function WeekView({
  anchor,
  today,
  appts,
  slots,
  onOpen,
}: {
  anchor: string;
  today: string;
  appts: BookEntry[];
  slots: Array<{ starts_at: string; status: string }>;
  onOpen: (e: BookEntry) => void;
}) {
  const days = Array.from({ length: 7 }, (_, i) => addDays(anchor, i));
  return (
    <div className="grid grid-cols-1 divide-y divide-line-soft sm:grid-cols-7 sm:divide-x sm:divide-y-0">
      {days.map((d) => {
        const list = appts.filter((a) => ist(a.starts_at) === d);
        const open = slots.filter((s) => s.status === "OPEN" && ist(s.starts_at) === d && new Date(s.starts_at).getTime() > Date.now()).length;
        return (
          <div key={d} className={`min-h-[360px] p-2 ${d === today ? "bg-brand-50" : ""}`}>
            <div className="mb-2 px-1">
              <p className={`text-[11px] font-semibold uppercase tracking-wider ${d === today ? "text-action-ink" : "text-subtle"}`}>
                {istDate(`${d}T12:00:00+05:30`, { weekday: "short" })}
              </p>
              <p className="text-lg font-bold text-ink">{istDate(`${d}T12:00:00+05:30`, { day: "numeric" })}</p>
              <p className="text-[11px] text-cobalt">{open ? `${open} open slots` : "Fully booked / closed"}</p>
            </div>
            <ul className="space-y-1.5">
              {list.map((a) => (
                <li key={a.request_id}>
                  <AppointmentChip entry={a} onOpen={onOpen} />
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

function AppointmentChip({ entry, onOpen, compact = false }: { entry: BookEntry; onOpen: (e: BookEntry) => void; compact?: boolean }) {
  const doc = doctorById(entry.doctor_id);
  return (
    <button
      type="button"
      onClick={() => onOpen(entry)}
      className={`block w-full rounded-lg border-l-[3px] px-2 py-1.5 text-left transition hover:brightness-95 focus-visible:outline-2 focus-visible:outline-cobalt ${STATUS[entry.status].card}`}
    >
      <span className="block text-[11px] font-semibold tabular-nums text-ink-2">
        {istTime(entry.starts_at)} · {STATUS[entry.status].label}
      </span>
      <span className="block truncate text-xs font-semibold text-ink">{entry.patient_name ?? entry.patient_id}</span>
      {!compact && <span className="block truncate text-[11px] text-muted">{doc?.name}</span>}
    </button>
  );
}

function DayView({
  doctors,
  appts,
  slots,
  onOpen,
  onBook,
}: {
  doctors: Array<{ doctor_id: string; name: string; department: string }>;
  appts: BookEntry[];
  slots: Array<{ slot_id: string; doctor_id: string; starts_at: string; status: string }>;
  onOpen: (e: BookEntry) => void;
  onBook: (doctorId: string) => void;
}) {
  const times = Array.from(new Set(slots.map((s) => timeKey(s.starts_at)))).sort();
  if (times.length === 0) {
    return <p className="p-6 text-sm text-muted">No OPD slots that day: the clinic is closed or the hospital system did not answer.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[720px] border-collapse text-sm">
        <thead>
          <tr className="bg-surface-3 text-left text-[11px] font-semibold uppercase tracking-wider text-subtle">
            <th className="sticky left-0 z-10 w-[220px] bg-surface-3 px-4 py-2.5">Doctor</th>
            {times.map((t) => (
              <th key={t} className="px-2 py-2.5 text-center tabular-nums">
                {istTime(`2026-01-01T${t}:00+05:30`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line-soft">
          {doctors.map((d) => (
            <tr key={d.doctor_id}>
              <th scope="row" className="sticky left-0 z-10 bg-card px-4 py-2 text-left font-normal">
                <span className="flex items-center gap-2.5">
                  <DoctorAvatar doctorId={d.doctor_id} name={d.name} size={32} />
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-semibold text-ink">{d.name}</span>
                    <span className="block truncate text-[11px] text-muted">{d.department}</span>
                  </span>
                </span>
              </th>
              {times.map((t) => {
                const slot = slots.find((s) => s.doctor_id === d.doctor_id && timeKey(s.starts_at) === t);
                const entry = slot && appts.find((a) => a.slot_id === slot.slot_id && a.status !== "CANCELLED");
                const past = slot && new Date(slot.starts_at).getTime() < Date.now();
                return (
                  <td key={t} className="h-16 min-w-[110px] p-1 align-top">
                    {entry ? (
                      <AppointmentChip entry={entry} onOpen={onOpen} compact />
                    ) : slot?.status === "OPEN" && !past ? (
                      <button
                        type="button"
                        onClick={() => onBook(d.doctor_id)}
                        className="flex h-full min-h-[52px] w-full items-center justify-center rounded-lg border border-dashed border-brand-300 text-[11px] font-semibold text-brand-700 hover:bg-brand-50"
                      >
                        Open · Book
                      </button>
                    ) : slot ? (
                      <span className="flex h-full min-h-[52px] items-center justify-center rounded-lg bg-surface-2 text-[11px] text-subtle">
                        {past ? "Past" : "Booked"}
                      </span>
                    ) : null}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AppointmentDetail({ entry, onClose, onReschedule }: { entry: BookEntry | null; onClose: () => void; onReschedule: (e: BookEntry) => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [busy, setBusy] = useState(false);
  const doc = doctorById(entry?.doctor_id);
  const upcoming = entry ? new Date(entry.starts_at).getTime() > Date.now() : false;
  const cancel = async () => {
    if (!entry) return;
    setBusy(true);
    try {
      await consoleApi.cancel(entry.request_id);
      toast({ tone: "success", title: `Cancelled ${entry.patient_name ?? entry.patient_id}'s appointment`, body: "The slot is open again." });
      void qc.invalidateQueries({ queryKey: ["console"] });
      onClose();
    } catch (e) {
      toast({ tone: "error", title: "Could not cancel", body: e instanceof Error ? e.message : undefined });
    } finally {
      setBusy(false);
      setConfirmCancel(false);
    }
  };
  return (
    <Modal open={!!entry} onClose={onClose} title="Appointment">
      {entry && (
        <div className="space-y-4">
          <div className="flex items-center gap-3">
            {doc && <DoctorAvatar doctorId={doc.doctor_id} name={doc.name} size={52} />}
            <div>
              <p className="text-base font-semibold text-ink">{entry.patient_name ?? entry.patient_id}</p>
              <p className="text-sm text-muted">
                {doc?.name} · {doc?.department}
              </p>
            </div>
            <span className="ml-auto">
              <Badge tone={STATUS[entry.status].tone}>{STATUS[entry.status].label}</Badge>
            </span>
          </div>
          <dl className="grid grid-cols-2 gap-3 rounded-xl bg-surface-3 p-4 text-sm">
            <div>
              <dt className="text-xs text-subtle">When</dt>
              <dd className="font-semibold text-ink">
                {istDate(entry.starts_at, { weekday: "short", day: "numeric", month: "short" })}, {istTime(entry.starts_at)}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-subtle">Type</dt>
              <dd className="font-semibold text-ink">{entry.kind === "FOLLOW_UP" ? "Follow-up" : "Consultation"}</dd>
            </div>
            <div>
              <dt className="text-xs text-subtle">Patient ID</dt>
              <dd className="font-semibold text-ink">{entry.patient_id}</dd>
            </div>
            <div>
              <dt className="text-xs text-subtle">Hospital reference</dt>
              <dd className="font-semibold text-ink">{entry.hospital_appointment_id ?? "Awaiting hospital"}</dd>
            </div>
          </dl>
          {entry.status === "PENDING" && (
            <p className="flex gap-2 rounded-xl border border-warning-border bg-warning-surface px-3 py-2 text-xs text-warning">
              <Clock className="h-4 w-4 shrink-0" aria-hidden="true" /> The hospital has not confirmed this yet. Do not tell the patient it is booked.
            </p>
          )}
          {upcoming && entry.status !== "CANCELLED" && (
            <div className="flex flex-wrap justify-end gap-2">
              {confirmCancel ? (
                <>
                  <span className="mr-auto self-center text-sm text-ink-2">Cancel this appointment?</span>
                  <button type="button" className={buttonClass.secondary} onClick={() => setConfirmCancel(false)}>
                    Keep it
                  </button>
                  <button type="button" className={buttonClass.danger} disabled={busy} onClick={() => void cancel()}>
                    {busy ? "Cancelling…" : "Yes, cancel"}
                  </button>
                </>
              ) : (
                <>
                  <button type="button" className={buttonClass.secondary} onClick={() => setConfirmCancel(true)}>
                    <CalendarX2 className="h-4 w-4" aria-hidden="true" /> Cancel
                  </button>
                  <button type="button" className={buttonClass.primary} onClick={() => onReschedule(entry)}>
                    Reschedule
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
