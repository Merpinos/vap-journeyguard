"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, CheckCircle2, Search } from "lucide-react";

import { Badge, buttonClass, DoctorAvatar, Modal, Skeleton, useToast } from "@/components/console/ui";
import {
  addDays,
  BookEntry,
  consoleApi,
  DOCTOR_PROFILES,
  DirectoryPatient,
  FALLBACK_DOCTORS,
  istDate,
  istDay,
  istTime,
} from "@/lib/console";

export interface BookingTarget {
  patient_id: string;
  full_name: string;
  journey_id: string | null;
}

/**
 * Book (or move) an OPD appointment through the same booking service Vaani uses: the hospital is asked, and
 * the appointment only counts as confirmed once the hospital has verified it.
 */
export function BookingModal({
  open,
  onClose,
  patient: presetPatient,
  reschedule,
  doctorId: presetDoctor,
}: {
  open: boolean;
  onClose: () => void;
  patient?: BookingTarget | null;
  reschedule?: BookEntry | null;
  doctorId?: string | null;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const today = istDay();
  const [patient, setPatient] = useState<BookingTarget | null>(presetPatient ?? null);
  const [term, setTerm] = useState("");
  const [department, setDepartment] = useState<string>("");
  const [doctorId, setDoctorId] = useState<string>(presetDoctor ?? reschedule?.doctor_id ?? "");
  const [day, setDay] = useState(today);
  const [slotId, setSlotId] = useState<string>("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setPatient(
      presetPatient ??
        (reschedule ? { patient_id: reschedule.patient_id, full_name: reschedule.patient_name ?? reschedule.patient_id, journey_id: reschedule.journey_id } : null)
    );
    const doc = presetDoctor ?? reschedule?.doctor_id ?? "";
    setDoctorId(doc);
    setDepartment(FALLBACK_DOCTORS.find((d) => d.doctor_id === doc)?.department ?? "");
    setDay(today);
    setSlotId("");
    setTerm("");
  }, [open, presetPatient, presetDoctor, reschedule, today]);

  const departments = useMemo(() => Array.from(new Set(FALLBACK_DOCTORS.map((d) => d.department))), []);
  const doctors = FALLBACK_DOCTORS.filter((d) => !department || d.department === department);

  const found = useQuery({
    queryKey: ["console", "patients", "pick", term],
    queryFn: () => consoleApi.patients({ q: term, limit: 6 }),
    enabled: open && !patient && term.trim().length >= 2,
  });
  const slots = useQuery({
    queryKey: ["console", "slots", doctorId, day],
    queryFn: () => consoleApi.appointments({ start: day, days: 1, doctor_id: doctorId }),
    enabled: open && !!doctorId,
  });
  const open_slots = (slots.data?.slots ?? []).filter((s) => s.status === "OPEN" && new Date(s.starts_at).getTime() > Date.now());
  const chosen = open_slots.find((s) => s.slot_id === slotId);

  const submit = async () => {
    if (!patient || !chosen) return;
    setSaving(true);
    try {
      let journeyId = patient.journey_id;
      try {
        journeyId = (await consoleApi.activeJourney(patient.patient_id)).journey_id ?? journeyId;
      } catch {
        // no open journey: fall back to the latest one
      }
      if (!journeyId) throw new Error("This patient has no journey to book against yet.");
      // Moving an appointment: the new slot was checked open above, so cancel the old one, then book.
      if (reschedule) await consoleApi.cancel(reschedule.request_id);
      const res = await consoleApi.book(journeyId, { doctor_id: chosen.doctor_id, slot_id: chosen.slot_id, slot_start: chosen.starts_at });
      const confirmed = res.status === "CONFIRMED";
      toast({
        tone: confirmed ? "success" : "info",
        title: confirmed
          ? `${reschedule ? "Moved" : "Booked"}: ${patient.full_name}, ${istDate(chosen.starts_at)} at ${istTime(chosen.starts_at)}`
          : "Sent to the hospital: waiting for it to confirm",
        body: confirmed ? "Verified with the hospital's system." : "It shows as Pending until the hospital confirms. Do not tell the patient it is booked yet.",
      });
      void qc.invalidateQueries({ queryKey: ["console"] });
      onClose();
    } catch (e) {
      toast({ tone: "error", title: "Could not book that slot", body: e instanceof Error ? e.message : undefined });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={reschedule ? "Reschedule appointment" : "Book an appointment"} wide>
      <div className="space-y-6">
        {/* Patient */}
        <section>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-subtle">Patient</h3>
          {patient ? (
            <div className="mt-2 flex items-center justify-between rounded-lg border border-line bg-surface-3 px-4 py-3">
              <div>
                <p className="text-sm font-semibold text-ink">{patient.full_name}</p>
                <p className="text-xs text-muted">{patient.patient_id}</p>
              </div>
              {!presetPatient && !reschedule && (
                <button type="button" className={buttonClass.ghost} onClick={() => setPatient(null)}>
                  Change
                </button>
              )}
            </div>
          ) : (
            <div className="mt-2">
              <label className="relative block">
                <span className="sr-only">Find a patient</span>
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden="true" />
                <input
                  autoFocus
                  value={term}
                  onChange={(e) => setTerm(e.target.value)}
                  placeholder="Name, patient ID or last 4 digits of mobile"
                  className="h-10 w-full rounded-lg border border-line bg-card pl-9 pr-3 text-sm focus:border-cobalt focus:outline-none focus:ring-2 focus:ring-cobalt/20"
                />
              </label>
              {term.trim().length >= 2 && (
                <ul className="mt-2 divide-y divide-line-soft rounded-lg border border-line">
                  {found.isLoading && <li className="p-3 text-xs text-muted">Searching…</li>}
                  {found.data?.items.length === 0 && <li className="p-3 text-xs text-muted">No patient matches “{term}”.</li>}
                  {found.data?.items.map((p: DirectoryPatient) => (
                    <li key={p.patient_id}>
                      <button
                        type="button"
                        onClick={() => setPatient({ patient_id: p.patient_id, full_name: p.full_name, journey_id: p.journey_id })}
                        className="flex w-full items-center justify-between px-3 py-2.5 text-left hover:bg-surface-3"
                      >
                        <span className="text-sm font-semibold text-ink">{p.full_name}</span>
                        <span className="text-xs text-muted">
                          {p.patient_id} · {p.phone_masked ?? "no mobile"}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>

        {/* Doctor */}
        <section>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-subtle">Doctor</h3>
            <label className="text-xs text-muted">
              <span className="mr-2">Department</span>
              <select
                value={department}
                onChange={(e) => {
                  setDepartment(e.target.value);
                  setDoctorId("");
                  setSlotId("");
                }}
                className="h-9 rounded-lg border border-line bg-card px-2 text-sm text-ink"
              >
                <option value="">All departments</option>
                {departments.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </label>
          </div>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {doctors.map((d) => (
              <button
                key={d.doctor_id}
                type="button"
                aria-pressed={doctorId === d.doctor_id}
                onClick={() => {
                  setDoctorId(d.doctor_id);
                  setSlotId("");
                }}
                className={`flex items-center gap-3 rounded-lg border px-3 py-2.5 text-left transition ${
                  doctorId === d.doctor_id ? "border-brand-900 bg-brand-100" : "border-line hover:bg-surface-3"
                }`}
              >
                <DoctorAvatar doctorId={d.doctor_id} name={d.name} size={40} />
                <span className="min-w-0">
                  <span className="block truncate text-sm font-semibold text-ink">{d.name}</span>
                  <span className="block truncate text-xs text-muted">
                    {d.department} · {DOCTOR_PROFILES[d.doctor_id]?.days}
                  </span>
                </span>
              </button>
            ))}
          </div>
        </section>

        {/* Day and slot */}
        {doctorId && (
          <section>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-subtle">Day and time (IST)</h3>
            <div className="mt-2 flex gap-2 overflow-x-auto pb-1">
              {Array.from({ length: 7 }, (_, i) => addDays(today, i)).map((d) => (
                <button
                  key={d}
                  type="button"
                  aria-pressed={day === d}
                  onClick={() => {
                    setDay(d);
                    setSlotId("");
                  }}
                  className={`min-w-[64px] rounded-lg border px-3 py-2 text-center transition ${
                    day === d ? "border-brand-900 bg-brand-900 text-white" : "border-line text-ink hover:bg-surface-3"
                  }`}
                >
                  <span className="block text-[11px] opacity-80">{istDate(`${d}T12:00:00+05:30`, { weekday: "short" })}</span>
                  <span className="block text-sm font-semibold">{istDate(`${d}T12:00:00+05:30`, { day: "numeric", month: "short" })}</span>
                </button>
              ))}
            </div>
            <div className="mt-3">
              {slots.isLoading ? (
                <Skeleton className="h-12" />
              ) : open_slots.length === 0 ? (
                <p className="rounded-lg bg-surface-3 px-4 py-3 text-sm text-muted">No open slots that day. Try another day.</p>
              ) : (
                <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Open slots">
                  {open_slots.map((s) => (
                    <button
                      key={s.slot_id}
                      type="button"
                      role="radio"
                      aria-checked={slotId === s.slot_id}
                      onClick={() => setSlotId(s.slot_id)}
                      className={`min-h-[40px] rounded-lg border px-4 text-sm font-semibold tabular-nums transition ${
                        slotId === s.slot_id ? "border-action bg-action text-white" : "border-line text-ink hover:border-brand-700"
                      }`}
                    >
                      {istTime(s.starts_at)}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </section>
        )}

        <div className="flex flex-col-reverse items-stretch gap-3 border-t border-line-soft pt-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="flex items-center gap-2 text-xs text-muted">
            <CalendarClock className="h-4 w-4 shrink-0" aria-hidden="true" />
            Confirmed only after the hospital verifies it.
            {reschedule && <Badge tone="warning">Current: {istDate(reschedule.starts_at)} {istTime(reschedule.starts_at)}</Badge>}
          </p>
          <button type="button" className={buttonClass.primary} disabled={!patient || !chosen || saving} onClick={() => void submit()}>
            <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
            {saving ? "Booking…" : reschedule ? "Move appointment" : "Book appointment"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
